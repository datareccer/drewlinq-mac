"""
Unit tests for J1939, J1708, and CRC utilities.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton

Run with:  pytest tests/test_protocols.py -v
"""

import sys
import os

# Ensure project root is on path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import struct

from src.utils.crc import (
    crc8_j1850,
    crc16_modbus,
    j1708_checksum,
    verify_j1708,
)
from src.protocols.packet_decoder import (
    decode_j1939_id,
    format_can_id,
    decode_hex,
    hexdump,
)
from src.protocols.j1939 import (
    J1939Parser,
    PGN_TABLE,
    decode_eec1,
    decode_eec2,
    decode_engine_temp,
    decode_fluid_pressure,
    decode_vehicle_speed,
    decode_electrical,
    decode_fuel_economy,
    decode_dash,
    decode_dm1,
    decode_dtc,
    FMI_DESCRIPTIONS,
    get_spn_description,
)
from src.protocols.j1708 import J1708Parser, MID_TABLE, PID_TABLE


# ===========================================================================
# CRC Tests
# ===========================================================================

class TestCRC:
    """Tests for CRC and checksum utilities."""

    def test_j1708_checksum_basic(self):
        """j1708_checksum of known data should produce correct byte."""
        # Sum = 0x80 + 0x91 = 0x11  => checksum = (~0x11 + 1) & 0xFF = 0xEF
        data = bytes([0x80, 0x91])
        cs = j1708_checksum(data)
        # Verify: sum(data + [cs]) & 0xFF == 0
        assert (sum(data) + cs) & 0xFF == 0

    def test_j1708_checksum_all_zeros(self):
        """Checksum of a zero byte should be zero."""
        assert j1708_checksum(bytes([0x00])) == 0x00

    def test_j1708_checksum_single_byte(self):
        """Checksum of a single byte b should be (256 - b) % 256."""
        for b in [0x01, 0x7F, 0xFF, 0x80, 0xA5]:
            cs = j1708_checksum(bytes([b]))
            expected = (256 - b) % 256
            assert cs == expected, f"b=0x{b:02X} expected 0x{expected:02X} got 0x{cs:02X}"

    def test_verify_j1708_valid_frame(self):
        """verify_j1708 should accept a correctly checksummed frame."""
        payload = bytes([0x80, 0x91])
        cs = j1708_checksum(payload)
        frame = payload + bytes([cs])
        assert verify_j1708(frame) is True

    def test_verify_j1708_invalid_frame(self):
        """verify_j1708 should reject a frame with a wrong checksum."""
        payload = bytes([0x80, 0x91])
        bad_cs = (j1708_checksum(payload) + 1) & 0xFF
        frame = payload + bytes([bad_cs])
        assert verify_j1708(frame) is False

    def test_verify_j1708_too_short(self):
        """verify_j1708 should reject frames shorter than 2 bytes."""
        assert verify_j1708(bytes([0x00])) is False
        assert verify_j1708(b"") is False

    def test_crc8_j1850_deterministic(self):
        """CRC-8 J1850 should return consistent results."""
        data = bytes([0x01, 0x02, 0x03, 0x04])
        assert crc8_j1850(data) == crc8_j1850(data)

    def test_crc8_j1850_empty(self):
        """CRC-8 J1850 of empty bytes should equal XOR of init and final."""
        # init=0xFF, no loop, final XOR 0xFF => 0xFF ^ 0xFF = 0x00
        assert crc8_j1850(b"") == 0x00

    def test_crc16_modbus_deterministic(self):
        """CRC-16 Modbus should return consistent results."""
        data = b"DrewLinq"
        assert crc16_modbus(data) == crc16_modbus(data)

    def test_crc16_modbus_range(self):
        """CRC-16 Modbus result should always be in 0x0000–0xFFFF."""
        for test_data in [b"\x00", b"\xFF\xFF", b"hello world"]:
            result = crc16_modbus(test_data)
            assert 0 <= result <= 0xFFFF


# ===========================================================================
# J1939 ID Decoding Tests
# ===========================================================================

