"""
DM1-DM11 DTC read and clear operations.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import logging
import struct
import time
from typing import Optional

from src.j2534_bridge import J2534Bridge, J1939, J1708
from src.protocols.j1939 import J1939Parser, decode_dm1

log = logging.getLogger("drewlinq")

# ---------------------------------------------------------------------------
# J1939 PGN constants used for DTC requests
# ---------------------------------------------------------------------------
PGN_REQUEST        = 0xEA00   # Request PGN (J1939 transport/request)
PGN_DM1_ACTIVE     = 0xFECA   # DM1: Active DTCs
PGN_DM2_PREV       = 0xFECB   # DM2: Previously Active DTCs
PGN_DM3_CLEAR_PREV = 0xFECC   # DM3: Clear Previously Active DTCs
PGN_DM11_CLEAR_ACT = 0xFED3   # DM11: Clear Active DTCs

# Default source address used by the tool (external test equipment)
TOOL_SA = 0xF9
BROADCAST_DA = 0xFF


# ---------------------------------------------------------------------------
# Simulated DTC data for --simulate mode
# ---------------------------------------------------------------------------

_SIMULATED_DM1_DTCS = [
    {
        "spn": 100,
        "fmi": 1,
        "oc": 3,
        "cm": 0,
        "spn_description": "Engine Oil Pressure",
        "fmi_description": "Data valid but below normal operational range – most severe",
        "pgn": 65226,
        "source": "DM1",
        "lamp": "amber_warning",
    },
    {
        "spn": 110,
        "fmi": 0,
        "oc": 1,
        "cm": 0,
        "spn_description": "Engine Coolant Temperature",
        "fmi_description": "Data valid but above normal operational range – most severe",
        "pgn": 65226,
        "source": "DM1",
        "lamp": "red_stop",
    },
    {
        "spn": 190,
        "fmi": 2,
        "oc": 5,
        "cm": 0,
        "spn_description": "Engine Speed",
        "fmi_description": "Data erratic, intermittent, or incorrect",
        "pgn": 65226,
        "source": "DM1",
        "lamp": "amber_warning",
    },
]

_SIMULATED_DM2_DTCS = [
    {
        "spn": 512,
        "fmi": 3,
        "oc": 2,
        "cm": 0,
        "spn_description": "Driver's Demand Engine – Percent Torque",
        "fmi_description": "Voltage above normal, or shorted to high source",
        "pgn": 65227,
        "source": "DM2",
        "lamp": "amber_warning",
    },
]


class DTCReader:
    """
    Reads and clears Diagnostic Trouble Codes via J1939 DM1-DM11 messages.
    Works in both live hardware mode and simulation mode.
    """

    def __init__(self, bridge: J2534Bridge, parser: J1939Parser) -> None:
        self._bridge = bridge
        self._parser = parser
        self._simulated = bridge.is_simulated()

    # -----------------------------------------------------------------------
    # Public interface
    # -----------------------------------------------------------------------

    def request_dm1(self, channel, sa: int = TOOL_SA, da: int = 0x00) -> list:
        """
        Request DM1 (Active Diagnostic Trouble Codes) from the ECM.

        Sends a J1939 request frame for PGN 0xFECA and waits for a DM1 response.

        Args:
            channel: J2534Channel open for J1939.
            sa:      Source address of this tool (default 0xF9).
            da:      Destination address of the ECM (default 0x00).

        Returns:
            List of DTC dicts.
        """
        if self._simulated:
            log.info("[SIM] Returning simulated DM1 DTCs.")
            return list(_SIMULATED_DM1_DTCS)

        try:
            request_bytes = self._build_request(PGN_DM1_ACTIVE, sa, da)
            self._bridge.PassThruWriteMsgs(channel, [{"data": request_bytes}], timeout_ms=200)
            raw = self._wait_for_response(channel, PGN_DM1_ACTIVE, timeout_ms=2000)
            if raw is None:
                log.warning("DM1 request timed out — no response from ECM.")
                return []
            return self._parse_dm_response(raw, 65226, "DM1")
        except Exception as exc:
            log.error(f"request_dm1 error: {exc}")
            return []

    def request_dm2(self, channel, sa: int = TOOL_SA, da: int = 0x00) -> list:
        """
        Request DM2 (Previously Active DTCs) from the ECM.

        Args:
            channel: J2534Channel open for J1939.
            sa:      Source address of this tool.
            da:      Destination address of the ECM.

        Returns:
            List of DTC dicts.
        """
        if self._simulated:
            log.info("[SIM] Returning simulated DM2 DTCs.")
            return list(_SIMULATED_DM2_DTCS)

        try:
            request_bytes = self._build_request(PGN_DM2_PREV, sa, da)
            self._bridge.PassThruWriteMsgs(channel, [{"data": request_bytes}], timeout_ms=200)
            raw = self._wait_for_response(channel, PGN_DM2_PREV, timeout_ms=2000)
            if raw is None:
                log.warning("DM2 request timed out — no response from ECM.")
                return []
            return self._parse_dm_response(raw, 65227, "DM2")
        except Exception as exc:
            log.error(f"request_dm2 error: {exc}")
            return []

    def clear_active_dtcs(self, channel, da: int = 0x00) -> bool:
        """
        Send DM11 broadcast to clear all active DTCs.

        DM11 (PGN 0xFED3) requires no data payload; it is a global broadcast.

        Args:
            channel: J2534Channel open for J1939.
            da:      Destination address (0x00 for ECM, 0xFF for global broadcast).

        Returns:
            True if sent successfully.
        """
        if self._simulated:
            log.info("[SIM] Simulating DM11 clear active DTCs.")
            return True

        try:
            can_id = self._build_can_id(PGN_DM11_CLEAR_ACT, TOOL_SA, da, priority=6)
            frame = struct.pack("<I", can_id) + b"\x00"  # DLC=0 per J1939 spec
            self._bridge.PassThruWriteMsgs(channel, [{"data": frame}], timeout_ms=500)
            log.info("DM11 (Clear Active DTCs) sent.")
            return True
        except Exception as exc:
            log.error(f"clear_active_dtcs error: {exc}")
            return False

    def clear_prev_active_dtcs(self, channel, da: int = 0x00) -> bool:
        """
        Send DM3 broadcast to clear all previously active DTCs.

        Args:
            channel: J2534Channel open for J1939.
            da:      Destination address.

        Returns:
            True if sent successfully.
        """
        if self._simulated:
            log.info("[SIM] Simulating DM3 clear prev-active DTCs.")
            return True

        try:
            can_id = self._build_can_id(PGN_DM3_CLEAR_PREV, TOOL_SA, da, priority=6)
            frame = struct.pack("<I", can_id) + b"\x00"
            self._bridge.PassThruWriteMsgs(channel, [{"data": frame}], timeout_ms=500)
            log.info("DM3 (Clear Prev-Active DTCs) sent.")
            return True
        except Exception as exc:
            log.error(f"clear_prev_active_dtcs error: {exc}")
            return False

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _build_request(self, pgn: int, sa: int, da: int) -> bytes:
        """
        Build a J1939 request frame (PGN 0xEA00) asking for a specific PGN.

        Request frame layout:
            CAN ID: Priority=6, PGN=0xEA00, DA=destination, SA=source
            Data: 3 bytes — PGN LSB, PGN middle, PGN MSB

        Args:
            pgn: The PGN being requested (e.g., 0xFECA for DM1).
            sa:  Source address of this tool.
            da:  Destination address.

        Returns:
            Raw bytes (4-byte CAN ID LE + 1-byte DLC + 3 data bytes).
        """
        # PGN 0xEA00 with DA in PS field makes it a PDU1 unicast request
        can_id = self._build_can_id(PGN_REQUEST, sa, da, priority=6)

        pgn_bytes = bytes([
            pgn & 0xFF,
            (pgn >> 8) & 0xFF,
            (pgn >> 16) & 0xFF,
        ])

        return struct.pack("<I", can_id) + bytes([len(pgn_bytes)]) + pgn_bytes

    def _build_can_id(self, pgn: int, sa: int, da: int, priority: int = 6) -> int:
        """
        Build a 29-bit J1939 CAN ID.

        For PDU1 PGNs (PF < 0xF0): DA goes into the PS field.
        For PDU2 PGNs (PF >= 0xF0): PGN already includes PS; DA is ignored.

        Args:
            pgn:      Parameter Group Number.
            sa:       Source Address.
            da:       Destination Address (used only for PDU1 PGNs).
            priority: CAN priority 0-7 (default 6).

        Returns:
            29-bit CAN ID integer.
        """
        dp = (pgn >> 16) & 0x01
        pf = (pgn >> 8) & 0xFF

        if pf < 0xF0:
            # PDU1: DA goes into PS field
            ps = da & 0xFF
            raw_pgn = (dp << 16) | (pf << 8) | ps
        else:
            # PDU2: broadcast, PS is part of PGN
            raw_pgn = pgn & 0x1FFFF

        can_id = (
            ((priority & 0x07) << 26) |
            (raw_pgn << 8) |
            (sa & 0xFF)
        )
        return can_id & 0x1FFFFFFF

    def _wait_for_response(
        self,
        channel,
        expected_pgn: int,
        timeout_ms: int = 2000,
    ) -> Optional[bytes]:
        """
        Poll the channel for a message matching the expected PGN.

        Args:
            channel:      J2534Channel to read from.
            expected_pgn: The PGN we expect in the response.
            timeout_ms:   Maximum time to wait in milliseconds.

        Returns:
            Data bytes of the matching frame, or None on timeout.
        """
        deadline = time.monotonic() + timeout_ms / 1000.0
        while time.monotonic() < deadline:
            msgs = self._bridge.PassThruReadMsgs(channel, num_msgs=10, timeout_ms=50)
            for msg in msgs:
                can_id = msg.get("extra_data", {}).get("can_id", 0)
                parsed = self._parser.parse_frame(can_id, msg.get("data", b""))
                if parsed.get("pgn") == expected_pgn:
                    return msg.get("data", b"")
            time.sleep(0.010)

        return None

    def _parse_dm_response(self, raw_data: bytes, pgn: int, source: str) -> list:
        """
        Parse a raw DM1/DM2 response payload into a list of DTC dicts.

        Args:
            raw_data: Raw frame data bytes.
            pgn:      Expected PGN (65226 for DM1, 65227 for DM2).
            source:   String label ("DM1" or "DM2").

        Returns:
            List of DTC dicts with added pgn and source fields.
        """
        decoded = decode_dm1(raw_data)
        dtcs = decoded.get("dtcs", [])
        lamp_status = decoded.get("lamp_status", {})

        result = []
        for dtc in dtcs:
            dtc["pgn"] = pgn
            dtc["source"] = source
            # Determine which lamp is active for this DTC
            dtc["lamp"] = _dominant_lamp(lamp_status)
            result.append(dtc)

        return result


def _dominant_lamp(lamp_status: dict) -> str:
    """Return the name of the most severe active lamp."""
    if lamp_status.get("red_stop") == "on":
        return "red_stop"
    if lamp_status.get("malfunction") == "on":
        return "malfunction"
    if lamp_status.get("amber_warning") == "on":
        return "amber_warning"
    if lamp_status.get("protect") == "on":
        return "protect"
    return "none"
