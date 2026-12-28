"""End-to-end tests in a test Home Assistant instance."""

from datetime import timedelta

from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.config_entries import SOURCE_USER, ConfigSubentryData
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.room_average_setpoints.const import DOMAIN
from custom_components.room_average_setpoints.logic import Debounced, next_setpoint, room_average

T, OUT = "climate.up", "binary_sensor.outage"
S = ["sensor.r1", "sensor.r2"]
P = "up_room_average"
ENABLE, SUNP = f"switch.{P}_use_room_average", f"switch.{P}_pause_when_sunny"
HEAT, COOL, STATUS = f"number.{P}_desired_heat", f"number.{P}_desired_cool", f"sensor.{P}_status"


class Env:
    def __init__(self, hass, freezer):
        self.hass, self.freezer, self.calls, self.deaf = hass, freezer, [], False

    async def set(self, e, v, **a):
        old = self.hass.states.get(e)
        self.hass.states.async_set(e, str(v), {**(old.attributes if old else {}), **a})
        await self.hass.async_block_till_done()

    async def wait(self, minutes):
        for _ in range(minutes):
            self.freezer.tick(timedelta(minutes=1))
            async_fire_time_changed(self.hass)
            await self.hass.async_block_till_done()

    async def call(self, domain, service, e, **d):
        await self.hass.services.async_call(domain, service, {"entity_id": e, **d}, blocking=True)
        await self.hass.async_block_till_done()

    def t(self, k="temperature"):
        return self.hass.states.get(T).attributes[k]

    def v(self, e):
        return self.hass.states.get(e).state

    def install(self):
        async def handle(call):
            self.calls.append(dict(call.data))
            if not self.deaf:
                st = self.hass.states.get(T)
                self.hass.states.async_set(T, st.state, {**st.attributes, **{k: v for k, v in call.data.items() if k != "entity_id"}})
        self.hass.services.async_register("climate", "set_temperature", handle)


async def start(hass, freezer, *, reading=70, rooms=(70, 70)):
    hass.config.units = US_CUSTOMARY_SYSTEM
    freezer.move_to("2026-12-07 17:00:00+00:00")
    e = Env(hass, freezer)
    await e.set(T, "heat", temperature=68, current_temperature=reading, min_temp=45, max_temp=90)
    for s, r in zip(S, rooms):
        await e.set(s, r, unit_of_measurement="°F")
    await e.set(OUT, "off")
    await e.set("weather.x", "sunny", cloud_coverage=10)
    await e.set("sun.sun", "above_horizon", elevation=30)
    e.entry = MockConfigEntry(
        domain=DOMAIN, unique_id=DOMAIN,
        options={"outage_entity": OUT, "weather_entity": "weather.x", "sun_min_elevation": 0, "sun_max_cloud_cover": 60},
        subentries_data=[ConfigSubentryData(
            subentry_type="zone", title="Up", unique_id=None,
            data={"name": "Up", "climate_entity": T, "room_sensors": S, "max_offset": 4})],
    )
    e.entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(e.entry.entry_id)
    await hass.async_block_till_done()
    e.install()
    return e


async def on(e):
    await e.call("switch", "turn_on", ENABLE)


async def test_follows_average_one_step_at_a_time(hass, freezer):
    e = await start(hass, freezer, reading=72, rooms=(69, 69))
    assert e.calls == []
    await on(e)
    assert e.v(HEAT) == "68.0" and e.t() == 69
    await e.wait(5)
    assert e.t() == 69
    await e.wait(6)
    assert e.t() == 70
    await e.wait(40)
    assert e.t() == 71 and e.v(HEAT) == "68.0"               # 68 + (72 - 69), then stays


async def test_less_heat_goes_at_once(hass, freezer):
    e = await start(hass, freezer, reading=68, rooms=(71, 71))
    await on(e)
    assert e.t() == 65


async def test_no_flapping_at_the_rounding_edge(hass, freezer):
    e = await start(hass, freezer)
    await on(e)
    for i in range(12):
        await e.set(S[0], 69.2 if i % 2 else 68.8)           # offset 0.4 / 0.6
        await e.wait(10)
    assert e.calls == []


