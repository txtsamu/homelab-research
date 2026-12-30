#!/usr/bin/env python3
"""Linux firmware flasher for the iBasso DC04 Ultra (DC04U).

The protocol was reverse engineered from iBasso's Windows updater
odt_usb_downloader_v1.2.6.exe (odt_usb_earphone.exe + odt_hid.dll, firmware
V3.76). It talks to the normal-mode HID interface only to request a reboot
into the device's BROM mode (0666:0888), then uses libusb to send the
ODT framed protocol over BROM interrupt endpoints 0x02 OUT / 0x81 IN.

Commands:
    info <fw.bin>        Validate firmware offline and print the write plan
    version              Read the running firmware version over /dev/hidraw
    inspect              Enter BROM, read chip info and current firmware header, reboot
    flash <fw.bin>       Dry run unless --execute is given

Requirements: pyusb and libusb-1.0. Linux access to /dev/hidraw* and the USB
device nodes requires root or the included udev rule.
"""
from __future__ import annotations

import argparse
import errno as errno_mod
import glob
import hashlib
import math
import os
import select
import struct
import sys
import time
import zlib
from collections import deque
from dataclasses import dataclass
from typing import Callable, Deque, Iterable, List, Optional, Sequence, Tuple

try:
    import usb.core
    import usb.util
except ImportError:  # pragma: no cover - import error is reported when hardware is used
    usb = None  # type: ignore[assignment]


# USB identities and the normal-mode HID reset report.
VID_NORMAL, PID_NORMAL = 0x0661, 0x0883
VID_BROM, PID_BROM = 0x0666, 0x0888
HID_REPORT_ID = 0x4B
HID_REPORT_SIZE = 64
BROM_RESET_REPORT = bytes([HID_REPORT_ID, 0x01, 0xFF]) + bytes(HID_REPORT_SIZE - 3)
FIRMWARE_QUERY_FRAME = bytes([HID_REPORT_ID, 0x80, 0x3F, 0x08, 0x58, 0xF0]) + bytes(HID_REPORT_SIZE - 6)

# ODT message framing and protocol commands.
MAGIC = 1482184002  # 0x58585542
MAGIC_BYTES = struct.pack("<I", MAGIC)
HEADER_LEN = 14  # magic, cmd, seq, flag, length, header crc32
BODY_CRC_LEN = 4
USB_PACKET_SIZE = 512
FLASH_SLICE = 256
MAX_DATA_LEN = 0xFFFFFFFF

CMD_HANDSHAKE = 0x110
CMD_SET_FLASH_WRITE_AREA = 0x120
CMD_WRITE_FLASH_DATA = 0x121
CMD_SET_FLASH_READ_AREA = 0x122
CMD_READ_FLASH_DATA = 0x123
CMD_END_AND_REBOOT = 0x124

RSP_HANDSHAKE = 0x210
RSP_SET_FLASH_WRITE_AREA = 0x220
RSP_WRITE_FLASH_DATA = 0x221
RSP_SET_FLASH_READ_AREA = 0x222
RSP_READ_FLASH_DATA = 0x223
RSP_END_AND_REBOOT = 0x224

# Firmware image format (new ODO/ODT layout used by DC04U V3.76).
TAG_MAGIC = 0x40565053  # "SPV@" at file offset 4
USER_FLAG_MAGIC = 0x4F414D00
INTEGRITY_FLAG = 0x4F414D41  # USER_FLAG_MAGIC | 0x41, integrity check enabled
HEADER_PREFIX_LEN = 32
ENTRY_LEN = 16
MIN_FIRMWARE_SIZE = 4096
MAX_FIRMWARE_ENTRIES = 32


class FlasherError(RuntimeError):
    pass


class FirmwareError(FlasherError):
    pass


class TransportError(FlasherError):
    pass


class ProtocolError(FlasherError):
    pass


class FlashVerifyError(FlasherError):
    pass


def log(message: str) -> None:
    print(message, flush=True)


def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def expected_response_cmd(cmd: int) -> int:
    """Request commands are 0x01xx and their replies are 0x02xx."""
    if not (0x0100 <= cmd <= 0x01FF):
        raise ValueError(f"request command must be 0x01xx, got 0x{cmd:04X}")
    return (cmd & 0x00FF) | 0x0200


def message_total_len(content_len: int) -> int:
    if content_len < 0 or content_len > 0xFFFF:
        raise ValueError("message content length out of range")
    return HEADER_LEN + (content_len + BODY_CRC_LEN if content_len else 0)


def make_message(cmd: int, seq: int, flag: int, content: bytes = b"") -> bytes:
    content = bytes(content)
    if not (0 <= cmd <= 0xFFFF):
        raise ValueError("cmd out of range")
    if len(content) > 0xFFFF:
        raise ValueError("content too long")
    header = struct.pack(
        "<IHBBH", MAGIC, cmd, seq & 0xFF, flag & 0xFF, len(content)
    )
    out = header + struct.pack("<I", crc32(header))
    if content:
        out += content + struct.pack("<I", crc32(content))
    return out


@dataclass(frozen=True)
class Frame:
    cmd: int
    seq: int
    flag: int
    content: bytes


