"""Constants for Room Average Setpoints."""

DOMAIN = "room_average_setpoints"
NAME = "Room Average Setpoints"
SUBENTRY_ZONE = "zone"

CONF_OUTAGE = "outage_entity"
CONF_WEATHER = "weather_entity"
CONF_SUN_ELEVATION = "sun_min_elevation"
CONF_SUN_CLOUDS = "sun_max_cloud_cover"

CONF_NAME = "name"
CONF_CLIMATE = "climate_entity"
CONF_SENSORS = "room_sensors"
CONF_THERMOSTAT_SENSOR = "thermostat_sensor"
CONF_MAX_OFFSET = "max_offset"

DEFAULT_SUN_ELEVATION = 0
DEFAULT_SUN_CLOUDS = 60
DEFAULT_MAX_OFFSET = 4

TICK_S = 60
APPLY_EVERY_S = 600             # automatic adjustments, one step at most each time
WRITE_CONFIRM_S = 120           # a setpoint not taken after this long is sent again
MAX_RETRIES = 2                 # then not again until the next regular adjustment
SENSOR_MAX_AGE_S = 6 * 3600     # a sensor silent for this long is left out
HOLD_OFFSET_S = 2 * 3600        # keep the last offset this long when readings are missing
OUTAGE_UNKNOWN_S = 300          # wait this long for the outage entity after a restart
SUN_ON_DELAY_S = 15 * 60
SUN_OFF_DELAY_S = 30 * 60
DEADBAND_STEPS = 0.75           # how far off the setpoint must be, in thermostat steps
