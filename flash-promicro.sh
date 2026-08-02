#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CACHE_DIR="${MESHTASTIC_FLASH_CACHE_DIR:-${SCRIPT_DIR}/.cache}"
VENV_DIR="${CACHE_DIR}/venv"
BOOTSTRAP_PYTHON="${MESHTASTIC_FLASH_PYTHON:-python3}"
REQUIREMENTS_FILE="${SCRIPT_DIR}/requirements.txt"

if [[ ! -f "${REQUIREMENTS_FILE}" ]]; then
  printf '缺少依赖清单：%s，喵~\n' "${REQUIREMENTS_FILE}" >&2
  exit 2
fi

REQUIREMENTS_HASH="$("${BOOTSTRAP_PYTHON}" -c 'import hashlib, pathlib, sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest()[:16])' "${REQUIREMENTS_FILE}")"
STAMP_FILE="${VENV_DIR}/.dependencies-${REQUIREMENTS_HASH}"

mkdir -p "${CACHE_DIR}"

if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
  printf '首次运行，正在创建隔离的 Python 环境，喵~\n'
  "${BOOTSTRAP_PYTHON}" -m venv "${VENV_DIR}"
fi

if [[ ! -f "${STAMP_FILE}" ]]; then
  printf '正在安装串口 DFU 依赖，喵~\n'
  "${VENV_DIR}/bin/python" -m pip install \
    --disable-pip-version-check \
    --quiet \
    --requirement "${REQUIREMENTS_FILE}"
  touch "${STAMP_FILE}"
fi

exec "${VENV_DIR}/bin/python" "${SCRIPT_DIR}/promicro_flasher.py" \
  --cache-dir "${CACHE_DIR}" \
  "$@"
