"""
Real-time PGN data streaming with background thread.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import logging
import math
import random
import threading
import time
from typing import Callable, Optional

from src.j2534_bridge import J2534Bridge
from src.protocols.j1939 import J1939Parser

log = logging.getLogger("drewlinq")

# ---------------------------------------------------------------------------
# Simulated driving cycle parameters
# ---------------------------------------------------------------------------

_SIM_CYCLE_PERIOD_S = 120.0   # full simulated drive cycle = 2 minutes


class LiveDataStream:
    """
    Reads J1939 PGN frames in a background thread and maintains a
    current snapshot of all decoded parameters.

    In simulation mode, generates realistic synthetic data following a
    simple driving cycle.
    """

    def __init__(
        self,
        bridge: J2534Bridge,
        parser: J1939Parser,
        config: dict,
    ) -> None:
        """
        Args:
            bridge: J2534Bridge instance.
            parser: J1939Parser instance.
            config: diagnostics config dict (live_data_rate_ms).
        """
        self._bridge = bridge
        self._parser = parser
        self._rate_ms = int(config.get("live_data_rate_ms", 100))
        self._simulated = bridge.is_simulated()

        self._data: dict = {}
        self._callbacks: list = []
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._channel = None
        self._start_time = time.monotonic()

        # Simulation state
        self._sim_t = 0.0    # simulation time offset

    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------

    def start(self, channel) -> None:
        """
        Start the background data streaming thread.

        Args:
            channel: J2534Channel to read from.
        """
        if self._running:
            log.warning("LiveDataStream.start() called while already running.")
            return
        self._channel = channel
        self._running = True
        self._start_time = time.monotonic()
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(channel,),
            name="LiveDataStream",
            daemon=True,
        )
        self._thread.start()
        log.info(
            f"LiveDataStream started — "
            f"rate={self._rate_ms}ms simulated={self._simulated}"
        )

    def stop(self) -> None:
        """Stop the background streaming thread."""
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        log.info("LiveDataStream stopped.")

    def register_callback(self, fn: Callable) -> None:
        """
        Register a callback that will be called with the latest data dict
        whenever new data arrives.

        Args:
            fn: Callable accepting a single dict argument.
        """
        self._callbacks.append(fn)

    def get_current_data(self) -> dict:
        """
        Return a snapshot of all current live parameter values.

        Returns:
            Dict of parameter_name -> value.
        """
        with self._lock:
            return dict(self._data)

    # -----------------------------------------------------------------------
    # Background thread
    # -----------------------------------------------------------------------

    def _run_loop(self, channel) -> None:
        """Main loop: read frames, decode, update _data, invoke callbacks."""
        while self._running:
            loop_start = time.monotonic()

            if self._simulated:
                elapsed = time.monotonic() - self._start_time
                new_data = self._generate_sim_data(elapsed)
            else:
                new_data = self._read_live_data(channel)

            if new_data:
                self._update_data(new_data)
                snapshot = self.get_current_data()
                for cb in self._callbacks:
                    try:
                        cb(snapshot)
                    except Exception as exc:
                        log.debug(f"LiveData callback error: {exc}")

            # Sleep for remainder of rate interval
            elapsed_loop = time.monotonic() - loop_start
            sleep_s = max(0.0, self._rate_ms / 1000.0 - elapsed_loop)
            time.sleep(sleep_s)

    def _read_live_data(self, channel) -> dict:
        """Read and decode one batch of J1939 frames from the channel."""
        result = {}
        try:
            msgs = self._bridge.PassThruReadMsgs(
                channel, num_msgs=20, timeout_ms=self._rate_ms
            )
            for msg in msgs:
                can_id = msg.get("extra_data", {}).get("can_id", 0)
                data = msg.get("data", b"")
                if not data:
                    continue
                parsed = self._parser.parse_frame(can_id, data)
                decoded = parsed.get("decoded_data", {})
                if decoded:
                    result.update(decoded)
        except Exception as exc:
            log.debug(f"_read_live_data error: {exc}")
        return result

    def _update_data(self, decoded: dict) -> None:
        """Merge new decoded values into the current data snapshot."""
        ts = time.time()
        with self._lock:
            for key, value in decoded.items():
                if value is not None:
                    self._data[key] = {
                        "value": value,
                        "updated": ts,
                    }

    # -----------------------------------------------------------------------
    # Simulation data generator
    # -----------------------------------------------------------------------

    def _generate_sim_data(self, elapsed_s: float) -> dict:
        """
        Generate a realistic simulated dataset for one time step.

        Simulates a driving cycle:
            0–10s:   engine idle (700 rpm, speed=0)
            10–30s:  acceleration to ~90 km/h
            30–80s:  highway cruise at 85-105 km/h
            80–100s: deceleration to stop
            100–120s: idle, then cycle repeats

        Args:
            elapsed_s: Seconds since streaming started.

        Returns:
            Dict of parameter_name -> value.
        """
        # Determine where we are in the drive cycle
        phase = (elapsed_s % _SIM_CYCLE_PERIOD_S) / _SIM_CYCLE_PERIOD_S

        def noise(scale: float = 1.0) -> float:
            return (random.random() - 0.5) * 2.0 * scale

        if phase < 0.08:  # 0-9.6s: idle
            rpm = 700 + noise(20)
            speed = 0.0
            load = 5.0 + noise(2)
            fuel_rate = 2.5 + noise(0.3)

        elif phase < 0.25:  # 9.6-30s: acceleration
            t_norm = (phase - 0.08) / (0.25 - 0.08)
            rpm = 700 + t_norm * 1200 + noise(50)
            speed = t_norm * 90 + noise(2)
            load = 20 + t_norm * 70 + noise(5)
            fuel_rate = 5 + t_norm * 30 + noise(2)

        elif phase < 0.67:  # 30-80s: highway cruise
            rpm = 1550 + noise(80)
            speed = 88 + noise(5)
            load = 55 + noise(8)
            fuel_rate = 20 + noise(3)

        elif phase < 0.83:  # 80-99.6s: deceleration
            t_norm = (phase - 0.67) / (0.83 - 0.67)
            rpm = 1550 - t_norm * 850 + noise(50)
            speed = 90 - t_norm * 90 + noise(3)
            load = 55 - t_norm * 50 + noise(5)
            fuel_rate = 20 - t_norm * 17 + noise(2)

        else:  # 99.6-120s: idle again
            rpm = 700 + noise(20)
            speed = 0.0
            load = 5.0 + noise(2)
            fuel_rate = 2.5 + noise(0.3)

        rpm = max(0.0, rpm)
        speed = max(0.0, speed)
        load = max(0.0, min(100.0, load))
        fuel_rate = max(0.0, fuel_rate)

        # Temperatures — warm up in first 3 minutes then stabilize
        warmup = min(1.0, elapsed_s / 180.0)
        coolant_temp = 20 + warmup * 72 + noise(1.5)   # 20→92°C
        oil_temp = 20 + warmup * 80 + noise(2.0)        # 20→100°C
        fuel_temp = 15 + warmup * 25 + noise(1.0)       # 15→40°C

        # Pressures
        oil_pressure = (300 + (rpm / 1800) * 250) + noise(15) if rpm > 500 else 0.0
        oil_pressure = max(0.0, oil_pressure)

        # Electrical
        battery_voltage = 14.2 + noise(0.15) if rpm > 500 else 12.6 + noise(0.1)
        battery_voltage = round(max(11.0, min(15.5, battery_voltage)), 2)

        # Fuel
        fuel_level = max(5.0, 75.0 - elapsed_s * 0.005 + noise(0.5))  # slowly draining

        # Inst fuel economy
        if speed > 2.0 and fuel_rate > 0.1:
            ife = (speed / fuel_rate) * (1000.0 / 3600.0)  # km/L rough
        else:
            ife = 0.0

        return {
            "rpm": round(rpm, 1),
            "torque_pct": round(load * 0.9 + noise(2), 1),
            "driver_demand_pct": round(load + noise(3), 1),
            "engine_starter_mode": 0,
            "accel_pedal_pct": round(load * 0.85 + noise(3), 1),
            "load_pct": round(load, 1),
            "coolant_temp_c": round(coolant_temp, 1),
            "oil_temp_c": round(oil_temp, 1),
            "fuel_temp_c": round(fuel_temp, 1),
            "oil_pressure_kpa": round(oil_pressure, 0),
            "coolant_pressure_kpa": round(160 + noise(5), 0),
            "coolant_level_pct": round(98.0 + noise(0.5), 1),
            "fuel_delivery_pressure_kpa": round(620 + noise(20), 0),
            "speed_kph": round(speed, 1),
            "cruise_set_speed_kph": None,
            "cruise_active": False,
            "battery_voltage": battery_voltage,
            "alternator_current_a": round(55 + noise(10) if rpm > 800 else 0, 0),
            "fuel_rate_l_h": round(fuel_rate, 2),
            "inst_fuel_economy_km_l": round(ife, 3),
            "fuel_level_pct": round(fuel_level, 1),
            "washer_fluid_low": False,
        }
