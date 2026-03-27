# =============================================================================
# tests/multi_client_sim.py
# Place this file at:  multiplayer-game-engine/tests/multi_client_sim.py
#
# Simulates N clients connecting simultaneously and sending random inputs.
# Used to test:
#   - Concurrent client handling
#   - Server performance under load
#   - State synchronization correctness
#   - Packet loss tolerance
#
# Usage:
#   python -m tests.multi_client_sim                        # 4 clients, 30s
#   python -m tests.multi_client_sim --clients 6 --duration 60
#   python -m tests.multi_client_sim --clients 4 --loss 0.1 --delay 50
# =============================================================================

import threading
import time
import random
import argparse
import uuid
import sys
import os
import statistics
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from client.client import GameClient
from protocol.constants import SERVER_HOST, SERVER_UDP_PORT


class SimClient:
    """A headless simulated client that moves randomly and collects metrics."""

    def __init__(self, cid: str, host: str, udp_port: int,
                 loss: float, delay: float, jitter: float):
        self.cid = cid
        self.client = GameClient(
            host=host,
            udp_port=udp_port,
            client_id=cid,
            use_chaos=(loss > 0 or delay > 0),
            chaos_loss=loss,
            chaos_delay=delay,
            chaos_jitter=jitter
        )
        self.result = None

    def run(self, duration: float):
        """Connect, move randomly for duration seconds, then disconnect."""
        if not self.client.start():
            print(f"  [{self.cid}] Failed to connect!")
            return

        print(f"  [{self.cid}] Connected ✓")
        t0 = time.time()

        while time.time() - t0 < duration:
            # Random movement with slight drift to keep players moving
            dx = random.gauss(0, 3)
            dy = random.gauss(0, 3)
            self.client.send_input(dx, dy)
            time.sleep(random.uniform(0.04, 0.08))   # ~15-25 inputs/sec

        self.client.stop(save_metrics=False)
        self.result = self.client.metrics.summary()
        self.result['client_id'] = self.cid
        print(f"  [{self.cid}] Done. "
              f"RTT={self.result['avg_rtt_ms']:.1f}ms  "
              f"Jitter={self.result['jitter_ms']:.1f}ms  "
              f"Loss={self.result['packet_loss_pct']:.1f}%")


def run_simulation(num_clients: int, duration: float, host: str,
                   udp_port: int, loss: float, delay: float, jitter: float):

    print("=" * 60)
    print(f"  MULTI-CLIENT SIMULATION")
    print("=" * 60)
    print(f"  Clients    : {num_clients}")
    print(f"  Duration   : {duration}s")
    print(f"  Host       : {host}:{udp_port}")
    print(f"  Chaos      : loss={loss*100:.0f}%  delay={delay:.0f}ms  jitter=±{jitter:.0f}ms")
    print("=" * 60)
    print("  Starting clients (staggered by 0.2s)...\n")

    sims = []
    threads = []

    for i in range(num_clients):
        cid = f"sim_{uuid.uuid4().hex[:4]}"
        sim = SimClient(cid, host, udp_port, loss, delay, jitter)
        sims.append(sim)
        t = threading.Thread(target=sim.run, args=(duration,), daemon=True)
        threads.append(t)

    # Stagger start to avoid thundering herd
    for t in threads:
        t.start()
        time.sleep(0.2)

    for t in threads:
        t.join()

    # Aggregate results
    results = [s.result for s in sims if s.result is not None]
    if not results:
        print("\nNo results collected — did the server start?")
        return

    print("\n" + "=" * 60)
    print("  AGGREGATED RESULTS")
    print("=" * 60)

    all_rtts   = [r['avg_rtt_ms']     for r in results]
    all_jitter = [r['jitter_ms']      for r in results]
    all_loss   = [r['packet_loss_pct'] for r in results]
    all_corr   = [r['corrections']    for r in results]

    print(f"  Clients completed  : {len(results)}/{num_clients}")
    print(f"  Avg RTT            : {statistics.mean(all_rtts):.2f} ms")
    print(f"  Avg Jitter         : {statistics.mean(all_jitter):.2f} ms")
    print(f"  Avg Packet Loss    : {statistics.mean(all_loss):.2f} %")
    print(f"  Total Corrections  : {sum(all_corr)}")
    print("=" * 60)

    # Save aggregated report
    os.makedirs('docs', exist_ok=True)
    report = {
        'config': {
            'num_clients': num_clients,
            'duration':    duration,
            'loss_rate':   loss,
            'delay_ms':    delay,
            'jitter_ms':   jitter
        },
        'aggregate': {
            'avg_rtt_ms':    round(statistics.mean(all_rtts), 2),
            'avg_jitter_ms': round(statistics.mean(all_jitter), 2),
            'avg_loss_pct':  round(statistics.mean(all_loss), 2),
            'total_corrections': sum(all_corr)
        },
        'per_client': results
    }
    with open('docs/sim_results.json', 'w') as f:
        json.dump(report, f, indent=2)
    print(f"\n  Full results saved to: docs/sim_results.json")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Multi-client game simulation')
    parser.add_argument('--clients',  type=int,   default=4,
                        help='Number of simulated clients')
    parser.add_argument('--duration', type=float, default=30.0,
                        help='How long each client runs (seconds)')
    parser.add_argument('--host',     default=SERVER_HOST)
    parser.add_argument('--port',     type=int, default=SERVER_UDP_PORT)
    parser.add_argument('--loss',     type=float, default=0.0,
                        help='Packet loss rate, 0.0-1.0 (e.g. 0.1 = 10%%)')
    parser.add_argument('--delay',    type=float, default=0.0,
                        help='Added latency in milliseconds')
    parser.add_argument('--jitter',   type=float, default=0.0,
                        help='Latency jitter ± in milliseconds')
    args = parser.parse_args()

    run_simulation(
        num_clients=args.clients,
        duration=args.duration,
        host=args.host,
        udp_port=args.port,
        loss=args.loss,
        delay=args.delay,
        jitter=args.jitter
    )