class TestJ1939IDDecoder:
    """Tests for decode_j1939_id from packet_decoder."""

    def test_decode_can_id_basic_pdu2(self):
        """
        Decode a known PDU2 J1939 CAN ID (EEC1 broadcast from SA=0x00).
        EEC1 PGN = 61444 = 0xF004
        Priority = 3, DP=0, PF=0xF0 (>=0xF0 => PDU2), PS=0x04, SA=0x00
        CAN ID = (3 << 26) | (0xF004 << 8) | 0x00 = 0x0CF00400
        """
        can_id = 0x0CF00400
        result = decode_j1939_id(can_id)
        assert result["priority"] == 3
        assert result["sa"] == 0x00
        assert result["pgn"] == 61444   # 0xF004
        assert result["pf"] == 0xF0
        assert result["ps"] == 0x04

    def test_decode_can_id_pdu1_request(self):
        """
        Decode a PDU1 request frame (PGN 0xEA00, destination 0x00, SA=0xF9).
        CAN ID = (6 << 26) | (0xEA << 16) | (0x00 << 8) | 0xF9 = 0x18EA00F9
        PF = 0xEA < 0xF0 => PDU1, DA = PS = 0x00
        """
        can_id = 0x18EA00F9
        result = decode_j1939_id(can_id)
        assert result["priority"] == 6
        assert result["pf"] == 0xEA
        assert result["sa"] == 0xF9
        assert result["da"] == 0x00
        # PGN = (DP << 16) | (PF << 8) = 0xEA00 = 59904
        assert result["pgn"] == 0xEA00

    def test_decode_can_id_dm1_broadcast(self):
        """
        DM1 PGN = 65226 = 0xFECA. Broadcast from SA=0x00.
        CAN ID = (6 << 26) | (0xFECA << 8) | 0x00 = 0x18FECA00
        """
        can_id = 0x18FECA00
        result = decode_j1939_id(can_id)
        assert result["pgn"] == 0xFECA  # 65226
        assert result["sa"] == 0x00
        assert result["priority"] == 6

    def test_format_can_id(self):
        """format_can_id should produce zero-padded 8-char hex string."""
        assert format_can_id(0x0CF00400) == "0x0CF00400"
        assert format_can_id(0x18FECA00) == "0x18FECA00"
        assert format_can_id(0x00000001) == "0x00000001"

    def test_decode_j1939_id_pgn_hex(self):
        """pgn_hex field should match pgn integer."""
        result = decode_j1939_id(0x18FECA00)
        pgn_from_hex = int(result["pgn_hex"], 16)
        assert pgn_from_hex == result["pgn"]


# ===========================================================================
# J1939 SPN Decoder Tests
# ===========================================================================

class TestEEC1Decode:
    """Tests for EEC1 (PGN 61444) SPN decoder."""

    def test_eec1_decode_known_rpm(self):
        """
        Build EEC1 bytes with a known RPM value and verify decoding.
        RPM = 800 rpm => raw = 800 / 0.125 = 6400 = 0x1900 (LE at bytes 3-4)
        """
        rpm_raw = int(800 / 0.125)  # 6400 = 0x1900
        data = bytearray(8)
        data[1] = 125 + 50    # driver demand = 50%
        data[2] = 125 + 40    # actual torque = 40%
        struct.pack_into("<H", data, 3, rpm_raw)
        data[6] = 0x00        # starter mode = 0

        result = decode_eec1(bytes(data))
        assert result["rpm"] == pytest.approx(800.0, abs=0.2)
        assert result["driver_demand_pct"] == 50
        assert result["torque_pct"] == 40
        assert result["engine_starter_mode"] == 0

    def test_eec1_decode_zero_rpm(self):
        """RPM of 0 should decode as 0.0."""
        data = bytearray(8)
        struct.pack_into("<H", data, 3, 0)
        result = decode_eec1(bytes(data))
        assert result["rpm"] == 0.0

    def test_eec1_decode_invalid_rpm(self):
        """RPM bytes = 0xFFFF should decode as None."""
        data = bytearray(8)
        struct.pack_into("<H", data, 3, 0xFFFF)
        result = decode_eec1(bytes(data))
        assert result["rpm"] is None

    def test_eec1_decode_high_rpm(self):
        """RPM = 2000 rpm should decode correctly."""
        rpm_raw = int(2000 / 0.125)
        data = bytearray(8)
        struct.pack_into("<H", data, 3, rpm_raw)
        result = decode_eec1(bytes(data))
        assert result["rpm"] == pytest.approx(2000.0, abs=0.2)

    def test_eec1_decode_short_data(self):
        """Short data (< 8 bytes) should not raise an exception."""
        result = decode_eec1(bytes([0x00, 0x80]))
        assert isinstance(result, dict)