async def test_wall_change_and_app_change(hass, freezer):
    e = await start(hass, freezer, reading=72, rooms=(70, 70))
    await on(e)
    await e.wait(30)
    assert e.t() == 70
    await e.set(T, "heat", temperature=72)
    assert e.v(HEAT) == "70.0"
    await e.wait(30)
    assert e.t() == 72
    await e.call("number", "set_value", HEAT, value=73)
    assert e.t() == 75                                       # a person asked: at once


async def test_outage_is_left_alone_and_not_adopted(hass, freezer):
    e = await start(hass, freezer)
    await on(e)
    await e.set(OUT, "on")
    await e.set(T, "heat", temperature=62)                   # the outage logic lowers the heat
    await e.wait(60)
    assert e.calls == [] and e.v(HEAT) == "68.0" and "outage" in e.v(STATUS)
    await e.set(OUT, "off")
    assert e.v(HEAT) == "68.0"
    await e.wait(15)
    assert e.t() in (63, 64)                                 # eases back up
    await e.wait(60)
    assert e.t() == 68


async def test_outage_sensor_missing_after_restart(hass, freezer):
    e = await start(hass, freezer, reading=72, rooms=(69, 69))
    await e.set(OUT, "unavailable")
    await on(e)
    await e.wait(4)
    assert e.calls == []
    await e.wait(15)
    assert e.t() > 68


async def test_restart_keeps_offset_and_catches_wall_change(hass, freezer):
    e = await start(hass, freezer, reading=72, rooms=(69, 69))
    await on(e)
    await e.wait(40)
    assert e.t() == 71
    assert await hass.config_entries.async_unload(e.entry.entry_id)
    for s in S:
        await e.set(s, "unavailable")
    await e.set(T, "heat", temperature=73)                   # changed while we were away
    e.calls.clear()
    assert await hass.config_entries.async_setup(e.entry.entry_id)
    await hass.async_block_till_done()
    e.install()
    await e.wait(30)
    assert e.v(HEAT) == "70.0" and e.t() == 73 and e.calls == []
    await e.wait(120)
    assert e.t() < 73                                        # gave up on the readings


async def test_lost_command_is_not_a_wall_change(hass, freezer):
    e = await start(hass, freezer, reading=70, rooms=(68, 68))
    e.deaf = True
    await on(e)
    await e.wait(8)
    assert len(e.calls) >= 2 and e.v(HEAT) == "68.0"
    e.deaf = False
    await e.wait(30)
    assert e.t() == 70 and e.v(HEAT) == "68.0"


async def test_mode_changes_and_auto(hass, freezer):
    e = await start(hass, freezer)
    await on(e)
    await e.set(T, "off")
    await e.wait(20)
    await e.set(T, "heat_cool", target_temp_low=66, target_temp_high=78, temperature=None)
    await e.wait(40)
    assert e.t("target_temp_low") == 68 and e.v(HEAT) == "68.0" and e.v(COOL) == "78.0"
    await e.call("number", "set_value", HEAT, value=77)
    assert float(e.v(COOL)) == 80 and e.t("target_temp_high") == 80


async def test_heat_mode_with_two_setpoints(hass, freezer):
    """Thermostats that keep a heating and a cooling setpoint in plain heat mode."""
    e = await start(hass, freezer, reading=68.7, rooms=(65.3, 65.3))
    await e.set(T, "heat", temperature=None, target_temp_low=68, target_temp_high=72)
    await on(e)
    assert e.v(STATUS) == "Following the room average"
    assert (e.t("target_temp_low"), e.t("target_temp_high")) == (69, 72)
    await e.wait(60)
    assert (e.t("target_temp_low"), e.t("target_temp_high")) == (71, 74)
    assert all({"target_temp_low", "target_temp_high"} <= set(c) and "temperature" not in c for c in e.calls)
    await e.set(T, "heat", target_temp_low=73)               # two up at the wall
    assert e.v(HEAT) == "70.0" and e.v(COOL) == "72.0"
    await e.set(T, "off")
    assert e.v(STATUS) == "Heating and cooling are off"
    await e.set(T, "heat", target_temp_low=None, target_temp_high=None)
    assert "No setpoint found" in e.v(STATUS)


