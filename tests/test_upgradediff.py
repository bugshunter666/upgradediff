"""Tests for upgradediff. No network: code and RPC answers are fixtures."""

from __future__ import annotations

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from upgradediff import cli
from upgradediff.bytecode import BytecodeError, code_size, from_hex, selectors, strip_metadata
from upgradediff.diff import Comparison, DiffError, Implementation, compare, proxy_target, read_implementation
from upgradediff.rpc import Rpc, RpcError

TRANSFER = "0xa9059cbb"
BALANCE = "0x70a08231"
APPROVE = "0x095ea7b3"
UPGRADE = "0x3659cfe6"


def dispatcher(*sigs: str) -> bytes:
    """A hand written dispatcher: PUSH4 sel EQ PUSH2 dest JUMPI, for each selector."""
    body = b""
    for sig in sigs:
        body += bytes.fromhex("63" + sig[2:] + "146100ff57")
    return body + bytes.fromhex("00")


class FakeRpc:
    def __init__(self, codes=None, storage=None):
        self.codes = codes or {}
        self.storage = storage or {}

    def get_code(self, address, block="latest"):
        return self.codes.get(address.lower(), "0x")

    def get_storage_at(self, address, slot, block="latest"):
        return self.storage.get(address.lower(), "0x" + "00" * 32)

    def block_number(self):
        return 1


class SelectorTests(unittest.TestCase):
    def test_two_selectors(self):
        found = selectors(dispatcher(TRANSFER, BALANCE))
        self.assertEqual(found, {TRANSFER, BALANCE})

    def test_none_in_empty_code(self):
        self.assertEqual(selectors(b""), set())

    def test_push4_that_is_not_compared_is_ignored(self):
        # PUSH4 followed by something that is not a comparison is not a selector.
        self.assertEqual(selectors(bytes.fromhex("63a9059cbb6000")), set())

    def test_gt_dispatcher_counts(self):
        self.assertEqual(selectors(bytes.fromhex("63a9059cbb116100ff57")), {TRANSFER})

    def test_metadata_is_not_read_as_code(self):
        # A CBOR tail that happens to contain a selector the code does not have.
        tail = bytes([0xA1]) + bytes.fromhex("63" + APPROVE[2:] + "146100ff57")
        length = len(tail).to_bytes(2, "big")
        code = dispatcher(TRANSFER) + tail + length
        self.assertEqual(selectors(code), {TRANSFER})
        self.assertLess(len(strip_metadata(code)), len(code))

    def test_size(self):
        self.assertEqual(code_size(dispatcher(TRANSFER)), 11)

    def test_bad_hex(self):
        with self.assertRaises(BytecodeError):
            from_hex("0xzz")
        with self.assertRaises(BytecodeError):
            from_hex("0xabc")


class CompareTests(unittest.TestCase):
    def impl(self, address, sigs, size=100):
        return Implementation(address=address, size=size, selectors=set(sigs))

    def test_removal_blocks(self):
        old = self.impl("0xaaa", [TRANSFER, BALANCE])
        new = self.impl("0xbbb", [TRANSFER])
        comparison = compare(old, new)
        self.assertEqual(comparison.removed, [BALANCE])
        self.assertEqual(comparison.blocking_removed, [BALANCE])
        self.assertEqual(comparison.kept, 1)
        self.assertFalse(comparison.ok)

    def test_allowed_removal_passes(self):
        old = self.impl("0xaaa", [TRANSFER, BALANCE])
        new = self.impl("0xbbb", [TRANSFER])
        comparison = compare(old, new, allowed_removed={BALANCE})
        self.assertEqual(comparison.blocking_removed, [])
        self.assertTrue(comparison.ok)

    def test_addition_alone_passes(self):
        old = self.impl("0xaaa", [TRANSFER])
        new = self.impl("0xbbb", [TRANSFER, APPROVE])
        comparison = compare(old, new)
        self.assertEqual(comparison.added, [APPROVE])
        self.assertTrue(comparison.ok)

    def test_size_delta_in_json(self):
        comparison = compare(self.impl("0xaaa", [TRANSFER], 100), self.impl("0xbbb", [TRANSFER], 130))
        self.assertEqual(comparison.as_dict()["size_delta"], 30)

    def test_proxy_pointing_at_new(self):
        old = self.impl("0xaaa", [TRANSFER])
        new = self.impl("0xbbb", [TRANSFER])
        comparison = compare(old, new, proxy="0xppp", target="0xbbb")
        self.assertTrue(comparison.proxy_points_at_new)
        self.assertTrue(comparison.ok)

    def test_proxy_pointing_somewhere_else_blocks(self):
        old = self.impl("0xaaa", [TRANSFER])
        new = self.impl("0xbbb", [TRANSFER])
        comparison = compare(old, new, proxy="0xppp", target="0xaaa")
        self.assertFalse(comparison.proxy_points_at_new)
        self.assertFalse(comparison.ok)

    def test_empty_proxy_slot_blocks(self):
        comparison = compare(self.impl("0xaaa", [TRANSFER]), self.impl("0xbbb", [TRANSFER]),
                             proxy="0xppp", target=None)
        self.assertFalse(comparison.proxy_points_at_new)
        self.assertFalse(comparison.ok)

    def test_warning_when_the_new_code_has_no_selectors(self):
        comparison = compare(self.impl("0xaaa", [TRANSFER]), self.impl("0xbbb", []))
        self.assertTrue(comparison.warnings)
        self.assertIn("no function selectors", comparison.warnings[0])

    def test_warning_when_the_old_code_has_no_selectors(self):
        comparison = compare(self.impl("0xaaa", []), self.impl("0xbbb", [TRANSFER]))
        self.assertTrue(any("old code" in w for w in comparison.warnings))


