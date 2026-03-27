#!/usr/bin/env python3
# =============================================================================
# run_server.py
# Place this file at:  multiplayer-game-engine/run_server.py  (project ROOT)
#
# Convenience entry point to start the game server.
#
# Usage:
#   python run_server.py                    # localhost, default ports
#   python run_server.py --host 0.0.0.0    # listen on all interfaces (LAN)
#   python run_server.py --host 0.0.0.0 --udp-port 9999
# =============================================================================

import sys
import os
import argparse

# Make sure project root is importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from protocol.constants import SERVER_HOST, SERVER_UDP_PORT, SERVER_TCP_PORT


def check_certificates():
    """Verify SSL certificates exist. Guide user to generate them if not."""
    cert = os.path.join('security', 'server.crt')
    key  = os.path.join('security', 'server.key')

    if os.path.exists(cert) and os.path.exists(key):
        print(f"  ✓ SSL certificates found.")
        return True

    print("  ✗ SSL certificates not found!")
    print()
    print("  You need to generate them first. Choose one method:")
    print()
    print("  Method 1 — openssl (recommended):")
    print("    cd security && bash gen_certs.sh")
    print("    (Windows: run gen_certs.bat instead)")
    print()
    print("  Method 2 — Python (no openssl needed):")
    print("    pip install cryptography")
    print("    python security/gen_certs_python.py")
    print()
    return False


def main():
    parser = argparse.ArgumentParser(
        description='Multiplayer Game Networking Engine — Server',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run_server.py                        # localhost only
  python run_server.py --host 0.0.0.0        # allow LAN connections
  python run_server.py --host 0.0.0.0 --udp-port 7777
        """
    )
    parser.add_argument('--host',     default=SERVER_HOST,
                        help=f'Bind address (default: {SERVER_HOST}). '
                             f'Use 0.0.0.0 for LAN multiplayer.')
    parser.add_argument('--udp-port', type=int, default=SERVER_UDP_PORT,
                        help=f'UDP game port (default: {SERVER_UDP_PORT})')
    parser.add_argument('--tcp-port', type=int, default=SERVER_TCP_PORT,
                        help=f'SSL/TCP port (default: {SERVER_TCP_PORT})')
    args = parser.parse_args()

    print()
    print("=" * 60)
    print("  Multiplayer Game Networking Engine")
    print("=" * 60)

    if not check_certificates():
        sys.exit(1)

    # Import here so any import errors show after the cert check
    from server.server import GameServer

    server = GameServer(
        host=args.host,
        udp_port=args.udp_port,
        tcp_port=args.tcp_port
    )
    server.start()


if __name__ == '__main__':
    main()
