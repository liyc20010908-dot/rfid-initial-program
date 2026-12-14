#!/bin/bash
# 演示模式启动：不连接任何串口和继电器，用模拟温度数据验证界面（不需要 pyserial）
cd "$(dirname "$0")" || exit 1

if [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
else
  PY="python3"
fi

"$PY" AAA_GUI.py --demo
STATUS=$?
if [ $STATUS -ne 0 ]; then
  echo
  echo "程序退出（状态码 $STATUS）。按回车关闭窗口。"
  read -r _
fi
