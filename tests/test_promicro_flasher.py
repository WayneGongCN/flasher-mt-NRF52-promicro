import hashlib
import json
import os
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import promicro_flasher as flasher


class SourceDiscoveryTest(unittest.TestCase):
    """验证源码与工具发现逻辑，喵~"""

    def test_environment_source_has_priority(self):
        """环境变量应优先于自动发现目录，喵~"""
        with mock.patch.dict(os.environ, {"MESHTASTIC_SOURCE_DIR": "/tmp/custom-meshtastic"}):
            self.assertEqual(flasher.default_source_dir(), Path("/tmp/custom-meshtastic"))

    def test_resolve_direct_firmware_root(self):
        """直接传入 firmware 仓库根目录应成功，喵~"""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "bin").mkdir()
            (root / "platformio.ini").touch()
            (root / "bin" / "buildinfo.py").touch()
            self.assertEqual(flasher.resolve_source_root(root), root.resolve())

    def test_resolve_aggregate_root(self):
        """传入包含 firmware 子目录的聚合目录应成功，喵~"""
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            root = parent / "firmware"
            (root / "bin").mkdir(parents=True)
            (root / "platformio.ini").touch()
            (root / "bin" / "buildinfo.py").touch()
            self.assertEqual(flasher.resolve_source_root(parent), root.resolve())

    def test_invalid_source_is_rejected(self):
        """缺少构建入口的目录必须被拒绝，喵~"""
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(flasher.FlashError):
                flasher.resolve_source_root(Path(temporary))

    def test_explicit_pio_binary(self):
        """明确指定的可执行 pio 应被采用，喵~"""
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / "pio"
            binary.touch(mode=0o755)
            self.assertEqual(flasher.resolve_pio_binary(binary), binary.resolve())

    def test_dirty_source_revision(self):
        """脏工作区修订应带有可追溯标记，喵~"""
        clean_result = mock.Mock(stdout="abcdef123456\n")
        dirty_result = mock.Mock(stdout=" M src/example.cpp\n")
        with mock.patch.object(flasher, "run_command", side_effect=[clean_result, dirty_result]):
            self.assertEqual(flasher.source_revision(Path("/tmp/firmware")), "abcdef123456-dirty")



class FirmwareArtifactTest(unittest.TestCase):
    """验证固件格式与摘要处理，喵~"""

    def test_md5_file(self):
        """MD5 应与标准库结果一致，喵~"""
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "firmware.bin"
            path.write_bytes(b"meshtastic")
            self.assertEqual(flasher.md5_file(path), hashlib.md5(b"meshtastic").hexdigest())

    def test_nested_manifest(self):
        """Nordic DFU manifest 应能从 ZIP 中解析，喵~"""
        expected = {"manifest": {"application": {"init_packet_data": {"softdevice_req": [182]}}}}
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "firmware.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("manifest.json", json.dumps(expected))
            self.assertEqual(flasher.nested_manifest(path), expected)

    def test_uf2_to_binary(self):
        """有效 UF2 数据块应转换为原始应用二进制，喵~"""
        payload = b"meshtastic"
        header = struct.pack(
            "<IIIIIIII",
            flasher.UF2_MAGIC_START0,
            flasher.UF2_MAGIC_START1,
            0,
            0x26000,
            len(payload),
            0,
            1,
            0,
        )
        block = header + payload + bytes(476 - len(payload)) + struct.pack("<I", flasher.UF2_MAGIC_END)
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "factory.uf2"
            destination = Path(temporary) / "factory.bin"
            source.write_bytes(block)
            self.assertEqual(flasher.uf2_to_binary(source, destination), 0x26000)
            self.assertEqual(destination.read_bytes(), payload)


class DeviceTest(unittest.TestCase):
    """验证目标设备识别和摘要，喵~"""

    def test_nice_nano_bootloader(self):
        """nice!nano 描述符应被识别为引导模式，喵~"""
        port = flasher.DevicePort("/dev/cu.test", 0x239A, 0x00B3, "ABC", "nice!nano", "Nice Keyboards", "")
        self.assertTrue(port.is_bootloader)
        self.assertTrue(flasher.is_candidate(port))

    def test_promicro_application(self):
        """ProMicro 应用描述符应属于候选设备但不是引导模式，喵~"""
        port = flasher.DevicePort(
            "/dev/cu.test",
            0x239A,
            0x00B3,
            "ABC",
            "ProMicro compatible nRF52840",
            "Nologo",
            "",
        )
        self.assertFalse(port.is_bootloader)
        self.assertTrue(flasher.is_candidate(port))
        self.assertIn("SN ABC", port.summary)


if __name__ == "__main__":
    unittest.main()
