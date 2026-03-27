# Real-Time Multiplayer Game Networking Engine

A complete UDP-based multiplayer game networking engine built from scratch
using low-level sockets, with SSL/TLS security, client-side prediction,
entity interpolation, and real-time performance analysis.

> University Socket Programming Mini Project — demonstrates TCP/UDP,
> SSL/TLS, concurrency, custom protocol design, and performance evaluation.

---

## Features

| Feature | Implementation |
|---|---|
| UDP game transport | Raw `socket.SOCK_DGRAM`, custom 12-byte binary protocol |
| SSL/TLS security | `ssl.SSLContext` over TCP for encrypted session establishment |
| Multiple clients | Multi-threaded server: UDP recv + broadcast + SSL accept + maintenance |
| Client prediction | Immediate local input + `PredictionBuffer` replay on reconciliation |
| State sync | 20 Hz authoritative broadcast, server-side entity validation |
| Packet loss tolerance | Sequence numbers, prediction holds during loss, correction on recovery |
| Latency/jitter | Heartbeat RTT measurement, `MetricsCollector`, matplotlib graphs |
| Performance analysis | Automated multi-client simulation, CSV/JSON reports, 4-panel graphs |
| Network simulation | `ChaosSocket`: configurable loss %, delay, jitter, duplication |
| Terminal UI | ANSI arena display, WASD controls, live metrics HUD, chat |

---

## Architecture

```
multiplayer-game-engine/
├── run_server.py          ← START HERE (server entry point)
├── run_client.py          ← AND HERE   (client entry point)
│
├── server/
│   ├── server.py          ← GameServer: 4 threads, UDP + SSL/TCP
│   └── game_state.py      ← Authoritative world state (thread-safe)
│
├── client/
│   ├── client.py          ← GameClient: networking core
│   ├── prediction.py      ← Client-side prediction + reconciliation
│   ├── interpolation.py   ← Remote entity smooth interpolation
│   └── game_ui.py         ← Terminal arena UI (ANSI, WASD controls)
│
├── protocol/
│   ├── constants.py       ← Message types, ports, game constants
│   └── packets.py         ← pack/unpack, all make_* constructors
│
├── security/
│   ├── gen_certs.sh       ← Generate SSL certificate (Linux/Mac)
│   ├── gen_certs.bat      ← Generate SSL certificate (Windows)
│   └── gen_certs_python.py← Python fallback (pip install cryptography)
│
├── performance/
│   ├── metrics.py         ← RTT, jitter, loss, throughput collector
│   ├── simulate_loss.py   ← ChaosSocket (software network chaos)
│   └── analyze.py         ← Generate performance graphs (matplotlib)
│
├── tests/
│   ├── test_packets.py    ← Protocol unit tests (18 tests)
│   ├── test_prediction.py ← Prediction unit tests (14 tests)
│   ├── multi_client_sim.py← Simulate N clients automatically
│   └── test_chaos.py      ← Run all chaos scenarios in sequence
│
└── docs/
    ├── protocol_spec.md   ← Full wire protocol documentation
    └── architecture.md    ← System design documentation
```

---

## Quick Start (Localhost — same computer)

### Step 1 — Install Python

Requires **Python 3.10 or newer**.

```bash
python --version   # must be 3.10+
```

### Step 2 — Clone / download the project

```bash
git clone https://github.com/your-team/multiplayer-game-engine
cd multiplayer-game-engine
```

### Step 3 — Install optional dependencies

```bash
pip install -r requirements.txt
```

(Only matplotlib and cryptography — the entire networking engine uses stdlib only.)

### Step 4 — Generate SSL certificates

**Linux / Mac:**
```bash
cd security
bash gen_certs.sh
cd ..
```

**Windows:**
```cmd
cd security
gen_certs.bat
cd ..
```

**No openssl? Use Python:**
```bash
python security/gen_certs_python.py
```

You should now have `security/server.crt` and `security/server.key`.

### Step 5 — Start the server

Open a terminal and run:
```bash
python run_server.py
```

You should see:
```
============================================================
  Multiplayer Game Networking Engine — SERVER
============================================================
  UDP game port  : 9999
  SSL/TCP port   : 10000
  Tick rate      : 20 Hz
  Max clients    : 8
  Waiting for players...
============================================================
```

### Step 6 — Start one or more clients

Open a **new terminal** for each player:
```bash
python run_client.py
```

Or with a custom name:
```bash
python run_client.py --name Alice
python run_client.py --name Bob
```

You'll see the terminal arena:
```
  MULTIPLAYER GAME ENGINE    Player: player_a1b2c3

┌────────────────────────────────────────────────────────────────────────────────┐
│·········································@······································│
│·················●······················································│
│················································································│
└────────────────────────────────────────────────────────────────────────────────┘
  RTT: 2.3ms  Jitter: 0.4ms  Loss: 0.0%  Updates/s: 20.0  Corrections: 0
  Players online: 2  Pos: (400, 150)
  Controls: WASD=move  T=chat  M=metrics  Q=quit
```

`@` = your player, `●` = other players (colored)

### Controls

| Key | Action |
|-----|--------|
| `W` / `S` / `A` / `D` | Move up / down / left / right |
| `T` | Open chat (type message, press Enter to send) |
| `M` | Print current performance metrics |
| `Q` | Quit |

---

## LAN Multiplayer (two different laptops)

### On the HOST machine (runs the server):

**Step 1** — Find your local IP address:
```bash
# Linux/Mac:
ip addr show     # or: hostname -I
ifconfig         # look for inet 192.168.x.x

# Windows:
ipconfig         # look for IPv4 Address: 192.168.x.x
```
Note your IP — e.g. `192.168.1.5`

