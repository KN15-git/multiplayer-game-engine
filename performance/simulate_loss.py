# =============================================================================
# performance/simulate_loss.py
# Place this file at:  multiplayer-game-engine/performance/simulate_loss.py
#
# SOFTWARE NETWORK CHAOS SIMULATOR
#
# In real deployments you'd use Linux 'tc netem' to simulate bad networks:
#   sudo tc qdisc add dev lo root netem loss 10% delay 50ms
#
# But for portability (Windows/Mac/Linux without root), this module wraps
# a UDP socket in Python to simulate:
#   - Random packet loss (drop X% of outgoing packets)
#   - Added latency (delay all packets by D ms)
#   - Jitter (random ± variation on the delay)
#   - Duplicate packets (send the same packet twice, X% of the time)
#
# HOW IT WORKS:
#   ChaosSocket wraps a real socket.socket.
#   Outgoing sendto() calls go through a delay queue managed by a background thread.
#   The background thread pops packets when their scheduled send time arrives.
#   Loss is implemented by simply never scheduling dropped packets.
# =============================================================================

import random
import time
import socket
import threading
import queue
import logging

log = logging.getLogger(__name__)


class ChaosSocket:
    """
    Drop-in replacement for socket.socket (UDP) with chaos injection.

    Args:
        sock       : the real underlying socket
        loss_rate  : 0.0 to 1.0 — fraction of packets to drop (0.1 = 10%)
        delay_ms   : base added latency in milliseconds
        jitter_ms  : ± random variation on the delay
        dup_rate   : 0.0 to 1.0 — fraction of packets to duplicate

    Example:
        import socket
        from performance.simulate_loss import ChaosSocket
        raw = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock = ChaosSocket(raw, loss_rate=0.10, delay_ms=50, jitter_ms=20)
        sock.sendto(data, addr)   # 10% chance of drop, ~50ms delay
        sock.recvfrom(4096)       # reads go through unchanged
    """

    def __init__(self,
                 sock: socket.socket,
                 loss_rate: float = 0.0,
                 delay_ms:  float = 0.0,
                 jitter_ms: float = 0.0,
                 dup_rate:  float = 0.0):

        self._sock      = sock
        self.loss_rate  = loss_rate
        self.delay_ms   = delay_ms
        self.jitter_ms  = jitter_ms
        self.dup_rate   = dup_rate

        # Stats
        self._sent     = 0
        self._dropped  = 0
        self._duped    = 0

        # Delay queue: (scheduled_send_time, data, addr)
        self._queue: queue.PriorityQueue = queue.PriorityQueue()
        self._stop  = threading.Event()
        self._worker = threading.Thread(target=self._delay_worker,
                                        daemon=True, name="chaos-sender")
        self._worker.start()
        log.info(f"ChaosSocket active — loss={loss_rate*100:.0f}%  "
                 f"delay={delay_ms:.0f}ms  jitter=±{jitter_ms:.0f}ms  "
                 f"dup={dup_rate*100:.0f}%")

    def sendto(self, data: bytes, addr: tuple) -> int:
        """
        Intercept sendto. Apply chaos, then schedule real send.
        Returns len(data) to match socket API.
        """
        # ── Packet loss ───────────────────────────────────────────────────────
        if random.random() < self.loss_rate:
            self._dropped += 1
            return len(data)   # pretend we sent it

        # ── Compute scheduled send time ───────────────────────────────────────
        jitter = random.uniform(-self.jitter_ms, self.jitter_ms) if self.jitter_ms > 0 else 0
        total_delay = max(0, self.delay_ms + jitter) / 1000.0
        send_at = time.time() + total_delay

        self._queue.put((send_at, data, addr))
        self._sent += 1

        # ── Duplication ───────────────────────────────────────────────────────
        if random.random() < self.dup_rate:
            dup_delay = total_delay + random.uniform(0.005, 0.020)
            self._queue.put((time.time() + dup_delay, data, addr))
            self._duped += 1

        return len(data)

    def recvfrom(self, bufsize: int):
        """
        Receive with simulated inbound packet loss.
        Drops received packets at the same rate as outgoing.
        This simulates loss on the server→client direction (state packets).
        """
        while True:
            data, addr = self._sock.recvfrom(bufsize)
            # Simulate inbound packet loss
            if random.random() < self.loss_rate:
                self._dropped += 1
                continue   # drop this packet, wait for next
            return data, addr

    def _delay_worker(self):
        """Background thread: drain the delay queue and send at scheduled times."""
        while not self._stop.is_set():
            try:
                send_at, data, addr = self._queue.get(timeout=0.01)
                now = time.time()
                if send_at > now:
                    time.sleep(send_at - now)
                try:
                    self._sock.sendto(data, addr)
                except OSError:
                    pass
            except queue.Empty:
                continue

    def close(self):
        self._stop.set()
        self._sock.close()

    def settimeout(self, t):
        self._sock.settimeout(t)

    def getsockname(self):
        return self._sock.getsockname()

    def bind(self, addr):
        self._sock.bind(addr)

    def stats(self) -> dict:
        total = self._sent + self._dropped
        return {
            'sent':       self._sent,
            'dropped':    self._dropped,
            'duped':      self._duped,
            'loss_actual': f"{self._dropped/total*100:.1f}%" if total else "0%"
        }

    def __repr__(self):
        return (f"ChaosSocket(loss={self.loss_rate*100:.0f}%, "
                f"delay={self.delay_ms:.0f}ms, jitter=±{self.jitter_ms:.0f}ms)")
