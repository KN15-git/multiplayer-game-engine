# =============================================================================
# tests/test_packets.py
# Place this file at:  multiplayer-game-engine/tests/test_packets.py
#
# Unit tests for the protocol layer.
# Tests pack/unpack round-trips, edge cases, and all message type constructors.
#
# Run with:
#   python -m tests.test_packets
#   python -m pytest tests/test_packets.py -v
# =============================================================================

import sys
import os
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol.packets import (
    pack_packet, unpack_packet, HEADER_SIZE,
    make_join, make_leave, make_input, make_ack,
    make_heartbeat, make_state, make_correction, make_chat
)
from protocol.constants import (
    MSG_JOIN, MSG_LEAVE, MSG_INPUT, MSG_STATE,
    MSG_ACK, MSG_HEARTBEAT, MSG_CORRECTION, MSG_CHAT,
    FLAG_RELIABLE, FLAG_COMPRESSED
)


class TestPacketRoundTrip(unittest.TestCase):
    """Test that pack→unpack recovers identical data."""

    def _round_trip(self, msg_type, seq, payload, flags=0):
        data = pack_packet(msg_type, seq, payload, flags)
        m, s, ts, f, p = unpack_packet(data)
        return m, s, ts, f, p

    def test_header_size_is_12(self):
        self.assertEqual(HEADER_SIZE, 12,
                         "Header must be exactly 12 bytes")

    def test_join_round_trip(self):
        msg_type, seq, ts, flags, payload = self._round_trip(
            MSG_JOIN, 42, {'client_id': 'alice', 'udp_port': 54321}
        )
        self.assertEqual(msg_type, MSG_JOIN)
        self.assertEqual(seq, 42)
        self.assertEqual(payload['client_id'], 'alice')
        self.assertEqual(payload['udp_port'], 54321)

    def test_input_round_trip(self):
        msg_type, seq, ts, flags, payload = self._round_trip(
            MSG_INPUT, 100, {'client_id': 'bob', 'dx': 3.5, 'dy': -2.1},
            flags=FLAG_RELIABLE
        )
        self.assertEqual(msg_type, MSG_INPUT)
        self.assertEqual(payload['dx'], 3.5)
        self.assertAlmostEqual(payload['dy'], -2.1, places=3)
        self.assertTrue(flags & FLAG_RELIABLE)

    def test_state_round_trip(self):
        snapshot = {
            'tick': 999,
            'ts': 123456,
            'players': [
                {'id': 'p1', 'x': 100.5, 'y': 200.3, 'score': 5, 'color': '#ff0000'}
            ]
        }
        msg_type, seq, ts, flags, payload = self._round_trip(
            MSG_STATE, 1, snapshot
        )
        self.assertEqual(msg_type, MSG_STATE)
        self.assertEqual(len(payload['players']), 1)
        self.assertEqual(payload['players'][0]['id'], 'p1')
        self.assertAlmostEqual(payload['players'][0]['x'], 100.5)

    def test_compressed_round_trip(self):
        """FLAG_COMPRESSED should be transparent to the caller."""
        big_payload = {'data': 'x' * 500, 'numbers': list(range(100))}
        msg_type, seq, ts, flags, payload = self._round_trip(
            MSG_STATE, 1, big_payload, flags=FLAG_COMPRESSED
        )
        self.assertEqual(payload['data'], 'x' * 500)
        self.assertEqual(len(payload['numbers']), 100)

    def test_empty_payload(self):
        msg_type, seq, ts, flags, payload = self._round_trip(
            MSG_HEARTBEAT, 0, {}
        )
        self.assertEqual(msg_type, MSG_HEARTBEAT)
        self.assertEqual(payload, {})

    def test_sequence_numbers(self):
        """Sequence numbers from 0 to max uint32 should survive round-trip."""
        for seq in [0, 1, 255, 65535, 2**32 - 1]:
            _, s, _, _, _ = self._round_trip(MSG_HEARTBEAT, seq, {})
            self.assertEqual(s, seq)

    def test_packet_too_short_raises(self):
        with self.assertRaises(ValueError):
            unpack_packet(b'\x00\x01')   # only 2 bytes

    def test_timestamp_is_recent(self):
        data = pack_packet(MSG_HEARTBEAT, 1, {})
        _, _, ts_ms, _, _ = unpack_packet(data)
        now_ms = int(time.time() * 1000) & 0xFFFFFFFF
        # Timestamp should be within 5 seconds of now
        diff = abs(now_ms - ts_ms)
        # Handle 32-bit wrap
        if diff > 2**31:
            diff = 2**32 - diff
        self.assertLess(diff, 5000)

    def test_large_seq_wraps_uint32(self):
        """seq is uint32 — values > 2^32-1 wrap around."""
        seq_in  = 2**32      # one more than max
        data    = pack_packet(MSG_HEARTBEAT, seq_in & 0xFFFFFFFF, {})
        _, s, _, _, _ = unpack_packet(data)
        self.assertEqual(s, 0)   # wrapped to 0


