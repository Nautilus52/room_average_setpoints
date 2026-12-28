"""Shifts each zone's setpoint so the zone follows the average of its rooms."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    APPLY_EVERY_S,
    CONF_CLIMATE,
    CONF_MAX_OFFSET,
    CONF_OUTAGE,
    CONF_SENSORS,
    CONF_SUN_CLOUDS,
    CONF_SUN_ELEVATION,
    CONF_THERMOSTAT_SENSOR,
    CONF_WEATHER,
    DEFAULT_MAX_OFFSET,
    DEFAULT_SUN_CLOUDS,
    DEFAULT_SUN_ELEVATION,
    DOMAIN,
    HOLD_OFFSET_S,
    MAX_RETRIES,
    OUTAGE_UNKNOWN_S,
    SENSOR_MAX_AGE_S,
    SUBENTRY_ZONE,
    SUN_OFF_DELAY_S,
    SUN_ON_DELAY_S,
    TICK_S,
    WRITE_CONFIRM_S,
)
from .logic import Debounced, next_setpoint, offset_for, room_average

_LOGGER = logging.getLogger(__name__)

HEAT, COOL = "heat", "cool"
BAD = (None, "", "unknown", "unavailable")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def sides(st: State) -> dict[str, str]:
    """Which setpoints this thermostat has now, and the attribute each one is in.

    Some thermostats keep separate heating and cooling setpoints even in plain heat
    or cool mode, so this can return both there. See active_sides.
    """
    if st.state not in ("heat", "cool", "heat_cool", "auto"):
        return {}
    attrs = st.attributes
    if st.state in ("heat", "cool") and _is_number(attrs.get("temperature")):
        return {HEAT if st.state == "heat" else COOL: "temperature"}
    if _is_number(attrs.get("target_temp_low")) and _is_number(attrs.get("target_temp_high")):
        return {HEAT: "target_temp_low", COOL: "target_temp_high"}
    return {}


def active_sides(st: State) -> dict[str, str]:
    """The setpoints in use. In heat or cool mode the other one does nothing, and
    many thermostats lock it, so it is left alone."""
    return {
        side: attr for side, attr in sides(st).items()
        if st.state not in ("heat", "cool") or side == st.state
    }


@dataclass
class ZoneState:
    """Everything about a zone that must survive a restart."""

    enabled: bool = False
    sun_pause: bool = False
    desired: dict[str, float] = field(default_factory=dict)
    sent: dict[str, float] = field(default_factory=dict)       # what we last set
    before: dict[str, float] = field(default_factory=dict)     # what it was, until confirmed
    sent_at: float = 0.0
    mode: str | None = None
    offset: float = 0.0
    offset_at: float = 0.0
    held: bool = False                                         # paused by an outage


class Zone:
    """One thermostat and its room sensors."""

    def __init__(self, controller: Controller, subentry: ConfigSubentry, saved: dict | None) -> None:
        self.controller = controller
        self.hass = controller.hass
        self.id = subentry.subentry_id
        self.name = subentry.title
        self.climate: str = subentry.data[CONF_CLIMATE]
        self.sensors: list[str] = list(subentry.data[CONF_SENSORS])
        self.thermostat_sensor: str | None = subentry.data.get(CONF_THERMOSTAT_SENSOR)
        self.max_offset = float(subentry.data.get(CONF_MAX_OFFSET) or DEFAULT_MAX_OFFSET)
        self.state = ZoneState(**(saved or {}))
        self.average: float | None = None
        self.status = "Off"
        self.next_apply = 0.0
        self.retries = 0
        self.lock = asyncio.Lock()

    # ---------------------------------------------------------------- readings
    def _temperature(self, entity_id: str, now: float) -> float | None:
        st = self.hass.states.get(entity_id)
        if st is None or st.state in BAD or now - st.last_reported.timestamp() > SENSOR_MAX_AGE_S:
            return None
        try:
            value = float(st.state)
        except ValueError:
            return None
        unit = st.attributes.get("unit_of_measurement")
        if unit in (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT):
            value = TemperatureConverter.convert(value, unit, self.controller.unit)
        return value

    def thermostat(self) -> State | None:
        st = self.hass.states.get(self.climate)
        return st if st is not None and st.state not in BAD else None

    def _current(self, st: State) -> dict[str, float]:
        return {side: float(st.attributes[attr]) for side, attr in active_sides(st).items()}

    def step(self, st: State) -> float:
        default = 1.0 if self.controller.fahrenheit else 0.5
        return float(st.attributes.get("target_temp_step") or default)

    def _update_offset(self, st: State, now: float) -> None:
        """Hold the last offset through a gap in the readings, e.g. after a restart."""
        z = self.state
        self.average = room_average([self._temperature(e, now) for e in self.sensors])
        reading = st.attributes.get("current_temperature")
        if self.thermostat_sensor:
            reading = self._temperature(self.thermostat_sensor, now)
        if z.sun_pause and self.controller.sunny:
            z.offset, z.offset_at, self.status = 0.0, now, "Paused: sunny"
        elif self.average is not None and isinstance(reading, (int, float)):
            z.offset = round(offset_for(float(reading), self.average, self.max_offset), 2)
            z.offset_at, self.status = now, "Following the room average"
        elif now - z.offset_at <= HOLD_OFFSET_S:
            self.status = "Readings missing: keeping the last offset"
        else:
            z.offset, self.status = 0.0, "Readings missing: normal thermostat control"

    # -------------------------------------------------------------------- work
    async def update(self, now: float, *, by_user: bool = False) -> None:
        async with self.lock:
            await self._update(now, by_user)
        self.controller.changed()

    async def _update(self, now: float, by_user: bool) -> None:
        z = self.state
        st = self.thermostat()
        if st is None:
            self.status = "Thermostat unavailable" if z.enabled else "Off"
            return
        self._update_offset(st, now)
        if not z.enabled:
            self.status = "Off"
            return
        if self.controller.on_hold(now):
            z.held, self.status = True, "Paused: power outage"
            return
        current = self._current(st)
        if not current:
            z.mode = st.state
            self.status = (
                "Heating and cooling are off" if st.state == "off"
                else f"No setpoint found (thermostat mode: {st.state})"
            )
            return
        if z.held or st.state != z.mode:
            # Setpoints may have been changed for the outage, or belong to another
            # mode: neither is someone asking for a different temperature
            z.held, z.mode = False, st.state
            z.sent.update(current)
            z.before.clear()
            self.next_apply = now                             # may have been out of use until now
        for side, attr in sides(st).items():
            z.desired.setdefault(side, float(st.attributes[attr]))
        for side, value in current.items():
            z.sent.setdefault(side, value)
        if self._adopt(current, self.step(st)):
            _LOGGER.debug("%s: changed at the thermostat to %s", self.name, current)
        if by_user or now >= self.next_apply:
            self.next_apply = now + APPLY_EVERY_S
            await self._send(st, current, now, by_user=by_user)
        elif z.before and self.retries < MAX_RETRIES and now - z.sent_at >= WRITE_CONFIRM_S:
            # Say the same again. Not a new step: that would speed up the heating.
            self.retries += 1
            z.sent_at = now
            await self._call(st, {side: z.sent[side] for side in current})

    def _adopt(self, current: dict[str, float], step: float) -> bool:
        """A setpoint we didn't send was set at the thermostat: move the desired temperature."""
        z, adopted = self.state, False
        for side, value in current.items():
            if abs(value - z.sent[side]) < step / 2:
                z.before.pop(side, None)                      # our setting arrived
            elif side in z.before and abs(value - z.before[side]) < step / 2:
                continue                                      # our setting hasn't arrived (yet)
            else:
                z.desired[side] = self.controller.clamp_desired(z.desired[side] + value - z.sent[side])
                z.sent[side] = value
                z.before.pop(side, None)
                adopted = True
        return adopted

    async def _send(
        self, st: State, current: dict[str, float], now: float, *, by_user: bool, plain: bool = False
    ) -> None:
        z, step = self.state, self.step(st)
        low, high = st.attributes.get("min_temp"), st.attributes.get("max_temp")
        targets = {}
        for side, value in current.items():
            target = next_setpoint(
                value, z.desired[side], 0.0 if plain else z.offset, step,
                by_user=by_user, heating=side == HEAT,
            )
            # Stay inside the thermostat's own range, or its correction would look
            # like a change made at the thermostat
            if low is not None:
                target = max(target, low)
            if high is not None:
                target = min(target, high)
            targets[side] = target
        changed = {s: t for s, t in targets.items() if abs(t - current[s]) >= step / 2}
        if not changed:
            return
        # Remembered before sending, so the echo is recognised as ours
        z.before.update({s: current[s] for s in changed})
        if any(abs(t - z.sent.get(s, t)) >= step / 2 for s, t in targets.items()):
            self.retries = 0                                  # something new to say
        z.sent.update(targets)
        z.sent_at = now
        await self.controller.save_now()
        await self._call(st, targets)

    async def _call(self, st: State, targets: dict[str, float]) -> None:
        attrs = sides(st)
        if len(attrs) > len(targets):
            # Home Assistant wants both or neither, and never the wrong way round.
            # The one not in use stays put unless the other gets too close to it.
            gap = self.controller.min_gap
            low = float(st.attributes[attrs[HEAT]])
            high = float(st.attributes[attrs[COOL]])
            if HEAT in targets:
                targets = {**targets, COOL: max(high, targets[HEAT] + gap)}
            else:
                targets = {**targets, HEAT: min(low, targets[COOL] - gap)}
        try:
            await self.hass.services.async_call(
                "climate", "set_temperature",
                {"entity_id": self.climate, **{attrs[s]: t for s, t in targets.items()}},
                blocking=True,
            )
        except Exception as err:  # noqa: BLE001 - tried again after WRITE_CONFIRM_S
            _LOGGER.warning("%s: could not set %s: %s", self.name, targets, err)

    # ----------------------------------------------------------- user controls
    async def set_enabled(self, on: bool) -> None:
        z, now = self.state, self.controller.now()
        st = self.thermostat()
        async with self.lock:
            current = self._current(st) if st else {}
            if on and not z.enabled:
                # Start from what the thermostat is set to
                z.desired.update({s: float(st.attributes[a]) for s, a in sides(st).items()} if st else {})
                z.sent.update(current)
                z.before.clear()
                z.mode = st.state if st else None
                z.held = False
                self.next_apply = now
            elif not on and z.enabled and current and not self.controller.on_hold(now):
                if all(s in z.desired for s in current):
                    await self._send(st, current, now, by_user=True, plain=True)
            z.enabled = on
        await self.update(now)

    async def set_desired(self, side: str, value: float) -> None:
        z, gap = self.state, self.controller.min_gap
        z.desired[side] = self.controller.clamp_desired(value)
        other = COOL if side == HEAT else HEAT
        if other in z.desired:
            # Heating and cooling must never overlap
            if side == HEAT:
                z.desired[COOL] = max(z.desired[COOL], z.desired[HEAT] + gap)
            else:
                z.desired[HEAT] = min(z.desired[HEAT], z.desired[COOL] - gap)
        await self.update(self.controller.now(), by_user=True)

    async def set_sun_pause(self, on: bool) -> None:
        self.state.sun_pause = on
        await self.update(self.controller.now())


