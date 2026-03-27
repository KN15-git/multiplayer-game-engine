# =============================================================================
# protocol/packets.py
# Place this file at:  multiplayer-game-engine/protocol/packets.py
#
# Defines the custom binary wire protocol used for ALL communication.
#
# PACKET STRUCTURE (12-byte fixed header + variable JSON payload):
#
#  Byte 0      : msg_type  (uint8)   — message type constant
#  Bytes 1-4   : seq_num   (uint32)  — sequence number (big-endian)
#  Bytes 5-8   : timestamp (uint32)  — Unix time in milliseconds (low 32 bits)
#  Bytes 9-10  : pay_len   (uint16)  — length of payload in bytes
#  Byte 11     : flags     (uint8)   — bitmask (RELIABLE, COMPRESSED, etc.)
#  Bytes 12+   : payload   (bytes)   — UTF-8 JSON, optionally zlib-compressed
#
# WHY CUSTOM PROTOCOL?
#   - Full control over byte layout (demonstrates low-level socket knowledge)
#   - Minimal overhead: 12-byte header vs HTTP/WebSocket which add 100s of bytes
#   - Sequence number enables duplicate detection and reordering
#   - Timestamp enables RTT measurement without extra round trips
# =============================================================================

import struct
import json
import zlib
import time

from protocol.constants import (
    MSG_JOIN, MSG_LEAVE, MSG_INPUT, MSG_STATE,
    MSG_ACK, MSG_HEARTBEAT, MSG_CORRECTION, MSG_CHAT,
    FLAG_RELIABLE, FLAG_COMPRESSED
)

# struct format string — '!' = network byte order (big-endian)
# B=uint8, I=uint32, H=uint16
_HEADER_FMT  = '!B I I H B'
HEADER_SIZE  = struct.calcsize(_HEADER_FMT)   # always 12 bytes


# ── Core pack / unpack ────────────────────────────────────────────────────────

def pack_packet(msg_type: int, seq: int, payload: dict,
                flags: int = 0) -> bytes:
    """
    Serialize a packet to bytes ready for sendto().

    Args:
        msg_type : one of the MSG_* constants
        seq      : monotonically increasing sequence number per sender
        payload  : dict — will be JSON-encoded
        flags    : bitmask of FLAG_* constants

    Returns:
        bytes — header + payload
    """
    body = json.dumps(payload, separators=(',', ':')).encode('utf-8')

    # Optional zlib compression (FLAG_COMPRESSED)
    if flags & FLAG_COMPRESSED:
        compressed = zlib.compress(body, level=1)   # level 1 = fast
        if len(compressed) < len(body):             # only use if it actually shrinks
            body = compressed
        else:
            flags &= ~FLAG_COMPRESSED               # revert flag if no benefit

    # Timestamp: lower 32 bits of milliseconds since epoch
    ts_ms = int(time.time() * 1000) & 0xFFFFFFFF

    header = struct.pack(_HEADER_FMT, msg_type, seq, ts_ms, len(body), flags)
    return header + body


def unpack_packet(data: bytes) -> tuple:
    """
    Deserialize bytes from recvfrom() into packet components.

    Returns:
        (msg_type, seq, timestamp_ms, flags, payload_dict)

    Raises:
        ValueError if data is too short or JSON is malformed
    """
    if len(data) < HEADER_SIZE:
        raise ValueError(f"Packet too short: {len(data)} bytes (need {HEADER_SIZE})")

    msg_type, seq, ts_ms, pay_len, flags = struct.unpack(
        _HEADER_FMT, data[:HEADER_SIZE]
    )

    body = data[HEADER_SIZE: HEADER_SIZE + pay_len]

    # Decompress if flagged
    if flags & FLAG_COMPRESSED:
        body = zlib.decompress(body)

    try:
        payload = json.loads(body.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ValueError(f"Bad payload: {e}")

    return msg_type, seq, ts_ms, flags, payload


# ── Convenience constructors ──────────────────────────────────────────────────
# Each function builds a ready-to-send bytes object for a specific message type.

def make_join(seq: int, client_id: str, udp_port: int) -> bytes:
    """
    JOIN packet — sent by client over SSL/TCP to register with the server.
    Includes the client's UDP port so the server knows where to send game data.
    """
    return pack_packet(MSG_JOIN, seq, {
        'client_id': client_id,
        'udp_port':  udp_port
    })


def make_leave(seq: int, client_id: str) -> bytes:
    """LEAVE packet — sent by client over UDP before disconnecting."""
    return pack_packet(MSG_LEAVE, seq, {'client_id': client_id})


def make_input(seq: int, client_id: str, dx: float, dy: float) -> bytes:
    """
    INPUT packet — sent by client over UDP every time the player moves.
    Marked RELIABLE so the server ACKs it (used for reconciliation).
    dx, dy are clamped to [-PLAYER_SPEED, +PLAYER_SPEED] before sending.
    """
    return pack_packet(MSG_INPUT, seq, {
        'client_id': client_id,
        'dx':        round(dx, 4),
        'dy':        round(dy, 4)
    }, flags=FLAG_RELIABLE)


def make_ack(seq: int, ack_seq: int) -> bytes:
    """ACK packet — confirms receipt of a RELIABLE packet."""
    return pack_packet(MSG_ACK, seq, {'ack_seq': ack_seq})


def make_heartbeat(seq: int, client_id: str) -> bytes:
    """
    HEARTBEAT packet — sent by client every HEARTBEAT_INTERVAL seconds.
    Server echoes it back; RTT = now - original send time.
    """
    return pack_packet(MSG_HEARTBEAT, seq, {'client_id': client_id})


def make_state(seq: int, snapshot: dict) -> bytes:
    """
    STATE packet — sent by server to all clients at TICK_RATE Hz.
    Contains the full authoritative world snapshot.
    Compressed to reduce bandwidth at scale.
    """
    return pack_packet(MSG_STATE, seq, snapshot, flags=FLAG_COMPRESSED)


def make_correction(seq: int, client_id: str, x: float, y: float) -> bytes:
    """
    CORRECTION packet — server forces a client to a specific position.
    Sent when reconciliation detects a large mismatch.
    """
    return pack_packet(MSG_CORRECTION, seq, {
        'client_id': client_id,
        'x': x,
        'y': y
    })


def make_chat(seq: int, client_id: str, message: str) -> bytes:
    """CHAT packet — relayed by server to all clients."""
    return pack_packet(MSG_CHAT, seq, {
        'client_id': client_id,
        'message':   message[:200]   # cap length
    })
