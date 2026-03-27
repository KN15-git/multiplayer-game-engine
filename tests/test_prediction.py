# =============================================================================
# tests/test_prediction.py
# Place this file at:  multiplayer-game-engine/tests/test_prediction.py
#
# Unit tests for client-side prediction and reconciliation logic.
#
# Run with:
#   python -m tests.test_prediction
#   python -m pytest tests/test_prediction.py -v
# =============================================================================

import sys
import os
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from client.prediction import LocalPlayer, PredictionBuffer, CORRECTION_THRESHOLD
from protocol.constants import ARENA_WIDTH, ARENA_HEIGHT, PLAYER_SPEED


class TestPredictionBuffer(unittest.TestCase):

    def test_push_and_replay(self):
        buf = PredictionBuffer()
        # Use values within PLAYER_SPEED (5.0) so clamping doesn't interfere
        buf.push(1, PLAYER_SPEED, 0.0)   # dx=5 (max allowed)
        buf.push(2, 0.0, PLAYER_SPEED)   # dy=5 (max allowed)
        x, y = buf.replay(100.0, 100.0)
        self.assertAlmostEqual(x, 100.0 + PLAYER_SPEED)
        self.assertAlmostEqual(y, 100.0 + PLAYER_SPEED)

    def test_acknowledge_removes_old(self):
        buf = PredictionBuffer()
        buf.push(1, 5.0, 0.0)
        buf.push(2, 5.0, 0.0)
        buf.push(3, 5.0, 0.0)
        buf.acknowledge(2)
        self.assertEqual(buf.pending_count(), 1)

    def test_acknowledge_all(self):
        buf = PredictionBuffer()
        for i in range(10):
            buf.push(i, 1.0, 0.0)
        buf.acknowledge(9)
        self.assertEqual(buf.pending_count(), 0)
        x, y = buf.replay(0.0, 0.0)
        self.assertEqual((x, y), (0.0, 0.0))

    def test_replay_clamps_to_arena(self):
        buf = PredictionBuffer()
        # Try to move way outside arena
        for _ in range(200):
            buf.push(_, 100.0, 100.0)
        x, y = buf.replay(0.0, 0.0)
        self.assertLessEqual(x, float(ARENA_WIDTH))
        self.assertLessEqual(y, float(ARENA_HEIGHT))
        self.assertGreaterEqual(x, 0.0)
        self.assertGreaterEqual(y, 0.0)

    def test_speed_clamping_in_replay(self):
        """replay should clamp each delta to PLAYER_SPEED."""
        buf = PredictionBuffer()
        buf.push(1, PLAYER_SPEED * 100, 0.0)  # absurdly large dx
        x, y = buf.replay(0.0, 0.0)
        # Should be clamped to PLAYER_SPEED from 0.0
        self.assertLessEqual(x, PLAYER_SPEED)


