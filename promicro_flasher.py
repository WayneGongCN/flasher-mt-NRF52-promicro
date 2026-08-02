#!/usr/bin/env python3
"""批量为 Nologo/nice!nano 兼容 ProMicro nRF52840 刷入 Meshtastic，喵~"""

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import serial
from serial.tools import list_ports


TOOL_VERSION = "1.0.0"
DEFAULT_TARGET = "nrf52_promicro_diy_tcxo"
MESHTASTIC_VID = 0x239A
KNOWN_PIDS = {0x00B3, 0x8029}
UF2_MAGIC_START0 = 0x0A324655
UF2_MAGIC_START1 = 0x9E5D5157
UF2_MAGIC_END = 0x0AB16F30
DEFAULT_DEVICE_TIMEOUT = 120
DEFAULT_VERIFY_TIMEOUT = 20


class FlashError(RuntimeError):
    """表示单块设备可以恢复的刷机失败，喵~"""


@dataclass
class DevicePort:
    """保存一次 USB 串口枚举快照，喵~"""

    device: str
    vid: Optional[int]
    pid: Optional[int]
    serial_number: str
    product: str
    manufacturer: str
    description: str

    @property
    def identity(self) -> str:
        """优先使用芯片序列号跨重启跟踪设备，喵~"""
        return self.serial_number or self.device

    @property
    def is_bootloader(self) -> bool:
        """根据 USB 描述符识别 nice!nano 引导模式，喵~"""
        haystack = " ".join((self.product, self.manufacturer, self.description)).lower()
        return "nice!nano" in haystack or "nice_nano" in haystack or "nice keyboards" in haystack

    @property
    def summary(self) -> str:
        """生成面向操作员的设备摘要，喵~"""
        vid_pid = "????:????"
        if self.vid is not None and self.pid is not None:
            vid_pid = "{:04X}:{:04X}".format(self.vid, self.pid)
        product = self.product or self.description or "未知产品"
        serial_number = self.serial_number or "无序列号"
        device = self.device or "USB（无串口）"
        return "{}，{}，VID:PID {}，SN {}".format(device, product, vid_pid, serial_number)


@dataclass
class FirmwareBundle:
    """保存从本地源码构建并校验的刷机文件，喵~"""

    version: str
    target: str
    source_root: Path
    source_revision: str
    firmware_uf2: Path
    firmware_ota: Path
    factory_uf2: Optional[Path]
    erase_ota: Optional[Path]
    metadata: Dict[str, object]


def message(text: str) -> None:
    """输出统一的中文操作提示，喵~"""
    print("{}，喵~".format(text), flush=True)


def warning(text: str) -> None:
    """输出统一的中文警告，喵~"""
    print("警告：{}，喵~".format(text), file=sys.stderr, flush=True)


def run_command(
    command: Sequence[str],
    capture: bool = False,
    cwd: Optional[Path] = None,
) -> subprocess.CompletedProcess:
    """运行外部命令，并把失败转换成清晰的刷机错误，喵~"""
    result = subprocess.run(
        list(command),
        check=False,
        cwd=str(cwd) if cwd else None,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )
    if result.returncode != 0:
        detail = (result.stdout or "").strip()
        if detail:
            raise FlashError("命令执行失败：{}\n{}".format(" ".join(command), detail))
        raise FlashError("命令执行失败：{}".format(" ".join(command)))
    return result


def default_source_dir() -> Path:
    """按环境变量、相邻仓库和常见开发目录顺序查找 Meshtastic 源码，喵~"""
    configured = os.environ.get("MESHTASTIC_SOURCE_DIR")
    if configured:
        return Path(configured).expanduser()

    script_dir = Path(__file__).resolve().parent
    candidates = [
        script_dir.parent.parent / "meshtastic",
        Path.cwd() / "meshtastic",
        Path.home() / "projects" / "github" / "meshtastic",
    ]
    for candidate in candidates:
        if (candidate / "platformio.ini").is_file() or (candidate / "firmware" / "platformio.ini").is_file():
            return candidate
    return Path("meshtastic")


def resolve_source_root(source_dir: Path) -> Path:
    """兼容传入 Meshtastic 聚合目录或 firmware 仓库根目录，喵~"""
    source_dir = source_dir.expanduser().resolve()
    for candidate in (source_dir, source_dir / "firmware"):
        if (candidate / "platformio.ini").is_file() and (candidate / "bin" / "buildinfo.py").is_file():
            return candidate
    raise FlashError(
        "未找到 Meshtastic firmware 源码根目录：{}；应包含 platformio.ini 和 bin/buildinfo.py".format(
            source_dir
        )
    )


