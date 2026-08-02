# 贡献指南

感谢参与改进本项目。

## 开发流程

1. Fork 仓库并从 `main` 创建功能分支。
2. 保持修改聚焦，避免把本地固件产物、虚拟环境或设备日志提交进仓库。
3. 为行为变化增加或更新测试。
4. 在提交前运行本地检查。
5. 提交 Pull Request，并说明使用的硬件、引导程序、Meshtastic 目标和验证结果。

## 本地检查

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/ruff check promicro_flasher.py tests
.venv/bin/python -m unittest discover -s tests -v
bash -n flash-promicro.sh
.venv/bin/python -m py_compile promicro_flasher.py
```

## 硬件测试

刷写会覆盖设备数据。Pull Request 不要求贡献者必须拥有硬件，但凡声称完成实机验证，都应提供以下信息：

- 板型与 VID:PID；
- Bootloader 与 SoftDevice 版本；
- PlatformIO 目标和 Meshtastic 修订；
- Factory Erase 使用 UF2 还是串口 DFU；
- 主固件写入和应用重新枚举结果。

请勿提交真实设备密钥、频道配置或含私人信息的完整日志。

## 代码约定

- 用户提示、文档和提交消息使用中文。
- 新增 Python 函数应有简短 docstring。
- 保持 Python 3.9 兼容。
- 不要绕过设备覆盖确认；新增破坏性选项必须默认要求显式确认。
