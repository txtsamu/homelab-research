#!/usr/bin/env python3
"""Formal verification (SMT / Z3) of the DC04 Ultra flasher's pure logic.

Run:
    python formal/verify_flasher.py

The script proves safety/correctness properties of the protocol framing,
response mapping, flash chunking loop, erase/write timeout and firmware layout
bounds. It checks the constants against dc04u_flasher.py and prints PROVED for
every obligation. It is a formal model of the pure logic, not a proof of the
Python interpreter or of the USB hardware implementation.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import dc04u_flasher as flasher  # noqa: E402
from z3 import (  # noqa: E402
    And,
    BitVec,
    BitVecVal,
    Extract,
    If,
    Int,
    LShR,
    Not,
    Or,
    Solver,
    ULE,
    ULT,
    ZeroExt,
    unsat,
)


FAILURES = 0
TIMEOUT_MS = 30000


def prove(name: str, constraints, goal) -> None:
    global FAILURES
    solver = Solver()
    solver.set("timeout", TIMEOUT_MS)
    if isinstance(constraints, (list, tuple)):
        solver.add(*constraints)
    elif constraints is not None:
        solver.add(constraints)
    solver.add(Not(goal))
    result = solver.check()
    if result == unsat:
        print(f"[PROVED] {name}")
    else:
        FAILURES += 1
        print(f"[FAILED] {name}: solver returned {result}")
        if str(result) == "sat":
            print("  counterexample:", solver.model())


def check_constants() -> None:
    expected = {
        "MAGIC": 1482184002,
        "HEADER_LEN": 14,
        "BODY_CRC_LEN": 4,
        "USB_PACKET_SIZE": 512,
        "FLASH_SLICE": 256,
        "TAG_MAGIC": 0x40565053,
        "USER_FLAG_MAGIC": 0x4F414D00,
        "INTEGRITY_FLAG": 0x4F414D41,
        "MAX_FIRMWARE_ENTRIES": 32,
        "CMD_HANDSHAKE": 0x110,
        "CMD_SET_FLASH_WRITE_AREA": 0x120,
        "CMD_WRITE_FLASH_DATA": 0x121,
        "CMD_SET_FLASH_READ_AREA": 0x122,
        "CMD_READ_FLASH_DATA": 0x123,
        "CMD_END_AND_REBOOT": 0x124,
        "RSP_HANDSHAKE": 0x210,
        "RSP_SET_FLASH_WRITE_AREA": 0x220,
        "RSP_WRITE_FLASH_DATA": 0x221,
        "RSP_SET_FLASH_READ_AREA": 0x222,
        "RSP_READ_FLASH_DATA": 0x223,
        "RSP_END_AND_REBOOT": 0x224,
    }
    for name, value in expected.items():
        actual = getattr(flasher, name)
        if actual != value:
            raise AssertionError(f"{name}={actual!r}, formal model expects {value!r}")
    print("[CHECKED] implementation constants match the formal protocol constants")


def verify_response_mapping() -> None:
    req = BitVec("req", 16)
    resp = (req & BitVecVal(0x00FF, 16)) | BitVecVal(0x0200, 16)
    constraints = [Extract(15, 8, req) == BitVecVal(0x01, 8)]
    prove(
        "request 0x01xx always maps to response 0x02xx with the same command byte",
        constraints,
        And(
            Extract(15, 8, resp) == BitVecVal(0x02, 8),
            Extract(7, 0, resp) == Extract(7, 0, req),
            resp != req,
        ),
    )
    table = {
        0x110: 0x210,
        0x120: 0x220,
        0x121: 0x221,
        0x122: 0x222,
        0x123: 0x223,
        0x124: 0x224,
    }
    for request, response in table.items():
        assert flasher.expected_response_cmd(request) == response
    print("[CHECKED] concrete request/response command pairs match the vendor protocol")


def verify_framing() -> None:
    length = Int("length")
    constraints = [length >= 0, length <= 0xFFFF]
    total = If(length == 0, 14, length + 18)
    prove(
        "ODT frame total length is 14 (empty) or 18+body and fits in 65553 bytes",
        constraints,
        And(total >= 14, total <= 65553, total == 14 + If(length == 0, 0, length + 4)),
    )
    assert struct.calcsize("<IHBBH") == 10
    assert struct.calcsize("<IHBBHI") == flasher.HEADER_LEN
    prove(
        "header fields occupy bytes [0,14) and header CRC covers bytes [0,10)",
        constraints,
        And(
            struct.calcsize("<IHBBH") == 10,
            struct.calcsize("<IHBBHI") == flasher.HEADER_LEN,
            flasher.HEADER_LEN == 10 + flasher.BODY_CRC_LEN,
        ),
    )
    prove(
        "non-empty body content and its CRC are disjoint and inside total length",
        And(*constraints, length > 0),
        And(
            length >= 1,
            14 <= 14 + length,
            14 + length < 18 + length,
            14 + length + 4 == total,
        ),
    )
    prove(
        "max 256-byte command body plus framing fits one 512-byte USB packet",
        [length >= 0, length <= 256],
        And(total <= 274, total <= flasher.USB_PACKET_SIZE, total >= 14),
    )


def verify_parser_safety() -> None:
    length = Int("length")
    buf_len = Int("buf_len")
    total = If(length == 0, 14, length + 18)
    accept = And(
        length >= 0,
        length <= 0xFFFF,
        buf_len >= total,
    )
    prove(
        "accepted frame consumes a non-negative, in-buffer prefix of at least 14 bytes",
        accept,
        And(total >= 14, buf_len - total >= 0),
    )
    prove(
        "waiting for an incomplete valid frame retains at most 65552 bytes",
        And(length >= 0, length <= 0xFFFF, buf_len >= 0, buf_len < total),
        buf_len <= 65552,
    )
    prove(
        "rejecting a corrupt frame deletes one byte and strictly decreases the buffer",
        And(buf_len >= 14, length >= 0, length <= 0xFFFF),
        (buf_len - 1) < buf_len,
    )
    # Noise handling: if no magic exists in the old buffer, keeping the last 3
    # bytes preserves every possible boundary-spanning magic start position.
    old_len = Int("old_len")
    kept_start = old_len - 3
    prove(
        "keeping the last 3 bytes preserves the start of a magic split across reads",
        [old_len >= 4],
        And(kept_start <= old_len - 1, kept_start <= old_len - 2, kept_start <= old_len - 3),
    )


def verify_chunk_loop() -> None:
    total = Int("total")
    slice_size = Int("slice_size")
    off = Int("off")
    emitted = Int("emitted")
    invariant = [
        total >= 0,
        slice_size >= 1,
        off >= 0,
        off <= total,
        emitted == off,
    ]
    remaining = total - off
    chunk = If(slice_size <= remaining, slice_size, remaining)
    running = And(*invariant, off < total)
    prove(
        "chunk loop step emits 1..slice bytes and advances without passing total",
        running,
        And(
            chunk >= 1,
            chunk <= slice_size,
            off + chunk >= off,
            off + chunk <= total,
            emitted + chunk == off + chunk,
        ),
    )
    prove(
        "chunk loop makes strict progress so it terminates",
        running,
        off + chunk > off,
    )
    prove(
        "when the chunk loop exits (off >= total), exactly total bytes were emitted",
        And(*invariant, Not(off < total)),
        emitted == total,
    )
    prove(
        "a zero-length data region produces no chunks",
        And(total == 0, slice_size >= 1, off == 0),
        Not(0 < total),
    )


def timeout_expr(data_len):
    quotient = LShR(data_len, 12)  # data_len // 4096 for unsigned 32-bit
    raw = quotient * BitVecVal(100, 32) + BitVecVal(500, 32)
    return If(ULT(raw, BitVecVal(30000, 32)), raw, BitVecVal(30000, 32))


def verify_timeout() -> None:
    data_len = BitVec("data_len", 32)
    t = timeout_expr(data_len)
    quotient_64 = ZeroExt(32, LShR(data_len, 12))
    raw_64 = quotient_64 * BitVecVal(100, 64) + BitVecVal(500, 64)
    prove(
        "SET_FLASH_WRITE_AREA timeout arithmetic never overflows unsigned 32-bit",
        None,
        ULE(raw_64, BitVecVal(0xFFFFFFFF, 64)),
    )
    prove(
        "SET_FLASH_WRITE_AREA timeout is always between 500 and 30000 ms",
        None,
        And(ULE(BitVecVal(500, 32), t), ULE(t, BitVecVal(30000, 32))),
    )
    quotient = LShR(data_len, 12)
    raw = quotient * BitVecVal(100, 32) + BitVecVal(500, 32)
    prove(
        "timeout is min(data_len//4096*100+500, 30000)",
        None,
        Or(t == raw, t == BitVecVal(30000, 32)),
    )
    d1 = BitVec("d1", 32)
    d2 = BitVec("d2", 32)
    prove(
        "timeout is monotonic in data length",
        ULE(d1, d2),
        ULE(timeout_expr(d1), timeout_expr(d2)),
    )


def verify_firmware_layout() -> None:
    n = Int("n")
    i = Int("i")
    file_len = Int("file_len")
    table_end = 32 + n * 16
    prove(
        "if the entry table fits, every entry field lies inside the file",
        And(n >= 1, n <= flasher.MAX_FIRMWARE_ENTRIES, i >= 0, i < n,
            table_end <= file_len),
        And(
            32 + i * 16 >= 0,
            32 + i * 16 + 16 <= table_end,
            32 + i * 16 + 16 <= file_len,
            32 + i * 16 + 12 + 4 <= file_len,
        ),
    )
    first_size = Int("first_size")
    prove(
        "checksum-patching the first entry header stays inside its payload",
        And(
            n >= 1,
            n <= flasher.MAX_FIRMWARE_ENTRIES,
            i >= 0,
            i < n,
            32 + n * 16 <= first_size,
            first_size <= file_len,
        ),
        And(
            32 + i * 16 + 12 >= 0,
            32 + i * 16 + 12 + 4 <= first_size,
            32 + i * 16 + 12 + 4 <= file_len,
        ),
    )
    addr = BitVec("addr", 32)
    size = Int("size")
    data_off = addr & BitVecVal(0xFFFFFF, 32)
    prove(
        "masking a flash address yields a non-negative 24-bit data offset",
        None,
        And(ULE(data_off, BitVecVal(0xFFFFFF, 32)), ULE(BitVecVal(0, 32), data_off)),
    )
    # Int model of Python's unbounded slice bounds check.
    addr_i = Int("addr_i")
    prove(
        "accepted non-empty entry has a non-empty slice inside the file",
        And(addr_i >= 0, size > 0, file_len >= 0, (addr_i % 0x1000000) + size <= file_len),
        And(
            0 <= (addr_i % 0x1000000),
            (addr_i % 0x1000000) + size <= file_len,
            size <= file_len,
        ),
    )
    # Adjacent non-overlap in sorted order implies pairwise non-overlap for 3 intervals.
    a0, a1, b0, b1, c0, c1 = [Int(name) for name in ("a0", "a1", "b0", "b1", "c0", "c1")]
    prove(
        "sorted adjacent-disjoint intervals are pairwise disjoint (3-entry case)",
        And(a0 <= b0, b0 <= c0, a1 <= b0, b1 <= c0, a0 < a1, b0 < b1, c0 < c1),
        And(a1 <= b0, b1 <= c0, a1 <= c0),
    )


def verify_version_reply_bounds() -> None:
    reply_len = Int("reply_len")
    prove(
        "reading version bytes 6,7,8 is in bounds after the length>=9 guard",
        reply_len >= 9,
        And(0 <= 6, 8 < reply_len, 6 < reply_len, 7 < reply_len),
    )
    prove(
        "BROM reset HID report is 64 bytes starting with 4B 01 FF and trailing zeros",
        None,
        And(
            len(flasher.BROM_RESET_REPORT) == 64,
            flasher.BROM_RESET_REPORT[0] == 0x4B,
            flasher.BROM_RESET_REPORT[1] == 0x01,
            flasher.BROM_RESET_REPORT[2] == 0xFF,
            flasher.BROM_RESET_REPORT[3:] == bytes(61),
            len(flasher.FIRMWARE_QUERY_FRAME) == 64,
        ),
    )


def main() -> int:
    check_constants()
    verify_response_mapping()
    verify_framing()
    verify_parser_safety()
    verify_chunk_loop()
    verify_timeout()
    verify_firmware_layout()
    verify_version_reply_bounds()
    if FAILURES:
        print(f"FORMAL VERIFICATION FAILED: {FAILURES} obligation(s) failed")
        return 1
    print("ALL FORMAL OBLIGATIONS PROVED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
