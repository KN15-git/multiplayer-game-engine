# =============================================================================
# client/prediction.py
# Place this file at:  multiplayer-game-engine/client/prediction.py
#
# CLIENT-SIDE PREDICTION & SERVER RECONCILIATION
#
# THE PROBLEM:
#   Without prediction, every player action must make a round trip to the server
#   before the player sees movement. At 50ms RTT this creates obvious, annoying lag.
#
# THE SOLUTION — Client-side prediction:
#   1. When the player presses a key, apply the movement IMMEDIATELY to local state.
#   2. Send the input to the server with a sequence number.
#   3. Store the input in a "pending" buffer.
#   4. When the server's authoritative state arrives:
#      a. Discard all pending inputs the server has already processed (seq <= ack).
#      b. Start from the server's position (authoritative truth).
#      c. Re-apply all remaining (newer) pending inputs on top.
#      d. This gives us our best prediction of where we actually are NOW.
#      e. If this differs from our current local position by more than a threshold,
#         snap/correct to the reconciled position.
#
# RESULT: Input feels instant. Server stays authoritative. Cheating is prevented.
#
# This is the same technique used in Quake, Counter-Strike, and most shooters.
# =============================================================================

import time
import logging
from protocol.constants import ARENA_WIDTH, ARENA_HEIGHT, PLAYER_SPEED

log = logging.getLogger(__name__)

# How many pixels of position error we tolerate before snapping to correction.
# Smaller = more accurate but more visible snapping. Larger = smoother but laggy.
CORRECTION_THRESHOLD = 3.0   # pixels


class PendingInput:
    """One player input that has been sent but not yet acknowledged by server."""
    __slots__ = ('seq', 'dx', 'dy', 'sent_at')

    def __init__(self, seq: int, dx: float, dy: float):
        self.seq     = seq
        self.dx      = dx
        self.dy      = dy
        self.sent_at = time.time()


class PredictionBuffer:
    """
    Ring buffer of unacknowledged inputs.

    When the server ACKs up to seq N, we discard all inputs with seq <= N.
    The remaining inputs are re-applied on top of the server's state.
    """

    def __init__(self, max_size: int = 128):
        self._inputs: list[PendingInput] = []
        self._max_size = max_size

    def push(self, seq: int, dx: float, dy: float):
        """Record a new input that hasn't been ACKed yet."""
        self._inputs.append(PendingInput(seq, dx, dy))
        # Safety cap — shouldn't happen under normal conditions
        if len(self._inputs) > self._max_size:
            self._inputs.pop(0)

    def acknowledge(self, ack_seq: int):
        """
        Discard all inputs with seq <= ack_seq.
        The server has confirmed it processed them.
        """
        self._inputs = [i for i in self._inputs if i.seq > ack_seq]

    def replay(self, start_x: float, start_y: float) -> tuple[float, float]:
        """
        Re-simulate all pending inputs from a given starting position.
        Returns the predicted (x, y) after applying all pending moves.
        """
        x, y = start_x, start_y
        for inp in self._inputs:
            dx = max(-PLAYER_SPEED, min(PLAYER_SPEED, inp.dx))
            dy = max(-PLAYER_SPEED, min(PLAYER_SPEED, inp.dy))
            x = max(0.0, min(float(ARENA_WIDTH),  x + dx))
            y = max(0.0, min(float(ARENA_HEIGHT), y + dy))
        return x, y

    def pending_count(self) -> int:
        return len(self._inputs)

    def oldest_pending_ms(self) -> float:
        """How long (ms) the oldest unACKed input has been waiting."""
        if not self._inputs:
            return 0.0
        return (time.time() - self._inputs[0].sent_at) * 1000


class LocalPlayer:
    """
    The client's local representation of the player character.

    Maintains:
      - Predicted position (updated immediately on input)
      - PredictionBuffer (stores unACKed inputs for reconciliation)
      - Reconciliation logic (corrects position when server state arrives)
    """

    def __init__(self, client_id: str):
        self.client_id = client_id
        self.x = float(ARENA_WIDTH)  / 2
        self.y = float(ARENA_HEIGHT) / 2
        self.buffer = PredictionBuffer()
        self._corrections = 0   # stat counter

    def apply_local_input(self, seq: int, dx: float, dy: float):
        """
        Step 1 of prediction: immediately move locally AND record the input.
        Called the moment the player presses a key.
        """
        dx = max(-PLAYER_SPEED, min(PLAYER_SPEED, dx))
        dy = max(-PLAYER_SPEED, min(PLAYER_SPEED, dy))
        self.x = max(0.0, min(float(ARENA_WIDTH),  self.x + dx))
        self.y = max(0.0, min(float(ARENA_HEIGHT), self.y + dy))
        self.buffer.push(seq, dx, dy)

    def reconcile(self, server_x: float, server_y: float,
                  last_processed_seq: int) -> bool:
        """
        Step 4 of prediction: called when server state arrives.

        1. ACK inputs up to last_processed_seq.
        2. Re-simulate remaining inputs from server_x, server_y.
        3. If result differs from local position → snap to corrected position.

        Returns True if a correction was applied (useful for debug/metrics).
        """
        # Discard ACKed inputs
        self.buffer.acknowledge(last_processed_seq)

        # Replay remaining inputs on top of authoritative server state
        pred_x, pred_y = self.buffer.replay(server_x, server_y)

        # Calculate prediction error
        error = ((pred_x - self.x)**2 + (pred_y - self.y)**2) ** 0.5

        if error > CORRECTION_THRESHOLD:
            log.debug(f"Correction: err={error:.1f}px  "
                      f"local=({self.x:.1f},{self.y:.1f})  "
                      f"corrected=({pred_x:.1f},{pred_y:.1f})")
            self.x = pred_x
            self.y = pred_y
            self._corrections += 1
            return True

        return False

    def force_correction(self, x: float, y: float):
        """
        Handle a MSG_CORRECTION from server — hard snap to given position.
        Called when the server detects an irreconcilable discrepancy.
        """
        self.x = x
        self.y = y
        self.buffer._inputs.clear()   # discard all pending inputs
        self._corrections += 1
        log.warning(f"Force correction applied: ({x:.1f}, {y:.1f})")

    def stats(self) -> dict:
        return {
            'corrections':     self._corrections,
            'pending_inputs':  self.buffer.pending_count(),
            'oldest_pending_ms': round(self.buffer.oldest_pending_ms(), 1)
        }