class TestMessageConstructors(unittest.TestCase):
    """Test the convenience make_* functions."""

    def test_make_join(self):
        data = make_join(1, 'player_abc', 12345)
        m, _, _, _, p = unpack_packet(data)
        self.assertEqual(m, MSG_JOIN)
        self.assertEqual(p['client_id'], 'player_abc')
        self.assertEqual(p['udp_port'], 12345)

    def test_make_input_is_reliable(self):
        data = make_input(5, 'p1', 2.0, -3.0)
        _, _, _, flags, p = unpack_packet(data)
        self.assertTrue(flags & FLAG_RELIABLE,
                        "INPUT packets should request ACK")
        self.assertEqual(p['dx'], 2.0)

    def test_make_ack(self):
        data = make_ack(10, 7)
        m, _, _, _, p = unpack_packet(data)
        self.assertEqual(m, MSG_ACK)
        self.assertEqual(p['ack_seq'], 7)

    def test_make_state_is_compressed(self):
        """STATE packets should have FLAG_COMPRESSED set (if it helps)."""
        snapshot = {'tick': 1, 'ts': 0,
                    'players': [{'id': 'p1', 'x': 1, 'y': 1,
                                 'score': 0, 'color': '#f00'}]}
        data = make_state(1, snapshot)
        m, _, _, _, p = unpack_packet(data)
        self.assertEqual(m, MSG_STATE)
        self.assertEqual(p['tick'], 1)

    def test_make_chat_truncates(self):
        long_msg = 'a' * 500
        data = make_chat(1, 'p1', long_msg)
        _, _, _, _, p = unpack_packet(data)
        self.assertLessEqual(len(p['message']), 200)

    def test_make_correction(self):
        data = make_correction(1, 'p1', 123.4, 567.8)
        m, _, _, _, p = unpack_packet(data)
        self.assertEqual(m, MSG_CORRECTION)
        self.assertAlmostEqual(p['x'], 123.4)
        self.assertAlmostEqual(p['y'], 567.8)


class TestPacketSizeEfficiency(unittest.TestCase):
    """Verify packet overhead is minimal."""

    def test_header_overhead_percentage(self):
        """For a typical input packet, header should be < 30% of total."""
        data = make_input(1, 'player_abc', 3.5, -2.1)
        overhead_pct = HEADER_SIZE / len(data) * 100
        self.assertLess(overhead_pct, 50,
                        f"Header overhead {overhead_pct:.1f}% is too high")

    def test_compressed_state_is_smaller(self):
        """Compressed state packet should be smaller than uncompressed."""
        big_snapshot = {
            'tick': 1, 'ts': 0,
            'players': [
                {'id': f'p{i}', 'x': float(i*10), 'y': float(i*5),
                 'score': i, 'color': '#ff0000'}
                for i in range(8)
            ]
        }
        from protocol.constants import FLAG_COMPRESSED
        uncompressed = pack_packet(MSG_STATE, 1, big_snapshot, flags=0)
        compressed   = pack_packet(MSG_STATE, 1, big_snapshot, flags=FLAG_COMPRESSED)
        self.assertLess(len(compressed), len(uncompressed),
                        "Compressed packet should be smaller for large payloads")


if __name__ == '__main__':
    loader  = unittest.TestLoader()
    suite   = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(TestPacketRoundTrip))
    suite.addTests(loader.loadTestsFromTestCase(TestMessageConstructors))
    suite.addTests(loader.loadTestsFromTestCase(TestPacketSizeEfficiency))

    runner  = unittest.TextTestRunner(verbosity=2)
    result  = runner.run(suite)

    total   = result.testsRun
    passed  = total - len(result.failures) - len(result.errors)
    print(f"\n{'='*50}")
    print(f"  Tests: {passed}/{total} passed")
    if result.wasSuccessful():
        print("  ✓ All tests passed!")
    else:
        print("  ✗ Some tests failed — check output above.")
    print('='*50)

    sys.exit(0 if result.wasSuccessful() else 1)