def resolve_pio_binary(explicit: Optional[Path]) -> Path:
    """优先使用明确路径，其次查找 PATH 与 PlatformIO 默认虚拟环境，喵~"""
    candidates: List[Path] = []
    if explicit:
        candidates.append(explicit.expanduser())
    path_binary = shutil.which("pio")
    if path_binary:
        candidates.append(Path(path_binary))
    candidates.append(Path.home() / ".platformio" / "penv" / "bin" / "pio")
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved.is_file() and os.access(resolved, os.X_OK):
            return resolved
    raise FlashError("未找到 PlatformIO 的 pio 可执行文件；请安装 PlatformIO 或使用 --pio-bin 指定")


def source_revision(source_root: Path) -> str:
    """记录本地源码提交与脏工作区状态，便于追溯实机固件，喵~"""
    revision = run_command(
        ["git", "rev-parse", "--short=12", "HEAD"],
        capture=True,
        cwd=source_root,
    ).stdout.strip()
    dirty = run_command(
        ["git", "status", "--porcelain"],
        capture=True,
        cwd=source_root,
    ).stdout.strip()
    return revision + ("-dirty" if dirty else "")


def build_version(source_root: Path) -> str:
    """使用仓库自带脚本读取与 PlatformIO 产物一致的长版本号，喵~"""
    result = run_command(
        [sys.executable, str(source_root / "bin" / "buildinfo.py"), "long"],
        capture=True,
        cwd=source_root,
    )
    version = result.stdout.strip()
    if not re.fullmatch(r"[0-9A-Za-z._+-]+", version):
        raise FlashError("本地源码返回了无效版本号：{}".format(version or "空"))
    return version


def md5_file(path: Path) -> str:
    """计算固件文件的 MD5，用于匹配官方元数据，喵~"""
    digest = hashlib.md5()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def uf2_to_binary(source: Path, destination: Path) -> int:
    """把官方 Factory Erase UF2 转为串口 DFU 可打包的应用二进制，喵~"""
    data = source.read_bytes()
    if len(data) % 512:
        raise FlashError("Factory Erase UF2 长度不是 512 字节的整数倍")

    output = bytearray()
    current_address: Optional[int] = None
    start_address: Optional[int] = None
    for offset in range(0, len(data), 512):
        block = data[offset : offset + 512]
        header = struct.unpack("<IIIIIIII", block[:32])
        if header[0] != UF2_MAGIC_START0 or header[1] != UF2_MAGIC_START1:
            raise FlashError("Factory Erase UF2 包含无效块")
        if struct.unpack("<I", block[508:512])[0] != UF2_MAGIC_END:
            raise FlashError("Factory Erase UF2 块结束标记无效")
        flags = header[2]
        target_address = header[3]
        payload_size = header[4]
        if flags & 1:
            continue
        if payload_size > 476:
            raise FlashError("Factory Erase UF2 数据块过大")
        if start_address is None:
            start_address = target_address
            current_address = target_address
        assert current_address is not None
        if target_address < current_address:
            raise FlashError("Factory Erase UF2 数据块地址乱序")
        output.extend(b"\x00" * (target_address - current_address))
        output.extend(block[32 : 32 + payload_size])
        current_address = target_address + payload_size

    if start_address is None or not output:
        raise FlashError("Factory Erase UF2 不包含可刷写数据")
    destination.write_bytes(bytes(output))
    return start_address


def nested_manifest(path: Path) -> Dict[str, object]:
    """读取 Nordic OTA 包内的 manifest.json，喵~"""
    with zipfile.ZipFile(path) as archive:
        with archive.open("manifest.json") as stream:
            return json.loads(stream.read().decode("utf-8"))


def create_erase_ota(factory_uf2: Path, erase_binary: Path, erase_ota: Path) -> None:
    """把官方擦除 UF2 重新封装成当前设备可用的串口 DFU 包，喵~"""
    start_address = uf2_to_binary(factory_uf2, erase_binary)
    if start_address != 0x26000:
        raise FlashError("擦除固件起始地址异常：0x{:X}".format(start_address))
    if erase_ota.exists():
        erase_ota.unlink()
    run_command(
        [
            sys.executable,
            "-m",
            "nordicsemi.__main__",
            "dfu",
            "genpkg",
            "--application",
            str(erase_binary),
            "--dev-type",
            "82",
            "--sd-req",
            "0xB6",
            str(erase_ota),
        ],
        capture=True,
    )