class FrameParser:
    """Incremental ODT frame parser tolerant of padding, noise and fragmentation."""

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, data: bytes) -> List[Frame]:
        self.buf.extend(data)
        frames: List[Frame] = []
        while True:
            idx = self.buf.find(MAGIC_BYTES)
            if idx < 0:
                # Keep the last 3 bytes: a magic value could span two reads.
                if len(self.buf) > len(MAGIC_BYTES) - 1:
                    del self.buf[: -(len(MAGIC_BYTES) - 1)]
                break
            if idx:
                del self.buf[:idx]
            if len(self.buf) < HEADER_LEN:
                break
            magic, cmd, seq, flag, length, header_crc = struct.unpack_from(
                "<IHBBHI", self.buf, 0
            )
            if magic != MAGIC:
                del self.buf[0]
                continue
            if crc32(bytes(self.buf[:10])) != header_crc:
                del self.buf[0]
                continue
            total = message_total_len(length)
            if len(self.buf) < total:
                break
            if length:
                content = bytes(self.buf[HEADER_LEN : HEADER_LEN + length])
                body_crc = struct.unpack_from("<I", self.buf, HEADER_LEN + length)[0]
                if crc32(content) != body_crc:
                    del self.buf[0]
                    continue
            else:
                content = b""
            del self.buf[:total]
            frames.append(Frame(cmd, seq, flag, content))
        return frames