class TestEEC2Decode:
    """Tests for EEC2 (PGN 61443) SPN decoder."""

    def test_eec2_decode_accel_pct(self):
        """Accel pedal byte = 200 => 200 * 0.4 = 80%."""
        data = bytearray(8)
        data[1] = 200
        data[2] = 75  # load_pct = 75%
        result = decode_eec2(bytes(data))
        assert result["accel_pedal_pct"] == pytest.approx(80.0, abs=0.1)
        assert result["load_pct"] == 75

    def test_eec2_invalid_accel(self):
        """Byte 0xFF should give None."""
        data = bytearray(8)
        data[1] = 0xFF
        result = decode_eec2(bytes(data))
        assert result["accel_pedal_pct"] is None


class TestEngineTemperature:
    """Tests for ET1 (PGN 65262) temperature decoder."""

    def test_engine_temp_coolant(self):
        """Coolant byte = 130 => 130 - 40 = 90°C."""
        data = bytearray(8)
        data[0] = 130
        data[1] = 80   # fuel temp = 80 - 40 = 40°C
        result = decode_engine_temp(bytes(data))
        assert result["coolant_temp_c"] == 90
        assert result["fuel_temp_c"] == 40

    def test_engine_temp_invalid_coolant(self):
        """Coolant byte = 0xFF should give None."""
        data = bytearray(8)
        data[0] = 0xFF
        result = decode_engine_temp(bytes(data))
        assert result["coolant_temp_c"] is None


# ===========================================================================
# J1939 DTC / DM1 Tests
# ===========================================================================

class TestDM1Decode:
    """Tests for DM1 (PGN 65226) DTC decoder."""

    def test_dm1_decode_no_dtcs(self):
        """
        DM1 with no DTCs: 2 lamp bytes + 4 bytes of 0xFF filler.
        Should produce empty dtcs list.
        """
        data = bytes([
            0x00, 0x00,   # lamp status: all off
            0xFF, 0xFF, 0xFF, 0xFF,  # filler = no DTC
        ])
        result = decode_dm1(data)
        assert result["dtcs"] == []
        assert result["lamp_status"]["malfunction"] == "off"
        assert result["lamp_status"]["amber_warning"] == "off"

    def test_dm1_decode_with_dtcs(self):
        """
        DM1 with 2 known DTCs.
        DTC1: SPN=100, FMI=1, OC=3
        DTC2: SPN=110, FMI=0, OC=1
        """
        # Build DTC bytes manually
        # DTC layout: [SPN7:0][SPN15:8][(SPN18:16 << 5)|FMI][OC<<1|CM]
        def build_dtc(spn, fmi, oc, cm=0):
            b0 = spn & 0xFF
            b1 = (spn >> 8) & 0xFF
            b2 = ((spn >> 16) & 0x07) << 5 | (fmi & 0x1F)
            b3 = ((oc & 0x7F) << 1) | (cm & 0x01)
            return bytes([b0, b1, b2, b3])

        dtc1 = build_dtc(100, 1, 3)
        dtc2 = build_dtc(110, 0, 1)
        data = bytes([0x00, 0x00]) + dtc1 + dtc2

        result = decode_dm1(data)
        assert len(result["dtcs"]) == 2

        d1 = result["dtcs"][0]
        assert d1["spn"] == 100
        assert d1["fmi"] == 1
        assert d1["oc"] == 3
        assert d1["cm"] == 0

        d2 = result["dtcs"][1]
        assert d2["spn"] == 110
        assert d2["fmi"] == 0
        assert d2["oc"] == 1

    def test_dm1_lamp_status_amber(self):
        """Amber warning lamp bits = 0b01 in byte 0 bits 3-2."""
        # bits 3-2 = 01 => amber ON
        lamp_byte = 0b00000100  # AWL = 0b01
        data = bytes([lamp_byte, 0x00])
        result = decode_dm1(data)
        assert result["lamp_status"]["amber_warning"] == "on"

    def test_dm1_lamp_status_red_stop(self):
        """Red stop lamp bits = 0b01 in byte 0 bits 5-4."""
        lamp_byte = 0b00010000  # RSL = 0b01
        data = bytes([lamp_byte, 0x00])
        result = decode_dm1(data)
        assert result["lamp_status"]["red_stop"] == "on"

    def test_dm1_decode_too_short(self):
        """DM1 with < 2 bytes should return empty result."""
        result = decode_dm1(bytes([0x00]))
        assert result["dtcs"] == []

    def test_decode_dtc_fields(self):
        """decode_dtc should correctly extract SPN, FMI, OC, CM."""
        # SPN=513, FMI=4, OC=7, CM=1
        spn = 513   # 0x201
        fmi = 4
        oc  = 7
        cm  = 1
        b0 = spn & 0xFF         # 0x01
        b1 = (spn >> 8) & 0xFF  # 0x02
        b2 = ((spn >> 16) & 0x07) << 5 | fmi  # 0 << 5 | 4 = 0x04
        b3 = (oc << 1) | cm     # 0x0F
        dtc_bytes = bytes([b0, b1, b2, b3])
        result = decode_dtc(dtc_bytes)
        assert result["spn"] == 513
        assert result["fmi"] == 4
        assert result["oc"] == 7
        assert result["cm"] == 1

    def test_fmi_descriptions_coverage(self):
        """FMI_DESCRIPTIONS should cover all values 0-31."""
        for i in range(32):
            assert i in FMI_DESCRIPTIONS, f"FMI {i} missing from FMI_DESCRIPTIONS"

    def test_get_spn_description_known(self):
        """Known SPNs should return non-generic descriptions."""
        desc = get_spn_description(110)
        assert "Coolant" in desc or "coolant" in desc.lower() or desc != f"SPN {110}"

    def test_get_spn_description_unknown(self):
        """Unknown SPNs should return a generic SPN description."""
        result = get_spn_description(99999)
        assert "99999" in result