def prepare_firmware(
    cache_dir: Path,
    source_dir: Path,
    pio_binary: Path,
    target: str,
    include_erase: bool,
) -> FirmwareBundle:
    """从本地 Meshtastic 源码构建并校验 ProMicro 固件，喵~"""
    source_root = resolve_source_root(source_dir)
    revision = source_revision(source_root)
    message("正在从本地源码构建：{}，修订 {}".format(source_root, revision))
    run_command(
        [str(pio_binary), "run", "-e", target, "-t", "mtjson"],
        cwd=source_root,
    )
    version = build_version(source_root)
    build_dir = source_root / ".pio" / "build" / target
    metadata_name = "firmware-{}-{}.mt.json".format(target, version)
    uf2_name = "firmware-{}-{}.uf2".format(target, version)
    ota_name = "firmware-{}-{}-ota.zip".format(target, version)
    firmware_uf2 = build_dir / uf2_name
    firmware_ota = build_dir / "firmware-{}-{}.zip".format(target, version)
    metadata_path = build_dir / metadata_name
    factory_name = "Meshtastic_nRF52_factory_erase_v3_S140_6.1.0.uf2"
    factory_uf2 = source_root / "bin" / factory_name

    required_files = [metadata_path, firmware_uf2, firmware_ota]
    if include_erase:
        required_files.append(factory_uf2)
    missing = [str(path) for path in required_files if not path.is_file()]
    if missing:
        raise FlashError("本地构建缺少产物：{}".format("、".join(missing)))

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if metadata.get("platformioTarget") != target:
        raise FlashError("固件元数据目标与请求目标不一致")
    expected_md5: Dict[str, str] = {}
    for file_info in metadata.get("files", []):
        if isinstance(file_info, dict):
            name = str(file_info.get("name") or "")
            if name in (uf2_name, ota_name):
                expected_md5[name] = str(file_info.get("md5") or "")
    for name, path in ((uf2_name, firmware_uf2), (ota_name, firmware_ota)):
        digest = expected_md5.get(name, "")
        if digest and md5_file(path) != digest:
            raise FlashError("固件文件校验失败：{}，请删除缓存后重试".format(name))

    manifest = nested_manifest(firmware_ota)
    application = manifest.get("manifest", {}).get("application", {})
    softdevice_req = application.get("init_packet_data", {}).get("softdevice_req", [])
    if 182 not in softdevice_req:
        raise FlashError("目标固件不是 ProMicro 所需的 S140 6.1.0/0xB6 SoftDevice 包")

    erase_ota: Optional[Path] = None
    prepared_factory_uf2: Optional[Path] = None
    if include_erase:
        prepared_factory_uf2 = factory_uf2
        erase_dir = cache_dir / "factory-erase" / md5_file(factory_uf2)
        erase_dir.mkdir(parents=True, exist_ok=True)
        erase_binary = erase_dir / "factory-erase-s140-6.1.0.bin"
        erase_ota = erase_dir / "factory-erase-s140-6.1.0-ota.zip"
        if not erase_ota.exists():
            create_erase_ota(factory_uf2, erase_binary, erase_ota)
        erase_manifest = nested_manifest(erase_ota)
        erase_application = erase_manifest.get("manifest", {}).get("application", {})
        erase_requirements = erase_application.get("init_packet_data", {}).get("softdevice_req", [])
        if 182 not in erase_requirements:
            raise FlashError("Factory Erase OTA 的 SoftDevice 要求不正确")

    message("本地固件构建完成：{}，目标 {}，修订 {}".format(version, target, revision))
    return FirmwareBundle(
        version,
        target,
        source_root,
        revision,
        firmware_uf2,
        firmware_ota,
        prepared_factory_uf2,
        erase_ota,
        metadata,
    )


def all_serial_ports() -> List[DevicePort]:
    """读取当前所有串口及其 USB 描述符，喵~"""
    ports: List[DevicePort] = []
    for port in list_ports.comports():
        ports.append(
            DevicePort(
                device=port.device,
                vid=port.vid,
                pid=port.pid,
                serial_number=port.serial_number or "",
                product=port.product or "",
                manufacturer=port.manufacturer or "",
                description=port.description or "",
            )
        )
    return ports


