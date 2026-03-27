# Architecture Documentation
## Multiplayer Game Networking Engine

---

## 1. System Overview

This project implements a real-time multiplayer game networking engine
from scratch using low-level UDP and TCP sockets.

```
┌─────────────────────────────────────────────────────┐
│              SECURE SESSION LAYER (SSL/TLS)         │
│      Client ──TCP+SSL──► Server  (JOIN only)        │
└─────────────────────────────────────────────────────┘
┌─────────────────────────────────────────────────────┐
│              GAME DATA LAYER (UDP)                  │
│  Client ──INPUT──►  Server  ◄──INPUT── Client       │
│  Client ◄──STATE── Server  ──STATE──► Client        │
│  Client ──♥──────► Server  ◄──♥────── Client        │
└─────────────────────────────────────────────────────┘
```

---

## 2. Server Architecture

The server is multi-threaded with one thread per concern:

```
GameServer
├── Thread 1: SSL/TCP Accept Loop
│   └── spawns: SSL Handshake Thread (per client, short-lived)
│       - verifies TLS connection
│       - processes JOIN packet
│       - registers UDP routing entry
│       - sends ACK and closes TCP connection
│
├── Thread 2: UDP Receive Loop
│   - recvfrom() on a single UDP socket
│   - dispatches by message type:
│     - INPUT    → GameState.apply_input()
│     - HEARTBEAT → echo back
│     - LEAVE    → remove client
│     - CHAT     → relay to all
│
├── Thread 3: Broadcast Loop (game loop, 20 Hz)
│   - GameState.snapshot() → pack_packet(MSG_STATE)
│   - sendto() to every registered client address
│
└── Thread 4: Maintenance Loop (every 5s)
    - GameState.remove_timed_out()
    - prints stats
```

### Shared State (thread safety)
- `GameState._players` dict — protected by `threading.Lock()`
- `_addr_to_id`, `_id_to_addr` routing tables — protected by `threading.Lock()`
- `_seq` counter — protected by `threading.Lock()`

---

## 3. Client Architecture

```
GameClient
├── SSL/TCP connect() — one-shot session establishment
│
├── Thread 1: UDP Receive Loop
│   - recvfrom() on UDP socket
│   - STATE  → reconcile own pos + update RemoteEntities
│   - ACK    → prune PredictionBuffer
│   - HB     → record RTT in MetricsCollector
│   - CORRECTION → force_correction()
│
├── Thread 2: Heartbeat Loop (1 Hz)
│   - send HEARTBEAT, record send time
│
└── Main thread / UI thread
    - reads keyboard input
    - calls send_input(dx, dy)
      ├── LocalPlayer.apply_local_input()  ← IMMEDIATE prediction
      └── sendto(INPUT packet)             ← send to server
```

---

## 4. Client-Side Prediction

```
Frame N:
  Player presses W
  ├── apply locally:  player.y -= 5    (instant, no lag)
  ├── store in buffer: PendingInput(seq=42, dx=0, dy=-5)
  └── send UDP INPUT(seq=42, dx=0, dy=-5) → server

...50ms later, server state arrives...

Server STATE says: player.y = 295
Our buffer has pending inputs: [seq=42 dy=-5]
Reconcile:
  ├── start from server: y=295
  ├── replay seq=42: y = 295-5 = 290
  ├── predicted: y=290, our local: y=290
  └── error = 0 → no correction needed ✓

If packet was lost and we predicted too far:
  ├── next STATE says: y=285
  ├── replay pending inputs: y = 280
  ├── our local: y=270  (two un-ACKed inputs ahead)
  ├── error = 10px > threshold (3px) → CORRECTION
  └── snap to 280
```

---

## 5. Entity Interpolation

Remote players are rendered 100ms in the past, smoothly interpolated
between the two most recent received positions:

```
Time:    t=0ms    t=50ms   t=100ms  t=150ms  t=200ms
Server:  [pos A]           [pos B]           [pos C]
Render:           [A→B lerp]        [B→C lerp]

Render time = now - 100ms
Find snapshots bracketing render_time: A and B
alpha = (render_time - t_A) / (t_B - t_A)
draw_x = A.x + alpha * (B.x - A.x)
```

---

## 6. Security Model

### SSL/TLS (session layer)
- Protocol: TLS 1.2/1.3 (Python ssl module, PROTOCOL_TLS_SERVER)
- Certificate: RSA 2048-bit, self-signed (demo) or CA-signed (production)
- Used ONLY for JOIN handshake (once per session)
- Protects: player ID registration, server→client session token

### UDP (game layer)
- Sequence numbers prevent replay attacks and packet injection
- Server validates all player IDs against the SSL-registered list
- Server clamps all movement values — speed hacks are impossible
- Unknown UDP senders are silently ignored

### For production use, extend with:
- DTLS (TLS over UDP) for encrypting game traffic
- Player authentication (token from SSL JOIN used in every UDP packet)
- Rate limiting (max inputs per second per client)

---

## 7. Performance Design

| Target | Design choice |
|---|---|
| Low latency | UDP, no head-of-line blocking |
| High throughput | Single UDP recv loop, no per-packet threads |
| Smooth rendering | 100ms interpolation buffer |
| Correctness | Authoritative server, client reconciliation |
| Bandwidth | Compressed state packets, 20 Hz broadcast |
| Scalability | Stateless UDP routing, interest management hook |