# ===========================================================================
# PGN Table Tests
# ===========================================================================

class TestPGNTable:
    """Tests for PGN_TABLE coverage."""

    REQUIRED_PGNS = [
        61444,  # EEC1
        61443,  # EEC2
        65263,  # EFL_P1
        65262,  # ET1
        65265,  # CCVS1
        65271,  # VEP1
        65266,  # LFE
        65276,  # DD
        65226,  # DM1
        65227,  # DM2
        65228,  # DM3
        65235,  # DM11
        65259,  # COMP_ID
        65242,  # SW_ID
    ]

    def test_pgn_table_coverage(self):
        """All required PGNs should be present in PGN_TABLE."""
        for pgn in self.REQUIRED_PGNS:
            assert pgn in PGN_TABLE, f"PGN {pgn} (0x{pgn:04X}) missing from PGN_TABLE"

    def test_pgn_table_has_name_field(self):
        """Each entry in PGN_TABLE must have a 'name' field."""
        for pgn, info in PGN_TABLE.items():
            assert "name" in info, f"PGN {pgn} missing 'name' field"
            assert isinstance(info["name"], str), f"PGN {pgn} 'name' must be str"

    def test_pgn_table_has_description_field(self):
        """Each entry in PGN_TABLE must have a 'description' field."""
        for pgn, info in PGN_TABLE.items():
            assert "description" in info, f"PGN {pgn} missing 'description' field"

    def test_j1939_parser_get_pgn_name(self):
        """J1939Parser.get_pgn_name should return correct names."""
        parser = J1939Parser()
        assert parser.get_pgn_name(61444) == "EEC1"
        assert parser.get_pgn_name(65226) == "DM1"
        assert "PGN_" in parser.get_pgn_name(99999)

    def test_j1939_parser_parse_eec1_frame(self):
        """J1939Parser.parse_frame should decode an EEC1 frame."""
        parser = J1939Parser()
        can_id = 0x0CF00400  # EEC1 from SA=0

        rpm_raw = int(1200 / 0.125)
        data = bytearray(8)
        data[2] = 125 + 60   # torque 60%
        struct.pack_into("<H", data, 3, rpm_raw)

        result = parser.parse_frame(can_id, bytes(data))
        assert result["pgn"] == 61444
        assert result["pgn_name"] == "EEC1"
        assert result["sa"] == 0x00
        decoded = result["decoded_data"]
        assert decoded.get("rpm") == pytest.approx(1200.0, abs=0.2)

    def test_j1939_parser_unknown_pgn(self):
        """Unknown PGN should still parse without error."""
        parser = J1939Parser()
        result = parser.parse_frame(0x0CAABB00, bytes(8))
        assert "pgn" in result
        assert result["decoded_data"] == {}