def write_timeout_ms(data_len: int) -> int:
    """Timeout used by the vendor tool for SET_FLASH_WRITE_AREA."""
    if data_len < 0:
        raise ValueError("data_len must be non-negative")
    return min(data_len // 4096 * 100 + 500, 30000)


def area_content(addr: int, data_len: int, data_slice: int) -> bytes:
    if not (0 <= addr <= 0xFFFFFFFF):
        raise ValueError("addr out of range")
    if not (0 <= data_len <= 0xFFFFFFFF):
        raise ValueError("data_len out of range")
    if not (0 <= data_slice <= 0xFFFFFFFF):
        raise ValueError("data_slice out of range")
    if addr + data_len > 0x100000000:
        raise ValueError("address range overflows 32-bit address space")
    return struct.pack("<IIII", addr, data_len, data_slice, 0)


def chunk_ranges(total_len: int, slice_size: int) -> Iterable[Tuple[int, int]]:
    """Yield (offset, size) chunks covering [0, total_len) with size <= slice_size."""
    if total_len < 0:
        raise ValueError("total_len must be non-negative")
    if slice_size <= 0:
        raise ValueError("slice_size must be positive")
    offset = 0
    while offset < total_len:
        size = min(slice_size, total_len - offset)
        yield offset, size
        offset += size


@dataclass(frozen=True)
class BinEntry:
    name: str
    addr: int
    size: int
    checksum: int
    data: bytes


@dataclass(frozen=True)
class FirmwareImage:
    path: str
    data: bytes
    sha256: str
    size: int
    user_flag: int
    encrypt_size: int
    build_date: str
    build_time: str
    entries: Tuple[BinEntry, ...]

    @property
    def nonzero_entries(self) -> Tuple[BinEntry, ...]:
        return tuple(e for e in self.entries if e.size != 0)

    @property
    def total_payload_bytes(self) -> int:
        return sum(e.size for e in self.nonzero_entries)

    @classmethod
    def load(cls, path: str) -> "FirmwareImage":
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as exc:
            raise FirmwareError(f"cannot read firmware {path}: {exc}") from exc
        return cls.parse(data, path=path)

    @classmethod
    def parse(cls, data: bytes, path: str = "<memory>") -> "FirmwareImage":
        data = bytes(data)
        if len(data) < MIN_FIRMWARE_SIZE:
            raise FirmwareError(
                f"firmware too small: {len(data)} bytes (minimum {MIN_FIRMWARE_SIZE})"
            )
        tag_magic = struct.unpack_from("<I", data, 4)[0]
        if tag_magic != TAG_MAGIC:
            raise FirmwareError(
                f"bad firmware magic at offset 4: 0x{tag_magic:08X} "
                f"(expected 0x{TAG_MAGIC:08X})"
            )
        user_flag = struct.unpack_from("<I", data, 12)[0]
        if (user_flag & 0xFFFFFF00) != USER_FLAG_MAGIC:
            raise FirmwareError(
                f"unsupported firmware layout: user_flag=0x{user_flag:08X}, "
                f"expected high byte pattern 0x{USER_FLAG_MAGIC:08X}"
            )
        if user_flag != INTEGRITY_FLAG:
            raise FirmwareError(
                f"firmware is not marked as integrity-checked: user_flag=0x{user_flag:08X}, "
                f"expected 0x{INTEGRITY_FLAG:08X} (use the untouched official DC04U image)"
            )
        encrypt_size = struct.unpack_from("<I", data, 16)[0]
        build_date_addr = struct.unpack_from("<I", data, 20)[0]
        build_time_addr = struct.unpack_from("<I", data, 24)[0]
        num_entries = struct.unpack_from("<I", data, 28)[0]
        if not (1 <= num_entries <= MAX_FIRMWARE_ENTRIES):
            raise FirmwareError(f"invalid firmware entry count: {num_entries}")
        entry_table_end = HEADER_PREFIX_LEN + num_entries * ENTRY_LEN
        if entry_table_end > len(data):
            raise FirmwareError("firmware entry table extends past end of file")

        entries: List[BinEntry] = []
        intervals: List[Tuple[int, int, str]] = []
        flash_intervals: List[Tuple[int, int, str]] = []
        for i in range(num_entries):
            off = HEADER_PREFIX_LEN + i * ENTRY_LEN
            raw_name = data[off : off + 4]
            name_bytes = raw_name.split(b"\x00", 1)[0]
            if not name_bytes:
                raise FirmwareError(f"entry {i} has an empty name")
            if any(b < 0x20 or b > 0x7E for b in name_bytes):
                raise FirmwareError(
                    f"entry {i} name is not printable ASCII: {raw_name!r}"
                )
            name = name_bytes.decode("ascii")
            addr, size, checksum = struct.unpack_from("<III", data, off + 4)
            if size:
                if addr + size > 0x100000000:
                    raise FirmwareError(
                        f"entry {name} flash address overflows 32-bit space: "
                        f"addr=0x{addr:08X} size=0x{size:X}"
                    )
                data_off = addr & 0xFFFFFF
                if data_off + size > 0x1000000:
                    raise FirmwareError(
                        f"entry {name} exceeds 24-bit file offset space: "
                        f"offset 0x{data_off:X} + size 0x{size:X}"
                    )
                if data_off + size > len(data):
                    raise FirmwareError(
                        f"entry {name} data out of bounds: offset 0x{data_off:X} + "
                        f"size 0x{size:X} > file size 0x{len(data):X}"
                    )
                payload = data[data_off : data_off + size]
                intervals.append((data_off, data_off + size, name))
                flash_intervals.append((addr, addr + size, name))
            else:
                payload = b""
            entries.append(BinEntry(name, addr, size, checksum, payload))

        if entries[0].size == 0:
            raise FirmwareError("first firmware entry has zero size (no CPU image)")
        if (entries[0].addr & 0xFFFFFF) != 0:
            raise FirmwareError("first firmware entry must start at file offset 0")
        intervals.sort()
        for prev, cur in zip(intervals, intervals[1:]):
            if cur[0] < prev[1]:
                raise FirmwareError(
                    f"overlapping firmware regions: {prev[2]} and {cur[2]}"
                )
        flash_intervals.sort()
        for prev, cur in zip(flash_intervals, flash_intervals[1:]):
            if cur[0] < prev[1]:
                raise FirmwareError(
                    f"overlapping flash addresses: {prev[2]} and {cur[2]}"
                )

        build_date = _read_cstring(data, build_date_addr, "build date")
        build_time = _read_cstring(data, build_time_addr, "build time")

        computed = calculate_resource_checksums(entries)
        for entry, actual in zip(entries, computed):
            if entry.checksum != actual:
                raise FirmwareError(
                    f"integrity checksum mismatch for {entry.name}: header has "
                    f"0x{entry.checksum:08X}, computed 0x{actual:08X}"
                )
        return cls(
            path=path,
            data=data,
            sha256=hashlib.sha256(data).hexdigest(),
            size=len(data),
            user_flag=user_flag,
            encrypt_size=encrypt_size,
            build_date=build_date,
            build_time=build_time,
            entries=tuple(entries),
        )


def _read_cstring(data: bytes, addr: int, field: str, limit: int = 64) -> str:
    off = addr & 0xFFFFFF
    if off >= len(data):
        raise FirmwareError(f"{field} offset 0x{off:X} is outside the image")
    end = data.find(b"\x00", off, min(len(data), off + limit))
    if end < 0:
        raise FirmwareError(f"{field} is not NUL-terminated within {limit} bytes")
    raw = data[off:end]
    if not raw or any(b < 0x20 or b > 0x7E for b in raw):
        raise FirmwareError(f"{field} is not printable ASCII: {raw!r}")
    return raw.decode("ascii")


def calculate_resource_checksums(entries: Sequence[BinEntry]) -> List[int]:
    """Reimplementation of the vendor tool's calcu_resource_checksum (new layout).

    The CPU checksum is the byte sum of the first entry with every entry's
    checksum field patched in and the CPU's own checksum field set to zero.
    Each later entry's checksum is the plain byte sum of its data.
    """
    if not entries:
        raise FirmwareError("no firmware entries")
    sums = [0] * len(entries)
    for i in range(1, len(entries)):
        sums[i] = sum(entries[i].data) & 0xFFFFFFFF
    first = bytearray(entries[0].data)
    needed = HEADER_PREFIX_LEN + len(entries) * ENTRY_LEN
    if len(first) < needed:
        raise FirmwareError("first firmware entry is too small to hold the header")
    for i in range(len(entries)):
        struct.pack_into("<I", first, HEADER_PREFIX_LEN + i * ENTRY_LEN + 12, sums[i])
    sums[0] = sum(first) & 0xFFFFFFFF
    return sums


def print_image_info(image: FirmwareImage) -> None:
    log(f"File:       {image.path}")
    log(f"Size:       {image.size} bytes (0x{image.size:X})")
    log(f"SHA-256:    {image.sha256}")
    log(f"User flag:  0x{image.user_flag:08X} (integrity check enabled)")
    log(f"Build date: {image.build_date}")
    log(f"Build time: {image.build_time}")
    log(f"Encrypt size: 0x{image.encrypt_size:X}")
    log("Entries:")
    for entry in image.entries:
        data_off = entry.addr & 0xFFFFFF
        data_info = (
            f"file offset 0x{data_off:X}"
            if entry.size
            else "empty (skipped)"
        )
        log(
            f"  {entry.name:<4} addr=0x{entry.addr:08X} size={entry.size:>7} "
            f"(0x{entry.size:X}) checksum=0x{entry.checksum:08X}  {data_info}"
        )
    log(
        f"Flash payload: {image.total_payload_bytes} bytes in "
        f"{len(image.nonzero_entries)} region(s)"
    )


class UsbTransport:
    """Raw 512-byte interrupt transfers to the BROM device via pyusb."""

    def __init__(
        self, dev: object, ep_in: object, ep_out: object, claimed: bool = False
    ) -> None:
        self.dev = dev
        self.ep_in = ep_in
        self.ep_out = ep_out
        self.claimed = claimed

    @classmethod
    def open(cls, dev: object, log_fn: Callable[[str], None] = log) -> "UsbTransport":
        if usb is None:
            raise TransportError("pyusb is not installed")
        claimed = False
        try:
            try:
                cfg = dev.get_active_configuration()
            except usb.core.USBError:
                dev.set_configuration()
                cfg = dev.get_active_configuration()
            intf = None
            ep_in = None
            ep_out = None
            for iface in cfg:
                if iface.bInterfaceNumber != 0:
                    continue
                eps = {ep.bEndpointAddress: ep for ep in iface}
                if 0x81 in eps and 0x02 in eps:
                    intf = iface
                    ep_in = eps[0x81]
                    ep_out = eps[0x02]
                    break
            if intf is None:
                raise TransportError("BROM interface 0 with endpoints 0x81/0x02 not found")
            try:
                if dev.is_kernel_driver_active(0):
                    log_fn("Detaching kernel driver from BROM interface 0")
                    dev.detach_kernel_driver(0)
            except (NotImplementedError, usb.core.USBError):
                pass
            usb.util.claim_interface(dev, 0)
            claimed = True
            alt = getattr(intf, "bAlternateSetting", 0)
            if alt != 0:
                dev.set_interface_altsetting(interface=0, alternate_setting=alt)
            return cls(dev, ep_in, ep_out, claimed=True)
        except TransportError:
            if claimed:
                try:
                    usb.util.release_interface(dev, 0)
                except Exception:
                    pass
            try:
                usb.util.dispose_resources(dev)
            except Exception:
                pass
            raise
        except Exception as exc:
            if claimed:
                try:
                    usb.util.release_interface(dev, 0)
                except Exception:
                    pass
            try:
                usb.util.dispose_resources(dev)
            except Exception:
                pass
            raise TransportError(f"failed to open BROM USB interface: {exc}") from exc

    def close(self) -> None:
        if usb is None:
            return
        if self.claimed:
            try:
                usb.util.release_interface(self.dev, 0)
            except Exception:
                pass
            self.claimed = False
        try:
            usb.util.dispose_resources(self.dev)
        except Exception:
            pass

    def write_packet(self, packet: bytes, timeout_ms: int = 1000) -> None:
        if len(packet) != USB_PACKET_SIZE:
            raise TransportError("internal error: USB packet must be 512 bytes")
        try:
            written = self.ep_out.write(packet, timeout=timeout_ms)
        except Exception as exc:
            raise TransportError(f"USB OUT transfer failed: {exc}") from exc
        if written is not None and written != len(packet):
            raise TransportError(
                f"short USB OUT transfer: wrote {written} of {len(packet)} bytes"
            )

    def read_packet(self, timeout_ms: int = 1000) -> Optional[bytes]:
        try:
            data = self.ep_in.read(USB_PACKET_SIZE, timeout=timeout_ms)
            return bytes(data)
        except Exception as exc:
            if usb is not None and isinstance(exc, usb.core.USBTimeoutError):
                return None
            errno = getattr(exc, "errno", None)
            if errno in (errno_mod.ETIMEDOUT, 110) or "timed out" in str(exc).lower():
                return None
            raise TransportError(f"USB IN transfer failed: {exc}") from exc

    def send_message(self, message: bytes) -> None:
        if not message:
            raise ValueError("cannot send empty message")
        offset = 0
        while offset < len(message):
            chunk = message[offset : offset + USB_PACKET_SIZE]
            offset += len(chunk)
            packet = chunk + bytes(USB_PACKET_SIZE - len(chunk))
            self.write_packet(packet)

    def recv_packet(self, timeout_ms: int) -> Optional[bytes]:
        return self.read_packet(timeout_ms)


class BromProtocol:
    def __init__(self, transport: UsbTransport) -> None:
        self.transport = transport
        self.parser = FrameParser()
        self.pending: Deque[Frame] = deque()
        self.seq = 0
        self._write_slice = FLASH_SLICE

    def reset_rx(self) -> None:
        self.parser.buf.clear()
        self.pending.clear()

    def _next_frame(self, timeout_ms: int) -> Frame:
        if timeout_ms <= 0:
            raise ValueError("timeout_ms must be positive")
        deadline = time.monotonic() + timeout_ms / 1000.0
        while True:
            if self.pending:
                return self.pending.popleft()
            remaining_s = deadline - time.monotonic()
            if remaining_s <= 0:
                raise TimeoutError(f"no complete reply within {timeout_ms} ms")
            remaining_ms = max(1, math.ceil(remaining_s * 1000))
            chunk = self.transport.recv_packet(min(10000, remaining_ms))
            if chunk is None:
                continue
            frames = self.parser.feed(chunk)
            if frames:
                if len(frames) > 1:
                    self.pending.extend(frames[1:])
                return frames[0]

    def command(
        self,
        cmd: int,
        content: bytes = b"",
        flag: int = 0,
        timeout_ms: int = 1000,
        expect: Optional[int] = None,
    ) -> Frame:
        message = make_message(cmd, self.seq, flag, content)
        self.transport.send_message(message)
        try:
            reply = self._next_frame(timeout_ms)
        except TimeoutError as exc:
            raise ProtocolError(
                f"command 0x{cmd:03X} (content {len(content)} bytes) timed out after "
                f"{timeout_ms} ms"
            ) from exc
        want = expected_response_cmd(cmd) if expect is None else expect
        if reply.cmd != want:
            raise ProtocolError(
                f"command 0x{cmd:03X}: unexpected reply 0x{reply.cmd:03X}, "
                f"expected 0x{want:03X}"
            )
        return reply

    def handshake(self) -> Tuple[int, ...]:
        reply = self.command(
            CMD_HANDSHAKE, b"", flag=1, timeout_ms=1000, expect=RSP_HANDSHAKE
        )
        if len(reply.content) < 44:
            raise ProtocolError(
                f"handshake reply too short: {len(reply.content)} bytes (expected 44)"
            )
        return struct.unpack_from("<11I", reply.content, 0)

    def set_flash_write_area(self, addr: int, data_len: int, data_slice: int) -> None:
        if data_len <= 0:
            raise ValueError("data_len must be positive")
        if not (1 <= data_slice <= 0xFFFF):
            raise ValueError("data_slice out of range")
        reply = self.command(
            CMD_SET_FLASH_WRITE_AREA,
            area_content(addr, data_len, data_slice),
            timeout_ms=write_timeout_ms(data_len),
            expect=RSP_SET_FLASH_WRITE_AREA,
        )
        if reply.content:
            raise ProtocolError(
                f"unexpected SET_FLASH_WRITE_AREA reply content: {reply.content.hex()}"
            )
        self._write_slice = data_slice

    def write_flash_data(self, data: bytes) -> Frame:
        if not data or len(data) > self._write_slice:
            raise ValueError(
                f"invalid write chunk length: {len(data)} (must be 1..{self._write_slice})"
            )
        reply = self.command(
            CMD_WRITE_FLASH_DATA,
            data,
            timeout_ms=1000,
            expect=RSP_WRITE_FLASH_DATA,
        )
        if not reply.content:
            raise ProtocolError("WRITE_FLASH_DATA reply has no status byte")
        if reply.content[0] != 0:
            raise ProtocolError(
                f"WRITE_FLASH_DATA failed with status 0x{reply.content[0]:02X}"
            )
        return reply

    def write_flash(
        self,
        addr: int,
        data: bytes,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> None:
        if not data:
            return
        self.set_flash_write_area(addr, len(data), FLASH_SLICE)
        done = 0
        for offset, size in chunk_ranges(len(data), FLASH_SLICE):
            self.write_flash_data(data[offset : offset + size])
            done += size
            if progress is not None:
                progress(done, len(data))

    def _set_flash_read_area(
        self, addr: int, length: int, data_slice: int = FLASH_SLICE
    ) -> None:
        if length <= 0:
            raise ValueError("read length must be positive")
        if data_slice != FLASH_SLICE:
            raise ValueError(f"vendor read slice must be {FLASH_SLICE}")
        reply = self.command(
            CMD_SET_FLASH_READ_AREA,
            area_content(addr, length, FLASH_SLICE),
            timeout_ms=1000,
            expect=RSP_SET_FLASH_READ_AREA,
        )
        if reply.content:
            raise ProtocolError(
                f"unexpected SET_FLASH_READ_AREA reply content: {reply.content.hex()}"
            )

    def read_flash_data(self) -> bytes:
        reply = self.command(
            CMD_READ_FLASH_DATA, b"", timeout_ms=1000, expect=RSP_READ_FLASH_DATA
        )
        return reply.content

    def read_flash(
        self,
        addr: int,
        length: int,
        progress: Optional[Callable[[int, int], None]] = None,
    ) -> bytes:
        if length <= 0:
            raise ValueError("read length must be positive")
        self._set_flash_read_area(addr, length, FLASH_SLICE)
        out = bytearray()
        while len(out) < length:
            chunk = self.read_flash_data()
            if not chunk:
                raise ProtocolError("READ_FLASH_DATA returned an empty chunk")
            out.extend(chunk)
            if len(out) > length:
                raise ProtocolError(
                    f"READ_FLASH_DATA returned too much data: {len(out)} > {length}"
                )
            if progress is not None:
                progress(len(out), length)
        return bytes(out)

    def end_and_reboot(self) -> None:
        self.command(
            CMD_END_AND_REBOOT,
            b"",
            timeout_ms=2000,
            expect=RSP_END_AND_REBOOT,
        )


def _hidraw_sort_key(path: str) -> Tuple[int, str]:
    name = os.path.basename(path)
    suffix = name.removeprefix("hidraw")
    return (int(suffix), name) if suffix.isdigit() else (1 << 30, name)


def _hid_descriptor_has_report_id(desc: bytes, report_id: int) -> bool:
    """Return True if a USB HID report descriptor declares the given Report ID."""
    i = 0
    n = len(desc)
    while i < n:
        b0 = desc[i]
        if b0 == 0xFE:  # Long item
            if i + 2 >= n:
                break
            data_size = desc[i + 1]
            i += 3 + data_size
            continue
        size_code = b0 & 0x03
        data_size = 4 if size_code == 3 else size_code
        if i + 1 + data_size > n:
            break
        # Global Report ID item: bTag=8, bType=1 -> upper 6 bits = 0x84.
        if (b0 & 0xFC) == 0x84 and data_size > 0:
            val = int.from_bytes(desc[i + 1 : i + 1 + data_size], "little")
            if val == report_id:
                return True
        i += 1 + data_size
    return False


def find_hidraw(
    vid: int = VID_NORMAL,
    pid: int = PID_NORMAL,
    report_id: Optional[int] = HID_REPORT_ID,
) -> Optional[str]:
    wanted = f"HID_ID=0003:{vid:08X}:{pid:08X}".upper()
    matches: List[Tuple[str, str]] = []
    for path in sorted(glob.glob("/dev/hidraw*"), key=_hidraw_sort_key):
        name = os.path.basename(path)
        try:
            with open(
                f"/sys/class/hidraw/{name}/device/uevent", "r", encoding="ascii"
            ) as f:
                lines = [line.strip().upper() for line in f]
        except OSError:
            continue
        if wanted in lines:
            matches.append((path, name))
    if not matches:
        return None
    if report_id is not None and len(matches) > 1:
        for path, name in matches:
            try:
                with open(
                    f"/sys/class/hidraw/{name}/device/report_descriptor", "rb"
                ) as f:
                    desc = f.read()
            except OSError:
                continue
            if _hid_descriptor_has_report_id(desc, report_id):
                return path
    return matches[0][0]


def send_brom_reset_report(hidraw_path: Optional[str] = None) -> str:
    path = hidraw_path or find_hidraw()
    if not path:
        raise TransportError(
            "DC04 Ultra normal-mode HID device (0661:0883) not found"
        )
    try:
        fd = os.open(path, os.O_RDWR)
        try:
            written = os.write(fd, BROM_RESET_REPORT)
        finally:
            os.close(fd)
    except PermissionError as exc:
        raise TransportError(
            f"permission denied opening {path}; run with sudo or install the udev rule"
        ) from exc
    except OSError as exc:
        raise TransportError(f"failed to send reset report to {path}: {exc}") from exc
    if written != len(BROM_RESET_REPORT):
        raise TransportError(
            f"short write to {path}: {written} of {len(BROM_RESET_REPORT)} bytes"
        )
    return path


def _find_usb_device(vid: int, pid: int) -> Optional[object]:
    if usb is None:
        raise TransportError("pyusb is not installed")
    try:
        return usb.core.find(idVendor=vid, idProduct=pid)
    except Exception as exc:
        raise TransportError(f"failed to enumerate USB devices: {exc}") from exc


def wait_for_usb(vid: int, pid: int, timeout_s: float) -> Optional[object]:
    if usb is None:
        raise TransportError("pyusb is not installed")
    deadline = time.monotonic() + timeout_s
    while True:
        dev = _find_usb_device(vid, pid)
        if dev is not None:
            return dev
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.1)


def format_firmware_reply(reply: bytes) -> Optional[Tuple[str, bytes]]:
    """Decode the normal-mode HID firmware version reply (same format as ibasso-control)."""
    if len(reply) < 9 or reply[0] != HID_REPORT_ID or reply[4] != 88:
        return None
    major, minor, build_byte = reply[6], reply[7], reply[8]
    build = "30" if build_byte == 0 else f"{build_byte:x}"
    return f"{major}.{minor:02d}.{build}", bytes(reply[:9])


def read_normal_firmware_version(hidraw_path: Optional[str] = None) -> Tuple[str, bytes]:
    """Query the running firmware version over the normal-mode HID interface."""
    path = hidraw_path or find_hidraw()
    if not path:
        raise TransportError("DC04 Ultra normal-mode HID device (0661:0883) not found")
    try:
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
    except PermissionError as exc:
        raise TransportError(
            f"permission denied opening {path}; run with sudo or install the udev rule"
        ) from exc
    except OSError as exc:
        raise TransportError(f"failed to open {path}: {exc}") from exc
    try:
        # Drain stale input reports (bounded in case the endpoint is noisy).
        for _ in range(64):
            ready, _, _ = select.select([fd], [], [], 0)
            if not ready:
                break
            try:
                if not os.read(fd, 65):
                    break
            except BlockingIOError:
                break
        written = os.write(fd, FIRMWARE_QUERY_FRAME)
        if written != len(FIRMWARE_QUERY_FRAME):
            raise TransportError(
                f"short HID query write: {written} of {len(FIRMWARE_QUERY_FRAME)} bytes"
            )
        deadline = time.monotonic() + 1.5
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            ready, _, _ = select.select([fd], [], [], min(0.1, remaining))
            if not ready:
                continue
            try:
                reply = os.read(fd, 65)
            except BlockingIOError:
                continue
            if not reply:
                raise TransportError(f"HID device {path} disconnected")
            formatted = format_firmware_reply(reply)
            if formatted is not None:
                return formatted
        raise TransportError("timed out waiting for HID firmware version reply")
    except TransportError:
        raise
    except OSError as exc:
        raise TransportError(f"HID communication error on {path}: {exc}") from exc
    finally:
        os.close(fd)


def _wait_for_normal_firmware_version(timeout_s: float = 3.0) -> Tuple[str, bytes]:
    """Poll briefly after USB re-enumeration while Linux binds hidraw."""
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            return read_normal_firmware_version()
        except TransportError as exc:
            if "permission denied" in str(exc).lower() or time.monotonic() >= deadline:
                raise
            time.sleep(0.2)


def print_chip_info(values: Sequence[int], log_fn: Callable[[str], None] = log) -> None:
    log_fn("Chip info:")
    log_fn(f"  capture={values[0]}")
    log_fn(f"  version=0x{values[1]:08X}")
    for index in range(2, 10):
        log_fn(f"  efuse[{index - 2}]=0x{values[index]:08X}")
    log_fn(f"  chip id=0x{values[10]:08X}")


def _old_header_entries(header: bytes) -> Tuple[int, List[Tuple[str, int, int, int]]]:
    if len(header) < HEADER_PREFIX_LEN + ENTRY_LEN:
        raise ProtocolError("old firmware header shorter than minimum header size")
    magic = struct.unpack_from("<I", header, 4)[0]
    flag = struct.unpack_from("<I", header, 12)[0]
    if magic != TAG_MAGIC:
        raise ProtocolError(f"unrecognized old firmware header magic 0x{magic:08X}")
    if (flag & 0xFFFFFF00) != USER_FLAG_MAGIC:
        raise ProtocolError(f"incompatible old firmware user flag 0x{flag:08X}")
    num = struct.unpack_from("<I", header, 28)[0]
    if not (1 <= num <= MAX_FIRMWARE_ENTRIES):
        raise ProtocolError(f"old firmware header reports unexpected entry count {num}")
    needed = HEADER_PREFIX_LEN + num * ENTRY_LEN
    if len(header) < needed:
        raise ProtocolError(
            f"old firmware header too short for {num} entries: "
            f"{len(header)} < {needed}"
        )
    entries: List[Tuple[str, int, int, int]] = []
    for i in range(num):
        off = HEADER_PREFIX_LEN + i * ENTRY_LEN
        raw_name = header[off : off + 4]
        name = raw_name.split(b"\x00", 1)[0].decode("ascii", "replace")
        addr, size, checksum = struct.unpack_from("<III", header, off + 4)
        entries.append((name, addr, size, checksum))
    return flag, entries


def _is_plausible_flash_string_addr(addr: int, flash_base: int = 0x48000000, size: int = 64) -> bool:
    return (
        (addr & 0xFF000000) == (flash_base & 0xFF000000)
        and (addr & 0xFFFFFF) + size <= 0x1000000
    )


def print_old_firmware_info(proto: BromProtocol, log_fn: Callable[[str], None] = log) -> None:
    """Read and print the firmware header/date strings already on the device."""
    flash_base = 0x48000000
    header = proto.read_flash(flash_base, 96)
    num = struct.unpack_from("<I", header, 28)[0]
    if 4 < num <= MAX_FIRMWARE_ENTRIES:
        header = proto.read_flash(flash_base, HEADER_PREFIX_LEN + num * ENTRY_LEN)
    flag, entries = _old_header_entries(header)
    log_fn("Current flash header:")
    log_fn(f"  user flag=0x{flag:08X}")
    for name, addr, size, checksum in entries:
        log_fn(
            f"  {name:<4} addr=0x{addr:08X} size={size} checksum=0x{checksum:08X}"
        )
    date_addr = struct.unpack_from("<I", header, 20)[0]
    time_addr = struct.unpack_from("<I", header, 24)[0]
    if _is_plausible_flash_string_addr(date_addr, flash_base) and _is_plausible_flash_string_addr(time_addr, flash_base):
        date_raw = proto.read_flash(date_addr, 64)
        time_raw = proto.read_flash(time_addr, 64)
        date_str = date_raw.split(b"\x00", 1)[0].decode("ascii", "replace")
        time_str = time_raw.split(b"\x00", 1)[0].decode("ascii", "replace")
        log_fn(f"  compiled={date_str} {time_str}")
    else:
        log_fn(
            f"  compiled=<invalid address date=0x{date_addr:08X} time=0x{time_addr:08X}>"
        )


def open_brom_protocol(
    timeout_s: float = 10.0,
    log_fn: Callable[[str], None] = log,
    on_brom_entered: Optional[Callable[[], None]] = None,
) -> BromProtocol:
    dev = _find_usb_device(VID_BROM, PID_BROM)
    if dev is None:
        hidraw_path = send_brom_reset_report()
        if on_brom_entered is not None:
            on_brom_entered()
        log_fn(f"Sent BROM reset report via {hidraw_path}")
        log_fn("Waiting for BROM device 0666:0888 ...")
        dev = wait_for_usb(VID_BROM, PID_BROM, timeout_s)
        if dev is None:
            raise TransportError(
                f"BROM device 0666:0888 did not appear within {timeout_s:.0f}s"
            )
    else:
        if on_brom_entered is not None:
            on_brom_entered()
        log_fn("Device is already in BROM mode (0666:0888)")
    transport = UsbTransport.open(dev, log_fn=log_fn)
    return BromProtocol(transport)


def _progress_printer(
    label: str, log_fn: Callable[[str], None] = log
) -> Callable[[int, int], None]:
    state = {"last": -10}

    def callback(done: int, total: int) -> None:
        if total <= 0:
            return
        pct = (done * 100) // total
        if pct >= state["last"] + 10 or done == total:
            if pct != state["last"]:
                log_fn(f"  {label}: {pct}% ({done}/{total})")
                state["last"] = pct

    return callback


def flash_image(
    proto: BromProtocol,
    image: FirmwareImage,
    verify: bool = True,
    log_fn: Callable[[str], None] = log,
) -> None:
    if not image.nonzero_entries:
        raise FirmwareError("firmware image has no non-empty entries to flash")
    values = proto.handshake()
    print_chip_info(values, log_fn=log_fn)
    try:
        print_old_firmware_info(proto, log_fn=log_fn)
    except (ProtocolError, FirmwareError) as exc:
        proto.reset_rx()
        log_fn(f"Warning: could not read old firmware info: {exc}")

    for entry in image.nonzero_entries:
        log_fn(
            f"Writing {entry.name}: {entry.size} bytes at 0x{entry.addr:08X} "
            f"(erase/write-area timeout {write_timeout_ms(entry.size)} ms)"
        )
        started = time.monotonic()
        proto.write_flash(
            entry.addr,
            entry.data,
            progress=_progress_printer(entry.name, log_fn),
        )
        elapsed = time.monotonic() - started
        rate = entry.size / elapsed if elapsed > 0 else 0
        log_fn(f"  {entry.name} written in {elapsed:.2f}s ({rate:.0f} B/s)")

    if verify:
        for entry in image.nonzero_entries:
            log_fn(f"Verifying {entry.name}: {entry.size} bytes at 0x{entry.addr:08X}")
            readback = proto.read_flash(
                entry.addr,
                entry.size,
                progress=_progress_printer(entry.name + " verify", log_fn),
            )
            if readback != entry.data:
                for i, (got, want) in enumerate(zip(readback, entry.data)):
                    if got != want:
                        raise FlashVerifyError(
                            f"verification mismatch in {entry.name} at data offset "
                            f"0x{i:X} (0x{got:02X} != 0x{want:02X})"
                        )
                raise FlashVerifyError(
                    f"verification length mismatch in {entry.name}: "
                    f"{len(readback)} != {len(entry.data)}"
                )
            log_fn(f"  {entry.name} verify OK")

    log_fn("Rebooting device via END_AND_REBOOT ...")
    proto.end_and_reboot()


def cmd_info(args: argparse.Namespace) -> int:
    try:
        image = FirmwareImage.load(args.firmware)
    except FirmwareError as exc:
        log(f"Firmware error: {exc}")
        return 1
    print_image_info(image)
    log("Firmware image is valid. No device was touched.")
    return 0


def cmd_version(args: argparse.Namespace) -> int:
    try:
        version, raw = read_normal_firmware_version()
    except TransportError as exc:
        log(f"Error: {exc}")
        return 1
    log(f"Running firmware version: {version} (raw reply: {raw.hex(' ')})")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    proto: Optional[BromProtocol] = None
    in_brom = False

    def mark_brom() -> None:
        nonlocal in_brom
        in_brom = True

    reboot_sent = False
    try:
        proto = open_brom_protocol(on_brom_entered=mark_brom)
        values = proto.handshake()
        print_chip_info(values)
        try:
            print_old_firmware_info(proto)
        except (ProtocolError, FirmwareError) as exc:
            proto.reset_rx()
            log(f"Warning: could not read old firmware info: {exc}")
        proto.end_and_reboot()
        reboot_sent = True
    except Exception as exc:
        log(f"Error: {exc}")
        if in_brom:
            log("Device may remain in BROM mode (0666:0888); rerun the tool to retry.")
        return 1
    finally:
        if proto is not None:
            proto.transport.close()
    if reboot_sent:
        try:
            dev = wait_for_usb(VID_NORMAL, PID_NORMAL, 15.0)
        except TransportError as exc:
            log(f"Warning: {exc}")
            return 1
        if dev is None:
            log("Warning: normal-mode device 0661:0883 did not reappear within 15s")
            return 1
        log("Device returned to normal mode (0661:0883).")
        try:
            version, raw = _wait_for_normal_firmware_version()
            log(f"Running firmware version: {version} (raw reply: {raw.hex(' ')})")
        except TransportError as exc:
            log(f"Note: could not query HID firmware version: {exc}")
    return 0


def cmd_flash(args: argparse.Namespace) -> int:
    try:
        image = FirmwareImage.load(args.firmware)
    except FirmwareError as exc:
        log(f"Firmware error: {exc}")
        return 1
    print_image_info(image)
    if not args.execute:
        log("Dry run only. No device was touched. Re-run with --execute to flash.")
        return 0
    if not args.yes:
        if not sys.stdin.isatty():
            log("Refusing non-interactive flash without --yes.")
            return 1
        try:
            answer = input("Type YES to flash this firmware into the DC04 Ultra: ").strip()
        except (EOFError, KeyboardInterrupt):
            log("Aborted.")
            return 1
        if answer != "YES":
            log("Aborted.")
            return 1
    log("Starting flash. Keep the device powered and connected until completion.")

    proto: Optional[BromProtocol] = None
    in_brom = False

    def mark_brom() -> None:
        nonlocal in_brom
        in_brom = True

    try:
        proto = open_brom_protocol(on_brom_entered=mark_brom)
        flash_image(proto, image, verify=not args.no_verify)
    except KeyboardInterrupt:
        log("Flash interrupted.")
        if in_brom:
            log(
                "Device was left in BROM mode (0666:0888) on purpose so it can be "
                "retried; do not power-cycle or unplug unless you have no alternative."
            )
        return 130
    except Exception as exc:
        log(f"Flash failed: {exc}")
        if in_brom:
            log(
                "Device was left in BROM mode (0666:0888) on purpose so it can be "
                "retried; do not power-cycle or unplug unless you have no alternative."
            )
        return 1
    finally:
        if proto is not None:
            proto.transport.close()

    try:
        dev = wait_for_usb(VID_NORMAL, PID_NORMAL, 15.0)
    except TransportError as exc:
        log(f"Warning: {exc}")
        return 1
    if dev is None:
        log("Warning: normal-mode device 0661:0883 did not reappear within 15s")
        return 1
    log("Device returned to normal mode (0661:0883).")
    try:
        version, raw = _wait_for_normal_firmware_version()
        log(f"Running firmware version: {version} (raw reply: {raw.hex(' ')})")
    except TransportError as exc:
        log(f"Note: could not query HID firmware version: {exc}")
    log("Flash complete. Recheck the volume level before listening.")
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Linux flasher for the iBasso DC04 Ultra (DC04U)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_info = sub.add_parser("info", help="validate firmware offline and show write plan")
    p_info.add_argument("firmware")
    p_info.set_defaults(func=cmd_info)

    p_version = sub.add_parser("version", help="read running firmware version over HID")
    p_version.set_defaults(func=cmd_version)

    p_inspect = sub.add_parser(
        "inspect", help="enter BROM, read chip info and current firmware header, reboot"
    )
    p_inspect.set_defaults(func=cmd_inspect)

    p_flash = sub.add_parser("flash", help="flash firmware (dry run unless --execute)")
    p_flash.add_argument("firmware")
    p_flash.add_argument("--execute", action="store_true", help="actually write to flash")
    p_flash.add_argument("--yes", action="store_true", help="skip interactive confirmation")
    p_flash.add_argument(
        "--no-verify", action="store_true", help="skip readback verification"
    )
    p_flash.set_defaults(func=cmd_flash)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
