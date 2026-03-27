# =============================================================================
# client/game_ui.py
# Place this file at:  multiplayer-game-engine/client/game_ui.py
#
# TERMINAL-BASED GAME UI
#
# Renders the game in the terminal using ASCII art + ANSI escape codes.
# No external libraries required (cross-platform: Windows, Mac, Linux).
#
# Controls:
#   WASD or Arrow keys — move player
#   T                  — type a chat message
#   Q or Ctrl+C        — quit
#   M                  — show metrics
#
# The UI runs a 30 Hz render loop that:
#   1. Reads pressed keys (non-blocking)
#   2. Translates keys to dx/dy inputs
#   3. Calls client.send_input()
#   4. Reads current positions from client.get_all_positions()
#   5. Renders arena + players to terminal
# =============================================================================

import sys
import os
import time
import threading
import platform

# ── Platform-specific keyboard input ─────────────────────────────────────────
if platform.system() == 'Windows':
    import msvcrt
    def _getch_nowait():
        """Return pressed key (lowercase) or None, non-blocking."""
        if msvcrt.kbhit():
            ch = msvcrt.getch()
            try:
                return ch.decode('utf-8').lower()
            except Exception:
                return None
        return None
else:
    import tty
    import termios
    import select
    def _getch_nowait():
        """Return pressed key or None, non-blocking."""
        dr, _, _ = select.select([sys.stdin], [], [], 0)
        if dr:
            ch = sys.stdin.read(1)
            return ch.lower()
        return None


# ── ANSI helpers ──────────────────────────────────────────────────────────────
def _clear():
    if platform.system() == 'Windows':
        os.system('cls')
    else:
        sys.stdout.write('\033[2J\033[H')
        sys.stdout.flush()

def _move_home():
    """Move cursor to top-left without clearing — avoids flicker."""
    sys.stdout.write('\033[H')
    sys.stdout.flush()

def _move_cursor(row, col):
    sys.stdout.write(f'\033[{row};{col}H')

def _color(text, code):
    return f'\033[{code}m{text}\033[0m'

def _bold(text):
    return f'\033[1m{text}\033[0m'

# ANSI color codes for players
PLAYER_COLORS = {
    '#e74c3c': '31',   # red
    '#3498db': '34',   # blue
    '#2ecc71': '32',   # green
    '#f39c12': '33',   # yellow
    '#9b59b6': '35',   # magenta
    '#1abc9c': '36',   # cyan
    '#e67e22': '33',   # orange (yellow fallback)
    '#e91e63': '35',   # pink (magenta fallback)
}