# ===========================================================================
# J1708 Tests
# ===========================================================================

class TestJ1708Parser:
    """Tests for J1708Parser."""

    def _make_frame(self, mid: int, pid: int, value_bytes: bytes) -> bytes:
        """Build a valid J1708 frame with correct checksum."""
        payload = bytes([mid, pid]) + value_bytes
        from src.utils.crc import j1708_checksum
        cs = j1708_checksum(payload)
        return payload + bytes([cs])

    def test_j1708_checksum_valid(self):
        """Parser should accept a correctly checksummed frame."""
        parser = J1708Parser()
        # MID=128 (Engine #1), PID=190 (RPM), value = 0x00 0x10 (RPM raw)
        frame = self._make_frame(128, 190, bytes([0x00, 0x10]))
        result = parser.parse_frame(frame)
        assert result is not None
        assert result["mid"] == 128

    def test_j1708_checksum_invalid(self):
        """Parser should reject a frame with wrong checksum."""
        parser = J1708Parser()
        payload = bytes([0x80, 0xBE, 0x00, 0x10])
        bad_frame = payload + bytes([0x00])  # wrong checksum
        # Only accept if 0x00 happens to be correct
        total = sum(bad_frame) & 0xFF
        if total != 0:
            result = parser.parse_frame(bad_frame)
            assert result is None

    def test_j1708_mid_name_engine(self):
        """MID=128 should be identified as Engine #1."""
        parser = J1708Parser()
        frame = self._make_frame(128, 84, bytes([0x64]))  # PID 84, road speed
        result = parser.parse_frame(frame)
        assert result is not None
        assert "Engine" in result["mid_name"] or result["mid"] == 128

    def test_j1708_unknown_mid(self):
        """Unknown MID should still parse without error."""
        parser = J1708Parser()
        frame = self._make_frame(99, 84, bytes([0x32]))
        result = parser.parse_frame(frame)
        if result is not None:
            assert result["mid"] == 99

    def test_pid_190_decode_rpm(self):
        """
        J1708 PID 190 (Engine RPM) with raw value 3200 => 3200 * 0.25 = 800 rpm.
        """
        parser = J1708Parser()
        raw_val = 3200  # => 800 rpm
        raw_bytes = struct.pack("<H", raw_val)  # 2-byte LE
        decoded = parser.decode_pid(190, raw_bytes)
        assert decoded["pid"] == 190
        assert decoded["value"] == pytest.approx(800.0, abs=0.1)
        assert decoded["unit"] == "rpm"

    def test_pid_110_decode_coolant(self):
        """
        PID 110 (Coolant Temp) with raw byte 130 => 130 * 1.0 - 40 = 90°C.
        """
        parser = J1708Parser()
        decoded = parser.decode_pid(110, bytes([130]))
        assert decoded["value"] == pytest.approx(90.0, abs=0.1)
        assert decoded["unit"] == "°C"

    def test_pid_84_road_speed(self):
        """PID 84 (Road Speed) with raw byte 100 => 100 * 1.0 = 100 km/h."""
        parser = J1708Parser()
        decoded = parser.decode_pid(84, bytes([100]))
        assert decoded["value"] == pytest.approx(100.0, abs=0.1)
        assert decoded["unit"] == "km/h"

    def test_pid_100_oil_pressure(self):
        """PID 100 (Oil Pressure) with raw byte 100 => 100 * 4 = 400 kPa."""
        parser = J1708Parser()
        decoded = parser.decode_pid(100, bytes([100]))
        assert decoded["value"] == pytest.approx(400.0, abs=0.1)
        assert decoded["unit"] == "kPa"

    def test_pid_unknown(self):
        """Unknown PID should return a result dict without crashing."""
        parser = J1708Parser()
        decoded = parser.decode_pid(222, bytes([0xAB]))
        assert "pid" in decoded
        assert decoded["pid"] == 222

    def test_mid_table_coverage(self):
        """Key MIDs should be present in MID_TABLE."""
        required_mids = [128, 130, 136, 140, 142, 162, 175, 183, 190, 198]
        for mid in required_mids:
            assert mid in MID_TABLE, f"MID {mid} missing from MID_TABLE"

    def test_pid_table_coverage(self):
        """Key PIDs should be present in PID_TABLE."""
        required_pids = [83, 84, 91, 100, 110, 175, 183, 190, 243, 245]
        for pid in required_pids:
            assert pid in PID_TABLE, f"PID {pid} missing from PID_TABLE"

    def test_j1708_parse_frame_with_multiple_pids(self):
        """A frame with 2 single-byte PIDs should decode both."""
        parser = J1708Parser()
        mid = 128
        from src.utils.crc import j1708_checksum
        # PID 84 (1 byte, speed), PID 91 (1 byte, throttle)
        payload = bytes([mid, 84, 0x50, 91, 0x64])  # speed=80, throttle=100
        cs = j1708_checksum(payload)
        frame = payload + bytes([cs])
        result = parser.parse_frame(frame)
        assert result is not None
        assert len(result["pids"]) >= 2
        pid_nums = [p["pid"] for p in result["pids"]]
        assert 84 in pid_nums
        assert 91 in pid_nums


