import contextlib
import io
import math
import os
import struct
import sys
import tempfile
import unittest
from collections import deque
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import dc04u_flasher as flasher


FIRMWARE_PATH = Path(
    os.environ.get("DC04U_FIRMWARE", str(ROOT / "firmware" / "DC04U_V3.76.bin"))
)
HAS_FIRMWARE = FIRMWARE_PATH.is_file()


class FakeDevice:
    """In-memory BROM device implementing the ODT framed protocol."""

    def __init__(self, fail_write_status=None, corrupt_after_write=False):
        self.flash = bytearray(0x100000)
        self.flash_base = 0x48000000
        self.queue = deque()
        self.handshake_flag = None
        self.write_area = None
        self.write_pos = 0
        self.read_area = None
        self.read_pos = 0
        self.write_calls = 0
        self.read_calls = 0
        self.max_write_chunk = 0
        self.reboot_called = False
        self.fail_write_status = fail_write_status
        self.corrupt_after_write = corrupt_after_write
        self.recv_timeouts = []
        self._seed_old_firmware()

    def _seed_old_firmware(self):
        header = bytearray(96)
        struct.pack_into("<I", header, 4, flasher.TAG_MAGIC)
        struct.pack_into("<I", header, 12, flasher.INTEGRITY_FLAG)
        struct.pack_into("<I", header, 20, 0x48000100)
        struct.pack_into("<I", header, 24, 0x48000140)
        struct.pack_into("<I", header, 28, 4)
        for i, name in enumerate((b"CPU\x00", b"MOD\x00", b"PBK\x00", b"EXT\x00")):
            header[32 + i * 16 : 36 + i * 16] = name
        self.flash[:96] = header
        self.flash[0x100 : 0x100 + 11] = b"Dec 16 2026\x00"
        self.flash[0x140 : 0x140 + 9] = b"14:18:02\x00"

    def _enqueue(self, cmd, content=b"", seq=0, flag=0):
        message = flasher.make_message(cmd, seq, flag, content)
        packet = message + bytes(flasher.USB_PACKET_SIZE - len(message))
        self.queue.append(packet)

    def send_message(self, message):
        parser = flasher.FrameParser()
        frames = parser.feed(message)
        if len(frames) != 1:
            raise AssertionError(f"fake device received {len(frames)} frames: {frames!r}")
        frame = frames[0]
        if frame.cmd == flasher.CMD_HANDSHAKE:
            self.handshake_flag = frame.flag
            info = struct.pack("<11I", 0, 0xA, 0x400D0002, 0x49114400, 0xB4D100C2, 6, 0, 0, 0xB0000000, 0, 0x49114480)
            self._enqueue(flasher.RSP_HANDSHAKE, info, frame.seq)
        elif frame.cmd == flasher.CMD_SET_FLASH_WRITE_AREA:
            addr, length, slice_size, reserved = struct.unpack("<IIII", frame.content)
            if reserved != 0:
                raise AssertionError("reserved field not zero")
            self.write_area = (addr, length, slice_size)
            self.write_pos = 0
            self._enqueue(flasher.RSP_SET_FLASH_WRITE_AREA, b"", frame.seq)
        elif frame.cmd == flasher.CMD_WRITE_FLASH_DATA:
            if self.write_area is None:
                raise AssertionError("write data before set write area")
            addr, length, slice_size = self.write_area
            if not frame.content or len(frame.content) > slice_size:
                raise AssertionError("bad write chunk size")
            if self.write_pos + len(frame.content) > length:
                raise AssertionError("write beyond declared area")
            self.write_calls += 1
            self.max_write_chunk = max(self.max_write_chunk, len(frame.content))
            if self.fail_write_status is not None:
                self._enqueue(flasher.RSP_WRITE_FLASH_DATA, bytes([self.fail_write_status]), frame.seq)
                return
            off = addr - self.flash_base + self.write_pos
            self.flash[off : off + len(frame.content)] = frame.content
            self.write_pos += len(frame.content)
            self._enqueue(flasher.RSP_WRITE_FLASH_DATA, b"\x00", frame.seq)
        elif frame.cmd == flasher.CMD_SET_FLASH_READ_AREA:
            addr, length, slice_size, reserved = struct.unpack("<IIII", frame.content)
            if reserved != 0:
                raise AssertionError("reserved field not zero")
            if slice_size != 256:
                raise AssertionError("vendor read slice must be 256")
            self.read_area = (addr, length, slice_size)
            self.read_pos = 0
            self._enqueue(flasher.RSP_SET_FLASH_READ_AREA, b"", frame.seq)
        elif frame.cmd == flasher.CMD_READ_FLASH_DATA:
            if self.read_area is None:
                raise AssertionError("read data before set read area")
            addr, length, slice_size = self.read_area
            if self.read_pos >= length:
                raise AssertionError("read past declared area")
            size = min(slice_size, length - self.read_pos)
            off = addr - self.flash_base + self.read_pos
            chunk = bytearray(self.flash[off : off + size])
            if self.corrupt_after_write and self.write_calls > 0 and chunk:
                chunk[0] ^= 0x01
            self.read_calls += 1
            self.read_pos += size
            self._enqueue(flasher.RSP_READ_FLASH_DATA, bytes(chunk), frame.seq)
        elif frame.cmd == flasher.CMD_END_AND_REBOOT:
            self.reboot_called = True
            self._enqueue(flasher.RSP_END_AND_REBOOT, b"", frame.seq)
        else:
            raise AssertionError(f"unexpected command 0x{frame.cmd:03X}")

    def recv_packet(self, timeout_ms):
        self.recv_timeouts.append(timeout_ms)
        if self.queue:
            return self.queue.popleft()
        return None