async def test_ignored_cooling_setpoint_does_not_speed_up_the_heat(hass, freezer):
    """A thermostat that locks its cooling setpoint while heating."""
    e = await start(hass, freezer, reading=72, rooms=(68, 68))
    await e.set(T, "heat", temperature=None, target_temp_low=68, target_temp_high=72)

    async def heat_only(call):
        e.calls.append(dict(call.data))
        assert call.data["target_temp_low"] <= call.data["target_temp_high"]   # or it is refused
        st = hass.states.get(T)
        new = {k: v for k, v in call.data.items() if k == "target_temp_low" or (k == "target_temp_high" and st.state != "heat")}
        hass.states.async_set(T, st.state, {**st.attributes, **new})

    hass.services.async_register("climate", "set_temperature", heat_only)
    await on(e)
    for minute, heat in ((8, 69), (4, 70), (10, 71), (10, 72)):
        await e.wait(minute)
        assert e.t("target_temp_low") == heat
    e.calls.clear()
    await e.wait(60)
    assert e.t("target_temp_low") == 72 and e.t("target_temp_high") == 72
    assert e.v(HEAT) == "68.0" and e.v(COOL) == "72.0"       # not mistaken for a wall change
    assert e.calls == []                                     # nothing left to say
    await e.call("number", "set_value", HEAT, value=70)
    assert e.t("target_temp_low") == 74                      # above the locked one is fine
    await e.call("number", "set_value", HEAT, value=68)
    await e.set(T, "heat_cool")                              # unlocked: opens up at once
    await e.wait(1)
    assert (e.t("target_temp_low"), e.t("target_temp_high")) == (72, 77)
    assert e.v(HEAT) == "68.0" and e.v(COOL) == "73.0"       # 73: kept 3 above the 70 above


async def test_sun_pause(hass, freezer):
    e = await start(hass, freezer, reading=72, rooms=(69, 69))
    await e.call("switch", "turn_on", SUNP)
    await on(e)
    await e.wait(60)
    assert e.t() == 68 and "sunny" in e.v(STATUS)
    await e.set("sun.sun", "below_horizon", elevation=-5)
    await e.wait(75)
    assert e.t() == 71


async def test_turning_off_restores_plain_setpoint(hass, freezer):
    e = await start(hass, freezer, reading=72, rooms=(69, 69))
    await on(e)
    await e.wait(40)
    await e.call("switch", "turn_off", ENABLE)
    assert e.t() == 68
    await e.set(T, "heat", temperature=60)
    e.calls.clear()
    await e.wait(30)
    assert e.calls == []


async def test_flows(hass, freezer):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    entry = r["result"]
    zone = {"name": "Up", "climate_entity": T, "room_sensors": S, "max_offset": 3}
    flow = hass.config_entries.subentries
    r = await flow.async_init((entry.entry_id, "zone"), context={"source": SOURCE_USER})
    r = await flow.async_configure(r["flow_id"], zone)
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert len(entry.runtime_data.zones) == 1
    r = await flow.async_init((entry.entry_id, "zone"), context={"source": SOURCE_USER})
    r = await flow.async_configure(r["flow_id"], {**zone, "name": "Again"})
    assert r["errors"] == {"climate_entity": "already_used"}


def test_rules():
    assert room_average([70, None, None]) is None and room_average([70, 72, None]) == 71 and room_average([70]) == 70
    assert next_setpoint(68, 70, 2, 1, by_user=False, heating=True) == 69
    assert next_setpoint(76, 74, 0, 1, by_user=False, heating=False) == 75
    d = Debounced(10, 20)
    assert not d.update(0, True) and not d.update(9, True) and d.update(10, True)
    assert d.update(11, False) and d.update(30, False) and not d.update(31, False)
