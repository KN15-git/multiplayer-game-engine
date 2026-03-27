# =============================================================================
# server/game_state.py
# Place this file at:  multiplayer-game-engine/server/game_state.py
#
# Authoritative game state — the server's single source of truth.
#
# WHY AUTHORITATIVE SERVER?
#   In multiplayer games, each client predicts its own movement locally,
#   but the SERVER is the final arbiter of where everything actually is.
#   This prevents cheating and resolves conflicts between clients.
#   Clients receive server state and correct themselves if they drifted.
# =============================================================================

import threading
import time
import math
import logging
import random 

from protocol.constants import ARENA_WIDTH, ARENA_HEIGHT, PLAYER_SPEED

log = logging.getLogger(__name__)


class Player:
    """
    Represents one connected player on the server side.

    Tracks:
      - Position (x, y) — authoritative coordinates
      - last_seq        — highest input sequence number processed
                          (used to reject duplicate/old packets)
      - last_seen       — timestamp of last received packet
                          (used to detect disconnected clients)
      - score           — simple score counter for demo purposes
    """

    def __init__(self, client_id: str, x: float = None, y: float = None):
        self.client_id  = client_id
        # Spawn players spread around the arena center
        self.x = x if x is not None else ARENA_WIDTH / 2 + (hash(client_id) % 200 - 100)
        self.y = y if y is not None else ARENA_HEIGHT / 2 + (hash(client_id) % 200 - 100)
        self.last_seq   = -1
        self.last_seen  = time.time()
        self.score      = 0
        self.color      = self._assign_color(client_id)

    @staticmethod
    def _assign_color(client_id: str) -> str:
        """Give each player a distinct color based on their ID hash."""
        colors = ['#e74c3c', '#3498db', '#2ecc71', '#f39c12',
                  '#9b59b6', '#1abc9c', '#e67e22', '#e91e63']
        return colors[abs(hash(client_id)) % len(colors)]

    def apply_input(self, dx: float, dy: float):
        """
        Apply movement delta, clamped to arena bounds.

        We clamp dx/dy to PLAYER_SPEED to prevent speed hacks —
        a malicious client cannot move more than allowed per input.
        """
        dx = max(-PLAYER_SPEED, min(PLAYER_SPEED, dx))
        dy = max(-PLAYER_SPEED, min(PLAYER_SPEED, dy))
        self.x = max(0.0, min(float(ARENA_WIDTH),  self.x + dx))
        self.y = max(0.0, min(float(ARENA_HEIGHT), self.y + dy))
        self.last_seen = time.time()

    def to_dict(self) -> dict:
        """Serialize player to dict for inclusion in state snapshot."""
        return {
            'id':    self.client_id,
            'x':     round(self.x, 2),
            'y':     round(self.y, 2),
            'score': self.score,
            'color': self.color
        }

    def distance_to(self, other: 'Player') -> float:
        return math.sqrt((self.x - other.x)**2 + (self.y - other.y)**2)