def make_synthetic_firmware(mod_offset=0x400, mod_size=0x20, cpu_size=0x200,
                            user_flag=flasher.INTEGRITY_FLAG, total_size=4096,
                            bad_checksum=False):
    data = bytearray(total_size)
    for i in range(total_size):
        data[i] = (i * 7 + 3) & 0xFF
    data[0x100:0x100 + 12] = b"Dec 16 2026\x00"
    data[0x120:0x120 + 9] = b"14:18:02\x00"
    mod_addr = 0x48000000 + mod_offset
    struct.pack_into("<I", data, 4, flasher.TAG_MAGIC)
    struct.pack_into("<I", data, 8, 0x48001000)
    struct.pack_into("<I", data, 12, user_flag)
    struct.pack_into("<I", data, 16, 0x19000)
    struct.pack_into("<I", data, 20, 0x48000100)
    struct.pack_into("<I", data, 24, 0x48000120)
    struct.pack_into("<I", data, 28, 2)
    for i, name in enumerate((b"CPU\x00", b"MOD\x00")):
        data[32 + i * 16 : 36 + i * 16] = name
    struct.pack_into("<III", data, 32 + 4, 0x48000000, cpu_size, 0)
    struct.pack_into("<III", data, 32 + 16 + 4, mod_addr, mod_size, 0)

    cpu = bytes(data[0:cpu_size])
    mod = bytes(data[mod_offset:mod_offset + mod_size])
    entries = [
        flasher.BinEntry("CPU", 0x48000000, cpu_size, 0, cpu),
        flasher.BinEntry("MOD", mod_addr, mod_size, 0, mod),
    ]
    sums = flasher.calculate_resource_checksums(entries)
    if bad_checksum:
        sums[1] ^= 1
    struct.pack_into("<I", data, 32 + 12, sums[0])
    struct.pack_into("<I", data, 32 + 16 + 12, sums[1])
    return bytes(data)


