"""
CRC and checksum utilities for J1939/J1708 protocols.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""


def crc8_j1850(data: bytes) -> int:
    """
    CRC-8 J1850 algorithm used in J1939/J1708 frames.
    Polynomial: 0x1D (reflected: 0xB8)
    Initial value: 0xFF
    Final XOR: 0xFF
    """
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x1D) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc ^ 0xFF


def crc16_modbus(data: bytes) -> int:
    """
    CRC-16 Modbus algorithm.
    Polynomial: 0x8005
    Initial value: 0xFFFF
    Input/Output reflected.
    """
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x0001:
                crc = (crc >> 1) ^ 0xA001
            else:
                crc >>= 1
    return crc & 0xFFFF


def j1708_checksum(data: bytes) -> int:
    """
    J1708 checksum — 2's complement of sum of all data bytes.
    The checksum byte, when added to the sum of all data bytes, equals 0x00 (mod 256).
    Returns the checksum byte to append to the frame.
    """
    total = sum(data) & 0xFF
    return ((~total) + 1) & 0xFF


def verify_j1708(frame: bytes) -> bool:
    """
    Verify a complete J1708 frame including its checksum byte.
    The last byte of the frame is the checksum.
    A valid frame has all bytes summing to 0x00 (mod 256).

    Args:
        frame: Complete J1708 frame including checksum byte at end.

    Returns:
        True if checksum is valid, False otherwise.
    """
    if len(frame) < 2:
        return False
    total = sum(frame) & 0xFF
    return total == 0x00