**Step 2** — Copy `security/server.crt` to a shared location (you'll need
to copy it to the other laptop too — see below).

**Step 3** — Start the server bound to ALL interfaces:
```bash
python run_server.py --host 0.0.0.0
```

`0.0.0.0` means "listen on all network interfaces" — this allows LAN connections.

**Step 4** — Make sure your firewall allows the ports:
```bash
# Linux (ufw):
sudo ufw allow 9999/udp
sudo ufw allow 10000/tcp

# Mac: System Preferences → Security → Firewall → allow Python
# Windows: Windows Defender Firewall → allow Python
```

---

### On EACH CLIENT machine (players):

**Step 1** — Copy the entire project to the client machine (or just `server.crt`):

The client needs `security/server.crt` from the server machine for SSL
verification. Options:

```bash
# Option A: copy just the cert file
scp user@192.168.1.5:~/multiplayer-game-engine/security/server.crt security/

# Option B: copy the whole project folder
scp -r user@192.168.1.5:~/multiplayer-game-engine .

# Option C: use a USB drive / shared folder
```

**Step 2** — Connect to the server using the HOST's IP:
```bash
python run_client.py --host 192.168.1.5
python run_client.py --host 192.168.1.5 --name PlayerName
```

That's it! Both players should see each other in the arena.

---

### Quick LAN check (can the client reach the server?)

Before running the full client, test connectivity:
```bash
# From client machine:
ping 192.168.1.5                         # basic network check
openssl s_client -connect 192.168.1.5:10000  # test SSL port
```

---

## Running Tests

### Unit tests (no server needed):
```bash
# Test protocol layer (18 tests)
python -m tests.test_packets

# Test prediction/reconciliation (14 tests)
python -m tests.test_prediction
```

### Integration tests (server must be running):
```bash
# Start server first:
python run_server.py

# In another terminal — simulate 4 clients for 30 seconds:
python -m tests.multi_client_sim --clients 4 --duration 30

# Simulate with 10% packet loss and 50ms delay:
python -m tests.multi_client_sim --clients 4 --duration 30 --loss 0.1 --delay 50

# Run ALL chaos scenarios automatically (takes ~2 minutes):
python -m tests.test_chaos
```

### Performance analysis:
```bash
# After running any client session (metrics.json is auto-saved):
python -m performance.analyze

# Generates: docs/performance_report.png (4-panel graph)
```

---

## Performance Evaluation

### Expected results on localhost:

| Metric | Expected value |
|---|---|
| Avg RTT | 1–5 ms |
| Jitter | < 1 ms |
| State updates/s | ~20 (= TICK_RATE) |
| Packet loss | 0% |
| Corrections | 0 |

### With simulated network conditions:

```bash
python -m tests.multi_client_sim --clients 4 --duration 30 \
       --loss 0.1 --delay 50 --jitter 20
```

| Metric | Baseline | 10% loss + 50ms delay |
|---|---|---|
| Avg RTT | ~3ms | ~105ms |
| Jitter | <1ms | ~15ms |
| State updates/s | 20.0 | ~18.5 |
| Corrections | 0 | moderate |

The engine continues to function correctly under all conditions —
clients never freeze, position only corrects smoothly.

---

## How the Security Works

```
Client                              Server
  |                                   |
  |── TCP SYN ──────────────────────► |
  |◄─ TCP SYN-ACK ─────────────────── |
  |── TCP ACK ──────────────────────► |   ← TCP connection established
  |                                   |
  |── TLS ClientHello ──────────────► |
  |◄─ TLS ServerHello + Certificate ─ |   ← Server sends server.crt
  |── Verify certificate ─────────── |   ← Client checks cert
  |── TLS Finished ─────────────────► |   ← Session keys derived
  |◄─ TLS Finished ─────────────────  |   ← Encrypted channel ready
  |                                   |
  |═══ All data below is ENCRYPTED ═══|
  |── JOIN {client_id, udp_port} ───► |   ← Encrypted JOIN
  |◄─ ACK {status: ok} ─────────────  |   ← Encrypted ACK
  |                                   |
  |── TCP FIN (close) ──────────────► |   ← SSL/TCP done
  |                                   |
  |══════ UDP game traffic starts ════|   ← Server knows our UDP addr
```

---

## Troubleshooting

| Problem | Solution |
|---|---|
| `Connection refused` | Start the server first: `python run_server.py` |
| `SSL certificate error` | Regenerate certs: `bash security/gen_certs.sh` |
| Client can't reach server on LAN | Use `--host 0.0.0.0` on server, check firewall |
| `ModuleNotFoundError` | Run from project root: `cd multiplayer-game-engine` |
| Terminal UI looks broken | Resize terminal to at least 90 columns wide |
| `Address already in use` | Kill old server process: `pkill -f run_server.py` |
| No metrics.json for analysis | Run a client session first, then analyze |

---

## Team

| Member | Contribution |
|---|---|
| Member 1 | Networking layer (`server/`, `protocol/`), SSL/TLS (`security/`) |
| Member 2 | Game state (`server/game_state.py`), prediction + interpolation (`client/`) |
| Member 3 | Performance analysis (`performance/`), testing (`tests/`), documentation (`docs/`) |

---

## References

- RFC 768 — UDP
- RFC 5246 — TLS 1.2
- RFC 3550 — RTP (jitter definition)
- Valve Developer Wiki — Source Multiplayer Networking (prediction/reconciliation)
- Quake III Arena Networking Model (Glenn Fiedler)