class ProtocolTests(unittest.TestCase):
    def test_expected_response_cmd_mapping(self):
        self.assertEqual(flasher.expected_response_cmd(0x110), 0x210)
        self.assertEqual(flasher.expected_response_cmd(0x120), 0x220)
        self.assertEqual(flasher.expected_response_cmd(0x124), 0x224)
        with self.assertRaises(ValueError):
            flasher.expected_response_cmd(0x210)
        with self.assertRaises(ValueError):
            flasher.expected_response_cmd(0x0010)

    def test_message_header_layout_and_roundtrip(self):
        message = flasher.make_message(0x123, 7, 1, b"hello")
        self.assertEqual(len(message), 14 + 5 + 4)
        magic, cmd, seq, flag, length, crc = struct.unpack_from("<IHBBHI", message, 0)
        self.assertEqual((magic, cmd, seq, flag, length), (flasher.MAGIC, 0x123, 7, 1, 5))
        self.assertEqual(crc, flasher.crc32(message[:10]))
        parser = flasher.FrameParser()
        self.assertEqual(
            parser.feed(message),
            [flasher.Frame(0x123, 7, 1, b"hello")],
        )

    def test_empty_body_roundtrip_and_length(self):
        message = flasher.make_message(0x124, 0, 0, b"")
        self.assertEqual(len(message), 14)
        self.assertEqual(flasher.message_total_len(0), 14)
        parser = flasher.FrameParser()
        self.assertEqual(parser.feed(message), [flasher.Frame(0x124, 0, 0, b"")])

    def test_parser_fragmentation_noise_and_multiple_frames(self):
        first = flasher.make_message(0x210, 0, 0, b"abc")
        second = flasher.make_message(0x223, 1, 7, b"")
        stream = b"\x00\x01" * 10 + first + b"\xAA" + second + b"\xff" * 20
        parser = flasher.FrameParser()
        frames = []
        for byte in stream:
            frames.extend(parser.feed(bytes([byte])))
        self.assertEqual(
            frames,
            [
                flasher.Frame(0x210, 0, 0, b"abc"),
                flasher.Frame(0x223, 1, 7, b""),
            ],
        )
        self.assertLessEqual(len(parser.buf), 3)

    def test_parser_skips_bad_header_crc(self):
        bad = bytearray(flasher.make_message(0x210, 0, 0, b"bad"))
        bad[10] ^= 0xFF
        good = flasher.make_message(0x223, 0, 0, b"good")
        parser = flasher.FrameParser()
        self.assertEqual(parser.feed(bytes(bad) + good), [flasher.Frame(0x223, 0, 0, b"good")])

    def test_parser_skips_bad_body_crc(self):
        bad = bytearray(flasher.make_message(0x210, 0, 0, b"bad"))
        bad[14] ^= 0xFF
        good = flasher.make_message(0x223, 0, 0, b"good")
        parser = flasher.FrameParser()
        self.assertEqual(parser.feed(bytes(bad) + good), [flasher.Frame(0x223, 0, 0, b"good")])

    def test_parser_rejects_truncated_frame_until_complete(self):
        message = flasher.make_message(0x223, 0, 0, b"payload")
        parser = flasher.FrameParser()
        self.assertEqual(parser.feed(message[:-1]), [])
        self.assertEqual(parser.feed(message[-1:]), [flasher.Frame(0x223, 0, 0, b"payload")])

    def test_chunk_ranges_cover_without_overlap(self):
        for total in (0, 1, 255, 256, 257, 512, 1000, 354486):
            for slice_size in (1, 7, 255, 256, 300):
                ranges = list(flasher.chunk_ranges(total, slice_size))
                self.assertEqual(sum(size for _, size in ranges), total)
                expected_offset = 0
                for offset, size in ranges:
                    self.assertEqual(offset, expected_offset)
                    self.assertTrue(1 <= size <= slice_size)
                    expected_offset += size
                self.assertEqual(expected_offset, total)
                self.assertEqual(len(ranges), math.ceil(total / slice_size))

    def test_chunk_ranges_invalid_arguments(self):
        with self.assertRaises(ValueError):
            list(flasher.chunk_ranges(-1, 256))
        with self.assertRaises(ValueError):
            list(flasher.chunk_ranges(10, 0))

    def test_write_timeout_matches_vendor_formula(self):
        self.assertEqual(flasher.write_timeout_ms(0), 500)
        self.assertEqual(flasher.write_timeout_ms(4095), 500)
        self.assertEqual(flasher.write_timeout_ms(4096), 600)
        self.assertEqual(flasher.write_timeout_ms(354486), 9100)
        self.assertEqual(flasher.write_timeout_ms(0xFFFFFFFF), 30000)

    def test_area_content(self):
        self.assertEqual(
            flasher.area_content(0x48000000, 256, 256),
            struct.pack("<IIII", 0x48000000, 256, 256, 0),
        )
        with self.assertRaises(ValueError):
            flasher.area_content(-1, 1, 1)
        with self.assertRaises(ValueError):
            flasher.area_content(0xFFFFFFF0, 0x20, 256)

    def test_hid_descriptor_report_id_matching(self):
        # Consumer control descriptor (no report ID 0x4B)
        consumer_desc = bytes([0x05, 0x0C, 0x09, 0x01, 0xA1, 0x01, 0x85, 0x01, 0xC0])
        self.assertFalse(flasher._hid_descriptor_has_report_id(consumer_desc, 0x4B))
        # Vendor descriptor declaring Report ID 0x4B (0x85 0x4B)
        vendor_desc = bytes([0x06, 0x00, 0xFF, 0x09, 0x01, 0xA1, 0x01, 0x85, 0x4B, 0xC0])
        self.assertTrue(flasher._hid_descriptor_has_report_id(vendor_desc, 0x4B))
        # 2-byte Usage Page item whose data bytes happen to be 0x85 0x4B must not false-match
        tricky_desc = bytes([0x06, 0x85, 0x4B, 0x09, 0x01, 0xC0])
        self.assertFalse(flasher._hid_descriptor_has_report_id(tricky_desc, 0x4B))
        # Truncated descriptor does not raise
        self.assertFalse(flasher._hid_descriptor_has_report_id(bytes([0x85]), 0x4B))

    def test_find_hidraw_prefers_report_id_4b_and_numeric_order(self):
        uevent_match = "DRIVER=hid-generic\nHID_ID=0003:00000661:00000883\n"
        consumer_desc = bytes([0x05, 0x0C, 0x85, 0x01, 0xC0])
        vendor_desc = bytes([0x06, 0x00, 0xFF, 0x85, 0x4B, 0xC0])
        files = {
            "/sys/class/hidraw/hidraw2/device/uevent": uevent_match,
            "/sys/class/hidraw/hidraw2/device/report_descriptor": consumer_desc,
            "/sys/class/hidraw/hidraw10/device/uevent": uevent_match,
            "/sys/class/hidraw/hidraw10/device/report_descriptor": vendor_desc,
        }

        def fake_open(path, mode="r", *args, **kwargs):
            if path not in files:
                raise FileNotFoundError(path)
            content = files[path]
            if "b" in mode:
                return io.BytesIO(content)
            return io.StringIO(content)

        with mock.patch("dc04u_flasher.glob.glob", return_value=["/dev/hidraw10", "/dev/hidraw2"]):
            with mock.patch("builtins.open", side_effect=fake_open):
                self.assertEqual(flasher.find_hidraw(), "/dev/hidraw10")
                # Without report_id filtering, numeric order picks hidraw2 before hidraw10
                self.assertEqual(flasher.find_hidraw(report_id=None), "/dev/hidraw2")

    def test_usb_transport_send_message_splits_512_byte_zero_padded_packets(self):
        written_packets = []

        class FakeEpOut:
            def write(self, packet, timeout=None):
                written_packets.append(bytes(packet))
                return len(packet)

        transport = flasher.UsbTransport(object(), object(), FakeEpOut())
        payload = bytes(range(256)) * 2 + b"\xAB\xCD"  # 514 bytes -> 2 packets
        transport.send_message(payload)
        self.assertEqual(len(written_packets), 2)
        self.assertEqual(len(written_packets[0]), 512)
        self.assertEqual(len(written_packets[1]), 512)
        self.assertEqual(written_packets[0], payload[:512])
        self.assertEqual(written_packets[1], b"\xAB\xCD" + bytes(510))

    def test_usb_transport_open_activates_config_and_altsetting(self):
        events = []

        class FakeEp:
            def __init__(self, addr):
                self.bEndpointAddress = addr

        class FakeIface:
            bInterfaceNumber = 0
            bAlternateSetting = 1

            def __iter__(self):
                return iter([FakeEp(0x81), FakeEp(0x02)])

        class FakeDev:
            def __init__(self):
                self.configured = False

            def get_active_configuration(self):
                if not self.configured:
                    raise flasher.usb.core.USBError("Configuration not set")
                return [FakeIface()]

            def set_configuration(self):
                events.append("set_configuration")
                self.configured = True

            def is_kernel_driver_active(self, intf):
                return False

            def set_interface_altsetting(self, interface, alternate_setting):
                events.append(("altsetting", interface, alternate_setting))

        dev = FakeDev()
        with mock.patch("dc04u_flasher.usb.util.claim_interface", side_effect=lambda d, i: events.append(("claim", i))):
            with mock.patch("dc04u_flasher.usb.util.release_interface", side_effect=lambda d, i: events.append(("release", i))):
                with mock.patch("dc04u_flasher.usb.util.dispose_resources", side_effect=lambda d: events.append("dispose")):
                    transport = flasher.UsbTransport.open(dev)
                    self.assertTrue(transport.claimed)
                    transport.close()
                    self.assertFalse(transport.claimed)
        self.assertEqual(
            events,
            ["set_configuration", ("claim", 0), ("altsetting", 0, 1), ("release", 0), "dispose"],
        )

    def test_read_normal_firmware_version_wraps_oserror(self):
        with mock.patch("dc04u_flasher.os.open", side_effect=OSError("device disappeared")):
            with self.assertRaisesRegex(flasher.TransportError, "failed to open"):
                flasher.read_normal_firmware_version("/dev/hidraw0")

    def test_format_firmware_reply(self):
        raw = bytes([0x4B, 0x80, 0x3F, 0x08, 0x58, 0xF0, 0x02, 0x3B, 0x30])
        self.assertEqual(flasher.format_firmware_reply(raw), ("2.59.30", raw))
        raw2 = bytearray(raw)
        raw2[8] = 0x0A
        self.assertEqual(flasher.format_firmware_reply(bytes(raw2))[0], "2.59.a")
        raw2[8] = 0x00
        self.assertEqual(flasher.format_firmware_reply(bytes(raw2))[0], "2.59.30")
        self.assertIsNone(flasher.format_firmware_reply(b"short"))


