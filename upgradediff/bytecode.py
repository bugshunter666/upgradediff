"""Reading the function surface out of runtime bytecode, with no source and no ABI."""

from __future__ import annotations

from typing import List, Set

PUSH4 = 0x63
# A selector is a 4 byte constant the dispatcher compares or orders a call against.
COMPARISONS = {0x14: "EQ", 0x11: "GT", 0x10: "LT"}
LOOKAHEAD = 3


class BytecodeError(Exception):
    """The code is not something that can be read as runtime bytecode."""


def strip_metadata(code: bytes) -> bytes:
    """Remove the CBOR metadata suffix, whose bytes are not instructions.

    Solidity appends a CBOR map followed by its two byte length. Leaving it in
    would invent selectors out of metadata bytes, so it is cut before the scan.
    """
    if len(code) < 4:
        return code
    length = int.from_bytes(code[-2:], "big")
    if length == 0 or length + 2 > len(code):
        return code
    start = len(code) - length - 2
    if code[start] in (0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0xBF):
        return code[:start]
    return code


def selectors(code: bytes) -> Set[str]:
    """Every four byte constant the dispatcher compares against, as 0x hex."""
    body = strip_metadata(code)
    found: Set[str] = set()
    index = 0
    limit = len(body)
    while index < limit:
        if body[index] == PUSH4 and index + 5 <= limit:
            value = body[index + 1:index + 5]
            for step in range(1, LOOKAHEAD + 1):
                if index + 4 + step < limit and body[index + 4 + step] in COMPARISONS:
                    found.add("0x" + value.hex())
                    break
            index += 5
            continue
        index += 1
    return found


def code_size(code: bytes) -> int:
    return len(code)


def has_selector(found: Set[str], signature_selector: str) -> bool:
    return signature_selector.lower() in found


def from_hex(value: str) -> bytes:
    clean = value[2:] if value.startswith("0x") else value
    if len(clean) % 2:
        raise BytecodeError("the code has an odd number of hex characters")
    try:
        return bytes.fromhex(clean)
    except ValueError as exc:
        raise BytecodeError(f"the code is not hex: {exc}") from exc
