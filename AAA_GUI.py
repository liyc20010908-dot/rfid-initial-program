"""RFID multi-tag temperature and sprinkler control interface.

Run this file to open the GUI. The TAKAYA/Magnus-S3 protocol implementation
is kept in aaa_core.py, copied from the user's original AAA.py.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import math
import queue
import random
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable


def _auto_detect_ports() -> tuple[str, str]:
    """Prefill serial-port fields with detected devices on macOS/Linux.

    Windows keeps the original COM3/COM4 defaults. On other systems there
    are no COM ports, so use pyserial's port list instead (skipping
    Bluetooth/debug entries). If nothing is detected, leave the fields
    blank so the user fills in the /dev/cu.* name manually.
    """
    import platform

    if platform.system() == "Windows":
        return "COM3", "COM4"
    try:
        from serial.tools import list_ports

        devices = [
            port.device
            for port in list_ports.comports()
            if "usb" in port.device.lower() or "acm" in port.device.lower()
        ]
    except Exception:
        devices = []
    rfid = devices[0] if devices else ""
    arduino = devices[1] if len(devices) > 1 else rfid
    return rfid, arduino


DEFAULT_RFID_COM, DEFAULT_ARDUINO_COM = _auto_detect_ports()
DEFAULT_TARGET_EPC = "E282403D000218DB0476532B"
DEFAULT_DROP_C = 0.5
GUI_POLL_MS = 75
SIMULATION_INTERVAL_SECONDS = 0.25


def parse_drop_threshold(text: str) -> float:
    """Parse and validate the temperature-drop threshold entered in the UI."""
    try:
        value = float(text.strip())
    except (TypeError, ValueError) as exc:
        raise ValueError("Temperature drop must be a number.") from exc
    if not math.isfinite(value):
        raise ValueError("Temperature drop must be a finite number.")
    if not 0.1 <= value <= 50.0:
        raise ValueError("Temperature drop must be between 0.1 and 50.0 °C.")
    return round(value, 2)


def normalize_epc(text: str) -> str:
    """Normalize an EPC for comparisons and display."""
    return "".join(text.split()).upper()


def format_elapsed(seconds: float) -> str:
    """Format chart elapsed time without using wall-clock time."""
    seconds = max(0, int(round(seconds)))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


@dataclass
class StopMarker:
    elapsed: float
    temperature: float
    label: str = "Automatic stop"


@dataclass
class SprayHistory:
    """Temperature samples belonging to one spray cycle."""

    control_epc: str | None = None
    baseline: float | None = None
    drop_threshold: float | None = None
    target_temperature: float | None = None
    samples: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    active: bool = False
    end_elapsed: float | None = None
    end_kind: str | None = None
    automatic_stop: StopMarker | None = None

    def start(self, control_epc: str, baseline: float, drop_threshold: float) -> None:
        self.control_epc = normalize_epc(control_epc)
        self.baseline = baseline
        self.drop_threshold = drop_threshold
        self.target_temperature = baseline - drop_threshold
        self.samples.clear()
        self.active = True
        self.end_elapsed = None
        self.end_kind = None
        self.automatic_stop = None

    def add_batch(self, elapsed: float, temperatures: dict[str, float]) -> None:
        if not self.active:
            return
        elapsed = max(0.0, elapsed)
        for epc, temperature in temperatures.items():
            normalized_epc = normalize_epc(epc)
            self.samples.setdefault(normalized_epc, []).append((elapsed, temperature))

    def update_threshold(self, drop_threshold: float) -> None:
        self.drop_threshold = drop_threshold
        if self.baseline is not None:
            self.target_temperature = self.baseline - drop_threshold

    def finish(
        self,
        elapsed: float,
        kind: str,
        temperature: float | None = None,
    ) -> None:
        if self.control_epc and temperature is not None:
            points = self.samples.setdefault(self.control_epc, [])
            if not points or abs(points[-1][0] - elapsed) > 1e-6:
                points.append((max(0.0, elapsed), temperature))
        self.active = False
        self.end_elapsed = max(0.0, elapsed)
        self.end_kind = kind
        if kind == "automatic" and temperature is not None:
            self.automatic_stop = StopMarker(
                elapsed=max(0.0, elapsed),
                temperature=temperature,
            )

    @property
    def has_started(self) -> bool:
        return self.baseline is not None and self.control_epc is not None

    @property
    def latest_elapsed(self) -> float:
        values = [points[-1][0] for points in self.samples.values() if points]
        return max(values, default=0.0)


class MultiTagTemperatureChart(ttk.Frame):
    """Canvas-based multi-tag chart with no matplotlib dependency."""

    COLORS = (
        "#1ABC9C",
        "#4EA5D9",
        "#F4B942",
        "#C77DFF",
        "#FF7F50",
        "#7BD389",
        "#EF5DA8",
        "#A3A948",
        "#5BC0EB",
        "#E55934",
    )

    def __init__(self, master: tk.Misc) -> None:
        super().__init__(master)
        self.history = SprayHistory()
        self.canvas = tk.Canvas(
            self,
            background="#101820",
            highlightthickness=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _event: self.redraw())

    def start_session(
        self,
        control_epc: str,
        baseline: float,
        drop_threshold: float,
    ) -> None:
        self.history.start(control_epc, baseline, drop_threshold)
        self.redraw()

    def add_batch(self, elapsed: float, temperatures: dict[str, float]) -> None:
        self.history.add_batch(elapsed, temperatures)
        self.redraw()

    def update_threshold(self, drop_threshold: float) -> None:
        if self.history.has_started:
            self.history.update_threshold(drop_threshold)
            self.redraw()

    def finish_session(
        self,
        elapsed: float,
        kind: str,
        temperature: float | None = None,
    ) -> None:
        if self.history.has_started:
            self.history.finish(elapsed, kind, temperature)
            self.redraw()

    def _series_color(self, epc: str, index: int) -> str:
        if epc == self.history.control_epc:
            return "#FF5C5C"
        return self.COLORS[index % len(self.COLORS)]

    @staticmethod
    def _short_epc(epc: str) -> str:
        if len(epc) <= 12:
            return epc
        return f"{epc[:5]}...{epc[-5:]}"

    def redraw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 360)
        height = max(canvas.winfo_height(), 260)
        left, right, top, bottom = 68, 24, 54, 52
        plot_width = max(1, width - left - right)
        plot_height = max(1, height - top - bottom)

        canvas.create_text(
            14,
            12,
            text="Spray Cycle: Time-Temperature Chart",
            fill="#E8F0F5",
            anchor="nw",
            font=("Microsoft YaHei UI", 12, "bold"),
        )

        all_points = [
            point
            for points in self.history.samples.values()
            for point in points
        ]
        if not self.history.has_started:
            canvas.create_text(
                width / 2,
                height / 2,
                text="Start the sprinkler to record a spray-cycle chart",
                fill="#8295A3",
                font=("Microsoft YaHei UI", 13),
            )
            return
        if not all_points:
            canvas.create_text(
                width / 2,
                height / 2,
                text="Sprinkler is ON. Waiting for tag temperature data...",
                fill="#8295A3",
                font=("Microsoft YaHei UI", 13),
            )
            return

        values = [temperature for _, temperature in all_points]
        if self.history.baseline is not None:
            values.append(self.history.baseline)
        if self.history.target_temperature is not None:
            values.append(self.history.target_temperature)
        minimum = min(values)
        maximum = max(values)
        span = max(maximum - minimum, 0.8)
        minimum -= max(span * 0.12, 0.25)
        maximum += max(span * 0.12, 0.25)

        x_end = self.history.end_elapsed
        if x_end is None:
            x_end = self.history.latest_elapsed
        x_end = max(x_end, 1.0)

        def x_position(elapsed: float) -> float:
            return left + min(max(elapsed / x_end, 0.0), 1.0) * plot_width

        def y_position(temperature: float) -> float:
            ratio = (maximum - temperature) / (maximum - minimum)
            return top + min(max(ratio, 0.0), 1.0) * plot_height

        for index in range(6):
            ratio = index / 5
            y = top + ratio * plot_height
            value = maximum - ratio * (maximum - minimum)
            canvas.create_line(left, y, width - right, y, fill="#263845")
            canvas.create_text(
                left - 9,
                y,
                text=f"{value:.1f}",
                fill="#9DB0BD",
                anchor="e",
                font=("Segoe UI", 9),
            )

        for index in range(6):
            ratio = index / 5
            x = left + ratio * plot_width
            elapsed = ratio * x_end
            canvas.create_line(x, top, x, height - bottom, fill="#1C2C37")
            canvas.create_text(
                x,
                height - bottom + 12,
                text=format_elapsed(elapsed),
                fill="#9DB0BD",
                anchor="n",
                font=("Segoe UI", 9),
            )

        canvas.create_line(left, top, left, height - bottom, fill="#71838E")
        canvas.create_line(
            left,
            height - bottom,
            width - right,
            height - bottom,
            fill="#71838E",
        )
        canvas.create_text(
            18,
            top + plot_height / 2,
            text="Temperature (°C)",
            fill="#C4D1D9",
            angle=90,
        )
        canvas.create_text(
            left + plot_width / 2,
            height - 8,
            text="Time Since Spray Started",
            fill="#C4D1D9",
        )

        if self.history.baseline is not None:
            y = y_position(self.history.baseline)
            canvas.create_line(
                left,
                y,
                width - right,
                y,
                fill="#F4B942",
                dash=(6, 4),
            )
            canvas.create_text(
                width - right - 4,
                y - 4,
                text=f"Baseline {self.history.baseline:.2f} °C",
                fill="#F4B942",
                anchor="se",
            )

        if self.history.target_temperature is not None:
            y = y_position(self.history.target_temperature)
            canvas.create_line(
                left,
                y,
                width - right,
                y,
                fill="#FF8A8A",
                dash=(3, 3),
            )
            canvas.create_text(
                width - right - 4,
                y + 4,
                text=(
                    "Automatic-stop temperature "
                    f"{self.history.target_temperature:.2f} °C"
                ),
                fill="#FF9E9E",
                anchor="ne",
            )

        epcs = sorted(
            self.history.samples,
            key=lambda epc: (epc != self.history.control_epc, epc),
        )
        legend_x = left
        legend_y = 34
        for index, epc in enumerate(epcs):
            color = self._series_color(epc, index)
            points = self.history.samples[epc]
            if not points:
                continue
            max_draw_points = max(int(plot_width * 2), 300)
            step = max(1, math.ceil(len(points) / max_draw_points))
            sampled_points = points[::step]
            if sampled_points[-1] != points[-1]:
                sampled_points.append(points[-1])
            coordinates: list[float] = []
            for elapsed, temperature in sampled_points:
                coordinates.extend((x_position(elapsed), y_position(temperature)))
            if len(coordinates) >= 4:
                canvas.create_line(
                    *coordinates,
                    fill=color,
                    width=3 if epc == self.history.control_epc else 2,
                    smooth=False,
                )
            elif coordinates:
                x, y = coordinates
                canvas.create_oval(
                    x - 3,
                    y - 3,
                    x + 3,
                    y + 3,
                    fill=color,
                    outline="",
                )

            if index < 7:
                canvas.create_line(
                    legend_x,
                    legend_y,
                    legend_x + 18,
                    legend_y,
                    fill=color,
                    width=3,
                )
                suffix = " (Control)" if epc == self.history.control_epc else ""
                legend_text = self._short_epc(epc) + suffix
                canvas.create_text(
                    legend_x + 23,
                    legend_y,
                    text=legend_text,
                    fill="#D7E2E8",
                    anchor="w",
                    font=("Segoe UI", 8),
                )
                legend_x += 145
                if legend_x > width - 150:
                    legend_x = left
                    legend_y += 16

        if len(epcs) > 7:
            canvas.create_text(
                width - right,
                14,
                text=f"{len(epcs) - 7} more tag(s)",
                fill="#9DB0BD",
                anchor="ne",
            )

        marker = self.history.automatic_stop
        if marker is not None:
            x = x_position(marker.elapsed)
            y = y_position(marker.temperature)
            canvas.create_line(
                x,
                top,
                x,
                height - bottom,
                fill="#FF5252",
                dash=(5, 3),
                width=2,
            )
            canvas.create_oval(
                x - 5,
                y - 5,
                x + 5,
                y + 5,
                fill="#FF3333",
                outline="#FFFFFF",
                width=1,
            )
            anchor = "se" if x > left + plot_width * 0.72 else "sw"
            label_x = x - 7 if anchor == "se" else x + 7
            canvas.create_text(
                label_x,
                y - 8,
                text=f"Automatic stop\n{marker.temperature:.2f} °C",
                fill="#FFFFFF",
                anchor=anchor,
                font=("Segoe UI", 10, "bold"),
            )


@dataclass(frozen=True)
class WorkerConfig:
    rfid_com: str
    arduino_com: str
    target_epc: str
    drop_threshold: float
    simulation: bool = False

    def validate(self) -> None:
        if not self.target_epc:
            raise ValueError("A control-tag EPC is required.")
        if not self.simulation:
            if not self.rfid_com or not self.arduino_com:
                raise ValueError("RFID and Arduino serial ports are required.")
            if self.rfid_com.upper() == self.arduino_com.upper():
                raise ValueError(
                    "RFID and Arduino cannot use the same serial port."
                )
        parse_drop_threshold(str(self.drop_threshold))


def load_hardware_core():
    """Import the original hardware code only when real mode is started."""
    try:
        import aaa_core as core
    except ModuleNotFoundError as exc:
        if exc.name == "serial":
            raise RuntimeError(
                "pyserial is not installed for the current Python. "
                "On Mac, run 1-安装依赖.command in this folder first "
                "(on Windows, Install_Dependencies.bat), then start "
                "Hardware Mode again."
            ) from exc
        raise
    return core


class ControllerWorker(threading.Thread):
    """Own all serial I/O and report state changes through a queue."""

    def __init__(
        self,
        config: WorkerConfig,
        events: queue.Queue[dict],
    ) -> None:
        super().__init__(name="rfid-controller", daemon=True)
        self.config = config
        self.events = events
        self.commands: queue.Queue[dict] = queue.Queue()
        self.stop_requested = threading.Event()
        self.drop_threshold = config.drop_threshold
        self.relay_is_on = False
        self.baseline_temperature: float | None = None
        self.spray_start_monotonic: float | None = None
        self.latest_target_temperature: float | None = None
        self.latest_target_time: float | None = None
        self.latest_readings: dict[str, dict] = {}

    def emit(self, event_type: str, **payload) -> None:
        payload["type"] = event_type
        self.events.put(payload)

    def request_relay(self, turn_on: bool) -> None:
        self.commands.put({"action": "relay", "turn_on": turn_on})

    def request_threshold(self, value: float) -> None:
        self.commands.put({"action": "threshold", "value": value})

    def stop(self) -> None:
        self.stop_requested.set()
        self.commands.put({"action": "stop"})

    def run(self) -> None:
        try:
            if self.config.simulation:
                self._run_simulation()
            else:
                self._run_hardware()
        except Exception as exc:
            self.emit("fatal_error", message=f"{type(exc).__name__}: {exc}")
        finally:
            self.emit("worker_stopped")

    def _start_spray(
        self,
        now: float,
        send_on: Callable[[], None],
        max_temperature_age: float,
    ) -> None:
        if self.relay_is_on:
            self.emit("relay_state", is_on=True)
            return
        if (
            self.latest_target_temperature is None
            or self.latest_target_time is None
            or now - self.latest_target_time > max_temperature_age
        ):
            self.emit(
                "command_rejected",
                message=(
                    "No recent valid temperature is available from the "
                    "control tag. The sprinkler cannot be started."
                ),
            )
            return
        send_on()
        self.baseline_temperature = self.latest_target_temperature
        self.spray_start_monotonic = now
        self.relay_is_on = True
        target_temperature = self.baseline_temperature - self.drop_threshold
        self.emit("relay_state", is_on=True)
        self.emit(
            "spray_started",
            control_epc=self.config.target_epc,
            baseline=self.baseline_temperature,
            drop_threshold=self.drop_threshold,
            target_temperature=target_temperature,
            initial_temperatures={
                epc: reading["temperature"]
                for epc, reading in self.latest_readings.items()
            },
        )
        self.emit(
            "log",
            message=(
                f"Sprinkler ON; baseline {self.baseline_temperature:.2f} °C, "
                f"automatic-stop temperature {target_temperature:.2f} °C."
            ),
        )

    def _finish_spray(
        self,
        now: float,
        send_off: Callable[[], None],
        kind: str,
        reason: str,
        stop_temperature: float | None = None,
        elapsed: float | None = None,
    ) -> None:
        if not self.relay_is_on:
            self.emit("relay_state", is_on=False)
            return
        send_off()
        if elapsed is None:
            elapsed = (
                now - self.spray_start_monotonic
                if self.spray_start_monotonic is not None
                else 0.0
            )
        elapsed = max(0.0, elapsed)
        baseline = self.baseline_temperature
        drop = (
            baseline - stop_temperature
            if baseline is not None and stop_temperature is not None
            else None
        )
        self.relay_is_on = False
        self.emit("relay_state", is_on=False)
        if kind == "automatic":
            self.emit(
                "automatic_stop",
                elapsed=elapsed,
                temperature=stop_temperature,
                baseline=baseline,
                drop=drop,
                threshold=self.drop_threshold,
                reason=reason,
            )
        else:
            self.emit(
                "spray_stopped",
                elapsed=elapsed,
                temperature=stop_temperature,
                kind=kind,
                reason=reason,
            )
        self.emit("log", message=reason)
        self.baseline_temperature = None
        self.spray_start_monotonic = None

    def _evaluate_temperature(
        self,
        current_temperature: float,
        sample_time: float,
        send_off: Callable[[], None],
    ) -> None:
        if not self.relay_is_on or self.baseline_temperature is None:
            return
        temperature_drop = self.baseline_temperature - current_temperature
        remaining = max(0.0, self.drop_threshold - temperature_drop)
        target_temperature = self.baseline_temperature - self.drop_threshold
        elapsed = (
            sample_time - self.spray_start_monotonic
            if self.spray_start_monotonic is not None
            else 0.0
        )
        self.emit(
            "control_status",
            baseline=self.baseline_temperature,
            current=current_temperature,
            drop=temperature_drop,
            remaining=remaining,
            threshold=self.drop_threshold,
            target_temperature=target_temperature,
        )
        if temperature_drop >= self.drop_threshold:
            self._finish_spray(
                now=sample_time,
                send_off=send_off,
                kind="automatic",
                reason=(
                    "Automatic stop: control tag temperature dropped by "
                    f"{temperature_drop:.2f} °C, reaching the "
                    f"{self.drop_threshold:.2f} °C threshold."
                ),
                stop_temperature=current_temperature,
                elapsed=elapsed,
            )

    def _handle_commands(
        self,
        now: float,
        send_on: Callable[[], None],
        send_off: Callable[[], None],
        max_temperature_age: float,
    ) -> None:
        while True:
            try:
                command = self.commands.get_nowait()
            except queue.Empty:
                return
            action = command.get("action")
            if action == "stop":
                self.stop_requested.set()
                return
            if action == "threshold":
                self.drop_threshold = parse_drop_threshold(str(command["value"]))
                target_temperature = (
                    self.baseline_temperature - self.drop_threshold
                    if self.baseline_temperature is not None
                    else None
                )
                self.emit(
                    "threshold_updated",
                    value=self.drop_threshold,
                    target_temperature=target_temperature,
                )
                self.emit(
                    "log",
                    message=(
                        "Temperature-drop threshold updated to "
                        f"{self.drop_threshold:.2f} °C."
                    ),
                )
                if (
                    self.relay_is_on
                    and self.latest_target_temperature is not None
                    and self.latest_target_time is not None
                ):
                    self._evaluate_temperature(
                        self.latest_target_temperature,
                        self.latest_target_time,
                        send_off,
                    )
            elif action == "relay":
                if command.get("turn_on"):
                    self._start_spray(now, send_on, max_temperature_age)
                else:
                    self._finish_spray(
                        now=now,
                        send_off=send_off,
                        kind="manual",
                        reason="Sprinkler stopped manually.",
                        stop_temperature=self.latest_target_temperature,
                    )

    def _emit_temperature_batch(
        self,
        readings: dict[str, dict],
        sample_time: float,
    ) -> None:
        self.latest_readings = {
            epc: dict(reading)
            for epc, reading in readings.items()
        }
        spray_elapsed = (
            sample_time - self.spray_start_monotonic
            if self.relay_is_on and self.spray_start_monotonic is not None
            else None
        )
        self.emit(
            "temperature_batch",
            readings=readings,
            sample_time=sample_time,
            clock=time.strftime("%H:%M:%S"),
            spray_elapsed=spray_elapsed,
        )

    def _run_simulation(self) -> None:
        randomizer = random.Random(20260803)
        epcs = (
            self.config.target_epc,
            "E282403D000218DB0476532C",
            "E282403D000218DB0476532D",
        )
        temperatures = {
            epcs[0]: 27.8,
            epcs[1]: 27.1,
            epcs[2]: 28.4,
        }
        send_on = lambda: None
        send_off = lambda: None
        self.emit("running", simulation=True)
        self.emit(
            "log",
            message=(
                "Demo Mode started; no serial ports or relay will be accessed."
            ),
        )
        try:
            while not self.stop_requested.is_set():
                now = time.monotonic()
                self._handle_commands(
                    now,
                    send_on,
                    send_off,
                    max_temperature_age=2.0,
                )
                if self.stop_requested.is_set():
                    break
                for index, epc in enumerate(epcs):
                    if self.relay_is_on:
                        cooling = (0.055, 0.032, 0.018)[index]
                    else:
                        cooling = -0.002
                    temperatures[epc] += randomizer.uniform(-0.012, 0.012) - cooling
                readings = {
                    epc: {
                        "temperature": round(temperature, 2),
                        "temp_code": 1800 + index * 11,
                        "rssi": 12 + index,
                    }
                    for index, (epc, temperature) in enumerate(temperatures.items())
                }
                target = readings[self.config.target_epc]["temperature"]
                self.latest_target_temperature = target
                self.latest_target_time = now
                self._emit_temperature_batch(readings, now)
                self._evaluate_temperature(target, now, send_off)
                self.stop_requested.wait(SIMULATION_INTERVAL_SECONDS)
        finally:
            if self.relay_is_on:
                self._finish_spray(
                    now=time.monotonic(),
                    send_off=send_off,
                    kind="program",
                    reason="Program stopped; sprinkler safely turned off.",
                    stop_temperature=self.latest_target_temperature,
                )

    def _run_hardware(self) -> None:
        core = load_hardware_core()
        rfid = None
        arduino = None
        calibration_database: dict = {}
        empty_cycle_count = 0
        last_calibration_refresh_time = 0.0

        try:
            self.emit(
                "log",
                message=f"Connecting to Arduino: {self.config.arduino_com}",
            )
            arduino = core.serial.Serial(
                port=self.config.arduino_com,
                baudrate=core.ARDUINO_BAUDRATE,
                timeout=0.2,
                write_timeout=1,
            )
            if self.stop_requested.wait(core.ARDUINO_BOOT_WAIT):
                return
            arduino.reset_input_buffer()
            arduino.reset_output_buffer()
            core.relay_off(arduino)

            self.emit(
                "log",
                message=f"Connecting to RFID reader: {self.config.rfid_com}",
            )
            rfid = core.serial.Serial(
                port=self.config.rfid_com,
                baudrate=core.RFID_BAUDRATE,
                timeout=0.1,
                write_timeout=1,
            )
            if self.stop_requested.wait(0.2):
                return
            rfid.reset_input_buffer()
            rfid.reset_output_buffer()

            if not core.initialize_reader(rfid):
                raise RuntimeError("RFID reader initialization failed.")

            self.emit(
                "log",
                message="Reading and caching tag calibration data...",
            )
            for attempt in range(1, core.CALIBRATION_STARTUP_ATTEMPTS + 1):
                result, count = core.acquire_calibrations(
                    rfid,
                    calibration_database,
                )
                last_calibration_refresh_time = time.monotonic()
                self.emit(
                    "log",
                    message=(
                        "Calibration read "
                        f"{attempt}/{core.CALIBRATION_STARTUP_ATTEMPTS}: "
                        f"{result.tag_response_count} response(s), "
                        f"{count} tag(s) cached."
                    ),
                )
                if self.config.target_epc in calibration_database:
                    break
                if self.stop_requested.is_set():
                    return

            if not core.configure_sensor_select(rfid):
                raise RuntimeError(
                    "Real-time temperature Sensor Select setup failed."
                )

            send_on = lambda: core.relay_on(arduino)
            send_off = lambda: core.relay_off(arduino)
            self.emit("running", simulation=False)
            self.emit(
                "log",
                message=(
                    f"Program running; control tag: {self.config.target_epc}."
                ),
            )

            while not self.stop_requested.is_set():
                now = time.monotonic()
                self._handle_commands(
                    now,
                    send_on,
                    send_off,
                    core.TARGET_TEMPERATURE_MAX_AGE_SECONDS,
                )
                if self.stop_requested.is_set():
                    break

                (
                    temperatures,
                    sensor_result,
                    sensor_parse_error_count,
                    missing_calibration_count,
                ) = core.acquire_temperatures(
                    rfid,
                    calibration_database,
                    configure_select=False,
                )
                sample_time = time.monotonic()
                readings = {
                    normalize_epc(epc): {
                        "temperature": temperature,
                        "temp_code": sensor.temp_code,
                        "rssi": sensor.on_chip_rssi,
                    }
                    for epc, (temperature, sensor) in temperatures.items()
                }

                if readings:
                    self._emit_temperature_batch(readings, sample_time)
                    target_result = readings.get(self.config.target_epc)
                    if target_result is not None:
                        current_temperature = target_result["temperature"]
                        self.latest_target_temperature = current_temperature
                        self.latest_target_time = sample_time
                        self._evaluate_temperature(
                            current_temperature,
                            sample_time,
                            send_off,
                        )
                elif sensor_result.tag_response_count > 0:
                    self.emit(
                        "log",
                        message=(
                            "Tag responses received but no valid temperatures "
                            "were calculated: "
                            f"{sensor_parse_error_count} parse/range error(s), "
                            f"{missing_calibration_count} missing calibration(s)."
                        ),
                    )

                if sensor_result.tag_response_count == 0:
                    empty_cycle_count += 1
                    if empty_cycle_count in (
                        core.REAPPLY_SENSOR_SELECT_AFTER_EMPTY_CYCLES,
                        core.REINITIALIZE_AFTER_EMPTY_CYCLES,
                    ):
                        self.emit(
                            "log",
                            message=(
                                "No tag response for "
                                f"{empty_cycle_count} consecutive cycle(s)."
                            ),
                        )
                else:
                    empty_cycle_count = 0

                now = time.monotonic()
                if (
                    missing_calibration_count > 0
                    and now - last_calibration_refresh_time
                    >= core.CALIBRATION_REFRESH_MIN_INTERVAL_SECONDS
                ):
                    result, count = core.acquire_calibrations(
                        rfid,
                        calibration_database,
                    )
                    last_calibration_refresh_time = now
                    self.emit(
                        "log",
                        message=(
                            "Calibration cache refreshed: "
                            f"{result.tag_response_count} response(s), "
                            f"{count} tag(s) cached."
                        ),
                    )
                    if not core.configure_sensor_select(rfid):
                        self.emit(
                            "log",
                            message=(
                                "Failed to restore Sensor Select after "
                                "refreshing calibration."
                            ),
                        )

                if (
                    empty_cycle_count
                    == core.REAPPLY_SENSOR_SELECT_AFTER_EMPTY_CYCLES
                ):
                    if not core.configure_sensor_select(rfid):
                        self.emit(
                            "log",
                            message="Failed to rewrite Sensor Select.",
                        )

                if empty_cycle_count >= core.REINITIALIZE_AFTER_EMPTY_CYCLES:
                    if self.relay_is_on:
                        self._finish_spray(
                            now=now,
                            send_off=send_off,
                            kind="safety",
                            reason=(
                                "The reader must be reinitialized; the "
                                "sprinkler was safely turned off first."
                            ),
                            stop_temperature=self.latest_target_temperature,
                        )
                    rfid.reset_input_buffer()
                    if not core.initialize_reader(rfid):
                        self.emit(
                            "log",
                            message="RFID automatic reinitialization failed.",
                        )
                        if self.stop_requested.wait(2.0):
                            break
                    elif not core.configure_sensor_select(rfid):
                        self.emit(
                            "log",
                            message=(
                                "Sensor Select setup failed after "
                                "reinitialization."
                            ),
                        )
                    empty_cycle_count = 0

                now = time.monotonic()
                if (
                    self.relay_is_on
                    and (
                        self.latest_target_time is None
                        or now - self.latest_target_time
                        >= core.CONTROL_TAG_LOSS_TIMEOUT_SECONDS
                    )
                ):
                    self._finish_spray(
                        now=now,
                        send_off=send_off,
                        kind="safety",
                        reason=(
                            "No valid temperature from the control tag for "
                            f"{core.CONTROL_TAG_LOSS_TIMEOUT_SECONDS:.1f} "
                            "seconds; sprinkler safely turned off."
                        ),
                        stop_temperature=self.latest_target_temperature,
                    )

                self._handle_commands(
                    time.monotonic(),
                    send_on,
                    send_off,
                    core.TARGET_TEMPERATURE_MAX_AGE_SECONDS,
                )
                self.stop_requested.wait(core.MEASUREMENT_INTERVAL)

        finally:
            if arduino is not None and arduino.is_open:
                if self.relay_is_on:
                    try:
                        self._finish_spray(
                            now=time.monotonic(),
                            send_off=lambda: core.relay_off(arduino),
                            kind="program",
                            reason="Program stopped; sprinkler safely turned off.",
                            stop_temperature=self.latest_target_temperature,
                        )
                    except Exception as exc:
                        self.emit(
                            "log",
                            message=(
                                "Failed to send relay OFF while stopping: "
                                f"{exc}"
                            ),
                        )
                else:
                    try:
                        core.relay_off(arduino)
                    except Exception as exc:
                        self.emit(
                            "log",
                            message=(
                                "Failed to send relay OFF before closing the "
                                f"serial port: {exc}"
                            ),
                        )
                arduino.close()
            if rfid is not None and rfid.is_open:
                rfid.close()


class Application:
    """Tkinter application. Only this class touches Tk widgets."""

    def __init__(self, root: tk.Tk, demo_by_default: bool = False) -> None:
        self.root = root
        self.root.title("RFID Multi-Tag Temperature Spray Control")
        self.root.geometry("1260x850")
        self.root.minsize(1040, 720)
        self.events: queue.Queue[dict] = queue.Queue()
        self.worker: ControllerWorker | None = None
        self.program_running = False
        self.target_ready = False
        self.relay_is_on = False
        self.relay_command_pending = False
        self.closing = False
        self.current_threshold = DEFAULT_DROP_C
        self.row_ids: dict[str, str] = {}
        self._build_style()
        self._build_ui(demo_by_default)
        self.root.after(GUI_POLL_MS, self._poll_events)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build_style(self) -> None:
        style = ttk.Style()
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Title.TLabel", font=("Microsoft YaHei UI", 18, "bold"))
        style.configure(
            "Threshold.TLabel",
            font=("Segoe UI", 28, "bold"),
            foreground="#B85C00",
        )
        style.configure("Metric.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure(
            "Run.TButton",
            font=("Microsoft YaHei UI", 11, "bold"),
            padding=(15, 9),
        )
        style.configure(
            "Relay.TButton",
            font=("Microsoft YaHei UI", 13, "bold"),
            padding=(15, 12),
        )
        style.configure("Control.Treeview", rowheight=28)
        style.configure(
            "Control.Treeview.Heading",
            font=("Microsoft YaHei UI", 9, "bold"),
        )

    def _build_ui(self, demo_by_default: bool) -> None:
        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x")
        ttk.Label(
            header,
            text="RFID Multi-Tag Temperature Spray Control",
            style="Title.TLabel",
        ).pack(side="left")
        self.status_var = tk.StringVar(value="Program not running")
        ttk.Label(
            header,
            textvariable=self.status_var,
            style="Metric.TLabel",
        ).pack(side="right")

        content = ttk.Panedwindow(outer, orient="horizontal")
        content.pack(fill="both", expand=True, pady=(10, 0))

        left = ttk.Frame(content, width=345)
        right = ttk.Frame(content)
        content.add(left, weight=0)
        content.add(right, weight=1)

        device_frame = ttk.LabelFrame(left, text="Devices and Program", padding=10)
        device_frame.pack(fill="x", padx=(0, 8))
        self.rfid_com_var = tk.StringVar(value=DEFAULT_RFID_COM)
        self.arduino_com_var = tk.StringVar(value=DEFAULT_ARDUINO_COM)
        self.epc_var = tk.StringVar(value=DEFAULT_TARGET_EPC)
        self.demo_var = tk.BooleanVar(value=demo_by_default)
        rows = (
            ("RFID Port", self.rfid_com_var),
            ("Arduino Port", self.arduino_com_var),
            ("Control Tag EPC", self.epc_var),
        )
        self.device_entries: list[ttk.Entry] = []
        for row, (label, variable) in enumerate(rows):
            ttk.Label(device_frame, text=label).grid(
                row=row,
                column=0,
                sticky="w",
                pady=3,
            )
            width = 29 if row == 2 else 14
            entry = ttk.Entry(
                device_frame,
                textvariable=variable,
                width=width,
            )
            entry.grid(row=row, column=1, sticky="ew", pady=3)
            self.device_entries.append(entry)
        self.demo_check = ttk.Checkbutton(
            device_frame,
            text="Demo Mode (no hardware access)",
            variable=self.demo_var,
        )
        self.demo_check.grid(
            row=3,
            column=0,
            columnspan=2,
            sticky="w",
            pady=(5, 3),
        )
        button_row = ttk.Frame(device_frame)
        button_row.grid(
            row=4,
            column=0,
            columnspan=2,
            sticky="ew",
            pady=(8, 0),
        )
        self.run_button = ttk.Button(
            button_row,
            text="Start Program",
            style="Run.TButton",
            command=self.start_program,
        )
        self.run_button.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.terminate_button = ttk.Button(
            button_row,
            text="Stop Program",
            style="Run.TButton",
            command=self.stop_program,
            state="disabled",
        )
        self.terminate_button.pack(side="left", fill="x", expand=True, padx=(4, 0))
        device_frame.columnconfigure(1, weight=1)

        threshold_frame = ttk.LabelFrame(
            left,
            text="Automatic Stop Threshold",
            padding=10,
        )
        threshold_frame.pack(fill="x", padx=(0, 8), pady=(10, 0))
        self.threshold_display_var = tk.StringVar(value=f"{DEFAULT_DROP_C:.2f} °C")
        ttk.Label(
            threshold_frame,
            text="Required Temperature Drop",
        ).pack(anchor="center")
        ttk.Label(
            threshold_frame,
            textvariable=self.threshold_display_var,
            style="Threshold.TLabel",
        ).pack(anchor="center", pady=(2, 8))
        threshold_row = ttk.Frame(threshold_frame)
        threshold_row.pack(fill="x")
        self.threshold_entry_var = tk.StringVar(value=f"{DEFAULT_DROP_C:.2f}")
        self.threshold_entry = ttk.Entry(
            threshold_row,
            textvariable=self.threshold_entry_var,
            width=10,
            justify="center",
        )
        self.threshold_entry.pack(side="left", fill="x", expand=True)
        self.threshold_entry.bind("<Return>", lambda _event: self.apply_threshold())
        ttk.Label(threshold_row, text=" °C").pack(side="left")
        ttk.Button(
            threshold_row,
            text="Apply",
            command=self.apply_threshold,
        ).pack(side="left", padx=(7, 0))
        ttk.Label(
            threshold_frame,
            text=(
                "Editable while running or spraying; "
                "press Enter or click Apply."
            ),
            foreground="#586A75",
            wraplength=310,
        ).pack(anchor="w", pady=(7, 0))

        relay_frame = ttk.LabelFrame(left, text="Sprinkler Relay", padding=10)
        relay_frame.pack(fill="x", padx=(0, 8), pady=(10, 0))
        self.relay_status_var = tk.StringVar(value="Relay: OFF")
        ttk.Label(
            relay_frame,
            textvariable=self.relay_status_var,
            style="Metric.TLabel",
        ).pack(anchor="center")
        self.relay_button = ttk.Button(
            relay_frame,
            text="Start Spraying",
            style="Relay.TButton",
            command=self.toggle_relay,
            state="disabled",
        )
        self.relay_button.pack(fill="x", pady=(8, 0))

        metrics_frame = ttk.LabelFrame(
            left,
            text="Control Tag Status",
            padding=10,
        )
        metrics_frame.pack(fill="x", padx=(0, 8), pady=(10, 0))
        self.current_temperature_var = tk.StringVar(value="--.-- °C")
        self.baseline_var = tk.StringVar(value="--.-- °C")
        self.current_drop_var = tk.StringVar(value="--.-- °C")
        self.remaining_var = tk.StringVar(value="--.-- °C")
        self.target_temperature_var = tk.StringVar(value="--.-- °C")
        metric_rows = (
            ("Current Temperature", self.current_temperature_var),
            ("Spray Baseline", self.baseline_var),
            ("Temperature Drop", self.current_drop_var),
            ("Remaining Drop", self.remaining_var),
            ("Automatic-Stop Temp.", self.target_temperature_var),
        )
        for row, (label, variable) in enumerate(metric_rows):
            ttk.Label(metrics_frame, text=label).grid(
                row=row,
                column=0,
                sticky="w",
                pady=3,
            )
            ttk.Label(
                metrics_frame,
                textvariable=variable,
                style="Metric.TLabel",
            ).grid(row=row, column=1, sticky="e", pady=3)
        metrics_frame.columnconfigure(1, weight=1)

        table_frame = ttk.LabelFrame(
            right,
            text="Real-Time Temperature for Each RFID Tag",
            padding=6,
        )
        table_frame.pack(fill="x")
        columns = ("epc", "role", "temperature", "time", "code", "rssi")
        self.tag_table = ttk.Treeview(
            table_frame,
            columns=columns,
            show="headings",
            height=6,
            style="Control.Treeview",
        )
        headings = (
            ("epc", "EPC", 300, "w"),
            ("role", "Role", 90, "center"),
            ("temperature", "Temperature (°C)", 110, "center"),
            ("time", "Updated", 90, "center"),
            ("code", "TempCode", 85, "center"),
            ("rssi", "OnChipRSSI", 95, "center"),
        )
        for column, title, width, anchor in headings:
            self.tag_table.heading(column, text=title)
            self.tag_table.column(
                column,
                width=width,
                minwidth=60,
                anchor=anchor,
                stretch=column == "epc",
            )
        table_scroll = ttk.Scrollbar(
            table_frame,
            orient="vertical",
            command=self.tag_table.yview,
        )
        self.tag_table.configure(yscrollcommand=table_scroll.set)
        self.tag_table.pack(side="left", fill="x", expand=True)
        table_scroll.pack(side="right", fill="y")

        chart_frame = ttk.LabelFrame(right, text="Spray Chart", padding=6)
        chart_frame.pack(fill="both", expand=True, pady=(10, 0))
        self.chart = MultiTagTemperatureChart(chart_frame)
        self.chart.pack(fill="both", expand=True)

        log_frame = ttk.LabelFrame(outer, text="Event Log", padding=6)
        log_frame.pack(fill="x", pady=(10, 0))
        self.log_text = tk.Text(
            log_frame,
            height=6,
            wrap="word",
            state="disabled",
            font=("Consolas", 9),
        )
        log_scroll = ttk.Scrollbar(
            log_frame,
            orient="vertical",
            command=self.log_text.yview,
        )
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        log_scroll.pack(side="right", fill="y")

    def append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"{time.strftime('%H:%M:%S')}  {message}\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_device_inputs_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for entry in self.device_entries:
            entry.configure(state=state)
        self.demo_check.configure(state=state)

    def start_program(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            return
        try:
            threshold = parse_drop_threshold(self.threshold_entry_var.get())
            config = WorkerConfig(
                rfid_com=self.rfid_com_var.get().strip(),
                arduino_com=self.arduino_com_var.get().strip(),
                target_epc=normalize_epc(self.epc_var.get()),
                drop_threshold=threshold,
                simulation=self.demo_var.get(),
            )
            config.validate()
        except ValueError as exc:
            messagebox.showerror("Invalid Parameters", str(exc), parent=self.root)
            return

        self.current_threshold = threshold
        self.threshold_display_var.set(f"{threshold:.2f} °C")
        self.target_ready = False
        self.relay_is_on = False
        self.relay_command_pending = False
        self.row_ids.clear()
        for item in self.tag_table.get_children():
            self.tag_table.delete(item)
        self.status_var.set("Starting program...")
        self.append_log("Starting program.")
        self.run_button.configure(state="disabled")
        self.terminate_button.configure(state="normal")
        self.relay_button.configure(state="disabled", text="Start Spraying")
        self._set_device_inputs_enabled(False)
        self.worker = ControllerWorker(config, self.events)
        self.worker.start()

    def stop_program(self) -> None:
        if self.worker is None or not self.worker.is_alive():
            return
        self.status_var.set("Stopping program safely...")
        self.append_log(
            "Stop requested; turning off the relay and closing serial ports."
        )
        self.terminate_button.configure(state="disabled")
        self.relay_button.configure(state="disabled")
        self.worker.stop()

    def apply_threshold(self) -> None:
        try:
            value = parse_drop_threshold(self.threshold_entry_var.get())
        except ValueError as exc:
            messagebox.showerror(
                "Invalid Temperature-Drop Threshold",
                str(exc),
                parent=self.root,
            )
            self.threshold_entry.focus_set()
            self.threshold_entry.selection_range(0, "end")
            return
        self.current_threshold = value
        self.threshold_entry_var.set(f"{value:.2f}")
        self.threshold_display_var.set(f"{value:.2f} °C")
        self.chart.update_threshold(value)
        if self.worker is not None and self.worker.is_alive():
            self.worker.request_threshold(value)
        else:
            self.append_log(
                f"Temperature-drop threshold saved as {value:.2f} °C."
            )

    def toggle_relay(self) -> None:
        if self.worker is None or not self.worker.is_alive():
            return
        desired_state = not self.relay_is_on
        self.relay_command_pending = True
        self.relay_button.configure(state="disabled")
        self.worker.request_relay(desired_state)

    def _update_tag_table(
        self,
        readings: dict[str, dict],
        clock: str,
    ) -> None:
        target_epc = (
            self.worker.config.target_epc
            if self.worker is not None
            else normalize_epc(self.epc_var.get())
        )
        for epc, reading in readings.items():
            role = "Control" if epc == target_epc else "Monitor"
            values = (
                epc,
                role,
                f"{reading['temperature']:.2f}",
                clock,
                str(reading.get("temp_code", "--")),
                str(reading.get("rssi", "--")),
            )
            if epc in self.row_ids and self.tag_table.exists(self.row_ids[epc]):
                self.tag_table.item(self.row_ids[epc], values=values)
            else:
                row_id = self.tag_table.insert("", "end", values=values)
                self.row_ids[epc] = row_id
            if epc == target_epc:
                self.current_temperature_var.set(
                    f"{reading['temperature']:.2f} °C"
                )
                self.target_ready = True
        if (
            self.program_running
            and self.target_ready
            and not self.relay_command_pending
        ):
            self.relay_button.configure(state="normal")

    def _handle_event(self, event: dict) -> None:
        event_type = event["type"]
        if event_type == "log":
            self.append_log(event["message"])
        elif event_type == "running":
            self.program_running = True
            mode = "Demo Mode" if event.get("simulation") else "Hardware Mode"
            self.status_var.set(f"Program running ({mode})")
            self.append_log(f"Program entered running state: {mode}.")
        elif event_type == "temperature_batch":
            readings = event["readings"]
            self._update_tag_table(readings, event["clock"])
            if event.get("spray_elapsed") is not None:
                temperatures = {
                    epc: reading["temperature"]
                    for epc, reading in readings.items()
                }
                self.chart.add_batch(event["spray_elapsed"], temperatures)
        elif event_type == "relay_state":
            self.relay_command_pending = False
            self.relay_is_on = bool(event["is_on"])
            if self.relay_is_on:
                self.relay_status_var.set("Relay: ON (spraying)")
                self.relay_button.configure(text="Stop Spraying", state="normal")
            else:
                self.relay_status_var.set("Relay: OFF")
                self.relay_button.configure(
                    text="Start Spraying",
                    state=(
                        "normal"
                        if self.program_running and self.target_ready
                        else "disabled"
                    ),
                )
        elif event_type == "spray_started":
            self.chart.start_session(
                event["control_epc"],
                event["baseline"],
                event["drop_threshold"],
            )
            self.chart.add_batch(
                0.0,
                event.get("initial_temperatures", {}),
            )
            self.baseline_var.set(f"{event['baseline']:.2f} °C")
            self.current_drop_var.set("0.00 °C")
            self.remaining_var.set(f"{event['drop_threshold']:.2f} °C")
            self.target_temperature_var.set(
                f"{event['target_temperature']:.2f} °C"
            )
            self.status_var.set(
                "Spraying; waiting for the temperature-drop threshold"
            )
        elif event_type == "control_status":
            self.baseline_var.set(f"{event['baseline']:.2f} °C")
            self.current_temperature_var.set(f"{event['current']:.2f} °C")
            self.current_drop_var.set(f"{event['drop']:.2f} °C")
            self.remaining_var.set(f"{event['remaining']:.2f} °C")
            self.target_temperature_var.set(
                f"{event['target_temperature']:.2f} °C"
            )
        elif event_type == "threshold_updated":
            self.current_threshold = event["value"]
            self.threshold_display_var.set(f"{self.current_threshold:.2f} °C")
            self.chart.update_threshold(self.current_threshold)
            target = event.get("target_temperature")
            if target is not None:
                self.target_temperature_var.set(f"{target:.2f} °C")
        elif event_type == "automatic_stop":
            temperature = event.get("temperature")
            self.chart.finish_session(
                event["elapsed"],
                "automatic",
                temperature,
            )
            self.remaining_var.set("0.00 °C")
            self.status_var.set("Automatic stop: threshold reached")
        elif event_type == "spray_stopped":
            self.chart.finish_session(
                event["elapsed"],
                event["kind"],
                event.get("temperature"),
            )
            self.status_var.set(
                "Program running; sprinkler OFF"
                if self.program_running
                else "Sprinkler OFF"
            )
        elif event_type == "command_rejected":
            self.relay_command_pending = False
            self.append_log(event["message"])
            messagebox.showwarning(
                "Action Not Performed",
                event["message"],
                parent=self.root,
            )
            if self.program_running and self.target_ready:
                self.relay_button.configure(state="normal")
        elif event_type == "fatal_error":
            self.append_log("Error: " + event["message"])
            self.status_var.set("Program error")
            if not self.closing:
                messagebox.showerror(
                    "Program Error",
                    event["message"],
                    parent=self.root,
                )
        elif event_type == "worker_stopped":
            self.program_running = False
            self.target_ready = False
            self.relay_is_on = False
            self.relay_command_pending = False
            self.relay_status_var.set("Relay: OFF")
            self.relay_button.configure(text="Start Spraying", state="disabled")
            self.run_button.configure(state="normal")
            self.terminate_button.configure(state="disabled")
            self._set_device_inputs_enabled(True)
            self.status_var.set("Program stopped")
            self.append_log("Program thread stopped; serial ports closed.")
            self.worker = None
            if self.closing:
                self.root.destroy()

    def _poll_events(self) -> None:
        handled = 0
        while handled < 200:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            self._handle_event(event)
            handled += 1
        if not self.closing or self.worker is not None:
            self.root.after(GUI_POLL_MS, self._poll_events)

    def on_close(self) -> None:
        if self.closing:
            return
        self.closing = True
        if self.worker is not None and self.worker.is_alive():
            self.status_var.set("Exiting safely...")
            self.worker.stop()
            self.root.after(GUI_POLL_MS, self._poll_events)
        else:
            self.root.destroy()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="RFID multi-tag temperature sprinkler GUI"
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="start with simulation mode selected",
    )
    args = parser.parse_args()
    root = tk.Tk()
    Application(root, demo_by_default=args.demo)
    root.mainloop()


if __name__ == "__main__":
    main()