def is_candidate(port: DevicePort) -> bool:
    """限制目标为 Adafruit/Nologo/nice!nano 系列 nRF52840 USB 串口，喵~"""
    if port.vid == MESHTASTIC_VID and port.pid in KNOWN_PIDS:
        return True
    haystack = " ".join((port.product, port.manufacturer, port.description)).lower()
    return any(keyword in haystack for keyword in ("promicro", "nice!nano", "nice_nano", "nrf52840"))


def candidate_ports() -> List[DevicePort]:
    """返回当前可能参与刷机的设备，喵~"""
    return [port for port in all_serial_ports() if is_candidate(port)]


def uf2_mount_candidates() -> List[Path]:
    """在 macOS 与常见 Linux 挂载根目录中查找 UF2 磁盘卷，喵~"""
    candidates: List[Path] = []
    roots = [Path("/Volumes"), Path("/media"), Path("/run/media")]
    for root in roots:
        if not root.is_dir():
            continue
        try:
            first_level = list(root.iterdir())
        except OSError:
            continue
        for first in first_level:
            if first.is_symlink() or not first.is_dir():
                continue
            candidates.append(first)
            if root != Path("/Volumes"):
                try:
                    candidates.extend(
                        child for child in first.iterdir() if child.is_dir() and not child.is_symlink()
                    )
                except OSError:
                    pass
    return candidates


def find_uf2_volumes() -> List[Path]:
    """只返回 Board-ID 明确属于 nice!nano nRF52840 的 UF2 磁盘卷，喵~"""
    volumes: List[Path] = []
    for candidate in uf2_mount_candidates():
        info_path = candidate / "INFO_UF2.TXT"
        try:
            info = info_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lowered = info.lower()
        if "nrf52840-nicenano" in lowered or "model: nice!nano" in lowered:
            volumes.append(candidate)
    return volumes


def wait_for_uf2_volume(timeout: int) -> Path:
    """等待唯一一块 nice!nano UF2 磁盘卷完成挂载，喵~"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        volumes = find_uf2_volumes()
        if len(volumes) == 1:
            return volumes[0]
        if len(volumes) > 1:
            raise FlashError("检测到多个 nice!nano UF2 磁盘卷，请每次只连接一块设备")
        time.sleep(0.25)
    raise FlashError("等待 nice!nano UF2 磁盘卷挂载超时")


def wait_for_uf2_disappearance(volume: Path, timeout: int) -> None:
    """等待 UF2 文件处理完成并触发设备重启卸载，喵~"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not volume.exists() or volume not in find_uf2_volumes():
            return
        time.sleep(0.1)
    raise FlashError("UF2 写入后设备未重启，请检查引导程序状态")


def copy_uf2(source: Path, volume: Path, timeout: int) -> None:
    """把 UF2 分块写入挂载卷，并将写满后的正常断开视为成功，喵~"""
    destination = volume / source.name
    write_error = ""
    message("正在复制 {} 到 {}".format(source.name, volume))
    try:
        with source.open("rb") as input_stream, destination.open("wb") as output_stream:
            while True:
                chunk = input_stream.read(64 * 1024)
                if not chunk:
                    break
                output_stream.write(chunk)
            output_stream.flush()
            os.fsync(output_stream.fileno())
    except OSError as error:
        write_error = str(error)

    try:
        wait_for_uf2_disappearance(volume, timeout)
    except FlashError:
        if write_error:
            raise FlashError("UF2 复制失败且磁盘卷未卸载：{}".format(write_error))
        raise
    if write_error:
        message("UF2 写满后设备已正常重启，忽略卸载瞬间的写入结束错误")


def find_port_by_name(name: str) -> Optional[DevicePort]:
    """按明确串口路径查找设备，喵~"""
    for port in all_serial_ports():
        if port.device == name:
            return port
    return None


def find_matching_port(
    identity: str,
    require_bootloader: bool = False,
    require_application: bool = False,
) -> Optional[DevicePort]:
    """跨 USB 重枚举查找同一块板，喵~"""
    matches = []
    for port in candidate_ports():
        if port.serial_number == identity or (not port.serial_number and port.device == identity):
            if require_bootloader and not port.is_bootloader:
                continue
            if require_application and port.is_bootloader:
                continue
            matches.append(port)
    if len(matches) == 1:
        return matches[0]
    return None


