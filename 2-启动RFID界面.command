#!/bin/bash
# 真实模式启动（连接 RFID 读写器和 Arduino 前先看 Mac使用说明.md 里的串口名说明）
# 如果依赖没装好（没有 .venv 或缺 pyserial），本脚本会自动先安装，不再静默失败。
cd "$(dirname "$0")" || exit 1

ensure_env() {
  if [ ! -x ".venv/bin/python" ]; then
    echo "首次运行：正在创建 Python 虚拟环境 .venv ..."
    if ! command -v python3 >/dev/null 2>&1; then
      echo "❌ 没有找到 python3，请先从 https://www.python.org/downloads/macos/ 安装 Python 3。"
      return 1
    fi
    if ! python3 -c "import tkinter" >/dev/null 2>&1; then
      echo "❌ 当前 Python 缺少 tkinter。Homebrew 的 Python 请先运行：brew install python-tk"
      echo "   或改用 python.org 官方安装包（自带 Tk）。"
      return 1
    fi
    python3 -m venv .venv || return 1
  fi
  if ! .venv/bin/python -c "import serial" >/dev/null 2>&1; then
    echo "正在安装 pyserial ..."
    .venv/bin/python -m pip install -q --upgrade pip
    .venv/bin/python -m pip install -r requirements.txt || return 1
  fi
  return 0
}

if ! ensure_env; then
  echo
  echo "环境准备失败，按回车关闭窗口。"
  read -r _
  exit 1
fi

.venv/bin/python AAA_GUI.py
STATUS=$?
if [ $STATUS -ne 0 ]; then
  echo
  echo "程序退出（状态码 $STATUS）。按回车关闭窗口。"
  read -r _
fi
