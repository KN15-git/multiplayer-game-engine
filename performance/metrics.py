# =============================================================================
# performance/metrics.py
# Place this file at:  multiplayer-game-engine/performance/metrics.py
#
# Collects real-time performance metrics for evaluation and reporting.
#
# METRICS COLLECTED:
#   RTT (Round-Trip Time / Latency):
#     Time for a packet to travel Client→Server→Client.
#     Measured via heartbeat: client records send time, server echoes timestamp,
#     client computes RTT = now - original_send_time.
#
#   Jitter:
#     Variability in RTT. Measured as mean absolute difference between
#     consecutive RTT samples.  RFC 3550 defines it similarly.
#     High jitter causes animation stuttering and prediction mismatches.
#
#   Packet Loss Rate:
#     Estimated from sequence number gaps in received STATE packets.
#     If seq jumps from 100 to 103, we estimate 2 packets were lost.
#
#   State Update Throughput:
#     How many MSG_STATE packets we actually receive per second.
#     Should be close to TICK_RATE (20 Hz). Drops indicate packet loss.
#
#   Correction Rate:
#     How often the client had to snap position due to prediction error.
#     High correction rate → too much latency or packet loss.
# =============================================================================

import time
import statistics
import json
import logging
import os

log = logging.getLogger(__name__)


class MetricsCollector:
    """
    Collects and reports networking performance metrics.
    Thread-safe (append-only lists, GIL protects in CPython).
    """

    def __init__(self):
        self._rtts:          list[float] = []   # ms
        self._state_times:   list[float] = []   # Unix timestamps of arrivals
        self._corrections:   int = 0
        self._last_state_seq: int = -1
        self._lost_packets:  int = 0
        self._start_time:    float = time.time()
        self._last_rtt_log:  float = time.time()

    # ── Data ingestion ────────────────────────────────────────────────────────

    def record_rtt(self, rtt_ms: float):
        """Record one RTT measurement (from heartbeat echo)."""
        if 0 < rtt_ms < 10_000:   # sanity filter
            self._rtts.append(rtt_ms)

    def record_state_arrival(self, seq: int = -1):
        """
        Record arrival of one MSG_STATE packet.
        For accurate loss detection, also call record_state_tick() with
        the tick field from the STATE payload (tick increments by 1 per
        broadcast, so gaps == true dropped packets).
        """
        self._state_times.append(time.time())

    def record_state_tick(self, tick: int):
        """
        Track server broadcast ticks to measure real packet loss.
        tick comes from snapshot['tick'] in the STATE payload and
        increments by exactly 1 per broadcast cycle.
        """
        if self._last_state_seq >= 0 and tick > self._last_state_seq:
            gap = tick - self._last_state_seq - 1
            if gap > 0:
                self._lost_packets += gap
        if tick > self._last_state_seq:
            self._last_state_seq = tick

    def record_correction(self):
        """Record that a prediction correction was applied."""
        self._corrections += 1

    # ── Computations ──────────────────────────────────────────────────────────

    def avg_rtt(self) -> float:
        return statistics.mean(self._rtts) if self._rtts else 0.0

    def min_rtt(self) -> float:
        return min(self._rtts) if self._rtts else 0.0

    def max_rtt(self) -> float:
        return max(self._rtts) if self._rtts else 0.0

    def jitter(self) -> float:
        """
        Mean Absolute Deviation of consecutive RTT samples.
        This is the standard jitter measure from RFC 3550 (RTP).
        """
        if len(self._rtts) < 2:
            return 0.0
        diffs = [abs(self._rtts[i] - self._rtts[i-1])
                 for i in range(1, len(self._rtts))]
        return statistics.mean(diffs)

    def state_throughput(self) -> float:
        """Actual state updates received per second over the last 5 seconds."""
        cutoff = time.time() - 5.0
        recent = [t for t in self._state_times if t >= cutoff]
        return len(recent) / 5.0

    def packet_loss_pct(self) -> float:
        """Estimated packet loss percentage based on sequence gaps."""
        total_expected = (self._lost_packets +
                          len(self._state_times) -
                          (1 if self._last_state_seq >= 0 else 0))
        if total_expected <= 0:
            return 0.0
        return (self._lost_packets / total_expected) * 100

    def uptime(self) -> float:
        return time.time() - self._start_time

    # ── Reporting ─────────────────────────────────────────────────────────────

    def summary(self) -> dict:
        return {
            'samples':         len(self._rtts),
            'avg_rtt_ms':      round(self.avg_rtt(), 2),
            'min_rtt_ms':      round(self.min_rtt(), 2),
            'max_rtt_ms':      round(self.max_rtt(), 2),
            'jitter_ms':       round(self.jitter(), 2),
            'state_updates_s': round(self.state_throughput(), 2),
            'packet_loss_pct': round(self.packet_loss_pct(), 2),
            'corrections':     self._corrections,
            'uptime_s':        round(self.uptime(), 1)
        }

    def print_summary(self):
        s = self.summary()
        log.info("╔══════════════════════════════════════╗")
        log.info("║      PERFORMANCE SUMMARY             ║")
        log.info("╠══════════════════════════════════════╣")
        log.info(f"║  RTT samples     : {s['samples']:<18}║")
        log.info(f"║  Avg RTT         : {s['avg_rtt_ms']:<15.2f} ms  ║")
        log.info(f"║  Min RTT         : {s['min_rtt_ms']:<15.2f} ms  ║")
        log.info(f"║  Max RTT         : {s['max_rtt_ms']:<15.2f} ms  ║")
        log.info(f"║  Jitter          : {s['jitter_ms']:<15.2f} ms  ║")
        log.info(f"║  State updates/s : {s['state_updates_s']:<18}║")
        log.info(f"║  Packet loss     : {s['packet_loss_pct']:<14.2f} %   ║")
        log.info(f"║  Corrections     : {s['corrections']:<18}║")
        log.info(f"║  Uptime          : {s['uptime_s']:<15.1f} s   ║")
        log.info("╚══════════════════════════════════════╝")

    def save_to_file(self, path: str = 'docs/metrics.json'):
        """Save raw RTT samples + summary for offline analysis."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        data = {
            'summary': self.summary(),
            'rtts':    self._rtts
        }
        with open(path, 'w') as f:
            json.dump(data, f, indent=2)
        log.info(f"Metrics saved to {path}")
