"""
Raw packet hex decoder and formatter utilities.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import time
from datetime import datetime


def decode_hex(data: bytes) -> dict:
    """
    Decode raw bytes into a structured hex representation.

    Args:
        data: Raw bytes.

    Returns:
        Dict with keys: hex, ascii, length, timestamp.
    """
    hex_str = data.hex(" ").upper()
    ascii_str = "".join(
        chr(b) if 0x20 <= b < 0x7F else "." for b in data
    )
    return {
        "hex": hex_str,
        "ascii": ascii_str,
        "length": len(data),
        "timestamp": datetime.now().isoformat(timespec="milliseconds"),
    }


def format_can_id(can_id: int) -> str:
    """
    Format a 29-bit extended CAN ID as a zero-padded hex string.

    Args:
        can_id: Integer CAN ID (up to 29 bits).

    Returns:
        String like "0x18FEF100".
    """
    return f"0x{can_id & 0x1FFFFFFF:08X}"


def decode_j1939_id(can_id: int) -> dict:
    """
    Decode a 29-bit J1939 extended CAN ID into its component fields.

    J1939 CAN ID bit layout (29 bits total):
        Bits 28–26: Priority (3 bits)
        Bit  25:    EDP — Extended Data Page
        Bit  24:    DP  — Data Page
        Bits 23–16: PF  — PDU Format (8 bits)
        Bits 15–8:  PS  — PDU Specific (destination addr or group ext)
        Bits  7–0:  SA  — Source Address

    PDU1 (PF < 240 = 0xF0): PS = Destination Address (DA)
        PGN = (EDP << 17) | (DP << 16) | (PF << 8)
    PDU2 (PF >= 240):        PS = Group Extension
        PGN = (EDP << 17) | (DP << 16) | (PF << 8) | PS

    Args:
        can_id: 29-bit CAN identifier integer.

    Returns:
        Dict with keys: priority, edp, dp, pf, ps, sa, pgn, da,
                        can_id_hex, pgn_hex.
    """
    can_id &= 0x1FFFFFFF  # mask to 29 bits

    priority = (can_id >> 26) & 0x07
    edp = (can_id >> 25) & 0x01
    dp = (can_id >> 24) & 0x01
    pf = (can_id >> 16) & 0xFF
    ps = (can_id >> 8) & 0xFF
    sa = can_id & 0xFF

    if pf < 0xF0:
        # PDU1 — unicast/peer-to-peer
        pgn = (edp << 17) | (dp << 16) | (pf << 8)
        da = ps
    else:
        # PDU2 — broadcast
        pgn = (edp << 17) | (dp << 16) | (pf << 8) | ps
        da = 0xFF  # broadcast

    return {
        "priority": priority,
        "edp": edp,
        "dp": dp,
        "pf": pf,
        "ps": ps,
        "sa": sa,
        "da": da,
        "pgn": pgn,
        "can_id": can_id,
        "can_id_hex": format_can_id(can_id),
        "pgn_hex": f"0x{pgn:04X}",
    }


def decode_j1708_header(data: bytes) -> dict:
    """
    Decode the header of a J1708 frame.

    J1708 frame structure:
        Byte 0:   MID  — Message ID (identifies the source ECU)
        Byte 1:   PID  — Parameter ID (first parameter, may be multi-byte)
        Last byte: Checksum

    Args:
        data: Raw J1708 frame bytes (including checksum).

    Returns:
        Dict with keys: mid, pid, length, raw_hex.
    """
    if len(data) < 2:
        return {"mid": 0, "pid": 0, "length": len(data), "raw_hex": data.hex(" ").upper()}

    return {
        "mid": data[0],
        "pid": data[1] if len(data) > 1 else 0,
        "length": len(data),
        "raw_hex": data.hex(" ").upper(),
    }


def hexdump(data: bytes, width: int = 16) -> str:
    """
    Format bytes as a hexdump similar to xxd output.

    Example output:
        00000000: 18 FE CA 00 08 00 00 64  00 01 06 6E 00 00 02 FF  .......d...n....

    Args:
        data:  Bytes to dump.
        width: Number of bytes per line (default 16).

    Returns:
        Multi-line formatted string.
    """
    lines = []
    for i in range(0, len(data), width):
        chunk = data[i: i + width]
        offset_str = f"{i:08X}"

        # Hex section, split at half-width for readability
        hex_parts = []
        for j, b in enumerate(chunk):
            if j == width // 2:
                hex_parts.append(" ")
            hex_parts.append(f"{b:02X}")
        hex_str = " ".join(hex_parts)

        # Pad if last line is short
        # Each byte = 3 chars; half-separator = 1 extra char
        full_width_chars = (width * 3) + 1  # +1 for the mid-space
        hex_str_padded = hex_str.ljust(full_width_chars)

        # ASCII section
        ascii_str = "".join(chr(b) if 0x20 <= b < 0x7F else "." for b in chunk)

        lines.append(f"{offset_str}: {hex_str_padded}  {ascii_str}")

    return "\n".join(lines)
