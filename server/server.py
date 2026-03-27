# =============================================================================
# server/server.py
# Place this file at:  multiplayer-game-engine/server/server.py
#
# The main game server. Run this first before any clients connect.
#
# ARCHITECTURE:
#   This server uses THREE concurrent threads:
#
#   1. SSL/TCP Accept Thread  — waits for new client connections on TCP port
#      └─ spawns one short-lived SSL Handshake Thread per new client
#         (registers the client's UDP address, sends back confirmation)
#
#   2. UDP Receive Thread     — single loop reading all incoming UDP datagrams
#      (handles: INPUT, HEARTBEAT, LEAVE from all clients)
#
#   3. Broadcast Thread       — ticks at TICK_RATE Hz, sends world state to all
#
#   4. Maintenance Thread     — runs every 5s, removes timed-out clients
#
# WHY UDP FOR GAME TRAFFIC?
#   UDP has no built-in ordering, delivery guarantee, or connection overhead.
#   For real-time games this is BETTER than TCP because:
#   - No head-of-line blocking (stale packet can't block newer packets)
#   - Lower latency (no ACK before next send)
#   - We implement our own lightweight reliability only where needed
#
# WHY SSL/TCP FOR SESSION SETUP?
#   The initial JOIN must be authenticated and encrypted to prevent:
#   - IP spoofing (attacker pretending to be another player)
#   - Eavesdropping on player credentials
#   TCP + SSL handles this perfectly; we only pay the overhead ONCE per session.
# =============================================================================

import socket
import ssl
import threading
import time
import logging
import sys
import os

# Make sure project root is on path when running as script
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol.constants import (
    SERVER_HOST, SERVER_UDP_PORT, SERVER_TCP_PORT,
    MSG_JOIN, MSG_LEAVE, MSG_INPUT, MSG_HEARTBEAT, MSG_CHAT,
    MSG_ACK, FLAG_RELIABLE,
    BUFFER_SIZE, MAX_CLIENTS, CLIENT_TIMEOUT, TICK_RATE
)
from protocol.packets import (
    unpack_packet, make_ack, make_state, make_heartbeat, pack_packet,
    make_correction, MSG_ACK, MSG_STATE
)
from server.game_state import GameState

# ── Logging setup ─────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s  [SERVER]  %(levelname)-8s  %(message)s',
    datefmt='%H:%M:%S'
)
log = logging.getLogger(__name__)


