#!/usr/bin/env python3
# =============================================================================
# run_client.py
# Place this file at:  multiplayer-game-engine/run_client.py  (project ROOT)
#
# Convenience entry point to start the game client (with terminal UI).
#
# Usage:
#   python run_client.py                              # connect to localhost
#   python run_client.py --host 192.168.1.5          # connect to LAN server
#   python run_client.py --name Alice                # custom player name
#   python run_client.py --headless                  # no UI, just networking
#   python run_client.py --loss 0.1 --delay 50       # simulate bad network
# =============================================================================

import sys
import os
import argparse
import logging

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from protocol.constants import SERVER_HOST, SERVER_UDP_PORT, SERVER_TCP_PORT


def main():
    parser = argparse.ArgumentParser(
        description='Multiplayer Game Networking Engine — Client',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Controls (in-game):
  W / A / S / D      Move up / left / down / right
  T                  Open chat input
  M                  Print performance metrics to console
  Q                  Quit

Examples:
  python run_client.py                         # connect to localhost
  python run_client.py --host 192.168.1.5     # connect to LAN server
  python run_client.py --name Bob             # custom player name
  python run_client.py --headless             # networking only (no UI)
  python run_client.py --loss 0.1 --delay 50  # simulate 10% loss + 50ms lag
        """
    )
    parser.add_argument('--host',     default=SERVER_HOST,
                        help=f'Server IP address (default: {SERVER_HOST})')
    parser.add_argument('--udp-port', type=int, default=SERVER_UDP_PORT,
                        help=f'Server UDP port (default: {SERVER_UDP_PORT})')
    parser.add_argument('--tcp-port', type=int, default=SERVER_TCP_PORT,
                        help=f'Server SSL/TCP port (default: {SERVER_TCP_PORT})')
    parser.add_argument('--name',     default=None,
                        help='Player name/ID (default: auto-generated)')
    parser.add_argument('--headless', action='store_true',
                        help='Run without terminal UI (for scripting/testing)')
    parser.add_argument('--duration', type=float, default=None,
                        help='Auto-quit after N seconds (headless mode)')
    parser.add_argument('--loss',     type=float, default=0.0,
                        help='Simulate packet loss 0.0-1.0 (e.g. 0.1 = 10%%)')
    parser.add_argument('--delay',    type=float, default=0.0,
                        help='Simulate added latency in ms')
    parser.add_argument('--jitter',   type=float, default=0.0,
                        help='Simulate latency jitter ±ms')
    parser.add_argument('--verbose',  action='store_true',
                        help='Enable debug logging')
    args = parser.parse_args()

    # Logging
    level = logging.DEBUG if args.verbose else logging.WARNING
    logging.basicConfig(
        level=level,
        format='%(asctime)s [%(name)s] %(levelname)s: %(message)s',
        datefmt='%H:%M:%S'
    )

    from client.client import GameClient

    client = GameClient(
        host=args.host,
        udp_port=args.udp_port,
        tcp_port=args.tcp_port,
        client_id=args.name,
        use_chaos=(args.loss > 0 or args.delay > 0),
        chaos_loss=args.loss,
        chaos_delay=args.delay,
        chaos_jitter=args.jitter
    )

    if not client.start():
        print(f"\nCould not connect to server at {args.host}:{args.udp_port}")
        print("Make sure the server is running first: python run_server.py")
        sys.exit(1)

    if args.headless:
        # Headless mode: just run the networking, print metrics at end
        print(f"Connected as '{client.client_id}' (headless mode)")
        if args.duration:
            print(f"Running for {args.duration} seconds...")
            import time
            time.sleep(args.duration)
        else:
            print("Running... Press Ctrl+C to stop.")
            try:
                import time
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                pass
        client.stop()
    else:
        # Full terminal UI
        from client.game_ui import TerminalGameUI
        ui = TerminalGameUI(client)
        try:
            ui.run()
        finally:
            client.stop()


if __name__ == '__main__':
    main()
