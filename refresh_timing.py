"""Wall-clock aligned refresh timing; no catch-up queue for missed minutes."""
import math

REFRESH_SECONDS = 60
UI_TICK_SECONDS = 0.5


def next_minute_boundary(now):
    return (math.floor(now / REFRESH_SECONDS) + 1) * REFRESH_SECONDS


def ui_tick_delay_ms(now):
    # Keep UI checks on clock half-seconds, including the :00 minute boundary.
    next_tick = (math.floor(now / UI_TICK_SECONDS) + 1) * UI_TICK_SECONDS
    return max(1, math.ceil((next_tick - now) * 1000))
