"""Command line entry point for upgradediff."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import __version__
from .diff import DiffError, compare, proxy_target, read_implementation
from .rpc import Rpc, RpcError

EXIT_OK = 0
EXIT_DIFFERENCE = 1
EXIT_USAGE = 2


def _allow_list(values: Optional[List[str]]) -> set:
    out = set()
    for value in values or []:
        for part in value.split(","):
            part = part.strip().lower()
            if part:
                out.add(part if part.startswith("0x") else "0x" + part)
    return out


def render(comparison) -> str:
    lines = [
        f"old  {comparison.old.address}  {comparison.old.size} bytes  {len(comparison.old.selectors)} selectors",
        f"new  {comparison.new.address}  {comparison.new.size} bytes  {len(comparison.new.selectors)} selectors",
        "",
    ]
    if comparison.removed:
        lines.append(f"removed from the function surface ({len(comparison.removed)})")
        for selector in comparison.removed:
            note = "  allowed" if selector in comparison.allowed_removed else "  callers of this will revert"
            lines.append(f"  {selector}{note}")
    else:
        lines.append("removed from the function surface (0)")
    if comparison.added:
        lines.append(f"added to the function surface ({len(comparison.added)})")
        for selector in comparison.added:
            lines.append(f"  {selector}")
    else:
        lines.append("added to the function surface (0)")
    lines.append(f"unchanged ({comparison.kept})")
    delta = comparison.new.size - comparison.old.size
    lines.append(f"code size {comparison.old.size} -> {comparison.new.size} ({delta:+d} bytes)")

    if comparison.proxy_address:
        lines.append("")
        target = comparison.proxy_target or "nothing: the implementation slot is empty"
        lines.append(f"proxy {comparison.proxy_address} points at {target}")
        if comparison.proxy_points_at_new:
            lines.append("that is the new implementation")
        else:
            lines.append("that is not the new implementation, so this upgrade has not landed")

    if comparison.warnings:
        lines.append("")
        for warning in comparison.warnings:
            lines.append(f"warning: {warning}")

    lines.append("")
    if comparison.ok:
        allowed = len(comparison.allowed_removed)
        suffix = f" ({allowed} removal(s) allowed on purpose)" if allowed else ""
        if comparison.proxy_points_at_new:
            lines.append("upgrade is in place: the proxy points at the new code and no selector a caller depends on disappeared" + suffix)
        else:
            lines.append("safe to run: no selector a caller depends on disappears" + suffix)
    else:
        reasons = []
        if comparison.blocking_removed:
            reasons.append(f"{len(comparison.blocking_removed)} selector(s) disappear")
        if comparison.proxy_points_at_new is False:
            reasons.append("the proxy does not point at the new implementation")
        lines.append("not safe to run: " + ", ".join(reasons))
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog="upgradediff",
        description="Compare two deployed implementations of a proxy: what the upgrade changes, and whether it is safe to run.",
        epilog="Examples:\n"
               "  upgradediff --rpc $RPC --old 0xaaa --new 0xbbb\n"
               "  upgradediff --rpc $RPC --proxy 0xppp --old 0xaaa --new 0xbbb\n"
               "  upgradediff --rpc $RPC --old 0xaaa --new 0xbbb --allow-removed 0x12345678 --json\n",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--rpc", required=True, help="JSON-RPC endpoint")
    p.add_argument("--old", required=True, help="the implementation deployed now")
    p.add_argument("--new", required=True, help="the implementation proposed for the upgrade")
    p.add_argument("--proxy", help="the proxy address, to check which implementation it points at")
    p.add_argument("--allow-removed", action="append", metavar="SELECTOR",
                   help="a selector allowed to disappear, repeatable or comma separated")
    p.add_argument("--block", default="latest", help="block number or tag (default: latest)")
    p.add_argument("--timeout", type=float, default=20.0, help="RPC timeout in seconds")
    p.add_argument("--json", action="store_true", help="machine readable output")
    p.add_argument("--version", action="version", version=f"upgradediff {__version__}")
    args = p.parse_args(argv)

    rpc = Rpc(args.rpc, args.timeout)
    try:
        old = read_implementation(rpc, args.old, args.block, "the implementation deployed now")
        new = read_implementation(rpc, args.new, args.block, "the implementation proposed")
        target = proxy_target(rpc, args.proxy, args.block) if args.proxy else None
    except DiffError as exc:
        print(f"upgradediff: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except RpcError as exc:
        print(f"upgradediff: {exc}", file=sys.stderr)
        return EXIT_USAGE

    comparison = compare(old, new, _allow_list(args.allow_removed), args.proxy, target)

    if args.json:
        print(json.dumps(comparison.as_dict(), indent=2, sort_keys=True))
    else:
        print(render(comparison))
    return EXIT_OK if comparison.ok else EXIT_DIFFERENCE
