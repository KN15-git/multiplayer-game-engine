# =============================================================================
# protocol/constants.py
# Place this file at:  multiplayer-game-engine/protocol/constants.py
#
# Shared constants used by BOTH server and client.
# Change SERVER_HOST to the server machine's IP when playing over LAN.
# =============================================================================

# ── Message type identifiers (1 byte each) ──────────────────────────────────
MSG_JOIN        = 0x01   # Client → Server : join request (sent over SSL/TCP)
MSG_LEAVE       = 0x02   # Client → Server : graceful disconnect
MSG_INPUT       = 0x03   # Client → Server : player movement input
MSG_STATE       = 0x04   # Server → Client : full world state snapshot
MSG_ACK         = 0x05   # Bidirectional   : acknowledgement
MSG_HEARTBEAT   = 0x06   # Bidirectional   : ping/pong for RTT measurement
MSG_CORRECTION  = 0x07   # Server → Client : forced position correction
MSG_CHAT        = 0x08   # Client → Server → Clients : chat message

# ── Packet flags (1 byte, bitmask) ──────────────────────────────────────────
FLAG_NONE       = 0x00
FLAG_RELIABLE   = 0x01   # Receiver should ACK this packet
FLAG_COMPRESSED = 0x02   # Payload is zlib-compressed

# ── Network configuration ────────────────────────────────────────────────────
# For LAN multiplayer: change SERVER_HOST to the host machine's local IP
# e.g. SERVER_HOST = '192.168.1.5'
SERVER_HOST     = '10.20.202.3'
SERVER_UDP_PORT = 9999   # UDP game traffic port
SERVER_TCP_PORT = 10000  # SSL/TCP session port (UDP_PORT + 1)

# ── Game / protocol settings ─────────────────────────────────────────────────
TICK_RATE        = 20       # State broadcasts per second (20 Hz)
MAX_CLIENTS      = 8        # Maximum simultaneous players
BUFFER_SIZE      = 4096     # UDP receive buffer in bytes
CLIENT_TIMEOUT   = 60.0     # Seconds before a silent client is removed
HEARTBEAT_INTERVAL = 1.0    # Seconds between heartbeat pings

# ── Game world ────────────────────────────────────────────────────────────────
ARENA_WIDTH     = 800
ARENA_HEIGHT    = 600
PLAYER_SPEED    = 5.0       # Max pixels per input event
