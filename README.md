# Room Average Setpoints

A Home Assistant integration that makes a thermostat follow **the average temperature of its rooms** instead of the one spot where it hangs.

The thermostat keeps doing its job (staging, variable speed, safeties). This only shifts its setpoint: *desired temperature + (thermostat reading − room average)*. It works with any thermostat Home Assistant can set, one zone per thermostat.

## Install

1. HACS → ⋮ → **Custom repositories** → add this repository as an **Integration**, download it and restart. Needs Home Assistant 2025.7 or newer.
2. **Settings → Devices & services → Add integration → Room Average Setpoints**.
3. On the integration's page, **Add zone** for each thermostat, and pick its room sensors.
4. Each zone's **Use room average** switch starts off. Switching it on copies the thermostat's current setpoint as the desired temperature.

If automations already adjust the same thermostats, turn them off first.

## Setup

**Shared settings:** outage sensor, weather, lowest sun height and cloud cover, all optional or pre-filled.

| Zone setting | Meaning |
|---|---|
| Thermostat | The climate entity to adjust. One zone per thermostat |
| Room temperature sensors | The rooms to average |
| Thermostat temperature sensor | Only needed if the thermostat doesn't report its own temperature |
| Largest offset | The setpoint never moves further than this from the desired temperature (default 4°) |

## Entities

Each zone gets its own device, named "*Zone* room average".

| Entity | What it does |
|---|---|
| Use room average (switch) | Turns averaging on or off for the zone |
| Pause when sunny (switch) | Drops the offset on sunny days |
| Desired heat, Desired cool (number) | What the rooms should average |
| Average (sensor) | Current room average |
| Status (sensor) | What it is doing and why. Attributes: `offset`, `last_sent` |
| Sun heating the house (binary sensor) | Shared by all zones |

## How it works

- **Changing the temperature:** use the *Desired* numbers or the thermostat itself. Two degrees up at the wall means two degrees up in the rooms, even if it was changed while Home Assistant was down.
- **One step at a time:** automatic adjustments that ask for more heating or cooling move one degree every 10 minutes, so they don't trigger backup heat. Changes made by a person go through at once.
- **Two setpoints:** in Heat mode only the heating setpoint is adjusted, and in Cool mode only the cooling one, because many thermostats lock the other. In Auto both move together.
- **No flapping:** the setpoint has to be at least ¾ of a degree off before it moves.
- **Missing readings:** at least two room sensors must be working. Otherwise the last offset is kept for 2 hours, then the thermostat goes back to normal. Sensors silent for 6 hours are ignored.
- **Pause when sunny** (optional): drops the offset while the sun is up and the sky is clear, for rooms with big windows.
- **Outage sensor** (optional): while it is on, thermostats are left alone. Afterwards the setpoint eases back to the desired temperature. [Solar Battery Manager](https://github.com/Nautilus52/solar-battery-storm-prep) provides one.
- **Switching a zone off** puts the plain desired temperature back.

## Troubleshooting

- **The setpoint isn't what I chose.** That's the offset at work. See the Status sensor's `offset`.
- **Nothing happens.** Check Status: the zone may be off, paused, or missing readings.
- **It starts from the wrong temperature.** Turn the zone off, set the thermostat, and turn the zone back on.

## Tests

```bash
pip install pytest-homeassistant-custom-component
python -m pytest
```
