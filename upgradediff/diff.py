"""Comparing two deployed implementations, and deciding whether the upgrade is safe to run."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Set

from .bytecode import selectors as read_selectors
from .rpc import Rpc, RpcError

EIP1967_IMPLEMENTATION_SLOT = "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc"
ZERO_ADDRESS = "0x" + "00" * 20


class DiffError(Exception):
    """The upgrade could not be compared at all."""


@dataclass
class Implementation:
    address: str
    size: int
    selectors: Set[str] = field(default_factory=set)


@dataclass
class Comparison:
    old: Implementation
    new: Implementation
    added: List[str]
    removed: List[str]
    kept: int
    allowed_removed: Set[str] = field(default_factory=set)
    blocking_removed: List[str] = field(default_factory=list)
    proxy_address: Optional[str] = None
    proxy_target: Optional[str] = None
    proxy_points_at_new: Optional[bool] = None
    warnings: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        if self.blocking_removed:
            return False
        if self.proxy_points_at_new is False:
            return False
        return True

    def as_dict(self) -> dict:
        return {
            "old": {"address": self.old.address, "size": self.old.size, "selectors": len(self.old.selectors)},
            "new": {"address": self.new.address, "size": self.new.size, "selectors": len(self.new.selectors)},
            "added": self.added,
            "removed": self.removed,
            "allowed_removed": sorted(self.allowed_removed),
            "blocking_removed": self.blocking_removed,
            "kept": self.kept,
            "size_delta": self.new.size - self.old.size,
            "proxy": {
                "address": self.proxy_address,
                "target": self.proxy_target,
                "points_at_new": self.proxy_points_at_new,
            },
            "warnings": self.warnings,
            "ok": self.ok,
        }


def _decode_address(word: Optional[str]) -> Optional[str]:
    if not word:
        return None
    clean = word[2:] if word.startswith("0x") else word
    address = "0x" + clean.rjust(40, "0")[-40:].lower()
    return None if address == ZERO_ADDRESS else address


def read_implementation(rpc: Rpc, address: str, block: str = "latest", label: str = "address") -> Implementation:
    code_hex = rpc.get_code(address, block)
    if code_hex in ("0x", "0x0", ""):
        raise DiffError(
            f"no code at {address} ({label}). If this is a proxy, pass the proxy with --proxy "
            f"and the implementation with --old or --new; a proxy address holds its own code, "
            f"an address with none is not a contract on this chain."
        )
    from .bytecode import from_hex

    code = from_hex(code_hex)
    return Implementation(address=address.lower(), size=len(code), selectors=read_selectors(code))


def proxy_target(rpc: Rpc, proxy: str, block: str = "latest") -> Optional[str]:
    return _decode_address(rpc.get_storage_at(proxy, EIP1967_IMPLEMENTATION_SLOT, block))


def compare(
    old: Implementation,
    new: Implementation,
    allowed_removed: Optional[Set[str]] = None,
    proxy: Optional[str] = None,
    target: Optional[str] = None,
) -> Comparison:
    allowed = {s.lower() for s in (allowed_removed or set())}
    added = sorted(new.selectors - old.selectors)
    removed = sorted(old.selectors - new.selectors)
    kept = len(old.selectors & new.selectors)

    comparison = Comparison(
        old=old, new=new, added=added, removed=removed, kept=kept, allowed_removed=allowed
    )
    comparison.blocking_removed = [s for s in removed if s not in allowed]

    if proxy is not None:
        comparison.proxy_address = proxy.lower()
        comparison.proxy_target = target
        comparison.proxy_points_at_new = target is not None and target == new.address

    if not new.selectors:
        comparison.warnings.append(
            "no function selectors found in the new code: it may be a proxy, a library, "
            "or code with a dispatcher this scan does not recognise"
        )
    if not old.selectors:
        comparison.warnings.append(
            "no function selectors found in the old code: the comparison of the function surface means nothing"
        )
    return comparison