class GameState:
    """
    Authoritative server-side world state.

    Thread-safety:
        All public methods acquire self._lock before reading or writing
        player data. This ensures the UDP receive thread, broadcast thread,
        and SSL accept thread can all call these methods safely.

    Design note:
        We use a single coarse-grained lock (not per-player locks) because:
        1. Critical sections are short (dict lookup + arithmetic)
        2. Simpler to reason about correctness
        3. Lock contention is negligible at <= 8 clients at 20 Hz
    """

    def __init__(self):
        self._lock    = threading.Lock()
        self._players: dict[str, Player] = {}
        self._tick    = 0
        self._start   = time.time()
        self._total_inputs = 0     # for stats reporting
        # coin game settings
        self._coins = []
        self._coin_count = 10
        self._game_duration = 60
        self._game_start = time.time()

        self.spawn_coins()

    # ── Player lifecycle ──────────────────────────────────────────────────────

    def spawn_coins(self):
        """Spawn coins randomly in the arena."""
        self._coins = []
        for _ in range(self._coin_count):
            self._coins.append({
                "x": random.randint(20, ARENA_WIDTH - 20),
                "y": random.randint(20, ARENA_HEIGHT - 20)
            })
    
    
    def add_player(self, client_id: str) -> bool:
        """
        Register a new player. Returns False if already registered.
        Thread-safe.
        """
        with self._lock:
            if client_id in self._players:
                return False
            self._players[client_id] = Player(client_id)
            log.info(f"Player added: {client_id}  "
                     f"pos=({self._players[client_id].x:.0f},"
                     f"{self._players[client_id].y:.0f})")
            return True

    def remove_player(self, client_id: str):
        """Remove a player. Silent if not found. Thread-safe."""
        with self._lock:
            if client_id in self._players:
                del self._players[client_id]
                log.info(f"Player removed: {client_id}")

    def get_player_count(self) -> int:
        with self._lock:
            return len(self._players)

    def list_players(self) -> list[str]:
        with self._lock:
            return list(self._players.keys())

    # ── Input processing ──────────────────────────────────────────────────────

    def apply_input(self, client_id: str, seq: int,
                    dx: float, dy: float) -> bool:
        """
        Apply a player's input if the sequence number is newer than the last.

        Sequence number check prevents:
          - Duplicate packets (same seq received twice due to retry)
          - Reordered packets (old packet arrives after newer one)

        Returns True if input was applied, False if rejected (stale/duplicate).
        """
        with self._lock:
            p = self._players.get(client_id)
            if p is None:
                return False

            if seq <= p.last_seq:
                # Stale or duplicate — silently discard
                return False

            p.last_seq = seq
            p.apply_input(dx, dy)

            # coin collection
            for coin in list(self._coins):
                if abs(p.x - coin["x"]) < 20 and abs(p.y - coin["y"]) < 20:
                    p.score += 1
                    self._coins.remove(coin)

            # respawn coins if needed
                if len(self._coins) == 0:
                    self.spawn_coins()

                    self._total_inputs += 1
            return True

    # ── State snapshot ────────────────────────────────────────────────────────

    def snapshot(self) -> dict:
        """
        Return the full authoritative world state as a serializable dict.

        This is broadcast to ALL clients at TICK_RATE Hz.
        Clients use this to:
          1. Update remote player positions (with interpolation)
          2. Reconcile their own predicted position
        """
        with self._lock:
            self._tick += 1
            time_left = max(0, self._game_duration - (time.time() - self._game_start))

        winner = None
        if time_left <= 0:
            winner = self.get_winner()

        return {
            'tick': self._tick,
            'ts': int(time.time() * 1000) & 0xFFFFFFFF,
            'players': [p.to_dict() for p in self._players.values()],
            'coins': self._coins,
            'time_left': int(time_left),
            'winner': winner
        } 
        
    def get_winner(self):
        """Return player with highest score when game ends."""
        if time.time() - self._game_start < self._game_duration:
            return None

        if not self._players:
            return None

        winner = max(self._players.values(), key=lambda p: p.score)
        return winner.client_id              

    # ── Timeout cleanup ───────────────────────────────────────────────────────

    def remove_timed_out(self, timeout: float) -> list[str]:
        """
        Remove players who haven't sent any packet for `timeout` seconds.
        Returns list of removed client_ids.
        Called periodically by the server's maintenance thread.
        """
        cutoff = time.time() - timeout
        to_remove = []
        with self._lock:
            for cid, p in list(self._players.items()):
                if p.last_seen < cutoff:
                    to_remove.append(cid)
        for cid in to_remove:
            self.remove_player(cid)
            log.warning(f"Player timed out and removed: {cid}")
        return to_remove

    # ── Stats ─────────────────────────────────────────────────────────────────

    def stats(self) -> dict:
        uptime = time.time() - self._start
        with self._lock:
            n = len(self._players)
        return {
            'uptime_s':     round(uptime, 1),
            'players':      n,
            'ticks':        self._tick,
            'total_inputs': self._total_inputs,
            'tick_rate_actual': round(self._tick / uptime, 1) if uptime > 0 else 0
        }
