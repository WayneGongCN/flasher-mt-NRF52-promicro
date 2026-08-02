# flasher-mt-NRF52-promicro

[![CI](https://github.com/WayneGongCN/flasher-mt-NRF52-promicro/actions/workflows/ci.yml/badge.svg)](https://github.com/WayneGongCN/flasher-mt-NRF52-promicro/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

从本地 [Meshtastic firmware](https://github.com/meshtastic/firmware) 源码构建固件，并为 Nologo/nice!nano 兼容的 ProMicro nRF52840 批量执行 Factory Erase、Nordic 串口 DFU 写入与启动验收。

项目不会下载预编译的 Meshtastic 发布包；主固件、元数据和 Factory Erase UF2 均来自本地源码工作区。

## 功能

- 使用 PlatformIO 构建 `nrf52_promicro_diy_tcxo`。
- 校验 UF2、Nordic DFU ZIP、Meshtastic `.mt.json` 和 SoftDevice `0xB6` 要求。
- 自动识别 VID `239A` 的 ProMicro/nice!nano 设备，并跨重启跟踪芯片序列号。
- 优先通过 `NICENANO` UF2 卷执行 Factory Erase，未挂载时自动回退串口 DFU。
- 主固件始终使用经过实机验证的 Nordic 串口 DFU 通道写入。
- macOS 下支持裸板没有应用串口时通过 USB 设备树验收。
- 支持固定数量、持续批量、失败继续、失败即停和 CSV 追溯日志。
- 可选检查 LoRa 芯片初始化结果。

## 安全提示

Factory Erase 和刷机会覆盖设备现有固件、配置、密钥与日志。默认交互模式会在写入前要求确认；`--yes` 会跳过确认，仅应在明确控制设备和批次时使用。

焊接 LoRa 模块后，请先连接匹配频段的天线再通电或发射。

## 运行要求

- macOS 或 Linux。
- Python 3.9 或更高版本，并支持 `python3 -m venv`。
- PlatformIO Core 6.x。
- 本地 Meshtastic firmware 源码。
- 支持 Adafruit Nordic 串口 DFU 的 ProMicro nRF52840。
- 可传输数据的 USB 线。

## 快速开始

克隆本项目和 Meshtastic 源码：

```bash
git clone https://github.com/WayneGongCN/flasher-mt-NRF52-promicro.git
git clone https://github.com/meshtastic/firmware.git meshtastic-firmware
cd flasher-mt-NRF52-promicro
```

刷写一块设备：

```bash
./flash-promicro.sh --source-dir ../meshtastic-firmware
```

启动脚本会在 `.cache/venv` 创建隔离 Python 环境，并安装固定版本的串口 DFU 依赖。

如果 Meshtastic 仓库位于本项目附近的常见开发目录，脚本会尝试自动发现；生产使用仍建议明确设置路径：

```bash
export MESHTASTIC_SOURCE_DIR=/path/to/meshtastic-firmware
./flash-promicro.sh
```

传入包含 `firmware/` 子目录的 Meshtastic 聚合目录也受支持。

## 常用命令

仅构建与校验，不连接设备：

```bash
./flash-promicro.sh --source-dir /path/to/firmware --build-only
```

批量刷写 20 块：

```bash
./flash-promicro.sh --source-dir /path/to/firmware --count 20
```

无人值守等待式批量刷写：

```bash
./flash-promicro.sh --source-dir /path/to/firmware --count 20 --yes
```

持续刷写直到按 `Ctrl-C`：

```bash
./flash-promicro.sh --source-dir /path/to/firmware --continuous --yes
```

仅升级主固件，不清理 LittleFS：

```bash
./flash-promicro.sh --source-dir /path/to/firmware --skip-erase
```

将 LoRa 初始化纳入通过条件：

```bash
./flash-promicro.sh --source-dir /path/to/firmware --require-radio
```

查看全部参数：

```bash
./flash-promicro.sh --help
```

## 源码与 PlatformIO 自动发现

Meshtastic 源码按以下顺序解析：

1. `--source-dir`；
2. `MESHTASTIC_SOURCE_DIR`；
3. 与常见 GitHub 目录布局相邻的 `meshtastic`；
4. 当前目录下的 `meshtastic`；
5. `~/projects/github/meshtastic`。

`pio` 按以下顺序解析：

1. `--pio-bin`；
2. `MESHTASTIC_PIO`；
3. `PATH`；
4. `~/.platformio/penv/bin/pio`。

## 自动化流程

每个批次先执行一次本地构建，然后对每块设备执行刷写：

1. 解析 firmware 仓库，记录 Git 提交；工作区有未提交修改时追加 `-dirty`。
2. 执行 `pio run -e nrf52_promicro_diy_tcxo -t mtjson`。
3. 校验本地 UF2、DFU ZIP、`.mt.json` 和 SoftDevice 要求。
4. 识别并确认唯一目标设备。
5. 通过 1200-baud 进入 `nice!nano` 引导模式。
6. 使用本地 Factory Erase UF2，或自动回退到串口 DFU 擦除包。
7. 通过 Nordic 串口 DFU 写入本地构建的主固件。
8. 按同一序列号确认 Meshtastic 应用重新枚举。
9. 将源码修订、设备序列号和结果写入 CSV。

## 缓存与日志

默认缓存目录为项目内的 `.cache/`：

- `venv/`：隔离 Python 环境；
- `factory-erase/`：由本地 UF2 生成的串口 DFU 擦除包；
- `flashing-log-local.csv`：UTF-8 BOM 格式的批量日志。

可通过环境变量或参数调整：

```bash
MESHTASTIC_FLASH_CACHE_DIR=/path/to/cache ./flash-promicro.sh
./flash-promicro.sh --cache-dir /path/to/cache --log-file /path/to/result.csv
```

PlatformIO 构建产物保留在 Meshtastic 仓库的 `.pio/build/<target>/`。

## 故障处理

- `等待 ProMicro 串口超时`：确认数据线可传输，重新插拔，或快速双击 Reset。
- `等待设备进入引导模式超时`：快速双击 Reset，使设备显示为 `nice!nano`。
- 已刷 Meshtastic 的未焊接裸板可能没有应用串口：快速双击 Reset，使 `NICENANO` 卷或 DFU 串口出现。
- `检测到多块候选设备`：断开其他 nRF52840，或诊断时使用 `--port`。
- `未检测到受支持的 LoRa 射频芯片`：检查模块焊接、天线和目标引脚定义。
- `本地构建缺少产物`：查看 PlatformIO 输出中的首个错误，并确认目标存在。
- `固件文件校验失败`：清理对应 `.pio/build/<target>` 后重新构建。

## 已验证环境

- macOS，ProMicro compatible nRF52840，VID:PID `239A:00B3`。
- nice!nano Bootloader 0.6.0，S140 6.1.1。
- `nrf52_promicro_diy_tcxo` 本地源码构建。
- UF2 Factory Erase 与串口 DFU Factory Erase 回退路径。
- 裸板无 LoRa、应用无串口时的 macOS USB 设备树验收。

## 开发

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
bash -n flash-promicro.sh
.venv/bin/python -m py_compile promicro_flasher.py
```

提交变更前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。版本变化记录在 [CHANGELOG.md](CHANGELOG.md)。安全问题请遵循 [SECURITY.md](SECURITY.md)，不要公开披露尚未修复的漏洞。

## 许可证与声明

本项目使用 [MIT License](LICENSE)。

Meshtastic、PlatformIO、Adafruit Nordic DFU 及其商标和源码分别遵循各自项目的许可证。本项目与 Meshtastic 官方项目不存在隶属关系。
