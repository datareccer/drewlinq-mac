"""
USB Interface Layer 1 — DrewLinqUSB.
Handles USB bulk transfer and CDC-ACM serial fallback with simulation mode.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import logging
import time
from typing import Optional

try:
    import usb.core
    import usb.util
    _USB_AVAILABLE = True
except ImportError:
    _USB_AVAILABLE = False

try:
    import serial
    _SERIAL_AVAILABLE = True
except ImportError:
    _SERIAL_AVAILABLE = False

log = logging.getLogger("drewlinq")

# Fake DM1 response (2 active DTCs) for simulation mode
# PGN 0xFECA, SA=0x00, Priority=6, 2 DTCs
# Lamp status bytes: 0x00 0x00 (no lamps active in status word, but DTCs present)
# DTC 1: SPN=100 (oil pressure), FMI=1 (below normal), OC=3
# DTC 2: SPN=110 (coolant temp), FMI=0 (above normal), OC=1
# Raw CAN: ID=0x18FECA00, data=8 bytes
_SIMULATED_DM1_RESPONSE = bytes([
    # J1939 frame header added by _frame_j1939: [can_id 4B LE][dlc 1B][data 8B]
    0x00, 0xCA, 0xFE, 0x18,   # CAN ID 0x18FECA00 little-endian
    0x08,                      # DLC = 8
    # Lamp status: 2 bytes
    0x00, 0x00,
    # DTC 1: SPN=100 FMI=1 OC=3 CM=0
    # SPN bits 7-0 = 100 & 0xFF = 0x64
    # SPN bits 15-8 = 100 >> 8 = 0x00
    # SPN bits 18-16 = 0, FMI = 1 => byte = (0 << 5) | 1 = 0x01, but top 3 bits are SPN[18:16]
    # Byte layout: [SPN7:0][SPN15:8][SPN18:16|FMI4:0][OC6:0|CM]
    0x64, 0x00, 0x01, 0x06,   # SPN=100, FMI=1, OC=3
    # DTC 2: SPN=110 FMI=0 OC=1 CM=0
    0x6E, 0x00, 0x00, 0x02,   # SPN=110, FMI=0, OC=1
])

# Fake EEC1 response for RPM etc.
_SIMULATED_EEC1_RESPONSE = bytes([
    0x00, 0xF0, 0x04, 0x0C,   # CAN ID 0x0CF00400 (SA=0, PGN EEC1=61444=0xF004, pri=3)
    0x08,
    0xF0, 0x00,               # Engine starter mode / torque bytes
    0x00, 0xF0,               # Actual engine - percent torque high nibble
    0x00, 0x19,               # RPM = 0x1900 * 0.125 = 800 rpm (bytes 3-4, little-endian /8)
    # actually: SPNs: byte0=torque, byte1=torque, byte2=torque, byte3-4=RPM/8 engine speed
    # EEC1: byte3=RPM low, byte4=RPM high  => RPM = (byte4<<8|byte3) * 0.125
    # 0x19, 0x00 => 0x0019 * 0.125 = 3.125 ... let's recalculate
    # 800 rpm => 800/0.125 = 6400 = 0x1900
    0x00, 0x00,               # filler
])


class DrewLinqUSB:
    """
    Layer 1 hardware interface for the DrewLinq J2534 PassThru adapter.
    Attempts USB bulk transfer first, falls back to CDC-ACM serial,
    then falls back to simulation mode if no hardware is present.
    """

    BULK_TIMEOUT_MS = 100

    def __init__(self, config: dict) -> None:
        """
        Args:
            config: Device config dict with keys:
                    vendor_id, product_id, baud_rate, timeout_ms
        """
        self._config = config
        self._vid = int(config.get("vendor_id", 0x0815))
        self._pid = int(config.get("product_id", 0x1234))
        self._baud = int(config.get("baud_rate", 115200))
        self._timeout_ms = int(config.get("timeout_ms", 1000))

        self._usb_dev = None
        self._ep_out = None
        self._ep_in = None
        self._serial_dev = None
        self._mode = "disconnected"   # "usb" | "serial" | "simulated" | "disconnected"
        self._simulated = False
        self._connected = False
        self._last_sent: bytes = b""

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def connect(self) -> bool:
        """
        Attempt connection in order: USB bulk → CDC-ACM serial → simulation.

        Returns:
            True on success (including simulation).
        """
        if self._try_usb():
            self._mode = "usb"
            self._connected = True
            self._simulated = False
            log.info("DrewLinqUSB connected via [bold green]USB bulk transfer[/bold green]",
                     extra={"markup": True})
            return True

        if self._try_serial():
            self._mode = "serial"
            self._connected = True
            self._simulated = False
            log.info("DrewLinqUSB connected via [bold cyan]CDC-ACM serial[/bold cyan]",
                     extra={"markup": True})
            return True

        # Simulation fallback
        self._mode = "simulated"
        self._connected = True
        self._simulated = True
        log.warning(
            "[yellow]SIMULATION MODE[/yellow] — No DrewLinq hardware detected. "
            "Using synthetic data.",
            extra={"markup": True},
        )
        return True

    def disconnect(self) -> None:
        """Release all resources."""
        try:
            if self._usb_dev is not None:
                usb.util.release_interface(self._usb_dev, 0)
                self._usb_dev.reset()
        except Exception:
            pass
        try:
            if self._serial_dev is not None and self._serial_dev.is_open:
                self._serial_dev.close()
        except Exception:
            pass
        self._usb_dev = None
        self._ep_out = None
        self._ep_in = None
        self._serial_dev = None
        self._connected = False
        self._mode = "disconnected"
        log.info("DrewLinqUSB disconnected.")

    def send(self, data: bytes) -> bool:
        """
        Send raw bytes to the device.

        Args:
            data: Raw bytes to transmit.

        Returns:
            True on success.
        """
        if not self._connected:
            log.error("send() called while not connected.")
            return False

        self._last_sent = data

        if self._simulated:
            log.debug(
                f"[SIM TX] {len(data)}B: {data.hex(' ').upper()}",
                extra={"markup": True},
            )
            return True

        try:
            if self._mode == "usb" and self._ep_out is not None:
                self._ep_out.write(data, timeout=self._timeout_ms)
                return True
            elif self._mode == "serial" and self._serial_dev is not None:
                self._serial_dev.write(data)
                return True
        except Exception as exc:
            log.error(f"send() error: {exc}")
            return False

        return False

    def receive(self, timeout_ms: int = 100) -> Optional[bytes]:
        """
        Receive raw bytes from the device.

        Args:
            timeout_ms: Read timeout in milliseconds.

        Returns:
            Received bytes, or None on timeout/error.
        """
        if not self._connected:
            return None

        if self._simulated:
            return self._simulated_receive()

        try:
            if self._mode == "usb" and self._ep_in is not None:
                try:
                    raw = self._ep_in.read(4096, timeout=timeout_ms)
                    return bytes(raw)
                except usb.core.USBTimeoutError:
                    return None
            elif self._mode == "serial" and self._serial_dev is not None:
                if self._serial_dev.in_waiting > 0:
                    return self._serial_dev.read(self._serial_dev.in_waiting)
                return None
        except Exception as exc:
            log.debug(f"receive() error: {exc}")
            return None

        return None

    def is_connected(self) -> bool:
        """Return True if currently connected (including simulation)."""
        return self._connected

    def get_mode(self) -> str:
        """Return connection mode: 'usb', 'serial', 'simulated', or 'disconnected'."""
        return self._mode

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _try_usb(self) -> bool:
        """Try to open the device in USB bulk mode."""
        if not _USB_AVAILABLE:
            return False
        try:
            dev = usb.core.find(idVendor=self._vid, idProduct=self._pid)
            if dev is None:
                return False

            dev.set_configuration()
            cfg = dev.get_active_configuration()
            intf = cfg[(0, 0)]

            ep_out = usb.util.find_descriptor(
                intf,
                custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
                == usb.util.ENDPOINT_OUT,
            )
            ep_in = usb.util.find_descriptor(
                intf,
                custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress)
                == usb.util.ENDPOINT_IN,
            )

            if ep_out is None or ep_in is None:
                return False

            self._usb_dev = dev
            self._ep_out = ep_out
            self._ep_in = ep_in
            return True

        except Exception as exc:
            log.debug(f"USB bulk connect failed: {exc}")
            return False

    def _try_serial(self) -> bool:
        """Try to open the device via CDC-ACM serial port."""
        if not _SERIAL_AVAILABLE:
            return False
        try:
            import serial.tools.list_ports
            for port_info in serial.tools.list_ports.comports():
                vid = port_info.vid
                if vid is not None and vid in [self._vid, 0x10C4, 0x1A86, 0x067B, 0x0403]:
                    try:
                        ser = serial.Serial(
                            port_info.device,
                            baudrate=self._baud,
                            timeout=1,
                            write_timeout=1,
                        )
                        self._serial_dev = ser
                        log.debug(f"Serial port opened: {port_info.device}")
                        return True
                    except Exception as exc:
                        log.debug(f"Serial open {port_info.device} failed: {exc}")
                        continue
        except Exception as exc:
            log.debug(f"Serial scan failed: {exc}")
        return False

    def _simulated_receive(self) -> Optional[bytes]:
        """
        Generate simulated responses based on the last sent command.
        Returns synthetic J1939 frame bytes or None.
        """
        if not self._last_sent:
            return None

        # Detect DM1 request: J1939 request frame for PGN 0xFECA (65226)
        # Request PGN = 0xEA00, data = 0xCA 0xFE 0x00
        last = self._last_sent
        is_dm1_request = False
        is_dm2_request = False

        for i in range(len(last) - 2):
            if last[i] == 0xCA and last[i + 1] == 0xFE:
                is_dm1_request = True
                break
            if last[i] == 0xCB and last[i + 1] == 0xFE:
                is_dm2_request = True
                break

        if is_dm1_request:
            return _SIMULATED_DM1_RESPONSE

        if is_dm2_request:
            # DM2: one previously active DTC
            return bytes([
                0x00, 0xCB, 0xFE, 0x18,
                0x08,
                0x00, 0x00,
                0x64, 0x00, 0x01, 0x06,
                0xFF, 0xFF, 0xFF, 0xFF,
            ])

        return None
