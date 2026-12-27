# Room Average Setpoints

A Home Assistant integration that makes a thermostat follow **the average temperature of its rooms** instead of the one spot where it hangs.

The thermostat keeps doing its job (staging, variable speed, safeties). This only shifts its setpoint: *desired temperature + (thermostat reading − room average)*. It works with any thermostat Home Assistant can set, one zone per thermostat.

## Install

1. HACS → ⋮ → **Custom repositories** → add this repository as an **Integration**, download it and restart. Needs Home Assistant 2025.7 or newer.
2. **Settings → Devices & services → Add integration → Room Average Setpoints**.
3. On the integration's page, **Add zone** for each thermostat, and pick its room sensors.
4. Each zone's **Use room average** switch starts off. Switching it on copies the thermostat's current setpoint as the desired temperature.

If automations already adjust the same thermostats, turn them off first.

## How it works

- **Changing the temperature:** use the *Desired* numbers or the thermostat itself. Two degrees up at the wall means two degrees up in the rooms, even if it was changed while Home Assistant was down.
- **One step at a time:** automatic adjustments that ask for more heating or cooling move one degree every 10 minutes, so they don't trigger backup heat. Changes made by a person go through at once.
- **No flapping:** the setpoint has to be at least ¾ of a degree off before it moves.
- **Missing readings:** at least two room sensors must be working. Otherwise the last offset is kept for 2 hours, then the thermostat goes back to normal. Sensors silent for 6 hours are ignored.
- **Pause when sunny** (optional): drops the offset while the sun is up and the sky is clear, for rooms with big windows.
- **Outage sensor** (optional): while it is on, thermostats are left alone. Afterwards the setpoint eases back to the desired temperature. [Solar Battery Manager](https://github.com/Nautilus52/solar-battery-storm-prep) provides one.
- **Switching a zone off** puts the plain desired temperature back.

## Tests

```bash
pip install pytest-homeassistant-custom-component
python -m pytest
```