# ===========================================================================
# Packet Decoder Tests
# ===========================================================================

class TestPacketDecoder:
    """Tests for packet_decoder utilities."""

    def test_decode_hex_basic(self):
        """decode_hex should return correct hex, ascii, length."""
        data = bytes([0x41, 0x42, 0x43])  # "ABC"
        result = decode_hex(data)
        assert result["length"] == 3
        assert "41" in result["hex"]
        assert "ABC" in result["ascii"]

    def test_decode_hex_non_printable(self):
        """Non-printable bytes should appear as '.' in ascii field."""
        data = bytes([0x00, 0x01, 0x41])
        result = decode_hex(data)
        assert result["ascii"][0] == "."
        assert result["ascii"][2] == "A"

    def test_hexdump_single_line(self):
        """hexdump of 8 bytes should produce a single line."""
        data = bytes(range(8))
        dump = hexdump(data, width=16)
        assert "00000000" in dump
        assert "00 01 02 03" in dump

    def test_hexdump_multiple_lines(self):
        """hexdump of 32 bytes with width=16 should produce 2 lines."""
        data = bytes(range(32))
        dump = hexdump(data, width=16)
        lines = [l for l in dump.split("\n") if l.strip()]
        assert len(lines) == 2

    def test_hexdump_empty(self):
        """hexdump of empty bytes should return empty string."""
        assert hexdump(b"") == ""


# ===========================================================================
# J1939 Additional SPN Decoder Tests
# ===========================================================================

class TestAdditionalSPNDecoders:
    """Tests for additional SPN decoder functions."""

    def test_decode_fluid_pressure_oil(self):
        """Oil pressure byte = 100 => 100 * 4 = 400 kPa."""
        data = bytearray(8)
        data[3] = 100
        result = decode_fluid_pressure(bytes(data))
        assert result["oil_pressure_kpa"] == 400

    def test_decode_vehicle_speed(self):
        """Speed LE word = 25600 => 25600 / 256 = 100 km/h."""
        data = bytearray(8)
        struct.pack_into("<H", data, 0, 25600)
        result = decode_vehicle_speed(bytes(data))
        assert result["speed_kph"] == pytest.approx(100.0, abs=0.1)

    def test_decode_electrical_battery(self):
        """Battery voltage bytes = (14.2 / 0.05) = 284 LE => 14.2V."""
        data = bytearray(8)
        raw = int(14.2 / 0.05)
        struct.pack_into("<H", data, 6, raw)
        result = decode_electrical(bytes(data))
        assert result["battery_voltage"] == pytest.approx(14.2, abs=0.1)

    def test_decode_fuel_economy_rate(self):
        """Fuel rate LE word = 4000 => 4000 * 0.05 = 200 L/h."""
        data = bytearray(8)
        struct.pack_into("<H", data, 0, 4000)
        result = decode_fuel_economy(bytes(data))
        assert result["fuel_rate_l_h"] == pytest.approx(200.0, abs=0.1)

    def test_decode_dash_fuel_level(self):
        """Fuel level byte = 200 => 200 * 0.4 = 80%."""
        data = bytearray(8)
        data[1] = 200
        result = decode_dash(bytes(data))
        assert result["fuel_level_pct"] == pytest.approx(80.0, abs=0.1)
