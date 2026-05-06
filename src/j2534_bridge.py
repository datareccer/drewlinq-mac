"""
J2534 PassThru API emulation — Layer 2.
Wraps DrewLinqUSB with a J2534-style interface for protocol framing.
DrewLinq Mac Bridge — Digital Damage — D. Wesley Middleton
"""

import logging
import struct
import time
from typing import Optional

from src.usb_interface import DrewLinqUSB

log = logging.getLogger("drewlinq")

# ---------------------------------------------------------------------------
# J2534 Protocol IDs
# ---------------------------------------------------------------------------
J1850VPW       = 0x01
J1850PWM       = 0x02
ISO9141        = 0x03
ISO14230       = 0x04
CAN            = 0x05
ISO15765       = 0x06
SCI_A_ENGINE   = 0x07
SCI_A_TRANS    = 0x08
SCI_B_ENGINE   = 0x09
SCI_B_TRANS    = 0x0A
J1939          = 0x20
J1708          = 0x21

# Filter types
PASS_FILTER    = 0x01
BLOCK_FILTER   = 0x02
FLOW_CONTROL_FILTER = 0x03

# Error codes
STATUS_NOERROR           = 0x00
ERR_DEVICE_NOT_CONNECTED = 0x01
ERR_INVALID_CHANNEL_ID   = 0x02
ERR_TIMEOUT              = 0x10
ERR_BUFFER_EMPTY         = 0x40

# ---------------------------------------------------------------------------
# J2534 Channel
# ---------------------------------------------------------------------------

class J2534Channel:
    """Represents an open J2534 logical channel for a given protocol."""

    _next_id = 1

    def __init__(self, protocol_id: int, baud_rate: int, flags: int) -> None:
        self.channel_id = J2534Channel._next_id
        J2534Channel._next_id += 1
        self.protocol_id = protocol_id
        self.baud_rate = baud_rate
        self.flags = flags
        self.filters: list = []
        self._filter_id_counter = 1

    def add_filter(
        self,
        filter_type: int,
        mask: bytes,
        pattern: bytes,
        flow_control: Optional[bytes] = None,
    ) -> int:
        """
        Add a message filter to this channel.

        Args:
            filter_type:  PASS_FILTER, BLOCK_FILTER, or FLOW_CONTROL_FILTER.
            mask:         Mask bytes.
            pattern:      Pattern bytes.
            flow_control: Flow control bytes (for ISO15765 only).

        Returns:
            filter_id integer.
        """
        fid = self._filter_id_counter
        self._filter_id_counter += 1
        self.filters.append({
            "filter_id": fid,
            "filter_type": filter_type,
            "mask": mask,
            "pattern": pattern,
            "flow_control": flow_control,
        })
        log.debug(
            f"Channel {self.channel_id}: added filter id={fid} "
            f"type={filter_type} mask={mask.hex()} pattern={pattern.hex()}"
        )
        return fid

    def remove_filters(self) -> None:
        """Remove all filters from this channel."""
        self.filters.clear()
        log.debug(f"Channel {self.channel_id}: all filters removed.")

    def __repr__(self) -> str:
        return (
            f"J2534Channel(id={self.channel_id}, "
            f"proto=0x{self.protocol_id:02X}, "
            f"baud={self.baud_rate})"
        )


# ---------------------------------------------------------------------------
# J2534 Bridge
# ---------------------------------------------------------------------------

