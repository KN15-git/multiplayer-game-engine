# Protocol Specification
## Multiplayer Game Networking Engine

---

## 1. Overview

All communication uses a **custom binary wire protocol** with a 12-byte
fixed header followed by a variable-length JSON payload.

Transport:
- **UDP** (port 9999) — game traffic (inputs, state, heartbeats)
- **SSL/TCP** (port 10000) — session establishment (JOIN only)

---

## 2. Packet Wire Format

```
Bytes  0      : msg_type   (uint8, big-endian)  — message type constant
Bytes  1–4    : seq_num    (uint32, big-endian) — sender's sequence number
Bytes  5–8    : timestamp  (uint32, big-endian) — Unix time ms (low 32 bits)
Bytes  9–10   : pay_len    (uint16, big-endian) — length of payload in bytes
Byte   11     : flags      (uint8)              — bitmask
Bytes  12–N   : payload    (UTF-8 JSON, optionally zlib-compressed)
```

Total header size: **12 bytes**

Python struct format: `'!B I I H B'`

---

## 3. Message Types

| Hex  | Name        | Direction            | Transport  | Description                          |
|------|-------------|----------------------|------------|--------------------------------------|
| 0x01 | JOIN        | Client → Server      | SSL/TCP    | Register player, provide UDP port    |
| 0x02 | LEAVE       | Client → Server      | UDP        | Graceful disconnect                  |
| 0x03 | INPUT       | Client → Server      | UDP        | Player movement delta (dx, dy)       |
| 0x04 | STATE       | Server → All clients | UDP        | Full world snapshot                  |
| 0x05 | ACK         | Bidirectional        | UDP        | Acknowledge a RELIABLE packet        |
| 0x06 | HEARTBEAT   | Bidirectional        | UDP        | Ping/pong for RTT measurement        |
| 0x07 | CORRECTION  | Server → Client      | UDP        | Force position correction            |
| 0x08 | CHAT        | Client ↔ Server      | UDP        | Chat message relay                   |

---

## 4. Flags Bitmask

| Bit | Name        | Value | Meaning                                    |
|-----|-------------|-------|--------------------------------------------|
| 0   | RELIABLE    | 0x01  | Receiver should send ACK for this packet   |
| 1   | COMPRESSED  | 0x02  | Payload is zlib-compressed (level 1)       |

---

## 5. Payload Schemas

### JOIN (0x01)
```json
{
  "client_id": "player_abc123",
  "udp_port":  54321
}
```
Server response (ACK, 0x05):
```json
{
  "status":    "ok",
  "client_id": "player_abc123",
  "tick_rate": 20,
  "arena_w":   800,
  "arena_h":   600
}
```

### INPUT (0x03)
```json
{
  "client_id": "player_abc123",
  "dx":        3.5,
  "dy":       -2.1
}
```
- `dx`, `dy` are clamped to `[-PLAYER_SPEED, +PLAYER_SPEED]` (5.0 px) server-side
- Always sent with `FLAG_RELIABLE` — server ACKs with the input's seq_num

### STATE (0x04)
```json
{
  "tick": 1234,
  "ts":   1700000000000,
  "players": [
    {"id": "player_abc", "x": 245.5, "y": 310.2, "score": 3, "color": "#e74c3c"},
    {"id": "player_xyz", "x": 500.0, "y": 150.0, "score": 1, "color": "#3498db"}
  ]
}
```
- Sent to all clients at `TICK_RATE` Hz (20 Hz = every 50ms)
- Always sent with `FLAG_COMPRESSED` (zlib, level 1)
- Clients use this to reconcile own position and update remote entities

### HEARTBEAT (0x06)
Client sends:
```json
{"client_id": "player_abc"}
```
Server echoes back:
```json
{"client_id": "player_abc", "echo_ts": 1700000000000}
```
RTT = `now_ms - echo_ts` (milliseconds)

### CORRECTION (0x07)
```json
{
  "client_id": "player_abc",
  "x": 300.0,
  "y": 400.0
}
```
Client snaps to this position and clears its prediction buffer.

---

## 6. Session Flow

```
Client                          Server
  |                               |
  |──SSL/TCP CONNECT──────────────►|  TLS handshake
  |◄──TLS HANDSHAKE COMPLETE──────|
  |                               |
  |──JOIN (0x01)──────────────────►|  Over SSL/TCP (encrypted)
  |                                |  Server registers UDP addr
  |◄──ACK {status:ok} (0x05)──────|  Over SSL/TCP
  |                               |
  |  SSL/TCP connection CLOSES    |
  |                               |
  |══════ UDP game traffic ═══════|
  |                               |
  |──INPUT (0x03) seq=1──────────►|  Player moves
  |──INPUT (0x03) seq=2──────────►|
  |──HEARTBEAT (0x06) seq=3──────►|
  |                               |
  |◄──STATE (0x04)────────────────|  Broadcast to all clients
  |◄──ACK (0x05) ack_seq=1────────|  ACK for reliable INPUT
  |◄──HEARTBEAT echo_ts=...───────|  Ping reply
  |                               |
  |──LEAVE (0x02)────────────────►|  Graceful disconnect
```

---

## 7. Sequence Numbers & Reliability

### Sequence numbers (per-sender, monotonically increasing)
- Every packet carries the sender's current sequence number
- Receiver tracks `last_seq` per client
- Packets with `seq <= last_seq` are silently discarded (duplicates/reorder)

### Reliability (FLAG_RELIABLE)
- Only INPUT packets are sent reliably (game inputs must be processed exactly once)
- Server sends ACK with `ack_seq = seq_of_input`
- Client's `PredictionBuffer` is pruned on receipt of ACK

### Packet loss tolerance
- Game state (STATE packets) are NOT reliably sent — stale state is useless
- Client prediction keeps the game running during loss
- On next STATE arrival, reconciliation corrects any drift
- Heartbeat loss is tracked: sustained silence triggers client removal

---

## 8. Update Rate Optimization

| Optimization | Implementation |
|---|---|
| Delta states | Only changed fields included (future: diff-based) |
| Compression  | FLAG_COMPRESSED on all STATE packets |
| Rate scaling | Broadcast skipped if no clients connected |
| Heartbeat    | 1 Hz (not every frame) to measure RTT |
| ACK batching | One ACK per INPUT (not per tick) |