class FirmwareTests(unittest.TestCase):
    @unittest.skipUnless(HAS_FIRMWARE, "firmware/DC04U_V3.76.bin not present")
    def test_actual_v376_image(self):
        image = flasher.FirmwareImage.load(str(FIRMWARE_PATH))
        self.assertEqual(image.size, 621008)
        self.assertEqual(image.sha256, "fc8914cbace2eddaaa5ba2fa445d32e6651f8ed7e83325ee4256929c0af851ed")
        self.assertEqual(image.build_date, "Dec 16 2026")
        self.assertEqual(image.build_time, "14:18:02")
        self.assertEqual(len(image.entries), 4)
        self.assertEqual([e.name for e in image.entries], ["CPU", "MOD", "PBK", "EXT"])
        self.assertEqual([e.size for e in image.entries], [354486, 96720, 0, 0])
        self.assertEqual([e.checksum for e in image.entries], [0x021738E6, 0x00ACFC34, 0, 0])
        self.assertEqual(image.total_payload_bytes, 451206)
        self.assertEqual(image.nonzero_entries[0].data[:8], image.data[:8])
        self.assertEqual(image.nonzero_entries[1].data, image.data[0x80000:0x80000 + 96720])

    def test_synthetic_image_roundtrip(self):
        data = make_synthetic_firmware()
        image = flasher.FirmwareImage.parse(data)
        self.assertEqual(image.build_date, "Dec 16 2026")
        self.assertEqual(image.build_time, "14:18:02")
        self.assertEqual([e.checksum for e in image.entries], flasher.calculate_resource_checksums(image.entries))

    def test_rejects_bad_magic(self):
        data = bytearray(make_synthetic_firmware())
        data[4] ^= 1
        with self.assertRaisesRegex(flasher.FirmwareError, "bad firmware magic"):
            flasher.FirmwareImage.parse(bytes(data))

    def test_rejects_legacy_layout(self):
        data = make_synthetic_firmware(user_flag=0x00000040)
        with self.assertRaisesRegex(flasher.FirmwareError, "unsupported firmware layout"):
            flasher.FirmwareImage.parse(data)

    def test_rejects_non_integrity_flag(self):
        data = make_synthetic_firmware(user_flag=0x4F414D40)
        with self.assertRaisesRegex(flasher.FirmwareError, "not marked as integrity-checked"):
            flasher.FirmwareImage.parse(data)

    def test_rejects_bad_checksum(self):
        data = make_synthetic_firmware(bad_checksum=True)
        with self.assertRaisesRegex(flasher.FirmwareError, "checksum mismatch"):
            flasher.FirmwareImage.parse(data)

    def test_rejects_truncated_file(self):
        data = make_synthetic_firmware(
            total_size=8192, mod_offset=0x1FF0, mod_size=0x10
        )[:-1]
        with self.assertRaisesRegex(flasher.FirmwareError, "out of bounds"):
            flasher.FirmwareImage.parse(data)

    def test_rejects_tiny_file(self):
        with self.assertRaisesRegex(flasher.FirmwareError, "too small"):
            flasher.FirmwareImage.parse(b"\x00" * 100)

    def test_rejects_overlapping_regions(self):
        data = make_synthetic_firmware(mod_offset=0x100, mod_size=0x20)
        with self.assertRaisesRegex(flasher.FirmwareError, "overlapping"):
            flasher.FirmwareImage.parse(data)

    def test_rejects_zero_size_first_entry(self):
        data = bytearray(make_synthetic_firmware())
        struct.pack_into("<I", data, 32 + 8, 0)
        mod = bytes(data[0x400:0x420])
        struct.pack_into("<I", data, 32 + 12, 0)
        struct.pack_into("<I", data, 32 + 16 + 12, sum(mod))
        with self.assertRaisesRegex(flasher.FirmwareError, "zero size"):
            flasher.FirmwareImage.parse(bytes(data))

    def test_rejects_non_nul_build_string(self):
        data = bytearray(make_synthetic_firmware())
        data[0x100:0x140] = b"A" * 0x40
        with self.assertRaisesRegex(flasher.FirmwareError, "not NUL-terminated"):
            flasher.FirmwareImage.parse(bytes(data))

    def test_rejects_non_printable_entry_name(self):
        data = bytearray(make_synthetic_firmware())
        data[32 : 36] = b"\x01\x02\x00\x00"
        with self.assertRaisesRegex(flasher.FirmwareError, "not printable ASCII"):
            flasher.FirmwareImage.parse(bytes(data))

    def test_rejects_flash_address_overflow(self):
        data = bytearray(make_synthetic_firmware())
        struct.pack_into("<II", data, 32 + 16 + 4, 0xFFFFFFF0, 0x20)
        with self.assertRaisesRegex(flasher.FirmwareError, "overflows 32-bit"):
            flasher.FirmwareImage.parse(bytes(data))


