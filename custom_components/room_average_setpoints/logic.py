"""Pure rules for Room Average Setpoints (no Home Assistant imports)."""

from __future__ import annotations

from collections.abc import Iterable

from .const import DEADBAND_STEPS


def room_average(values: Iterable[float | None]) -> float | None:
    """Average of the usable sensors; None unless at least two (or the only one) are."""
    values = list(values)
    good = [v for v in values if v is not None]
    if not good or len(good) < min(2, len(values)):
        return None
    return sum(good) / len(good)


def offset_for(thermostat: float, average: float, limit: float) -> float:
    """Degrees to add to the desired temperature, limited either way."""
    return max(-limit, min(limit, thermostat - average))


def next_setpoint(
    current: float, desired: float, offset: float, step: float, *, by_user: bool, heating: bool
) -> float:
    """What the thermostat should be set to now.

    Automatic adjustments that call for more heating or cooling move one step at a
    time, so they never make the system jump to full power or backup heat. A change
    made by a person goes through at once.
    """
    goal = desired + offset
    if abs(goal - current) < DEADBAND_STEPS * step and not by_user:
        return current
    target = round(goal / step) * step
    if by_user:
        return target
    if heating:
        return min(target, current + step)
    return max(target, current - step)


class Debounced:
    """A yes/no that must hold for a while before it counts."""

    def __init__(self, on_delay: float, off_delay: float) -> None:
        self._delay = {True: on_delay, False: off_delay}
        self.value = False
        self._since: float | None = None

    def update(self, now: float, raw: bool) -> bool:
        if raw == self.value:
            self._since = None
        elif self._since is None:
            self._since = now
        elif now - self._since >= self._delay[raw]:
            self.value, self._since = raw, None
        return self.value
