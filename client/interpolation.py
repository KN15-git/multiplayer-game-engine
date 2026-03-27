# =============================================================================
# client/interpolation.py
# Place this file at:  multiplayer-game-engine/client/interpolation.py
#
# ENTITY INTERPOLATION — smooth rendering of remote players
#
# THE PROBLEM:
#   The server sends state updates at 20 Hz (every 50ms).
#   If we render remote players AT the received position, they will "teleport"
#   50ms worth of movement every frame — visually jerky.
#   Network jitter makes this worse: sometimes packets arrive 30ms apart,
#   sometimes 80ms apart.
#
# THE SOLUTION — Interpolation:
#   Instead of rendering at the LATEST received position, we render at a
#   position BETWEEN the two most recent received positions, at a time that
#   is slightly in the PAST (render delay = 100ms = 2 ticks of buffer).
#
#   This gives us a buffer of at least 1-2 state updates to interpolate
#   between, producing perfectly smooth movement at any frame rate.
#
# TRADE-OFF:
#   Remote players appear 100ms behind their actual position.
#   This is acceptable for non-competitive games.
#   In competitive games, the delay is reduced and extrapolation is added.
# =============================================================================

import time
import logging

log = logging.getLogger(__name__)

# How far in the past we render remote entities (seconds).
# Must be >= 1 server tick interval (1/20 = 50ms) to have something to interpolate.
RENDER_DELAY = 0.10    # 100ms


class StateSnapshot:
    """One received position sample for a remote entity."""
    __slots__ = ('recv_time', 'x', 'y')

    def __init__(self, x: float, y: float):
        self.recv_time = time.time()
        self.x = x
        self.y = y


class RemoteEntity:
    """
    Interpolates a remote player's position between received server snapshots.

    Usage:
        entity = RemoteEntity('player_abc')
        # When state arrives from server:
        entity.push_state(x, y)
        # When rendering:
        draw_at_x, draw_at_y = entity.get_interpolated()
    """

    def __init__(self, entity_id: str, color: str = '#888888'):
        self.entity_id = entity_id
        self.color     = color
        self._history: list[StateSnapshot] = []
        self._max_history = 30   # ~1.5 seconds of history at 20 Hz

    def push_state(self, x: float, y: float, color: str = None):
        """Record a new position from a server state update."""
        if color:
            self.color = color
        self._history.append(StateSnapshot(x, y))
        # Prune old history
        if len(self._history) > self._max_history:
            self._history.pop(0)

    def get_interpolated(self) -> tuple[float, float]:
        """
        Return the smoothly interpolated position to render at.

        Algorithm:
        1. Target render time = now - RENDER_DELAY (100ms in the past)
        2. Find the two snapshots that bracket that target time
        3. Linearly interpolate between them based on alpha = elapsed fraction
        4. If no bracket found (target time before all history), use oldest
        5. If target time after all history (no new data), use latest
        """
        if not self._history:
            return 0.0, 0.0

        if len(self._history) == 1:
            s = self._history[0]
            return s.x, s.y

        render_time = time.time() - RENDER_DELAY

        # Target time is before our earliest sample — use oldest
        if render_time <= self._history[0].recv_time:
            s = self._history[0]
            return s.x, s.y

        # Target time is after our latest sample — return latest
        # (mild extrapolation would go here in a more advanced engine)
        if render_time >= self._history[-1].recv_time:
            s = self._history[-1]
            return s.x, s.y

        # Find the two snapshots that straddle render_time
        for i in range(len(self._history) - 1):
            s0 = self._history[i]
            s1 = self._history[i + 1]
            if s0.recv_time <= render_time <= s1.recv_time:
                time_range = s1.recv_time - s0.recv_time
                if time_range < 1e-9:   # avoid division by zero
                    return s1.x, s1.y
                alpha = (render_time - s0.recv_time) / time_range
                # Linear interpolation: lerp(a, b, t) = a + t*(b-a)
                x = s0.x + alpha * (s1.x - s0.x)
                y = s0.y + alpha * (s1.y - s0.y)
                return x, y

        # Fallback
        s = self._history[-1]
        return s.x, s.y

    def history_count(self) -> int:
        return len(self._history)