def wait_for_initial_device(explicit_port: Optional[str], timeout: int) -> DevicePort:
    """等待操作员连接恰好一块目标板，喵~"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if explicit_port:
            port = find_port_by_name(explicit_port)
            if port:
                return port
        else:
            ports = candidate_ports()
            if len(ports) == 1:
                return ports[0]
            if len(ports) > 1:
                summaries = "\n".join("  - {}".format(port.summary) for port in ports)
                raise FlashError("检测到多块候选设备，请仅保留一块或使用 --port：\n{}".format(summaries))
        time.sleep(0.5)
    raise FlashError("等待 ProMicro 串口超时，请检查数据线或快速双击 Reset")


def wait_for_same_device(
    identity: str,
    timeout: int,
    require_bootloader: bool = False,
    require_application: bool = False,
) -> DevicePort:
    """等待同一块板完成 USB 重枚举，喵~"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        port = find_matching_port(
            identity,
            require_bootloader=require_bootloader,
            require_application=require_application,
        )
        if port:
            return port
        time.sleep(0.25)
    expected = "引导模式" if require_bootloader else "应用模式"
    raise FlashError("等待设备进入{}超时，请快速双击 Reset 后重试".format(expected))


def macos_usb_devices() -> List[DevicePort]:
    """从 macOS USB 设备树读取没有暴露串口的应用设备，喵~"""
    if sys.platform != "darwin":
        return []
    try:
        result = subprocess.run(
            ["system_profiler", "SPUSBDataType", "-json"],
            check=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
        payload = json.loads(result.stdout) if result.returncode == 0 else {}
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return []

    devices: List[DevicePort] = []

    def walk(nodes: object) -> None:
        """递归遍历 system_profiler 返回的 USB 节点，喵~"""
        if isinstance(nodes, list):
            for node in nodes:
                walk(node)
            return
        if not isinstance(nodes, dict):
            return

        serial_number = str(nodes.get("serial_num", ""))
        product = str(nodes.get("_name", ""))
        vendor_text = str(nodes.get("vendor_id", ""))
        product_text = str(nodes.get("product_id", ""))
        try:
            vid = int(vendor_text, 16)
            pid = int(product_text, 16)
        except ValueError:
            vid = None
            pid = None
        if serial_number and vid == MESHTASTIC_VID and pid in KNOWN_PIDS:
            devices.append(DevicePort(
                device="",
                vid=vid,
                pid=pid,
                serial_number=serial_number,
                product=product,
                manufacturer=str(nodes.get("manufacturer", "")),
                description="USB 设备树",
            ))
        walk(nodes.get("_items", []))

    walk(payload.get("SPUSBDataType", []))
    return devices


def wait_for_application(identity: str, timeout: int) -> DevicePort:
    """等待应用 USB 枚举，并兼容未焊外设时不暴露串口的情况，喵~"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        runtime = find_matching_port(identity, require_application=True)
        if runtime:
            return runtime
        matches = [
            device
            for device in macos_usb_devices()
            if device.serial_number == identity and not device.is_bootloader
        ]
        if len(matches) == 1:
            return matches[0]
        time.sleep(0.5)
    raise FlashError("等待设备进入应用模式超时；如仍显示 nice!nano，请快速双击 Reset 后重试")


def wait_for_device_removal(timeout: int) -> None:
    """等待上一块目标板完全断开，避免批量模式重复烧录同一设备，喵~"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not candidate_ports():
            return
        time.sleep(0.25)
    raise FlashError("等待上一块设备断开超时")


def touch_1200(port: DevicePort) -> None:
    """通过 1200-baud 与 DTR 下降沿请求进入 DFU，喵~"""
    try:
        connection = serial.Serial(port.device, 1200, timeout=1)
        connection.dtr = True
        time.sleep(0.25)
        connection.dtr = False
        time.sleep(0.25)
        connection.close()
    except serial.SerialException as error:
        raise FlashError("无法通过串口请求 DFU：{}".format(error))


def enter_dfu(port: DevicePort, timeout: int) -> DevicePort:
    """让应用进入 nice!nano 串口 DFU 引导模式，喵~"""
    identity = port.identity
    if not port.is_bootloader:
        message("正在通过 1200-baud 复位进入 DFU")
        touch_1200(port)
    bootloader = wait_for_same_device(identity, timeout, require_bootloader=True)
    message("已进入 DFU：{}".format(bootloader.summary))
    return bootloader


def flash_dfu(package: Path, port: DevicePort, attempts: int = 1) -> None:
    """等待串口稳定后使用 Adafruit Nordic DFU 写入，并处理瞬态 USB 重枚举，喵~"""
    identity = port.identity
    last_detail = ""
    for attempt in range(1, attempts + 1):
        current = wait_for_same_device(identity, 30, require_bootloader=True)
        time.sleep(0.5)
        current = wait_for_same_device(identity, 30, require_bootloader=True)
        command = [
            sys.executable,
            "-m",
            "nordicsemi.__main__",
            "dfu",
            "serial",
            "--package",
            str(package),
            "-p",
            current.device,
            "-b",
            "115200",
            "--singlebank",
        ]
        try:
            result = subprocess.run(
                command,
                check=False,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=180,
            )
            output = result.stdout or ""
            print(output, end="" if output.endswith("\n") else "\n", flush=True)
            if result.returncode == 0 and "Device programmed." in output:
                return
            last_detail = output.strip() or "DFU 命令退出码 {}".format(result.returncode)
        except subprocess.TimeoutExpired:
            last_detail = "DFU 写入超过 180 秒"

        if attempt < attempts:
            warning("DFU 第 {} 次写入未确认成功，等待设备稳定后重试".format(attempt))
            time.sleep(2)

    raise FlashError("DFU 写入连续 {} 次失败：{}".format(attempts, last_detail))


def trigger_factory_erase(identity: str, timeout: int) -> DevicePort:
    """打开擦除固件串口，等待 LittleFS 格式化完成并自动回到 DFU，喵~"""
    time.sleep(1.5)
    bootloader = find_matching_port(identity, require_bootloader=True)
    if bootloader:
        message("Factory Erase 已通过 DFU 串口自动完成，设备已返回 DFU")
        return bootloader

    runtime = wait_for_same_device(identity, timeout, require_application=True)
    message("Factory Erase 固件已启动，正在格式化内部存储")
    deadline = time.monotonic() + timeout
    captured = bytearray()
    saw_done = False
    disconnect_detail = ""
    connection = serial.Serial()
    try:
        connection.port = runtime.device
        connection.baudrate = 115200
        connection.timeout = 0.5
        connection.dtr = False
        connection.open()
        connection.dtr = True
        while time.monotonic() < deadline:
            try:
                available = connection.in_waiting
                chunk = connection.read(min(available, 4096) if available else 1)
            except serial.SerialException as error:
                disconnect_detail = str(error)
                break
            if chunk:
                captured.extend(chunk)
                text = captured.decode("utf-8", errors="replace")
                if "Done, rebooting device into DFU mode" in text:
                    saw_done = True
            if saw_done and not connection.is_open:
                break
    except serial.SerialException as error:
        disconnect_detail = str(error)
    finally:
        if connection.is_open:
            try:
                connection.close()
            except serial.SerialException:
                pass

    if saw_done:
        message("Factory Erase 已完成")
        return wait_for_same_device(identity, timeout, require_bootloader=True)

    try:
        bootloader = wait_for_same_device(identity, min(timeout, 15), require_bootloader=True)
    except FlashError:
        text = captured.decode("utf-8", errors="replace").strip()
        detail = text or disconnect_detail or "无串口输出"
        raise FlashError("Factory Erase 未返回完成标记或 DFU 状态：{}".format(detail))
    else:
        message("Factory Erase 已完成，设备自动返回 DFU")
        return bootloader


def read_boot_log(port: DevicePort, seconds: int) -> str:
    """短暂读取启动日志，供可选的 LoRa 硬件校验使用，喵~"""
    deadline = time.monotonic() + seconds
    captured = bytearray()
    try:
        with serial.Serial(port.device, 115200, timeout=0.5) as connection:
            connection.dtr = True
            while time.monotonic() < deadline:
                chunk = connection.read(4096)
                if chunk:
                    captured.extend(chunk)
    except serial.SerialException:
        pass
    return captured.decode("utf-8", errors="replace")


def verify_application(identity: str, timeout: int, require_radio: bool) -> Tuple[DevicePort, str]:
    """确认 Meshtastic 应用重新枚举，并可选检查 LoRa 初始化，喵~"""
    runtime = wait_for_application(identity, timeout)
    if runtime.is_bootloader:
        raise FlashError("写入后设备仍停留在 nice!nano 引导模式")
    message("应用已重新枚举：{}".format(runtime.summary))
    if not require_radio:
        detail = "USB 应用枚举成功" if runtime.device else "USB 应用枚举成功（未暴露串口）"
        return runtime, detail

    if not runtime.device:
        raise FlashError("固件已启动，但设备未暴露串口，无法检查 LoRa 初始化日志")

    log_timeout = max(timeout, 90)
    message("正在等待 LoRa 射频芯片初始化结果，最长 {} 秒".format(log_timeout))
    boot_log = read_boot_log(runtime, log_timeout)
    if re.search(r"(?:SX126x|LR11x0).*init result 0", boot_log, flags=re.IGNORECASE):
        return runtime, "USB 与 LoRa 初始化成功"
    if "critical error 3" in boot_log.lower() or "No LLCC68 radio" in boot_log:
        raise FlashError("固件已启动，但未检测到受支持的 LoRa 射频芯片，请检查焊接和引脚")
    raise FlashError("未在时限内确认 LoRa 初始化成功；可不带 --require-radio 仅校验刷写")


def confirm_device(port: DevicePort, bundle: FirmwareBundle, erase: bool, assume_yes: bool) -> None:
    """在破坏性写入前展示精确目标并获取确认，喵~"""
    message("待刷设备：{}".format(port.summary))
    message("固件版本：{}，目标：{}，Factory Erase：{}".format(
        bundle.version,
        bundle.target,
        "是" if erase else "否",
    ))
    message("源码：{}，修订：{}".format(bundle.source_root, bundle.source_revision))
    if assume_yes:
        return
    answer = input("确认覆盖该设备现有固件吗？输入 y 继续：").strip().lower()
    if answer not in ("y", "yes"):
        raise FlashError("操作员取消刷写")


def append_result(
    log_path: Path,
    index: int,
    identity: str,
    bundle: FirmwareBundle,
    erase: bool,
    result: str,
    port: str,
    detail: str,
) -> None:
    """把每块板的刷写结果追加到 CSV，便于批次追溯，喵~"""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    exists = log_path.exists() and log_path.stat().st_size > 0
    with log_path.open("a", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        if not exists:
            writer.writerow(
                [
                    "时间",
                    "批次序号",
                    "设备序列号",
                    "固件版本",
                    "目标",
                    "源码目录",
                    "源码修订",
                    "Factory Erase",
                    "结果",
                    "串口",
                    "详情",
                ]
            )
        writer.writerow(
            [
                dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                index,
                identity,
                bundle.version,
                bundle.target,
                str(bundle.source_root),
                bundle.source_revision,
                "是" if erase else "否",
                result,
                port,
                detail.replace("\n", " | "),
            ]
        )


def flash_one(
    index: int,
    args: argparse.Namespace,
    bundle: FirmwareBundle,
    log_path: Path,
) -> bool:
    """执行一块板的完整擦除、写入、校验和记录流程，喵~"""
    message("请连接第 {} 块 ProMicro；如无串口，请快速双击 Reset".format(index))
    if not args.yes:
        input("设备就绪后按回车开始检测：")
    initial: Optional[DevicePort] = None
    identity = "未知"
    current_port = args.port or ""
    try:
        initial = wait_for_initial_device(args.port, args.device_timeout)
        identity = initial.identity
        current_port = initial.device
        confirm_device(initial, bundle, not args.skip_erase, args.yes)
        bootloader = enter_dfu(initial, args.dfu_timeout)

        volume: Optional[Path] = None
        if args.transport == "auto" and not args.skip_erase:
            try:
                volume = wait_for_uf2_volume(10)
            except FlashError:
                message("未发现 UF2 磁盘卷，回退到串口 DFU")

        if volume is not None:
            message("使用 UF2 磁盘卷执行 Factory Erase：{}".format(volume))
            if bundle.factory_uf2 is None:
                raise FlashError("未准备 Factory Erase UF2")
            message("正在写入 Factory Erase 固件")
            copy_uf2(bundle.factory_uf2, volume, args.device_timeout)
            bootloader = trigger_factory_erase(identity, args.device_timeout)
        else:
            if not args.skip_erase:
                if bundle.erase_ota is None:
                    raise FlashError("未准备 Factory Erase OTA 包")
                message("正在通过串口 DFU 写入 Factory Erase 固件")
                flash_dfu(bundle.erase_ota, bootloader)
                bootloader = trigger_factory_erase(identity, args.device_timeout)

        time.sleep(5)
        message("正在通过串口 DFU 写入 Meshtastic 固件")
        flash_dfu(bundle.firmware_ota, bootloader)

        runtime, detail = verify_application(identity, args.verify_timeout, args.require_radio)
        current_port = runtime.device
        append_result(log_path, index, identity, bundle, not args.skip_erase, "成功", current_port, detail)
        message("第 {} 块刷写成功，SN {}".format(index, identity))
        return True
    except (FlashError, OSError, zipfile.BadZipFile) as error:
        detail = str(error)
        append_result(log_path, index, identity, bundle, not args.skip_erase, "失败", current_port, detail)
        warning("第 {} 块刷写失败：{}".format(index, detail))
        return False


def build_parser() -> argparse.ArgumentParser:
    """定义命令行参数，喵~"""
    parser = argparse.ArgumentParser(
        description="从本地源码构建并为 ProMicro nRF52840 批量刷入 Meshtastic 固件",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=default_source_dir(),
        help="Meshtastic 聚合目录或 firmware 源码根目录",
    )
    parser.add_argument(
        "--pio-bin",
        type=Path,
        default=Path(os.environ["MESHTASTIC_PIO"]) if os.environ.get("MESHTASTIC_PIO") else None,
        help="PlatformIO 的 pio 可执行文件",
    )
    parser.add_argument("--target", default=DEFAULT_TARGET, help="PlatformIO 固件目标")
    parser.add_argument("--tool-version", action="version", version="%(prog)s {}".format(TOOL_VERSION))
    parser.add_argument("--count", type=int, default=1, help="本批次计划刷写数量")
    parser.add_argument("--continuous", action="store_true", help="持续刷写，直到按 Ctrl-C")
    parser.add_argument("--skip-erase", action="store_true", help="跳过 Factory Erase，仅升级固件")
    parser.add_argument("--require-radio", action="store_true", help="必须检测到 LoRa 芯片才判定成功")
    parser.add_argument(
        "--transport",
        choices=("auto", "serial"),
        default="auto",
        help="刷写传输方式；auto 优先用 UF2 擦除、主固件始终使用串口 DFU",
    )
    parser.add_argument("--port", help="明确指定串口路径；批量模式通常不要设置")
    parser.add_argument("--yes", action="store_true", help="跳过每块板的覆盖确认与回车提示")
    parser.add_argument("--fail-fast", action="store_true", help="任一设备失败后立即结束批次")
    parser.add_argument("--build-only", action="store_true", help="仅构建并校验本地固件，不连接设备")
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache"), help="依赖与固件缓存目录")
    parser.add_argument("--log-file", type=Path, help="CSV 结果日志，默认放在缓存目录")
    parser.add_argument("--device-timeout", type=int, default=DEFAULT_DEVICE_TIMEOUT, help="等待设备出现的秒数")
    parser.add_argument("--dfu-timeout", type=int, default=30, help="等待设备进入 DFU 的秒数")
    parser.add_argument("--verify-timeout", type=int, default=DEFAULT_VERIFY_TIMEOUT, help="写入后等待应用枚举的秒数")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    """准备固件并按单块或批量模式执行，喵~"""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.count < 1:
        parser.error("--count 必须大于 0")
    args.cache_dir = args.cache_dir.expanduser().resolve()
    args.cache_dir.mkdir(parents=True, exist_ok=True)
    log_path = (args.log_file or (args.cache_dir / "flashing-log-local.csv")).expanduser().resolve()

    try:
        pio_binary = resolve_pio_binary(args.pio_bin)
        bundle = prepare_firmware(
            args.cache_dir,
            args.source_dir,
            pio_binary,
            args.target,
            not args.skip_erase,
        )
    except (FlashError, OSError, zipfile.BadZipFile) as error:
        warning("固件准备失败：{}".format(error))
        return 2

    if args.build_only:
        message("仅构建模式完成，产物目录 {}".format(bundle.firmware_uf2.parent))
        return 0

    successes = 0
    failures = 0
    index = 1
    try:
        while args.continuous or index <= args.count:
            success = flash_one(index, args, bundle, log_path)
            if success:
                successes += 1
            else:
                failures += 1
                if args.fail_fast:
                    break
            index += 1
            if args.continuous or index <= args.count:
                message("请拔下上一块设备")
                if not args.yes:
                    input("拔下后按回车：")
                try:
                    wait_for_device_removal(args.device_timeout)
                except FlashError as error:
                    warning(str(error))
                    failures += 1
                    break
    except KeyboardInterrupt:
        print()
        warning("操作员终止了批量刷写")

    message("批次结束：成功 {} 块，失败 {} 块，日志 {}".format(successes, failures, log_path))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