class J2534Bridge:
    """
    Emulates the J2534 PassThru API on top of the DrewLinqUSB interface.
    Provides protocol-aware framing for J1939 CAN and J1708.
    """

    def __init__(self, usb_interface: DrewLinqUSB) -> None:
        self._usb = usb_interface
        self._device_id: Optional[int] = None
        self._channels: dict = {}
        self._open = False
        self._device_counter = 1

    # -----------------------------------------------------------------------
    # PassThru API
    # -----------------------------------------------------------------------

    def PassThruOpen(self) -> int:
        """
        Open the PassThru device.

        Returns:
            device_id integer.
        """
        if not self._usb.is_connected():
            raise RuntimeError("DrewLinqUSB not connected. Call connect() first.")
        self._device_id = self._device_counter
        self._device_counter += 1
        self._open = True
        log.info(f"PassThruOpen: device_id={self._device_id}")
        return self._device_id

    def PassThruClose(self, device_id: int) -> None:
        """
        Close the PassThru device and release all channels.

        Args:
            device_id: Device ID returned by PassThruOpen.
        """
        if device_id != self._device_id:
            log.warning(f"PassThruClose: unknown device_id={device_id}")
            return
        for ch in list(self._channels.values()):
            self.PassThruDisconnect(ch)
        self._channels.clear()
        self._open = False
        log.info(f"PassThruClose: device_id={device_id}")

    def PassThruConnect(
        self,
        device_id: int,
        protocol_id: int,
        flags: int,
        baud_rate: int,
    ) -> J2534Channel:
        """
        Open a logical channel for a protocol.

        Args:
            device_id:   Device ID.
            protocol_id: Protocol constant (J1939, J1708, ISO15765, CAN, etc.).
            flags:       Protocol-specific flags.
            baud_rate:   Bus baud rate (e.g., 250000 for J1939).

        Returns:
            J2534Channel instance.
        """
        channel = J2534Channel(protocol_id, baud_rate, flags)
        self._channels[channel.channel_id] = channel
        proto_name = self._proto_name(protocol_id)
        log.info(
            f"PassThruConnect: channel_id={channel.channel_id} "
            f"protocol={proto_name} baud={baud_rate}"
        )
        return channel

    def PassThruDisconnect(self, channel: J2534Channel) -> None:
        """
        Close a logical channel.

        Args:
            channel: J2534Channel to close.
        """
        channel.remove_filters()
        self._channels.pop(channel.channel_id, None)
        log.info(f"PassThruDisconnect: channel_id={channel.channel_id}")

    def PassThruReadMsgs(
        self,
        channel: J2534Channel,
        num_msgs: int = 1,
        timeout_ms: int = 100,
    ) -> list:
        """
        Read messages from the channel.

        Reads raw bytes from the USB interface and frames them per protocol.

        Args:
            channel:    J2534Channel to read from.
            num_msgs:   Maximum number of messages to return.
            timeout_ms: Read timeout in milliseconds.

        Returns:
            List of message dicts: {protocol, timestamp, data, extra_data}.
        """
        raw = self._usb.receive(timeout_ms=timeout_ms)
        if not raw:
            return []

        if channel.protocol_id in (J1939, CAN):
            frames = self._frame_j1939(raw)
        elif channel.protocol_id == J1708:
            frames = self._frame_j1708(raw)
        else:
            frames = [{
                "protocol": channel.protocol_id,
                "timestamp": time.monotonic(),
                "data": raw,
                "extra_data": {},
            }]

        return frames[:num_msgs]

    def PassThruWriteMsgs(
        self,
        channel: J2534Channel,
        messages: list,
        timeout_ms: int = 100,
    ) -> int:
        """
        Write messages to the channel.

        Args:
            channel:    J2534Channel to write to.
            messages:   List of message dicts with 'data' key (bytes).
            timeout_ms: Write timeout (currently unused).

        Returns:
            Number of messages written.
        """
        written = 0
        for msg in messages:
            data = msg.get("data", b"")
            if isinstance(data, (list, bytearray)):
                data = bytes(data)
            if self._usb.send(data):
                written += 1
            else:
                log.warning(f"PassThruWriteMsgs: send failed for msg {msg}")
        return written

    def PassThruStartMsgFilter(
        self,
        channel: J2534Channel,
        filter_type: int,
        mask_msg: dict,
        pattern_msg: dict,
        flow_control_msg: Optional[dict] = None,
    ) -> int:
        """
        Add a message filter to a channel.

        Args:
            channel:          J2534Channel.
            filter_type:      PASS_FILTER, BLOCK_FILTER, or FLOW_CONTROL_FILTER.
            mask_msg:         Dict with 'data' key (bytes) for mask.
            pattern_msg:      Dict with 'data' key (bytes) for pattern.
            flow_control_msg: Optional dict with 'data' key for flow control.

        Returns:
            filter_id integer.
        """
        mask = mask_msg.get("data", b"") if mask_msg else b""
        pattern = pattern_msg.get("data", b"") if pattern_msg else b""
        flow = flow_control_msg.get("data", b"") if flow_control_msg else None
        return channel.add_filter(filter_type, mask, pattern, flow)

    # -----------------------------------------------------------------------
    # Frame parsers
    # -----------------------------------------------------------------------

    def _frame_j1939(self, raw: bytes) -> list:
        """
        Parse raw USB bytes into J1939 CAN frames.

        Expected wire format (as produced by DrewLinq firmware):
            [CAN_ID: 4 bytes LE][DLC: 1 byte][DATA: DLC bytes] repeated

        Args:
            raw: Raw bytes from USB interface.

        Returns:
            List of message dicts.
        """
        frames = []
        offset = 0
        ts = time.monotonic()

        while offset + 5 <= len(raw):
            try:
                can_id = struct.unpack_from("<I", raw, offset)[0]
                dlc = raw[offset + 4]
                offset += 5

                if dlc > 8:
                    # Invalid DLC — try to resync by advancing one byte
                    offset -= 4
                    continue

                if offset + dlc > len(raw):
                    break

                data = raw[offset: offset + dlc]
                offset += dlc

                frames.append({
                    "protocol": J1939,
                    "timestamp": ts,
                    "data": bytes(data),
                    "extra_data": {"can_id": can_id},
                })
            except struct.error:
                break

        return frames

    def _frame_j1708(self, raw: bytes) -> list:
        """
        Parse raw USB bytes into J1708 frames.

        Expected wire format:
            [LENGTH: 1 byte][DATA: LENGTH bytes] repeated
            (The DrewLinq firmware prepends a length byte to each J1708 message)

        Args:
            raw: Raw bytes from USB interface.

        Returns:
            List of message dicts.
        """
        frames = []
        offset = 0
        ts = time.monotonic()

        while offset + 1 <= len(raw):
            length = raw[offset]
            offset += 1

            if length == 0 or length > 21:  # J1708 max frame = 21 bytes
                continue

            if offset + length > len(raw):
                break

            data = raw[offset: offset + length]
            offset += length

            frames.append({
                "protocol": J1708,
                "timestamp": ts,
                "data": bytes(data),
                "extra_data": {},
            })

        return frames

    # -----------------------------------------------------------------------
    # Utility
    # -----------------------------------------------------------------------

    @staticmethod
    def _proto_name(protocol_id: int) -> str:
        names = {
            J1939: "J1939",
            J1708: "J1708",
            CAN: "CAN",
            ISO15765: "ISO15765",
            J1850VPW: "J1850VPW",
            J1850PWM: "J1850PWM",
            ISO9141: "ISO9141",
            ISO14230: "ISO14230",
        }
        return names.get(protocol_id, f"0x{protocol_id:02X}")

    def is_simulated(self) -> bool:
        """Return True if the underlying USB interface is in simulation mode."""
        return self._usb._simulated

    def __repr__(self) -> str:
        return (
            f"J2534Bridge(open={self._open}, "
            f"channels={len(self._channels)}, "
            f"simulated={self.is_simulated()})"
        )