class TerminalGameUI:
    """
    Terminal-based game UI using ASCII art arena.

    Arena is scaled down to fit comfortably in any terminal window.
    Game arena: 800x600 → Terminal: 60x20 characters
    """

    ARENA_COLS = 60    # terminal columns for arena
    ARENA_ROWS = 20    # terminal rows for arena
    SCALE_X    = 13.3  # game_pixels / terminal_cell  (800/60)
    SCALE_Y    = 30.0  # game_pixels / terminal_cell  (600/20)

    def __init__(self, client):
        self.client = client
        self._running  = False
        self._chat_log: list[str] = []
        self._status   = "Connecting..."
        self._chat_mode = False
        self._chat_buf  = ""

    def _world_to_term(self, x: float, y: float) -> tuple[int, int]:
        """Convert game coordinates to terminal cell (col, row)."""
        col = max(1, min(self.ARENA_COLS, int(x / self.SCALE_X)))
        row = max(1, min(self.ARENA_ROWS, int(y / self.SCALE_Y)))
        return col, row

    def _render(self):
        """Draw one frame to the terminal."""
        positions = self.client.get_all_positions()
        metrics   = self.client.metrics.summary()

        # Build arena grid
        arena = [['·'] * self.ARENA_COLS for _ in range(self.ARENA_ROWS)]
        # Draw coins
        coins = self.client.last_state.get("coins", [])

        for coin in coins:
            col, row = self._world_to_term(coin["x"], coin["y"])
            r, c = row - 1, col - 1
            if 0 <= r < self.ARENA_ROWS and 0 <= c < self.ARENA_COLS:
                arena[r][c] = _color('$', '33')   # yellow coin

        # Place remote players
        for rp in positions['remote']:
            col, row = self._world_to_term(rp['x'], rp['y'])
            r, c = row - 1, col - 1
            if 0 <= r < self.ARENA_ROWS and 0 <= c < self.ARENA_COLS:
                color_code = PLAYER_COLORS.get(rp.get('color', ''), '33')
                # Trim ID to 2 chars for display
                label = rp['id'][-2:].upper()
                arena[r][c] = _color('●', color_code)

        # Place local player (always shown as @)
        lp = positions['local']
        col, row = self._world_to_term(lp['x'], lp['y'])
        r, c = row - 1, col - 1
        if 0 <= r < self.ARENA_ROWS and 0 <= c < self.ARENA_COLS:
            arena[r][c] = _bold(_color('@', '92'))   # bright green

        # Build output lines
        lines = []
        border_top = '┌' + '─' * self.ARENA_COLS + '┐'
        border_bot = '└' + '─' * self.ARENA_COLS + '┘'

        lines.append(_bold('  MULTIPLAYER GAME ENGINE  ') +
                     f'  Player: {_color(self.client.client_id, "36")}')
        lines.append(border_top)

        for row_cells in arena:
            lines.append('│' + ''.join(row_cells) + '│')

        lines.append(border_bot)

        # Stats panel — use variables to avoid f-string quoting issues (Python < 3.12)
        rtt    = metrics['avg_rtt_ms']
        jitter = metrics['jitter_ms']
        loss   = metrics['packet_loss_pct']
        ups    = metrics['state_updates_s']
        corr   = metrics['corrections']
        lp_x   = lp['x']
        lp_y   = lp['y']
        lines.append(
            '  RTT: ' + _color(f'{rtt:.1f}ms', '33') + '  '
            'Jitter: ' + _color(f'{jitter:.1f}ms', '33') + '  '
            'Loss: ' + _color(f'{loss:.1f}%', '31') + '  '
            'Updates/s: ' + _color(str(ups), '32') + '  '
            'Corrections: ' + str(corr)
        )

        total_players = 1 + len(positions['remote'])
        time_left = self.client.last_state.get("time_left", 0)

        lines.append(
            '  Players online: ' + _color(str(total_players), '36') + '  '
            + f'Pos: ({lp_x:.0f}, {lp_y:.0f})  '
            + f'Time: {time_left}s  '
            + self._status
        )

        lines.append(_color('  Controls: WASD=move  T=chat  M=metrics  Q=quit', '90'))

        # Chat log (last 4 messages)
        lines.append('  ' + '─' * 40)
        # Scoreboard
        for p in self.client.last_state.get("players", []):
            lines.append(f"  {p['id']}: {p.get('score',0)} coins")
            
        winner = self.client.last_state.get("winner")
        if winner:
            lines.append(_color(f"  WINNER: {winner} ", "92"))
            
        for msg in self._chat_log[-4:]:
            lines.append(f'  {msg}')

        if self._chat_mode:
            lines.append(f'  > {self._chat_buf}_')
        else:
            lines.append('  (press T to chat)')

        # Render
        sys.stdout.write('\033[H')
        sys.stdout.write('\n'.join(lines))
        sys.stdout.write('\033[J')   # clear rest of screen
        sys.stdout.flush()

    def _input_loop(self):
        """Read keyboard and send inputs at 30 Hz."""
        step = 5.0   # movement step in game pixels per keypress

        while self._running:
            key = _getch_nowait()

            if key is None:
                key = ''

            if self._chat_mode:
                if key == '\r' or key == '\n':
                    if self._chat_buf.strip():
                        self.client.send_chat(self._chat_buf.strip())
                        self._chat_log.append(
                            f'{self.client.client_id}: {self._chat_buf.strip()}'
                        )
                    self._chat_mode = False
                    self._chat_buf  = ""
                elif key in ('\x7f', '\b'):   # backspace
                    self._chat_buf = self._chat_buf[:-1]
                elif key == '\x1b':           # escape
                    self._chat_mode = False
                    self._chat_buf  = ""
                elif len(key) == 1 and key.isprintable():
                    self._chat_buf += key
                continue

            # Movement
            dx, dy = 0.0, 0.0
            if key in ('w', '\x1b[a'):   dy = -step
            elif key in ('s', '\x1b[b'): dy =  step
            elif key in ('a', '\x1b[d'): dx = -step
            elif key in ('d', '\x1b[c'): dx =  step
            elif key == 't':
                self._chat_mode = True
                continue
            elif key == 'm':
                self.client.metrics.print_summary()
                continue
            elif key in ('q', '\x03'):   # q or Ctrl+C
                self._running = False
                continue

            if dx != 0 or dy != 0:
                self.client.send_input(dx, dy)
                self._status = f"↑↓←→ input sent  seq={self.client._seq}"

            time.sleep(1/30)

    def _on_chat(self, sender: str, message: str):
        if sender != self.client.client_id:
            self._chat_log.append(f'{sender}: {message}')
            if len(self._chat_log) > 20:
                self._chat_log.pop(0)

    def run(self):
        """Main UI entry point. Blocks until user quits."""
        self.client.on_chat_message = self._on_chat
        self.client.on_state_update = lambda _: None   # state handled in render

        _clear()

        # On Unix, set terminal to raw mode for single-keypress reading
        old_settings = None
        if platform.system() != 'Windows':
            fd = sys.stdin.fileno()
            old_settings = termios.tcgetattr(fd)
            tty.setraw(fd)

        self._running = True

        # Input loop in background thread
        input_thread = threading.Thread(target=self._input_loop,
                                        daemon=True, name="ui-input")
        input_thread.start()

        try:
            while self._running:
                _move_home()        # move cursor instead of clearing screen
                self._render()
                time.sleep(1/30)    # smoother rendering
        except KeyboardInterrupt:
            pass
        finally:
            # Restore terminal settings
            if old_settings is not None:
                termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
            _clear()
            print("Game session ended.")