class ReadImplementationTests(unittest.TestCase):
    def test_no_code_is_an_error_with_a_next_step(self):
        rpc = FakeRpc()
        with self.assertRaises(DiffError) as caught:
            read_implementation(rpc, "0xaaa")
        self.assertIn("--proxy", str(caught.exception))

    def test_reads_selectors(self):
        rpc = FakeRpc({"0xaaa": "0x" + dispatcher(TRANSFER, BALANCE).hex()})
        impl = read_implementation(rpc, "0xAAA")
        self.assertEqual(impl.address, "0xaaa")
        self.assertEqual(impl.selectors, {TRANSFER, BALANCE})

    def test_proxy_target_from_the_1967_slot(self):
        rpc = FakeRpc(storage={"0xppp": "0x" + "00" * 12 + "bb" * 20})
        self.assertEqual(proxy_target(rpc, "0xppp"), "0x" + "bb" * 20)

    def test_empty_slot_is_none(self):
        self.assertIsNone(proxy_target(FakeRpc(), "0xppp"))


class CliTests(unittest.TestCase):
    def comparison(self, ok=True):
        old = Implementation("0xaaa", 100, {TRANSFER, BALANCE})
        new = Implementation("0xbbb", 120, {TRANSFER})
        return compare(old, new, allowed_removed={BALANCE} if ok else set())

    def run_cli(self, argv, comparison=None, error=None):
        out = io.StringIO()
        with mock.patch.object(cli, "read_implementation", side_effect=error) if error else mock.patch.object(
            cli, "read_implementation", side_effect=lambda rpc, address, block, label: (
                Implementation(address, 100, {TRANSFER, BALANCE}) if address == "0xaaa"
                else Implementation(address, 120, {TRANSFER})
            )
        ):
            with mock.patch.object(cli, "proxy_target", return_value=None):
                with redirect_stdout(out):
                    code = cli.main(argv)
        return code, out.getvalue()

    def test_clean_upgrade_exits_zero(self):
        code, out = self.run_cli(["--rpc", "http://x", "--old", "0xaaa", "--new", "0xbbb",
                                  "--allow-removed", BALANCE])
        self.assertEqual(code, 0)
        self.assertIn("safe to run", out)

    def test_removal_exits_one_and_names_the_selector(self):
        code, out = self.run_cli(["--rpc", "http://x", "--old", "0xaaa", "--new", "0xbbb"])
        self.assertEqual(code, 1)
        self.assertIn(BALANCE, out)
        self.assertIn("not safe to run", out)

    def test_json_output(self):
        code, out = self.run_cli(["--rpc", "http://x", "--old", "0xaaa", "--new", "0xbbb", "--json"])
        payload = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(payload["removed"], [BALANCE])
        self.assertFalse(payload["ok"])

    def test_no_code_exits_two(self):
        code, _ = self.run_cli(["--rpc", "http://x", "--old", "0xaaa", "--new", "0xbbb"],
                               error=DiffError("no code"))
        self.assertEqual(code, 2)

    def test_node_error_exits_two(self):
        code, _ = self.run_cli(["--rpc", "http://x", "--old", "0xaaa", "--new", "0xbbb"],
                               error=RpcError("no node"))
        self.assertEqual(code, 2)

    def test_allow_list_accepts_commas_and_bare_hex(self):
        self.assertEqual(cli._allow_list(["a9059cbb,70a08231"]), {"0xa9059cbb", "0x70a08231"})


class RpcTests(unittest.TestCase):
    def test_bad_url_raises(self):
        with self.assertRaises(RpcError):
            Rpc("http://127.0.0.1:1", timeout=1.0).block_number()


if __name__ == "__main__":
    unittest.main()
