"""
SAE J1939 CAN protocol parser — Layer 3.
Decodes PGNs, SPNs, DTCs, and common engine/drivetrain parameters.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import struct
import time
from typing import Optional

from src.protocols.packet_decoder import decode_j1939_id

# ---------------------------------------------------------------------------
# PGN Table
# ---------------------------------------------------------------------------

PGN_TABLE: dict = {
    # Engine controllers
    61444: {"name": "EEC1",        "description": "Electronic Engine Controller 1",      "length": 8},
    61443: {"name": "EEC2",        "description": "Electronic Engine Controller 2",      "length": 8},
    61442: {"name": "EEC3",        "description": "Electronic Engine Controller 3",      "length": 8},
    # Fluid levels / pressures
    65263: {"name": "EFL_P1",      "description": "Engine Fluid Level/Pressure 1",       "length": 8},
    # Engine temperature
    65262: {"name": "ET1",         "description": "Engine Temperature 1",                "length": 8},
    # Cruise control / speed
    65265: {"name": "CCVS1",       "description": "Cruise Control/Vehicle Speed 1",      "length": 8},
    # Electrical power
    65271: {"name": "VEP1",        "description": "Vehicle Electrical Power 1",          "length": 8},
    # Fuel economy
    65266: {"name": "LFE",         "description": "Fuel Economy (Liquid)",               "length": 8},
    # Dash display
    65276: {"name": "DD",          "description": "Dash Display 1",                      "length": 8},
    # Diagnostics
    65226: {"name": "DM1",         "description": "Active Diagnostic Trouble Codes",     "length": -1},
    65227: {"name": "DM2",         "description": "Previously Active DTCs",              "length": -1},
    65228: {"name": "DM3",         "description": "Clear Previously Active DTCs",        "length": 0},
    65235: {"name": "DM11",        "description": "Clear Active DTCs",                   "length": 0},
    # Component identification
    65259: {"name": "COMP_ID",     "description": "Component Identification",            "length": -1},
    65242: {"name": "SW_ID",       "description": "Software Identification",             "length": -1},
    # Additional common PGNs
    65253: {"name": "HOURS",       "description": "Engine Hours, Revolutions",           "length": 8},
    65248: {"name": "VD",          "description": "Vehicle Distance",                    "length": 8},
    65217: {"name": "HOURS2",      "description": "High Resolution Engine Hours",        "length": 8},
    60928: {"name": "ACL",         "description": "Address Claimed / Cannot Claim",      "length": 8},
    59904: {"name": "RQST",        "description": "Request PGN",                         "length": 3},
    65280: {"name": "PROP_A",      "description": "Proprietary A",                       "length": -1},
    65408: {"name": "PROP_B",      "description": "Proprietary B",                       "length": -1},
    61184: {"name": "PROP_A_PGN",  "description": "Proprietary A PGN",                  "length": -1},
}

# ---------------------------------------------------------------------------
# FMI Descriptions (Failure Mode Identifiers)
# ---------------------------------------------------------------------------

FMI_DESCRIPTIONS: dict = {
    0:  "Data valid but above normal operational range – most severe",
    1:  "Data valid but below normal operational range – most severe",
    2:  "Data erratic, intermittent, or incorrect",
    3:  "Voltage above normal, or shorted to high source",
    4:  "Voltage below normal, or shorted to low source",
    5:  "Current below normal, or open circuit",
    6:  "Current above normal, or grounded circuit",
    7:  "Mechanical system not responding or out of adjustment",
    8:  "Abnormal frequency or pulse width or period",
    9:  "Abnormal update rate",
    10: "Abnormal rate of change",
    11: "Root cause not known",
    12: "Bad intelligent device or component",
    13: "Out of calibration",
    14: "Special instructions",
    15: "Data valid but above normal operating range – least severe",
    16: "Data valid but above normal operating range – moderately severe",
    17: "Data valid but below normal operating range – least severe",
    18: "Data valid but below normal operating range – moderately severe",
    19: "Received network data in error",
    20: "Data drifted high",
    21: "Data drifted low",
    22: "Reserved for SAE assignment",
    23: "Reserved for SAE assignment",
    24: "Reserved for SAE assignment",
    25: "Reserved for SAE assignment",
    26: "Reserved for SAE assignment",
    27: "Reserved for SAE assignment",
    28: "Reserved for SAE assignment",
    29: "Reserved for SAE assignment",
    30: "Reserved for SAE assignment",
    31: "Condition exists",
}

# ---------------------------------------------------------------------------
# SPN Descriptions (abbreviated)
# ---------------------------------------------------------------------------

_SPN_DESCRIPTIONS: dict = {
    84:   "Wheel-Based Vehicle Speed",
    91:   "Accelerator Pedal Position 1",
    92:   "Percent Load At Current Speed",
    94:   "Fuel Delivery Pressure",
    96:   "Fuel Level 1",
    100:  "Engine Oil Pressure",
    101:  "Engine Coolant Pressure",
    110:  "Engine Coolant Temperature",
    111:  "Engine Coolant Level 1",
    115:  "Net Battery Current",
    168:  "Battery Potential / Power Input 1",
    174:  "Fuel Temperature 1",
    175:  "Engine Oil Temperature 1",
    183:  "Engine Fuel Rate",
    184:  "Instantaneous Fuel Economy",
    190:  "Engine Speed",
    512:  "Driver's Demand Engine – Percent Torque",
    513:  "Actual Engine – Percent Torque",
    514:  "Nominal Friction – Percent Torque",
    515:  "Engine's Desired Operating Speed",
    558:  "Accelerator Pedal Low Idle Switch",
    559:  "Accelerator Pedal Kickdown Switch",
    595:  "Cruise Control Set Speed",
    596:  "Cruise Control Active",
    1675: "Engine Starter Mode",
}


def get_spn_description(spn: int) -> str:
    """Return a human-readable description for a given SPN number."""
    return _SPN_DESCRIPTIONS.get(spn, f"SPN {spn}")


# ---------------------------------------------------------------------------
# SPN Decoders
# ---------------------------------------------------------------------------

def decode_eec1(data: bytes) -> dict:
    """
    Decode PGN 61444 (EEC1) — Electronic Engine Controller 1.

    J1939 EEC1 byte layout:
        Byte 0:   Engine Torque Mode (bits 0-3), Actual Eng Percent Torque (high nib unused)
        Byte 1:   Driver's Demand Engine – Percent Torque (SPN512) — offset -125%
        Byte 2:   Actual Engine – Percent Torque (SPN513) — offset -125%
        Bytes 3-4: Engine Speed (SPN190) — resolution 0.125 rpm/bit, range 0-8031.875
        Byte 5:   Source Address of Controlling Device
        Byte 6:   Engine Starter Mode (SPN1675) bits 0-3, Eng Demand Percent Torque bits 4-7
        Byte 7:   (reserved)
    """
    if len(data) < 8:
        data = data.ljust(8, b"\xFF")

    engine_starter_mode = data[6] & 0x0F
    driver_demand_pct = data[1] - 125 if data[1] != 0xFF else None
    actual_torque_pct = data[2] - 125 if data[2] != 0xFF else None

    rpm_raw = struct.unpack_from("<H", data, 3)[0]
    rpm = rpm_raw * 0.125 if rpm_raw != 0xFFFF else None

    return {
        "rpm": round(rpm, 2) if rpm is not None else None,
        "torque_pct": actual_torque_pct,
        "driver_demand_pct": driver_demand_pct,
        "engine_starter_mode": engine_starter_mode,
        "engine_starter_mode_desc": _starter_mode_desc(engine_starter_mode),
    }


def _starter_mode_desc(mode: int) -> str:
    modes = {
        0: "Start not requested",
        1: "Starter active, gear not engaged",
        2: "Starter active, gear engaged",
        3: "Start finished – starter not engaged",
        4: "Starter inhibited – reason unknown",
        5: "Starter inhibited – fault detected",
        6: "Starter inhibited – engine running",
        7: "Starter inhibited – engine not ready",
        8: "Starter inhibited – active immobilizer",
        9: "Starter inhibited – pre-crank conditions not met",
        12: "Error",
        15: "Not available",
    }
    return modes.get(mode, f"Reserved ({mode})")


def decode_eec2(data: bytes) -> dict:
    """
    Decode PGN 61443 (EEC2) — Electronic Engine Controller 2.

    Byte layout:
        Byte 0:   Accel pedal low idle switch (SPN558) bits 0-1,
                  Accel pedal kickdown switch (SPN559) bits 2-3,
                  Road speed limit status bits 4-5
        Byte 1:   Accelerator Pedal Position 1 (SPN91) — resolution 0.4%/bit
        Byte 2:   Engine Percent Load At Current Speed (SPN92) — resolution 1%
        Bytes 3-4: Accel Pedal Position 2 (SPN29) — resolution 0.4%/bit (LE)
        Bytes 5-6: (reserved/proprietary)
        Byte 7:   Remote Accel Pedal Position
    """
    if len(data) < 8:
        data = data.ljust(8, b"\xFF")

    accel_low_idle = (data[0] >> 0) & 0x03
    accel_kickdown = (data[0] >> 2) & 0x03
    accel_pct = data[1] * 0.4 if data[1] != 0xFF else None
    load_pct = data[2] if data[2] != 0xFF else None

    return {
        "accel_pedal_pct": round(accel_pct, 1) if accel_pct is not None else None,
        "load_pct": load_pct,
        "accel_pedal_low_idle": accel_low_idle,
        "accel_pedal_kickdown": accel_kickdown,
    }


def decode_engine_temp(data: bytes) -> dict:
    """
    Decode PGN 65262 (ET1) — Engine Temperature 1.

    Byte layout:
        Byte 0:   Engine Coolant Temp (SPN110) — offset -40°C, 1°C/bit
        Byte 1:   Fuel Temperature 1 (SPN174) — offset -40°C, 1°C/bit
        Bytes 2-3: Engine Oil Temperature 1 (SPN175) — offset -273°C, 0.03125°C/bit
        Bytes 4-5: Turbo Oil Temp (SPN176) — offset -273°C, 0.03125°C/bit
        Byte 6:   Engine Intercooler Temp (SPN52) — offset -40°C, 1°C/bit
        Byte 7:   Engine Intercooler Thermostat Opening (SPN1134) — 0.4%/bit
    """
    if len(data) < 8:
        data = data.ljust(8, b"\xFF")

    coolant = (data[0] - 40) if data[0] != 0xFF else None
    fuel_temp = (data[1] - 40) if data[1] != 0xFF else None

    oil_raw = struct.unpack_from("<H", data, 2)[0]
    oil_temp = round(oil_raw * 0.03125 - 273, 1) if oil_raw != 0xFFFF else None

    return {
        "coolant_temp_c": coolant,
        "fuel_temp_c": fuel_temp,
        "oil_temp_c": oil_temp,
    }


def decode_fluid_pressure(data: bytes) -> dict:
    """
    Decode PGN 65263 (EFL_P1) — Engine Fluid Level/Pressure 1.

    Byte layout:
        Byte 0:   Fuel Delivery Pressure (SPN94) — 4 kPa/bit
        Byte 1:   Extended Crankcase Blowby Pressure (SPN22) — 0.05 kPa/bit
        Byte 2:   Engine Oil Level (SPN98) — 0.4%/bit
        Byte 3:   Engine Oil Pressure (SPN100) — 4 kPa/bit
        Bytes 4-5: Crankcase Pressure (SPN101) — 0.0078125 kPa/bit, offset -250 kPa
        Byte 6:   Engine Coolant Level (SPN111) — 0.4%/bit
        Byte 7:   Engine Coolant Pressure (SPN109) — 2 kPa/bit
    """
    if len(data) < 8:
        data = data.ljust(8, b"\xFF")

    fuel_pressure = data[0] * 4 if data[0] != 0xFF else None
    oil_pressure = data[3] * 4 if data[3] != 0xFF else None
    coolant_level = round(data[6] * 0.4, 1) if data[6] != 0xFF else None
    coolant_pressure = data[7] * 2 if data[7] != 0xFF else None

    return {
        "oil_pressure_kpa": oil_pressure,
        "coolant_pressure_kpa": coolant_pressure,
        "coolant_level_pct": coolant_level,
        "fuel_delivery_pressure_kpa": fuel_pressure,
    }


def decode_vehicle_speed(data: bytes) -> dict:
    """
    Decode PGN 65265 (CCVS1) — Cruise Control/Vehicle Speed 1.

    Byte layout:
        Byte 0:   Park brake switch (SPN70) bits 2-3, Wheel-based speed low byte
        Bytes 0-1: Wheel-Based Vehicle Speed (SPN84) — 1/256 km/h per bit, LE
        Byte 2:   Cruise control active (SPN595) bits 0-1, CC enable bits 2-3,
                  Brake switch bits 4-5, Clutch switch bits 6-7
        Byte 3:   Cruise Control Set Speed (SPN88) — 0.4054 km/h/bit ... actually 1 km/h/bit
        Bytes 4-5: (Cruise control distance, SPN527)
        Byte 6:   CC set/coast, CC resume/accel switches
        Byte 7:   CC pause switch, CC active bits
    """
    if len(data) < 8:
        data = data.ljust(8, b"\xFF")

    speed_raw = struct.unpack_from("<H", data, 0)[0]
    speed_kph = round(speed_raw / 256.0, 2) if speed_raw != 0xFFFF else None

    cruise_active_bits = data[2] & 0x03
    cruise_active = (cruise_active_bits == 0x01)
    cruise_set_raw = data[3]
    cruise_set_kph = cruise_set_raw if cruise_set_raw != 0xFF else None

    return {
        "speed_kph": speed_kph,
        "cruise_set_speed_kph": cruise_set_kph,
        "cruise_active": cruise_active,
    }


def decode_electrical(data: bytes) -> dict:
    """
    Decode PGN 65271 (VEP1) — Vehicle Electrical Power 1.

    Byte layout:
        Bytes 0-1: Net Battery Current (SPN114) — 1A/bit offset -125A
        Bytes 2-3: Alternator Current (SPN115) — 1A/bit
        Bytes 4-5: Charging Voltage (SPN167) — 0.05V/bit offset 0
        Bytes 6-7: Battery Potential (SPN168) — 0.05V/bit
    """
    if len(data) < 8:
        data = data.ljust(8, b"\xFF")

    alt_current_raw = struct.unpack_from("<H", data, 2)[0]
    alt_current = (alt_current_raw - 0) if alt_current_raw != 0xFFFF else None

    batt_raw = struct.unpack_from("<H", data, 6)[0]
    battery_voltage = round(batt_raw * 0.05, 2) if batt_raw != 0xFFFF else None

    return {
        "battery_voltage": battery_voltage,
        "alternator_current_a": alt_current,
    }


def decode_fuel_economy(data: bytes) -> dict:
    """
    Decode PGN 65266 (LFE) — Fuel Economy (Liquid).

    Byte layout:
        Bytes 0-1: Engine Fuel Rate (SPN183) — 0.05 L/h per bit
        Bytes 2-3: Instantaneous Fuel Economy (SPN184) — 1/512 km/L per bit
        Bytes 4-5: Average Fuel Economy (SPN185) — 1/512 km/L per bit
        Bytes 6-7: Throttle Valve 1 Position (SPN51) — 0.4%/bit
    """
    if len(data) < 8:
        data = data.ljust(8, b"\xFF")

    fuel_rate_raw = struct.unpack_from("<H", data, 0)[0]
    fuel_rate = round(fuel_rate_raw * 0.05, 2) if fuel_rate_raw != 0xFFFF else None

    ife_raw = struct.unpack_from("<H", data, 2)[0]
    ife = round(ife_raw / 512.0, 3) if ife_raw != 0xFFFF else None

    return {
        "fuel_rate_l_h": fuel_rate,
        "inst_fuel_economy_km_l": ife,
    }


def decode_dash(data: bytes) -> dict:
    """
    Decode PGN 65276 (DD) — Dash Display 1.

    Byte layout:
        Byte 0:   Washer Fluid Level (SPN80) bits 2-3
        Byte 1:   Fuel Level 1 (SPN96) — 0.4%/bit
        Byte 2:   Fuel Level 2 (SPN97) — 0.4%/bit
        Byte 3:   Auxiliary Gauge 1 (SPN169) — 0.4%/bit
        Byte 4:   Auxiliary Gauge 2 (SPN170) — 0.4%/bit
        Bytes 5-7: (reserved)
    """
    if len(data) < 8:
        data = data.ljust(8, b"\xFF")

    washer_fluid_low_bits = (data[0] >> 2) & 0x03
    washer_fluid_low = (washer_fluid_low_bits == 0x00)
    fuel_level = round(data[1] * 0.4, 1) if data[1] != 0xFF else None

    return {
        "fuel_level_pct": fuel_level,
        "washer_fluid_low": washer_fluid_low,
    }


# ---------------------------------------------------------------------------
# DTC Decoding
# ---------------------------------------------------------------------------

def decode_dtc(dtc_bytes: bytes) -> dict:
    """
    Decode a single 4-byte J1939 DTC.

    DTC byte layout (4 bytes):
        Byte 0:      SPN bits 7–0
        Byte 1:      SPN bits 15–8
        Byte 2 bits 7-5: SPN bits 18–16
        Byte 2 bits 4-0: FMI (5 bits)
        Byte 3 bits 7-1: OC — Occurrence Count (7 bits)
        Byte 3 bit  0:   CM — Conversion Method flag

    Args:
        dtc_bytes: Exactly 4 bytes.

    Returns:
        Dict with: spn, fmi, oc, cm, spn_description, fmi_description.
    """
    if len(dtc_bytes) < 4:
        return {"spn": 0, "fmi": 0, "oc": 0, "cm": 0, "spn_description": "Invalid DTC", "fmi_description": ""}

    spn = dtc_bytes[0] | (dtc_bytes[1] << 8) | ((dtc_bytes[2] >> 5) << 16)
    fmi = dtc_bytes[2] & 0x1F
    oc = (dtc_bytes[3] >> 1) & 0x7F
    cm = dtc_bytes[3] & 0x01

    return {
        "spn": spn,
        "fmi": fmi,
        "oc": oc,
        "cm": cm,
        "spn_description": get_spn_description(spn),
        "fmi_description": FMI_DESCRIPTIONS.get(fmi, f"FMI {fmi}"),
    }


def decode_dm1(data: bytes) -> dict:
    """
    Decode PGN 65226 (DM1) — Active Diagnostic Trouble Codes.

    Frame layout:
        Bytes 0–1: Lamp status
            Byte 0 bits 7–6: Malfunction Indicator Lamp (MIL)
            Byte 0 bits 5–4: Red Stop Lamp (RSL)
            Byte 0 bits 3–2: Amber Warning Lamp (AWL)
            Byte 0 bits 1–0: Protect Lamp (PL)
            Byte 1: (flash info — not decoded here)
        Bytes 2–5: DTC #1 (4 bytes, see decode_dtc)
        Bytes 6–9: DTC #2 (4 bytes)
        ... repeated for each DTC

    Args:
        data: Complete DM1 payload bytes (at least 2 for lamp status, then 4N for DTCs).

    Returns:
        Dict with: lamp_status (dict), dtcs (list of decoded DTC dicts).
    """
    if len(data) < 2:
        return {"lamp_status": {}, "dtcs": []}

    lamp_byte = data[0]
    mil_bits  = (lamp_byte >> 6) & 0x03
    rsl_bits  = (lamp_byte >> 4) & 0x03
    awl_bits  = (lamp_byte >> 2) & 0x03
    pl_bits   = (lamp_byte >> 0) & 0x03

    lamp_status = {
        "malfunction": _lamp_status_str(mil_bits),
        "red_stop": _lamp_status_str(rsl_bits),
        "amber_warning": _lamp_status_str(awl_bits),
        "protect": _lamp_status_str(pl_bits),
    }

    dtcs = []
    offset = 2
    while offset + 4 <= len(data):
        dtc_raw = data[offset: offset + 4]
        # Skip the "no DTC present" filler 0xFF,0xFF,0xFF,0xFF
        if dtc_raw == b"\xFF\xFF\xFF\xFF":
            offset += 4
            continue
        dtc = decode_dtc(dtc_raw)
        dtcs.append(dtc)
        offset += 4

    return {"lamp_status": lamp_status, "dtcs": dtcs}


def _lamp_status_str(bits: int) -> str:
    return {0b00: "off", 0b01: "on", 0b10: "error", 0b11: "not_available"}.get(bits, "unknown")


# ---------------------------------------------------------------------------
# Main Parser Class
# ---------------------------------------------------------------------------

class J1939Parser:
    """
    SAE J1939 CAN frame parser.
    Decodes CAN IDs, identifies PGNs, and dispatches to SPN decoders.
    """

    _DECODERS = {
        61444: decode_eec1,
        61443: decode_eec2,
        65262: decode_engine_temp,
        65263: decode_fluid_pressure,
        65265: decode_vehicle_speed,
        65271: decode_electrical,
        65266: decode_fuel_economy,
        65276: decode_dash,
        65226: decode_dm1,
    }

    def __init__(self) -> None:
        self._frame_count = 0

    def parse_frame(self, can_id: int, data: bytes) -> dict:
        """
        Decode a J1939 CAN frame into a structured dict.

        Args:
            can_id: 29-bit CAN identifier.
            data:   Frame data bytes (0–8).

        Returns:
            Dict with: pgn, pgn_name, pgn_description, sa, da, priority,
                       can_id, can_id_hex, decoded_data, timestamp.
        """
        self._frame_count += 1
        id_fields = decode_j1939_id(can_id)
        pgn = id_fields["pgn"]

        pgn_info = PGN_TABLE.get(pgn, {})
        pgn_name = pgn_info.get("name", f"PGN_{pgn}")
        pgn_description = pgn_info.get("description", "Unknown PGN")

        decoded_data: dict = {}
        decoder = self._DECODERS.get(pgn)
        if decoder is not None:
            try:
                decoded_data = decoder(data)
            except Exception as exc:
                decoded_data = {"decode_error": str(exc)}

        return {
            "pgn": pgn,
            "pgn_hex": f"0x{pgn:04X}",
            "pgn_name": pgn_name,
            "pgn_description": pgn_description,
            "sa": id_fields["sa"],
            "da": id_fields["da"],
            "priority": id_fields["priority"],
            "can_id": can_id,
            "can_id_hex": id_fields["can_id_hex"],
            "data_hex": data.hex(" ").upper() if data else "",
            "data_length": len(data),
            "decoded_data": decoded_data,
            "timestamp": time.monotonic(),
        }

    def get_pgn_name(self, pgn: int) -> str:
        """Return the short name for a PGN, e.g. 'EEC1'."""
        return PGN_TABLE.get(pgn, {}).get("name", f"PGN_{pgn}")
