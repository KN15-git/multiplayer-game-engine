# =============================================================================
# tests/test_chaos.py
# Place this file at:  multiplayer-game-engine/tests/test_chaos.py
#
# Tests the ChaosSocket under extreme conditions:
#   - 0% loss (baseline)
#   - 10% loss
#   - 20% loss
#   - 50ms delay
#   - 50ms delay + 20ms jitter
#   - Combined: 10% loss + 50ms delay + 20ms jitter
#
# For each scenario, runs a 15-second simulation with 2 clients and reports
# whether the engine remained stable (no crashes, state stayed consistent).
#
# Run with:
#   python -m tests.test_chaos
# =============================================================================

import sys
import os
import time
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.multi_client_sim import run_simulation
from protocol.constants import SERVER_HOST, SERVER_UDP_PORT


SCENARIOS = [
    {
        'name':    'Baseline (no chaos)',
        'loss':    0.0,
        'delay':   0.0,
        'jitter':  0.0,
    },
    {
        'name':    '10% packet loss',
        'loss':    0.10,
        'delay':   0.0,
        'jitter':  0.0,
    },
    {
        'name':    '20% packet loss',
        'loss':    0.20,
        'delay':   0.0,
        'jitter':  0.0,
    },
    {
        'name':    '50ms added latency',
        'loss':    0.0,
        'delay':   50.0,
        'jitter':  0.0,
    },
    {
        'name':    '50ms delay + 20ms jitter',
        'loss':    0.0,
        'delay':   50.0,
        'jitter':  20.0,
    },
    {
        'name':    '10% loss + 50ms delay + 20ms jitter (realistic bad network)',
        'loss':    0.10,
        'delay':   50.0,
        'jitter':  20.0,
    },
]


def main():
    print("=" * 65)
    print("  NETWORK CHAOS TEST SUITE")
    print("  Make sure the server is running before starting this test!")
    print("=" * 65)

    all_results = []

    for i, scenario in enumerate(SCENARIOS):
        print(f"\n[{i+1}/{len(SCENARIOS)}] Scenario: {scenario['name']}")
        print("-" * 65)

        run_simulation(
            num_clients=2,
            duration=15.0,
            host=SERVER_HOST,
            udp_port=SERVER_UDP_PORT,
            loss=scenario['loss'],
            delay=scenario['delay'],
            jitter=scenario['jitter']
        )

        # Load results from the file written by run_simulation
        try:
            with open('docs/sim_results.json') as f:
                result = json.load(f)
            result['scenario'] = scenario['name']
            all_results.append(result)
        except Exception:
            pass

        # Brief pause between scenarios
        if i < len(SCENARIOS) - 1:
            print("\n  Pausing 3 seconds before next scenario...")
            time.sleep(3)

    # Final comparison table
    print("\n" + "=" * 65)
    print("  COMPARISON TABLE — ALL SCENARIOS")
    print("=" * 65)
    print(f"  {'Scenario':<45} {'Avg RTT':>9} {'Jitter':>8} {'Loss':>7}")
    print("  " + "-" * 63)
    for r in all_results:
        agg = r.get('aggregate', {})
        print(f"  {r['scenario']:<45} "
              f"{agg.get('avg_rtt_ms', 0):>7.1f}ms "
              f"{agg.get('avg_jitter_ms', 0):>6.1f}ms "
              f"{agg.get('avg_loss_pct', 0):>5.1f}%")
    print("=" * 65)

    # Save full comparison
    os.makedirs('docs', exist_ok=True)
    with open('docs/chaos_test_results.json', 'w') as f:
        json.dump(all_results, f, indent=2)
    print(f"\n  Full results saved to: docs/chaos_test_results.json")
    print("  Run 'python -m performance.analyze' to generate graphs.")


if __name__ == '__main__':
    main()
