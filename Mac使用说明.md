# Mac 使用说明 —— RFID 多标签温度喷洒控制界面

## 先说结论

程序代码本身不用改：`AAA_GUI.py` + `aaa_core.py` 用的是 Python 标准界面库
tkinter 加唯一的第三方库 pyserial，两者在 Windows / Mac / Linux 上都能跑。
Windows 的 `.bat` 文件只是"双击启动"的壳，Mac 上换成 `.command` 即可，
本文件夹里已经配好。Muse 已在 Linux 上实测演示模式完整通过
（界面打开、3 枚模拟标签温度实时刷新、曲线与表格正常）。

## 使用步骤

1. 把整个 `RFID-Mac` 文件夹拷到 Mac 上（任意位置，例如桌面）。
2. 双击 **「1-安装依赖.command」**（只需第一次）。
   - 如果 macOS 拦住说"来自身份不明的开发者"：**右键点文件 → 打开 → 再点"打开"**，
     之后就能正常双击了。
   - 它会在文件夹里建一个 `.venv` 虚拟环境并安装 pyserial，不污染系统 Python。
   - 前提：Mac 上装有 Python 3。没有的话去 python.org 下载 macOS 安装包
     （官方包自带界面库 Tk，最省事）。Homebrew 的 Python 需要另装
     `brew install python-tk`，脚本检测到缺 Tk 时会提示。
3. 先双击 **「3-演示模式.command」**，点 Start Program，
   确认表格里 3 枚标签的温度在动、界面无报错 —— 这一步不需要任何硬件。
4. 接真实硬件时双击 **「2-启动RFID界面.command」**，但先看下一节改串口名。

## 与 Windows 唯一的真区别：串口名

Mac 上没有 COM3 / COM4。插上读写器和 Arduino 后，打开"终端"运行：

```
ls /dev/cu.*
```

对照新出现的设备名填进界面的 **RFID Port** 和 **Arduino Port** 两个输入框，常见对应：

| 设备 | Windows | Mac 上通常是 |
|---|---|---|
| RFID 读写器（USB 转串口） | COM3 | `/dev/cu.usbserial-XXXX` |
| Arduino Uno 原版 | COM4 | `/dev/cu.usbmodemXXXX` |
| Arduino 克隆板（CH340 芯片） | COM4 | `/dev/cu.wchusbserialXXXX` |

区分哪个是哪个的办法：先只插一个设备跑一次 `ls /dev/cu.*` 记下名字，再插第二个。
新版 macOS 对 CH340 / CP210x / FTDI 多数免驱；如果插上后 `ls` 里没有任何新设备，
多半是读写器的 USB 芯片需要单独装 Mac 驱动，届时把芯片型号发给 Muse 再查。

## 其他小差异（都不影响功能）

- 界面里指定的 Windows 字体（微软雅黑、Segoe UI、Consolas）在 Mac 上不存在，
  系统会自动换成默认字体，外观略有不同，功能无差别。
- 以后在 Windows 上改了代码，只需把新的 `AAA_GUI.py` / `aaa_core.py`
  覆盖进这个文件夹，`.command` 启动脚本不用动，两边代码保持同一份。

## 安全（沿用原 README 的提醒）

第一次真实测试务必断开水泵，只看继电器指示灯是否按预期开/关，
确认后再接水泵。演示模式不碰任何硬件，可以随便试。