class GameServer:
    """
    UDP multiplayer game server with SSL/TLS session establishment.

    Usage:
        server = GameServer()
        server.start()   # blocks until Ctrl+C
    """

    def __init__(self,
                 host: str = SERVER_HOST,
                 udp_port: int = SERVER_UDP_PORT,
                 tcp_port: int = SERVER_TCP_PORT):

        self.host     = host
        self.udp_port = udp_port
        self.tcp_port = tcp_port

        # ── UDP socket for all game traffic ───────────────────────────────────
        # AF_INET = IPv4,  SOCK_DGRAM = UDP
        self.udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        # Set receive timeout so the recv loop can check self._running
        self.udp_sock.settimeout(1.0)
        self.udp_sock.bind((host, udp_port))
        log.info(f"UDP socket bound to {host}:{udp_port}")

        # ── TCP socket for SSL session establishment ───────────────────────────
        self.tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.tcp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.tcp_sock.bind((host, tcp_port))
        self.tcp_sock.listen(MAX_CLIENTS)
        self.tcp_sock.settimeout(1.0)
        log.info(f"TCP socket bound to {host}:{tcp_port}")

        # ── SSL context (server side) ──────────────────────────────────────────
        # TLS_SERVER means this socket will perform the server role in handshake
        self.ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        # Load our self-signed certificate and private key
        cert_path = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                                 'security', 'server.crt')
        key_path  = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                                 'security', 'server.key')
        self.ssl_ctx.load_cert_chain(cert_path, key_path)
        log.info("SSL context loaded (cert + key)")

        # ── Routing tables (protected by _lock) ───────────────────────────────
        # UDP is connectionless — we identify clients by (ip, port) address
        self._addr_to_id: dict[tuple, str] = {}   # (ip,port) → client_id
        self._id_to_addr: dict[str, tuple] = {}   # client_id → (ip,port)
        self._lock = threading.Lock()

        self.game_state = GameState()

        self._seq     = 0
        self._seq_lock = threading.Lock()
        self._running = False

    # ── Sequence number ───────────────────────────────────────────────────────

    def _next_seq(self) -> int:
        with self._seq_lock:
            self._seq += 1
            return self._seq

    # ══════════════════════════════════════════════════════════════════════════
    # THREAD 1 — SSL/TCP Accept Loop
    # Waits for new TCP connections. Each connection gets its own thread
    # for the brief SSL handshake + JOIN processing.
    # ══════════════════════════════════════════════════════════════════════════

    def _tcp_accept_loop(self):
        log.info(f"SSL/TCP accept loop started on port {self.tcp_port}")
        while self._running:
            try:
                conn, addr = self.tcp_sock.accept()
            except socket.timeout:
                continue    # check self._running and loop
            except OSError:
                break

            # Wrap the raw TCP socket in SSL
            # This performs the TLS handshake transparently
            try:
                ssl_conn = self.ssl_ctx.wrap_socket(conn, server_side=True)
            except ssl.SSLError as e:
                log.warning(f"SSL handshake failed from {addr}: {e}")
                conn.close()
                continue

            # Each client JOIN is handled in its own daemon thread
            t = threading.Thread(
                target=self._handle_ssl_join,
                args=(ssl_conn, addr),
                daemon=True,
                name=f"ssl-{addr[0]}:{addr[1]}"
            )
            t.start()

    def _handle_ssl_join(self, ssl_conn: ssl.SSLSocket, tcp_addr: tuple):
        """
        Process a single client's JOIN request over SSL/TCP.

        This is the SECURITY LAYER:
        - All data is encrypted by TLS
        - Server certificate proves server identity
        - Client sends its player ID and UDP port
        - Server registers the UDP (ip, port) → client_id mapping
        - Server replies with ACK (also encrypted)
        """
        try:
            data = ssl_conn.recv(BUFFER_SIZE)
            if not data:
                return

            msg_type, seq, ts, flags, payload = unpack_packet(data)

            if msg_type != MSG_JOIN:
                log.warning(f"Expected JOIN from {tcp_addr}, got {msg_type:#x}")
                return

            client_id = payload.get('client_id', '')
            udp_port  = payload.get('udp_port', self.udp_port)

            if not client_id:
                log.warning(f"JOIN missing client_id from {tcp_addr}")
                return

            # The client's UDP address uses the same IP as their TCP connection
            udp_addr = (tcp_addr[0], udp_port)

            with self._lock:
                # Reject if server is full
                if (len(self._id_to_addr) >= MAX_CLIENTS and
                        client_id not in self._id_to_addr):
                    reject = pack_packet(MSG_ACK, self._next_seq(),
                                        {'status': 'full'})
                    ssl_conn.sendall(reject)
                    log.warning(f"Server full — rejected {client_id}")
                    return

                # Register the routing entries
                self._addr_to_id[udp_addr] = client_id
                self._id_to_addr[client_id] = udp_addr

            self.game_state.add_player(client_id)

            log.info(f"✓ JOIN accepted: {client_id}  UDP={udp_addr}")

            # Send ACK back over the encrypted SSL channel
            ack = pack_packet(MSG_ACK, self._next_seq(), {
                'status':    'ok',
                'client_id': client_id,
                'tick_rate': TICK_RATE,
                'arena_w':   800,
                'arena_h':   600
            })
            ssl_conn.sendall(ack)

        except Exception as e:
            log.error(f"SSL JOIN handler error from {tcp_addr}: {e}")
        finally:
            ssl_conn.close()   # SSL/TCP connection is only used for JOIN

    # ══════════════════════════════════════════════════════════════════════════
    # THREAD 2 — UDP Receive Loop
    # Single thread reading ALL incoming UDP datagrams.
    # Fast: no I/O waiting, just recvfrom → parse → act → loop.
    # ══════════════════════════════════════════════════════════════════════════

    def _udp_recv_loop(self):
        log.info("UDP receive loop started")
        while self._running:
            try:
                data, addr = self.udp_sock.recvfrom(BUFFER_SIZE)
            except socket.timeout:
                continue
            except OSError:
                break

            try:
                self._handle_udp_packet(data, addr)
            except Exception as e:
                log.debug(f"Packet handling error from {addr}: {e}")

    def _handle_udp_packet(self, data: bytes, addr: tuple):
        """Dispatch one received UDP datagram to the correct handler."""
        msg_type, seq, ts_ms, flags, payload = unpack_packet(data)

        # Look up which client this address belongs to
        # FIRST handle JOIN (before lookup)
        if msg_type == MSG_JOIN:
            client_id = payload.get('client_id')
            udp_addr = addr

            with self._lock:
                self._addr_to_id[udp_addr] = client_id
                self._id_to_addr[client_id] = udp_addr

            self.game_state.add_player(client_id)
            log.info(f"✓ UDP JOIN: {client_id} {udp_addr}")
            return

        # THEN do normal lookup
        with self._lock:
            client_id = self._addr_to_id.get(addr)

        if client_id is None:
            log.debug(f"Packet from unknown addr {addr} — ignoring")
            return

        if msg_type == MSG_INPUT:
            self._handle_input(client_id, seq, flags, payload, addr)

        elif msg_type == MSG_HEARTBEAT:
            self._handle_heartbeat(client_id, seq, ts_ms, addr)

        elif msg_type == MSG_LEAVE:
            self._handle_leave(client_id, addr)

        elif msg_type == MSG_CHAT:
            self._handle_chat(client_id, payload)

    def _handle_input(self, client_id: str, seq: int, flags: int,
                      payload: dict, addr: tuple):
        """Process a player movement input."""
        dx = float(payload.get('dx', 0))
        dy = float(payload.get('dy', 0))

        applied = self.game_state.apply_input(client_id, seq, dx, dy)

        # If the packet requested an ACK, send one back
        if flags & FLAG_RELIABLE:
            ack = make_ack(self._next_seq(), seq)
            self.udp_sock.sendto(ack, addr)

    def _handle_heartbeat(self, client_id: str, seq: int,
                      ts_ms: int, addr: tuple):
        """
        Echo the heartbeat back to the client AND update last_seen
        so the server knows the client is still alive.
        """

        # update player's last_seen timestamp
        with self.game_state._lock:
            player = self.game_state._players.get(client_id)
            if player:
                player.last_seen = time.time()

        # send heartbeat response
        hb = pack_packet(0x06, self._next_seq(), {
            'client_id': client_id,
            'echo_ts': ts_ms
        })

        self.udp_sock.sendto(hb, addr)
        
    def _handle_leave(self, client_id: str, addr: tuple):
            """Handle a graceful disconnect."""
            self.game_state.remove_player(client_id)
            with self._lock:
                self._addr_to_id.pop(addr, None)
                self._id_to_addr.pop(client_id, None)
            log.info(f"← LEAVE: {client_id}")
            
    def _handle_chat(self, sender_id: str, payload: dict):
        """Relay chat message to all clients."""
        msg = payload.get('message', '')[:200]
        broadcast_pkt = pack_packet(0x08, self._next_seq(), {
            'from':    sender_id,
            'message': msg
        })
        with self._lock:
            addrs = list(self._id_to_addr.values())
        for addr in addrs:
            try:
                self.udp_sock.sendto(broadcast_pkt, addr)
            except Exception:
                pass

    # ══════════════════════════════════════════════════════════════════════════
    # THREAD 3 — State Broadcast Loop
    # Ticks at TICK_RATE Hz, sends the full world state to every connected client.
    # This is the core "game loop" on the server side.
    # ══════════════════════════════════════════════════════════════════════════

    def _broadcast_loop(self):
        log.info(f"Broadcast loop started at {TICK_RATE} Hz")
        interval = 1.0 / TICK_RATE   # seconds per tick (0.05s at 20 Hz)

        while self._running:
            tick_start = time.perf_counter()

            # Take a snapshot of the current authoritative state
            snapshot = self.game_state.snapshot()

            # Only broadcast if there are connected clients
            with self._lock:
                addrs = list(self._id_to_addr.values())

            if addrs:
                pkt = make_state(self._next_seq(), snapshot)
                for addr in addrs:
                    try:
                        self.udp_sock.sendto(pkt, addr)
                    except Exception as e:
                        log.debug(f"Broadcast sendto {addr} failed: {e}")

            # Precise sleep: account for time spent building/sending the packet
            elapsed = time.perf_counter() - tick_start
            sleep_time = interval - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)

    # ══════════════════════════════════════════════════════════════════════════
    # THREAD 4 — Maintenance Loop
    # Runs every 5 seconds. Removes clients who stopped sending heartbeats.
    # ══════════════════════════════════════════════════════════════════════════

    def _maintenance_loop(self):
        log.info("Maintenance loop started (timeout check every 5s)")
        while self._running:
            time.sleep(5.0)
            removed = self.game_state.remove_timed_out(CLIENT_TIMEOUT)
            for cid in removed:
                with self._lock:
                    addr = self._id_to_addr.pop(cid, None)
                    if addr:
                        self._addr_to_id.pop(addr, None)
            # Print server stats every 30 seconds
            stats = self.game_state.stats()
            log.info(f"[Stats] uptime={stats['uptime_s']}s  "
                     f"players={stats['players']}  "
                     f"ticks={stats['ticks']}  "
                     f"inputs={stats['total_inputs']}  "
                     f"actual_hz={stats['tick_rate_actual']}")

    # ── Start / Stop ──────────────────────────────────────────────────────────

    def start(self):
        """Start all server threads and block until Ctrl+C."""
        self._running = True
        log.info("=" * 60)
        log.info("  Multiplayer Game Networking Engine — SERVER")
        log.info("=" * 60)
        log.info(f"  UDP game port  : {self.udp_port}")
        log.info(f"  SSL/TCP port   : {self.tcp_port}")
        log.info(f"  Tick rate      : {TICK_RATE} Hz")
        log.info(f"  Max clients    : {MAX_CLIENTS}")
        log.info("  Waiting for players...")
        log.info("=" * 60)

        threads = [
            threading.Thread(target=self._tcp_accept_loop, daemon=True,
                             name="tcp-accept"),
            threading.Thread(target=self._udp_recv_loop,   daemon=True,
                             name="udp-recv"),
            threading.Thread(target=self._broadcast_loop,  daemon=True,
                             name="broadcast"),
            threading.Thread(target=self._maintenance_loop, daemon=True,
                             name="maintenance"),
        ]

        for t in threads:
            t.start()
            log.info(f"  Started thread: {t.name}")

        try:
            while self._running:
                time.sleep(0.5)
        except KeyboardInterrupt:
            log.info("\nCtrl+C received — shutting down...")
        finally:
            self.stop()

    def stop(self):
        self._running = False
        try:
            self.udp_sock.close()
        except Exception:
            pass
        try:
            self.tcp_sock.close()
        except Exception:
            pass
        stats = self.game_state.stats()
        log.info(f"Server stopped. Final stats: {stats}")


# ── Entry point ───────────────────────────────────────────────────────────────
if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description='Game Networking Server')
    parser.add_argument('--host', default=SERVER_HOST,
                        help='IP address to bind to (default: 127.0.0.1, '
                             'use 0.0.0.0 for LAN)')
    parser.add_argument('--udp-port', type=int, default=SERVER_UDP_PORT)
    parser.add_argument('--tcp-port', type=int, default=SERVER_TCP_PORT)
    args = parser.parse_args()

    GameServer(host=args.host,
               udp_port=args.udp_port,
               tcp_port=args.tcp_port).start()
