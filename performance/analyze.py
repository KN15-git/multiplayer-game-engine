# =============================================================================
# performance/analyze.py
# Place this file at:  multiplayer-game-engine/performance/analyze.py
#
# Reads saved metrics.json and generates performance evaluation graphs.
#
# Usage:
#   python -m performance.analyze                    # analyze docs/metrics.json
#   python -m performance.analyze --file my_data.json
# =============================================================================

import json
import sys
import os
import argparse
import statistics

def run_analysis(metrics_file: str = 'docs/metrics.json'):
    # ── Load data ─────────────────────────────────────────────────────────────
    try:
        with open(metrics_file) as f:
            data = json.load(f)
    except FileNotFoundError:
        print(f"Error: {metrics_file} not found.")
        print("Run a client session with --save-metrics first.")
        sys.exit(1)

    rtts    = data.get('rtts', [])
    summary = data.get('summary', {})

    if not rtts:
        print("No RTT data found in metrics file.")
        sys.exit(1)

    # ── Text report ───────────────────────────────────────────────────────────
    print("\n" + "="*50)
    print("  PERFORMANCE EVALUATION REPORT")
    print("="*50)
    print(f"  RTT samples      : {len(rtts)}")
    print(f"  Average RTT      : {statistics.mean(rtts):.2f} ms")
    print(f"  Min RTT          : {min(rtts):.2f} ms")
    print(f"  Max RTT          : {max(rtts):.2f} ms")
    print(f"  Std deviation    : {statistics.stdev(rtts):.2f} ms" if len(rtts)>1 else "")
    diffs = [abs(rtts[i]-rtts[i-1]) for i in range(1, len(rtts))]
    print(f"  Jitter (MAD)     : {statistics.mean(diffs):.2f} ms" if diffs else "")
    print(f"  State updates/s  : {summary.get('state_updates_s', 'N/A')}")
    print(f"  Packet loss      : {summary.get('packet_loss_pct', 'N/A')} %")
    print(f"  Corrections      : {summary.get('corrections', 'N/A')}")
    print("="*50 + "\n")

    # ── Graphs (requires matplotlib) ──────────────────────────────────────────
    try:
        import matplotlib.pyplot as plt
        import matplotlib.gridspec as gridspec
    except ImportError:
        print("matplotlib not installed — skipping graphs.")
        print("Install with: pip install matplotlib")
        return

    os.makedirs('docs', exist_ok=True)

    fig = plt.figure(figsize=(14, 8))
    fig.suptitle('Network Performance Analysis', fontsize=14, fontweight='bold')
    gs = gridspec.GridSpec(2, 2, figure=fig, hspace=0.4, wspace=0.35)

    # ── Plot 1: RTT over time ──────────────────────────────────────────────
    ax1 = fig.add_subplot(gs[0, 0])
    ax1.plot(rtts, color='#2196F3', linewidth=0.8, alpha=0.8, label='RTT')
    ax1.axhline(statistics.mean(rtts), color='red', linestyle='--',
                linewidth=1.2, label=f"Mean: {statistics.mean(rtts):.1f}ms")
    ax1.fill_between(range(len(rtts)), rtts,
                     alpha=0.1, color='#2196F3')
    ax1.set_title('RTT (Latency) over Time')
    ax1.set_xlabel('Sample #')
    ax1.set_ylabel('RTT (ms)')
    ax1.legend(fontsize=8)
    ax1.grid(True, alpha=0.3)

    # ── Plot 2: Jitter over time ───────────────────────────────────────────
    ax2 = fig.add_subplot(gs[0, 1])
    if diffs:
        ax2.plot(diffs, color='#FF9800', linewidth=0.8, alpha=0.8, label='Jitter')
        ax2.axhline(statistics.mean(diffs), color='red', linestyle='--',
                    linewidth=1.2, label=f"Mean: {statistics.mean(diffs):.1f}ms")
        ax2.fill_between(range(len(diffs)), diffs, alpha=0.1, color='#FF9800')
    ax2.set_title('Jitter over Time')
    ax2.set_xlabel('Sample #')
    ax2.set_ylabel('|RTT[n] - RTT[n-1]| (ms)')
    ax2.legend(fontsize=8)
    ax2.grid(True, alpha=0.3)

    # ── Plot 3: RTT histogram ──────────────────────────────────────────────
    ax3 = fig.add_subplot(gs[1, 0])
    ax3.hist(rtts, bins=20, color='#4CAF50', edgecolor='white', alpha=0.8)
    ax3.axvline(statistics.mean(rtts), color='red', linestyle='--',
                label=f"Mean: {statistics.mean(rtts):.1f}ms")
    ax3.set_title('RTT Distribution')
    ax3.set_xlabel('RTT (ms)')
    ax3.set_ylabel('Frequency')
    ax3.legend(fontsize=8)
    ax3.grid(True, alpha=0.3, axis='y')

    # ── Plot 4: Summary bar chart ──────────────────────────────────────────
    ax4 = fig.add_subplot(gs[1, 1])
    labels  = ['Avg RTT', 'Min RTT', 'Max RTT', 'Jitter']
    values  = [
        statistics.mean(rtts),
        min(rtts),
        max(rtts),
        statistics.mean(diffs) if diffs else 0
    ]
    colors = ['#2196F3', '#4CAF50', '#f44336', '#FF9800']
    bars = ax4.bar(labels, values, color=colors, edgecolor='white', alpha=0.85)
    for bar, val in zip(bars, values):
        ax4.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.3,
                 f'{val:.1f}ms', ha='center', va='bottom', fontsize=8)
    ax4.set_title('Summary Metrics')
    ax4.set_ylabel('milliseconds')
    ax4.grid(True, alpha=0.3, axis='y')

    plt.savefig('docs/performance_report.png', dpi=150, bbox_inches='tight')
    print("Graph saved to: docs/performance_report.png")
    plt.show()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Analyze network performance metrics')
    parser.add_argument('--file', default='docs/metrics.json',
                        help='Path to metrics JSON file')
    args = parser.parse_args()
    run_analysis(args.file)
