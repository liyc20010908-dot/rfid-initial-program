#!/bin/bash
# 第一次使用时双击运行：创建独立的 Python 环境并安装 pyserial
cd "$(dirname "$0")" || exit 1

echo "=== RFID 温度喷洒控制界面 —— 安装依赖（Mac）==="
echo

if ! command -v python3 >/dev/null 2>&1; then
  echo "❌ 没有找到 python3。"
  echo "请先从 https://www.python.org/downloads/macos/ 安装 Python 3（自带界面库 Tk）。"
  echo "按回车关闭窗口。"
  read -r _
  exit 1
fi

echo "Python 版本：$(python3 --version)"

if ! python3 -c "import tkinter" >/dev/null 2>&1; then
  echo "⚠️ 当前 Python 缺少 tkinter（界面库）。"
  echo "如果你用的是 Homebrew 的 Python，请先在终端运行：brew install python-tk"
  echo "或者改用 python.org 官方安装包（自带 Tk），装好后重新双击本脚本。"
  echo "按回车关闭窗口。"
  read -r _
  exit 1
fi

echo "正在创建虚拟环境 .venv ..."
python3 -m venv .venv || { echo "❌ 虚拟环境创建失败"; read -r _; exit 1; }

echo "正在安装 pyserial ..."
.venv/bin/python -m pip install --upgrade pip >/dev/null 2>&1
.venv/bin/python -m pip install -r requirements.txt

echo
echo "✅ 安装完成。接下来可以双击「3-演示模式.command」先试界面，"
echo "   或接好硬件后双击「2-启动RFID界面.command」。"
echo "按回车关闭窗口。"
read -r _
