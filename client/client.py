# =============================================================================
# client/client.py
# Place this file at:  multiplayer-game-engine/client/client.py
#
# UDP Game Client
#
# This is the networking core of the client. It:
#   1. Establishes a secure SSL/TCP session with the server (JOIN)
#   2. Opens a raw UDP socket for game traffic
#   3. Sends player inputs immediately (with local prediction)
#   4. Receives server state and reconciles position
#   5. Measures RTT, jitter, throughput via heartbeats
#
# It does NOT handle rendering — that is in client/game_ui.py
# This separation means the networking layer can be tested without a display.
# =============================================================================

import socket
import ssl
import threading
import time
import logging
import uuid
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol.constants import (
    SERVER_HOST, SERVER_UDP_PORT, SERVER_TCP_PORT,
    MSG_JOIN, MSG_LEAVE, MSG_INPUT, MSG_STATE,
    MSG_ACK, MSG_HEARTBEAT, MSG_CORRECTION, MSG_CHAT,
    BUFFER_SIZE, HEARTBEAT_INTERVAL, TICK_RATE
)
from protocol.packets import (
    unpack_packet, make_join, make_leave, make_input,
    make_heartbeat, make_chat, pack_packet
)
from client.prediction import LocalPlayer
from client.interpolation import RemoteEntity
from performance.metrics import MetricsCollector

log = logging.getLogger(__name__)


