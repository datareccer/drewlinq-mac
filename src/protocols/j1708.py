"""
SAE J1708/J1587 protocol parser.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import struct
from typing import Optional

from src.utils.crc import verify_j1708

# ---------------------------------------------------------------------------
# MID Table — Message Identifiers (source ECU)
# ---------------------------------------------------------------------------

MID_TABLE: dict = {
    128: {"name": "Engine #1",                      "abbr": "ENG1"},
    130: {"name": "Turbocharger",                   "abbr": "TURBO"},
    136: {"name": "Transmission",                   "abbr": "TRANS"},
    140: {"name": "Engine Retarder",                "abbr": "RETARD"},
    142: {"name": "Instrument Cluster",             "abbr": "CLUSTER"},
    162: {"name": "Vehicle Management System",      "abbr": "VMS"},
    163: {"name": "Fuel System",                    "abbr": "FUEL"},
    175: {"name": "Collision Avoidance System",     "abbr": "CAS"},
    183: {"name": "Fuel System Controller",         "abbr": "FSC"},
    190: {"name": "Engine (Alternate)",             "abbr": "ENG2"},
    198: {"name": "Steering Column Unit",           "abbr": "SCU"},
    # Additional MIDs
    132: {"name": "Power Unit",                     "abbr": "PWR"},
    134: {"name": "Axle, Drive",                    "abbr": "AXLE"},
    144: {"name": "Suspension – Drive Axle #1",     "abbr": "SUSP1"},
    146: {"name": "Instrument Cluster 2",           "abbr": "CLSTR2"},
    150: {"name": "Brakes, Drive Axle Group",       "abbr": "BRAKE"},
    171: {"name": "Driver Information Center",      "abbr": "DIC"},
    177: {"name": "Tachograph",                     "abbr": "TACHO"},
    184: {"name": "Cargo Environment Trailer",      "abbr": "CARGO"},
    200: {"name": "Multiple Axle Controller",       "abbr": "MCTRL"},
}

# ---------------------------------------------------------------------------
# PID Table — Parameter Identifiers
# Format: {pid: {name, unit, scale, offset, length_bytes}}
# ---------------------------------------------------------------------------

PID_TABLE: dict = {
    # Road speed
    83:  {"name": "Road Speed (cruise set)",  "unit": "km/h",  "scale": 0.5,    "offset": 0,    "length": 1},
    84:  {"name": "Road Speed",               "unit": "km/h",  "scale": 1.0,    "offset": 0,    "length": 1},
    # Accelerator
    91:  {"name": "Accelerator Position",     "unit": "%",     "scale": 0.5,    "offset": 0,    "length": 1},
    # Engine
    100: {"name": "Engine Oil Pressure",      "unit": "kPa",   "scale": 4.0,    "offset": 0,    "length": 1},
    110: {"name": "Engine Coolant Temp",      "unit": "°C",    "scale": 1.0,    "offset": -40,  "length": 1},
    175: {"name": "Engine Oil Temp",          "unit": "°C",    "scale": 0.25,   "offset": -273, "length": 2},
    183: {"name": "Fuel Rate",                "unit": "L/h",   "scale": 0.05,   "offset": 0,    "length": 2},
    190: {"name": "Engine RPM",               "unit": "rpm",   "scale": 0.25,   "offset": 0,    "length": 2},
    # Distance / hours
    243: {"name": "Total Vehicle Distance",   "unit": "km",    "scale": 0.161,  "offset": 0,    "length": 4},
    245: {"name": "Total Engine Hours",       "unit": "h",     "scale": 0.05,   "offset": 0,    "length": 4},
    # Additional PIDs
    96:  {"name": "Fuel Level",               "unit": "%",     "scale": 0.5,    "offset": 0,    "length": 1},
    102: {"name": "Boost Pressure",           "unit": "kPa",   "scale": 2.0,    "offset": 0,    "length": 1},
    108: {"name": "Barometric Pressure",      "unit": "kPa",   "scale": 0.5,    "offset": 0,    "length": 1},
    168: {"name": "Battery Voltage",          "unit": "V",     "scale": 0.05,   "offset": 0,    "length": 2},
    171: {"name": "Ambient Air Temp",         "unit": "°C",    "scale": 1.0,    "offset": -40,  "length": 1},
    173: {"name": "Engine Exhaust Gas Temp",  "unit": "°C",    "scale": 1.0,    "offset": 0,    "length": 2},
    174: {"name": "Fuel Temperature",         "unit": "°C",    "scale": 1.0,    "offset": -40,  "length": 1},
    # Transmission
    127: {"name": "Transmission Temp",        "unit": "°C",    "scale": 1.0,    "offset": -40,  "length": 1},
    191: {"name": "Transmission Ratio",       "unit": "",      "scale": 0.001,  "offset": 0,    "length": 2},
}

# ---------------------------------------------------------------------------
# Diagnostic PID codes (multi-parameter / high PIDs)
# PIDs 192-253: manufacturer specific, 254: request, 255: DTC data link
# ---------------------------------------------------------------------------

SPECIAL_PIDS = {
    194: "Active Diagnostic Trouble Codes",
    197: "Temporarily Active DTCs",
    254: "Data Request",
    255: "DTC Definition (multi-section)",
}


# ---------------------------------------------------------------------------
# J1708 Parser
# ---------------------------------------------------------------------------

class J1708Parser:
    """
    SAE J1708/J1587 frame parser.
    Verifies checksum and decodes MID/PID parameters.
    """

    def __init__(self) -> None:
        self._frame_count = 0

    def parse_frame(self, data: bytes) -> Optional[dict]:
        """
        Parse a complete J1708 frame.

        Frame structure:
            Byte 0:     MID (Message ID / Source Address)
            Byte 1..N-1: PID-data pairs
            Byte N:     Checksum (2's complement, last byte)

        Args:
            data: Complete J1708 frame including checksum.

        Returns:
            Dict with mid, mid_name, pids, raw_hex — or None if checksum fails.
        """
        if len(data) < 2:
            return None

        if not self._verify_checksum(data):
            return None

        self._frame_count += 1

        mid = data[0]
        mid_info = MID_TABLE.get(mid, {"name": f"MID {mid}", "abbr": f"M{mid}"})
        mid_name = mid_info["name"]

        # Parse PIDs from bytes[1..len-2] (exclude MID and checksum)
        payload = data[1: len(data) - 1]
        pids = self._decode_pids(payload)

        return {
            "mid": mid,
            "mid_name": mid_name,
            "mid_abbr": mid_info.get("abbr", ""),
            "pids": pids,
            "raw_hex": data.hex(" ").upper(),
            "frame_length": len(data),
        }

    def decode_pid(self, pid: int, data: bytes) -> dict:
        """
        Decode a single J1708 PID value from raw bytes.

        Args:
            pid:  PID number.
            data: Raw value bytes (length per PID_TABLE).

        Returns:
            Dict with pid, name, raw_value, value, unit.
        """
        pid_info = PID_TABLE.get(pid)
        if pid_info is None:
            return {
                "pid": pid,
                "name": SPECIAL_PIDS.get(pid, f"PID {pid}"),
                "raw_bytes": data.hex(" ").upper(),
                "value": None,
                "unit": "",
            }

        length = pid_info["length"]
        scale = pid_info["scale"]
        offset = pid_info["offset"]
        name = pid_info["name"]
        unit = pid_info["unit"]

        # Read raw integer (little-endian, unsigned)
        raw_value: Optional[float] = None
        try:
            if length == 1 and len(data) >= 1:
                raw_int = data[0]
                raw_value = raw_int * scale + offset
            elif length == 2 and len(data) >= 2:
                raw_int = struct.unpack_from("<H", data)[0]
                raw_value = raw_int * scale + offset
            elif length == 4 and len(data) >= 4:
                raw_int = struct.unpack_from("<I", data)[0]
                raw_value = raw_int * scale + offset
        except Exception:
            pass

        return {
            "pid": pid,
            "name": name,
            "raw_bytes": data.hex(" ").upper() if data else "",
            "value": round(raw_value, 3) if raw_value is not None else None,
            "unit": unit,
        }

    def _verify_checksum(self, frame: bytes) -> bool:
        """Delegate to shared checksum utility."""
        return verify_j1708(frame)

    def _decode_pids(self, payload: bytes) -> list:
        """
        Decode a sequence of PID-data pairs from the payload portion of a J1708 frame.

        J1587 PID encoding rules:
            PID 0–127:  1 additional data byte follows
            PID 128–191: 2 additional data bytes follow
            PID 192–253: First byte after PID encodes additional length
            PID 254:     Request (1 byte follows — the requested PID)
            PID 255:     Multi-frame DTC data

        Args:
            payload: Bytes between the MID and the checksum.

        Returns:
            List of decoded PID dicts.
        """
        results = []
        offset = 0

        while offset < len(payload):
            pid = payload[offset]
            offset += 1

            # Determine data length per J1587 rules
            if pid <= 127:
                data_len = 1
            elif pid <= 191:
                data_len = 2
            elif pid <= 253:
                # Next byte is the data count
                if offset >= len(payload):
                    break
                data_len = payload[offset]
                offset += 1
            elif pid == 254:
                data_len = 1  # Request: requested PID
            else:  # 255
                if offset >= len(payload):
                    break
                data_len = payload[offset]
                offset += 1

            if offset + data_len > len(payload):
                # Incomplete data — decode what we have
                data_bytes = payload[offset:]
                offset = len(payload)
            else:
                data_bytes = payload[offset: offset + data_len]
                offset += data_len

            decoded = self.decode_pid(pid, data_bytes)
            results.append(decoded)

        return results