class TestLocalPlayerPrediction(unittest.TestCase):

    def test_immediate_movement(self):
        """Local player moves immediately without waiting for server."""
        p = LocalPlayer('test')
        start_x, start_y = p.x, p.y
        p.apply_local_input(1, 5.0, 0.0)
        self.assertAlmostEqual(p.x, start_x + 5.0)
        self.assertAlmostEqual(p.y, start_y)

    def test_boundary_clamping(self):
        """Player cannot move outside arena bounds."""
        p = LocalPlayer('test')
        # Force position to near edge
        p.x, p.y = 0.0, 0.0
        p.apply_local_input(1, -100.0, -100.0)
        self.assertEqual(p.x, 0.0)
        self.assertEqual(p.y, 0.0)

        p.x, p.y = float(ARENA_WIDTH), float(ARENA_HEIGHT)
        p.apply_local_input(2, 100.0, 100.0)
        self.assertEqual(p.x, float(ARENA_WIDTH))
        self.assertEqual(p.y, float(ARENA_HEIGHT))

    def test_reconcile_no_correction_needed(self):
        """If server position matches prediction, no correction applied."""
        p = LocalPlayer('test')
        p.apply_local_input(1, 5.0, 0.0)
        # Server says same position — no correction
        corrected = p.reconcile(p.x, p.y, 1)
        self.assertFalse(corrected)

    def test_reconcile_large_error_corrects(self):
        """Large discrepancy between predicted and server pos triggers correction."""
        p = LocalPlayer('test')
        p.apply_local_input(1, 5.0, 0.0)
        original_x = p.x
        # Server says player is 100px away — big error
        corrected = p.reconcile(original_x + 100.0, p.y, 1)
        self.assertTrue(corrected)

    def test_reconcile_replays_pending_inputs(self):
        """Pending inputs are re-applied on top of server position."""
        p = LocalPlayer('test')
        # Apply inputs seq 1, 2, 3
        p.apply_local_input(1, 5.0, 0.0)
        p.apply_local_input(2, 5.0, 0.0)
        p.apply_local_input(3, 5.0, 0.0)
        # Server has only processed seq 1 (authoritative pos after seq 1)
        server_x = 100.0 + 5.0   # spawn + seq1 input
        p.reconcile(server_x, p.y, 1)
        # After reconcile, seq 2 and 3 should be replayed
        # So x should be server_x + 5 + 5 = server_x + 10
        self.assertAlmostEqual(p.x, server_x + 10.0, delta=1.0)

    def test_force_correction_clears_buffer(self):
        """Force correction should discard all pending inputs."""
        p = LocalPlayer('test')
        for i in range(10):
            p.apply_local_input(i, 5.0, 0.0)
        p.force_correction(200.0, 300.0)
        self.assertAlmostEqual(p.x, 200.0)
        self.assertAlmostEqual(p.y, 300.0)
        self.assertEqual(p.buffer.pending_count(), 0)

    def test_duplicate_seq_ignored(self):
        """The buffer doesn't deduplicate — but server ignores old seqs."""
        # This tests that buffer.acknowledge works correctly for
        # the scenario where a seq is re-used (shouldn't happen in practice)
        buf = PredictionBuffer()
        buf.push(5, 10.0, 0.0)
        buf.push(5, 10.0, 0.0)   # same seq pushed twice
        buf.acknowledge(5)
        # Both should be gone
        self.assertEqual(buf.pending_count(), 0)

    def test_stats_increment_corrections(self):
        p = LocalPlayer('test')
        p.apply_local_input(1, 5.0, 0.0)
        initial = p.stats()['corrections']
        p.force_correction(500.0, 500.0)
        self.assertEqual(p.stats()['corrections'], initial + 1)


class TestInterpolation(unittest.TestCase):

    def test_interpolation_between_two_states(self):
        """Interpolated position should be between two received states."""
        import time
        from client.interpolation import RemoteEntity, RENDER_DELAY

        entity = RemoteEntity('p1')
        # Push two states 100ms apart
        entity.push_state(0.0, 0.0)
        time.sleep(0.06)
        entity.push_state(100.0, 0.0)
        time.sleep(RENDER_DELAY + 0.01)

        x, y = entity.get_interpolated()
        # x should be somewhere between 0 and 100
        self.assertGreaterEqual(x, 0.0)
        self.assertLessEqual(x, 100.0)

    def test_single_state_returns_that_state(self):
        from client.interpolation import RemoteEntity
        entity = RemoteEntity('p1')
        entity.push_state(42.0, 77.0)
        x, y = entity.get_interpolated()
        self.assertAlmostEqual(x, 42.0)
        self.assertAlmostEqual(y, 77.0)

    def test_empty_entity_returns_zero(self):
        from client.interpolation import RemoteEntity
        entity = RemoteEntity('p1')
        x, y = entity.get_interpolated()
        self.assertEqual((x, y), (0.0, 0.0))


if __name__ == '__main__':
    loader = unittest.TestLoader()
    suite  = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(TestPredictionBuffer))
    suite.addTests(loader.loadTestsFromTestCase(TestLocalPlayerPrediction))
    suite.addTests(loader.loadTestsFromTestCase(TestInterpolation))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    total  = result.testsRun
    passed = total - len(result.failures) - len(result.errors)
    print(f"\n{'='*50}")
    print(f"  Tests: {passed}/{total} passed")
    if result.wasSuccessful():
        print("  ✓ All prediction tests passed!")
    print('='*50)

    sys.exit(0 if result.wasSuccessful() else 1)