class FlashFlowTests(unittest.TestCase):
    def setUp(self):
        self.image = flasher.FirmwareImage.parse(make_synthetic_firmware())

    def test_flash_image_success_and_verify(self):
        device = FakeDevice()
        proto = flasher.BromProtocol(device)
        logs = []
        flasher.flash_image(proto, self.image, verify=True, log_fn=logs.append)
        self.assertTrue(device.reboot_called)
        self.assertEqual(device.handshake_flag, 1)
        cpu, mod = self.image.nonzero_entries
        self.assertEqual(device.flash[: cpu.size], cpu.data)
        self.assertEqual(device.flash[0x400 : 0x400 + mod.size], mod.data)
        expected_writes = math.ceil(cpu.size / 256) + math.ceil(mod.size / 256)
        self.assertEqual(device.write_calls, expected_writes)
        self.assertLessEqual(device.max_write_chunk, 256)
        self.assertGreater(device.read_calls, expected_writes)
        self.assertTrue(any("verify OK" in line for line in logs))
        self.assertTrue(any("Rebooting" in line for line in logs))

    def test_flash_image_no_verify_skips_readback(self):
        device = FakeDevice(corrupt_after_write=True)
        proto = flasher.BromProtocol(device)
        flasher.flash_image(proto, self.image, verify=False, log_fn=lambda _: None)
        self.assertTrue(device.reboot_called)

    def test_write_error_aborts_without_reboot(self):
        device = FakeDevice(fail_write_status=1)
        proto = flasher.BromProtocol(device)
        with self.assertRaisesRegex(flasher.ProtocolError, "status 0x01"):
            flasher.flash_image(proto, self.image, verify=True, log_fn=lambda _: None)
        self.assertFalse(device.reboot_called)

    def test_verify_mismatch_aborts_without_reboot(self):
        device = FakeDevice(corrupt_after_write=True)
        proto = flasher.BromProtocol(device)
        with self.assertRaises(flasher.FlashVerifyError):
            flasher.flash_image(proto, self.image, verify=True, log_fn=lambda _: None)
        self.assertFalse(device.reboot_called)

    def test_timeout_raises_protocol_error(self):
        device = FakeDevice()
        proto = flasher.BromProtocol(device)
        original = device.send_message
        device.send_message = lambda _message: None
        with self.assertRaisesRegex(flasher.ProtocolError, "timed out"):
            proto.command(flasher.CMD_HANDSHAKE, b"", timeout_ms=10)
        device.send_message = original

    def test_write_and_read_slice_guards(self):
        device = FakeDevice()
        proto = flasher.BromProtocol(device)
        with self.assertRaises(ValueError):
            proto.write_flash_data(b"x" * 257)
        with self.assertRaises(ValueError):
            proto.set_flash_write_area(0x48000000, 0, 256)
        with self.assertRaises(ValueError):
            proto._set_flash_read_area(0x48000000, 64, 128)

    def test_read_flash_handles_subslice_chunks_and_reports_bytes(self):
        device = FakeDevice()
        proto = flasher.BromProtocol(device)
        expected = bytes(range(200)) * 2  # 400 bytes
        device.flash[0x200 : 0x200 + len(expected)] = expected

        orig_send = device.send_message

        def subslice_send(message):
            parser = flasher.FrameParser()
            frame = parser.feed(message)[0]
            if frame.cmd == flasher.CMD_READ_FLASH_DATA:
                addr, length, _ = device.read_area
                size = min(64, length - device.read_pos)
                off = addr - device.flash_base + device.read_pos
                chunk = bytes(device.flash[off : off + size])
                device.read_pos += size
                device._enqueue(flasher.RSP_READ_FLASH_DATA, chunk, frame.seq)
                return
            orig_send(message)

        device.send_message = subslice_send
        progress_calls = []
        actual = proto.read_flash(
            0x48000200, len(expected), progress=lambda done, total: progress_calls.append((done, total))
        )
        self.assertEqual(actual, expected)
        self.assertEqual(progress_calls[-1], (len(expected), len(expected)))

    def test_print_old_firmware_info_ignores_invalid_date_addr(self):
        device = FakeDevice()
        struct.pack_into("<I", device.flash, 20, 0xFFFFFFFF)
        struct.pack_into("<I", device.flash, 24, 0x00000000)
        proto = flasher.BromProtocol(device)
        logs = []
        flasher.print_old_firmware_info(proto, log_fn=logs.append)
        self.assertEqual(device.read_calls, 1)  # Only the 96-byte header read
        self.assertTrue(any("invalid address" in line for line in logs))

    def test_flash_image_aborts_on_transport_error_during_old_info(self):
        device = FakeDevice()
        proto = flasher.BromProtocol(device)

        def fail_on_read(message):
            frame = flasher.FrameParser().feed(message)[0]
            if frame.cmd == flasher.CMD_SET_FLASH_READ_AREA:
                raise flasher.TransportError("USB disconnected")
            return FakeDevice.send_message(device, message)

        device.send_message = fail_on_read
        with self.assertRaisesRegex(flasher.TransportError, "USB disconnected"):
            flasher.flash_image(proto, self.image, verify=True, log_fn=lambda _: None)
        self.assertEqual(device.write_calls, 0)
        self.assertFalse(device.reboot_called)

    def test_flash_image_recovers_from_blank_old_flash_header(self):
        device = FakeDevice()
        device.flash[:96] = b"\xff" * 96
        proto = flasher.BromProtocol(device)
        logs = []
        flasher.flash_image(proto, self.image, verify=True, log_fn=logs.append)
        self.assertTrue(any("Warning: could not read old firmware info" in line for line in logs))
        self.assertTrue(device.reboot_called)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory(prefix="dc04u-test-")
        self.fw_path = Path(self.tempdir.name) / "synthetic.bin"
        self.fw_path.write_bytes(make_synthetic_firmware())

    def tearDown(self):
        self.tempdir.cleanup()

    def test_info_cli(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = flasher.main(["info", str(self.fw_path)])
        self.assertEqual(rc, 0)
        text = out.getvalue()
        self.assertIn("Firmware image is valid", text)
        self.assertIn("CPU", text)
        self.assertIn("SHA-256", text)

    def test_flash_dry_run_does_not_touch_device(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = flasher.main(["flash", str(self.fw_path)])
        self.assertEqual(rc, 0)
        self.assertIn("Dry run only", out.getvalue())

    def test_flash_execute_noninteractive_requires_yes(self):
        out = io.StringIO()
        fake_stdin = io.StringIO("")
        with contextlib.redirect_stdout(out):
            old_stdin = sys.stdin
            sys.stdin = fake_stdin
            try:
                rc = flasher.main(["flash", str(self.fw_path), "--execute"])
            finally:
                sys.stdin = old_stdin
        self.assertEqual(rc, 1)
        self.assertIn("--yes", out.getvalue())

    def test_info_cli_invalid_file_returns_nonzero(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = flasher.main(["info", str(ROOT / "does-not-exist.bin")])
        self.assertEqual(rc, 1)
        self.assertIn("Firmware error", out.getvalue())

    def test_inspect_reboots_even_when_old_header_unrecognized(self):
        device = FakeDevice()
        device.flash[:96] = b"\xff" * 96
        device.close = lambda: None
        proto = flasher.BromProtocol(device)
        out = io.StringIO()
        with mock.patch("dc04u_flasher.open_brom_protocol", return_value=proto):
            with mock.patch("dc04u_flasher.wait_for_usb", return_value=object()):
                with mock.patch(
                    "dc04u_flasher._wait_for_normal_firmware_version",
                    return_value=("3.76.30", b"\x4b" + b"\x00" * 8),
                ):
                    with contextlib.redirect_stdout(out):
                        rc = flasher.main(["inspect"])
        self.assertEqual(rc, 0)
        self.assertTrue(device.reboot_called)
        self.assertIn("Warning: could not read old firmware info", out.getvalue())

    def test_inspect_handles_open_transport_error_cleanly(self):
        out = io.StringIO()
        with mock.patch(
            "dc04u_flasher.open_brom_protocol",
            side_effect=flasher.TransportError("no device"),
        ):
            with contextlib.redirect_stdout(out):
                rc = flasher.main(["inspect"])
        self.assertEqual(rc, 1)
        self.assertIn("Error: no device", out.getvalue())

    def test_flash_invalid_image_fails_before_device(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = flasher.main(["flash", str(ROOT / "does-not-exist.bin"), "--execute", "--yes"])
        self.assertEqual(rc, 1)
        self.assertIn("Firmware error", out.getvalue())


if __name__ == "__main__":
    unittest.main()