class Controller:
    """All zones, plus what they share: sunshine, outages, saving."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        cfg = {**entry.data, **entry.options}
        self.outage_entity: str | None = cfg.get(CONF_OUTAGE) or None
        self.weather_entity: str | None = cfg.get(CONF_WEATHER) or None
        self.sun_elevation = float(cfg.get(CONF_SUN_ELEVATION, DEFAULT_SUN_ELEVATION))
        self.sun_clouds = float(cfg.get(CONF_SUN_CLOUDS, DEFAULT_SUN_CLOUDS))
        self.unit = hass.config.units.temperature_unit
        self.fahrenheit = self.unit == UnitOfTemperature.FAHRENHEIT
        self.min_gap = 3.0 if self.fahrenheit else 1.5
        self.zones: dict[str, Zone] = {}
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._sun = Debounced(SUN_ON_DELAY_S, SUN_OFF_DELAY_S)
        self._outage_unknown_since: float | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self._listeners: list[Callable[[], None]] = []

    @staticmethod
    def now() -> float:
        return dt_util.utcnow().timestamp()

    @property
    def desired_range(self) -> tuple[float, float]:
        return (45.0, 95.0) if self.fahrenheit else (7.0, 35.0)

    def clamp_desired(self, value: float) -> float:
        low, high = self.desired_range
        return max(low, min(high, round(value, 1)))

    @property
    def sunny(self) -> bool:
        return self._sun.value

    # ------------------------------------------------------------------- setup
    async def async_load(self) -> None:
        saved = await self._store.async_load() or {}
        for subentry in self.entry.subentries.values():
            if subentry.subentry_type == SUBENTRY_ZONE:
                self.zones[subentry.subentry_id] = Zone(self, subentry, saved.get(subentry.subentry_id))

    @callback
    def async_start(self) -> None:
        @callback
        def _started(_hass: HomeAssistant) -> None:
            self._unsubs.append(
                async_track_time_interval(self.hass, self._on_tick, timedelta(seconds=TICK_S))
            )
            watched = [z.climate for z in self.zones.values()]
            if self.outage_entity:
                watched.append(self.outage_entity)
            if watched:
                self._unsubs.append(
                    async_track_state_change_event(self.hass, watched, self._on_change)
                )
            self._run()

        self._unsubs.append(async_at_started(self.hass, _started))

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        await self.save_now()

    def _data(self) -> dict[str, Any]:
        return {zone_id: asdict(zone.state) for zone_id, zone in self.zones.items()}

    async def save_now(self) -> None:
        await self._store.async_save(self._data())

    # ---------------------------------------------------------- shared readings
    def on_hold(self, now: float) -> bool:
        """During an outage, and while we can't tell yet after a restart."""
        if not self.outage_entity:
            return False
        st = self.hass.states.get(self.outage_entity)
        if st is None or st.state in BAD:
            if self._outage_unknown_since is None:
                self._outage_unknown_since = now
            return now - self._outage_unknown_since < OUTAGE_UNKNOWN_S
        self._outage_unknown_since = None
        return st.state == "on"

    def _sunny_now(self) -> bool:
        sun = self.hass.states.get("sun.sun")
        weather = self.hass.states.get(self.weather_entity) if self.weather_entity else None
        if sun is None or weather is None:
            return False
        if (sun.attributes.get("elevation") or -90) <= self.sun_elevation:
            return False
        clouds = weather.attributes.get("cloud_coverage")
        if isinstance(clouds, (int, float)):
            return clouds < self.sun_clouds
        if weather.state in BAD:
            return self.sunny                                  # no news: no change
        return weather.state in ("sunny", "partlycloudy")

    # ------------------------------------------------------------------ events
    @callback
    def _on_tick(self, _now: datetime) -> None:
        self._sun.update(self.now(), self._sunny_now())
        self._run()

    @callback
    def _run(self) -> None:
        for zone in self.zones.values():
            self.hass.async_create_task(zone.update(self.now()))

    @callback
    def _on_change(self, event: Event[EventStateChangedData]) -> None:
        if event.data["entity_id"] == self.outage_entity:
            self._run()
            return
        for zone in self.zones.values():
            if zone.climate == event.data["entity_id"]:
                self.hass.async_create_task(zone.update(self.now()))

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def changed(self) -> None:
        self._store.async_delay_save(self._data, 10)
        for listener in list(self._listeners):
            listener()