class GameClient:
    """
    Core networking client for the multiplayer game engine.

    Usage (minimal):
        client = GameClient()
        client.start()
        client.send_input(dx=5, dy=0)     # player moved right
        client.stop()
    """

    def __init__(self,
                 host: str          = SERVER_HOST,
                 udp_port: int      = SERVER_UDP_PORT,
                 tcp_port: int      = SERVER_TCP_PORT,
                 client_id: str     = None,
                 use_chaos: bool    = False,
                 chaos_loss: float  = 0.0,
                 chaos_delay: float = 0.0,
                 chaos_jitter: float = 0.0):

        self.host      = host
        self.udp_port  = udp_port
        self.tcp_port  = tcp_port
        self.client_id = client_id or f"player_{uuid.uuid4().hex[:6]}"

        # ── UDP socket ────────────────────────────────────────────────────────
        # Bind to any available local port (OS assigns it)
        _raw_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        _raw_sock.bind(('0.0.0.0', 0))
        _raw_sock.settimeout(1.0)

        # Optionally wrap with ChaosSocket for network condition simulation
        if use_chaos and (chaos_loss > 0 or chaos_delay > 0):
            from performance.simulate_loss import ChaosSocket
            self.udp_sock = ChaosSocket(
                _raw_sock,
                loss_rate=chaos_loss,
                delay_ms=chaos_delay,
                jitter_ms=chaos_jitter
            )
        else:
            self.udp_sock = _raw_sock

        self.local_udp_port = _raw_sock.getsockname()[1]

        # Game state
        self.local_player   = LocalPlayer(self.client_id)
        self.remote_entities: dict[str, RemoteEntity] = {}
        self._entities_lock = threading.Lock()

        # Performance
        self.metrics = MetricsCollector()

        # Sequence counter
        self._seq      = 0
        self._seq_lock = threading.Lock()

        # RTT tracking: seq → time packet was sent
        self._hb_sent: dict[int, float] = {}

        # State for the UI to read
        self.last_state:  dict = {}
        self.is_connected = False
        self._running     = False

        # Callback hooks (set these from UI layer)
        self.on_state_update  = None   # called with snapshot dict
        self.on_chat_message  = None   # called with (sender, message)
        self.on_disconnected  = None   # called on connection loss

    def _next_seq(self) -> int:
        with self._seq_lock:
            self._seq += 1
            return self._seq

    # ══════════════════════════════════════════════════════════════════════════
    # CONNECTION — SSL/TCP JOIN
    # ══════════════════════════════════════════════════════════════════════════

    def connect(self, timeout: float = 10.0) -> bool:
        """
        UDP-only connection (no TCP/SSL).
        Sends a JOIN packet via UDP.
        """
        log.info(f"Connecting (UDP only) as '{self.client_id}'")

        try:
            # Send JOIN packet via UDP
            pkt = make_join(self._next_seq(), self.client_id, self.local_udp_port)
            self.udp_sock.sendto(pkt, (self.host, self.udp_port))

            self.is_connected = True
            log.info("✓ Connected via UDP")
            return True

        except Exception as e:
            log.error(f"UDP connect failed: {e}")
            return False

    # ══════════════════════════════════════════════════════════════════════════
    # UDP RECEIVE LOOP
    # ══════════════════════════════════════════════════════════════════════════

    def _recv_loop(self):
        log.debug("UDP recv loop started")
        consecutive_errors = 0

        while self._running:
            try:
                data, _ = self.udp_sock.recvfrom(BUFFER_SIZE)
                consecutive_errors = 0
            except socket.timeout:
                continue
            except OSError:
                break

            try:
                msg_type, seq, ts_ms, flags, payload = unpack_packet(data)

                if msg_type == MSG_STATE:
                    self._on_state(seq, payload)

                elif msg_type == MSG_ACK:
                    ack_seq = payload.get('ack_seq', 0)
                    # RTT from ACK if we tracked this seq
                    if ack_seq in self._hb_sent:
                        rtt = (time.time() - self._hb_sent.pop(ack_seq)) * 1000
                        self.metrics.record_rtt(rtt)
                    # Acknowledge inputs
                    self.local_player.buffer.acknowledge(ack_seq)

                elif msg_type == MSG_HEARTBEAT:
                    echo_ts = payload.get('echo_ts', 0)
                    now_ms  = int(time.time() * 1000) & 0xFFFFFFFF
                    # Handle 32-bit millisecond wrap-around
                    rtt_ms = (now_ms - echo_ts) & 0xFFFFFFFF
                    if rtt_ms < 60_000:   # sanity: ignore if > 60s
                        self.metrics.record_rtt(float(rtt_ms))

                elif msg_type == MSG_CORRECTION:
                    self.local_player.force_correction(
                        payload['x'], payload['y']
                    )
                    self.metrics.record_correction()

                elif msg_type == MSG_CHAT:
                    if self.on_chat_message:
                        self.on_chat_message(
                            payload.get('from', '?'),
                            payload.get('message', '')
                        )

            except Exception as e:
                log.debug(f"Recv parse error: {e}")

    def _on_state(self, seq: int, snapshot: dict):
        """
        Handle incoming authoritative world state.
        1. Update remote entities (for interpolation)
        2. Reconcile own position with server's view of us
        3. Record metrics
        """
        self.metrics.record_state_arrival(seq)
        # Use server broadcast tick for accurate loss detection
        tick = snapshot.get('tick', -1)
        if tick > 0:
            self.metrics.record_state_tick(tick)
        self.last_state = snapshot

        players = snapshot.get('players', [])

        # Find our own entry and the highest seq processed
        my_entry = None
        for p in players:
            if p['id'] == self.client_id:
                my_entry = p
                break

        # Update remote entities
        with self._entities_lock:
            seen_ids = set()
            for p in players:
                pid = p['id']
                seen_ids.add(pid)
                if pid == self.client_id:
                    continue
                if pid not in self.remote_entities:
                    self.remote_entities[pid] = RemoteEntity(
                        pid, p.get('color', '#888'))
                self.remote_entities[pid].push_state(
                    p['x'], p['y'], p.get('color'))

            # Remove players who left
            gone = set(self.remote_entities.keys()) - seen_ids
            for gid in gone:
                del self.remote_entities[gid]

        # Reconcile our own position
        if my_entry is not None:
            # Use last sent seq as the "processed up to" marker
            last_seq = self.local_player.buffer._inputs[-1].seq \
                if self.local_player.buffer._inputs else self._seq
            corrected = self.local_player.reconcile(
                my_entry['x'], my_entry['y'], last_seq
            )
            if corrected:
                self.metrics.record_correction()

        # Notify UI
        if self.on_state_update:
            self.on_state_update(snapshot)

    # ══════════════════════════════════════════════════════════════════════════
    # HEARTBEAT LOOP
    # ══════════════════════════════════════════════════════════════════════════

    def _heartbeat_loop(self):
        log.debug("Heartbeat loop started")
        while self._running:
            seq = self._next_seq()
            pkt = make_heartbeat(seq, self.client_id)
            self._hb_sent[seq] = time.time()
            try:
                self.udp_sock.sendto(pkt, (self.host, self.udp_port))
            except Exception:
                pass
            # Clean up old unresponded heartbeats (prevent memory leak)
            stale_cutoff = time.time() - 10.0
            stale = [s for s, t in self._hb_sent.items() if t < stale_cutoff]
            for s in stale:
                self._hb_sent.pop(s, None)
            time.sleep(HEARTBEAT_INTERVAL)

    # ══════════════════════════════════════════════════════════════════════════
    # PUBLIC API
    # ══════════════════════════════════════════════════════════════════════════

    def send_input(self, dx: float, dy: float):
        """
        Send a player movement input.
        Applies local prediction immediately, sends to server.
        """
        if not self._running:
            return
        seq = self._next_seq()
        self.local_player.apply_local_input(seq, dx, dy)
        pkt = make_input(seq, self.client_id, dx, dy)
        try:
            self.udp_sock.sendto(pkt, (self.host, self.udp_port))
        except Exception as e:
            log.debug(f"send_input error: {e}")

    def send_chat(self, message: str):
        """Send a chat message to all players."""
        if not self._running:
            return
        pkt = make_chat(self._next_seq(), self.client_id, message)
        try:
            self.udp_sock.sendto(pkt, (self.host, self.udp_port))
        except Exception:
            pass

    def get_all_positions(self) -> dict:
        """
        Return current positions of all entities for the renderer.
        {
            'local': {'x': ..., 'y': ..., 'id': ...},
            'remote': [{'id': ..., 'x': ..., 'y': ..., 'color': ...}, ...]
        }
        """
        result = {
            'local': {
                'id': self.client_id,
                'x':  self.local_player.x,
                'y':  self.local_player.y
            },
            'remote': []
        }
        with self._entities_lock:
            for entity in self.remote_entities.values():
                x, y = entity.get_interpolated()
                result['remote'].append({
                    'id':    entity.entity_id,
                    'x':     x,
                    'y':     y,
                    'color': entity.color
                })
        return result

    # ── Start / Stop ──────────────────────────────────────────────────────────

    def start(self) -> bool:
        """Connect to server and start background threads. Returns success."""
        if not self.connect():
            return False

        self._running = True
        threading.Thread(target=self._recv_loop,      daemon=True,
                         name="client-recv").start()
        threading.Thread(target=self._heartbeat_loop, daemon=True,
                         name="client-hb").start()
        log.info(f"Client '{self.client_id}' started.")
        return True

    def stop(self, save_metrics: bool = True):
        """Disconnect cleanly and print performance summary."""
        if not self._running:
            return
        self._running = False
        self.is_connected = False

        # Send graceful LEAVE
        try:
            pkt = make_leave(self._next_seq(), self.client_id)
            self.udp_sock.sendto(pkt, (self.host, self.udp_port))
        except Exception:
            pass

        time.sleep(0.1)

        try:
            self.udp_sock.close()
        except Exception:
            pass

        self.metrics.print_summary()
        if save_metrics:
            self.metrics.save_to_file('docs/metrics.json')

        log.info(f"Client '{self.client_id}' stopped.")
