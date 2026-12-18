"""Constants for the E.ON Next integration."""
DOMAIN = "eon_next"

GRAPHQL_URL = "https://api.eonnext-kraken.energy/v1/graphql/"
REST_URL = "https://api.eonnext-kraken.energy/v1"

CONF_SCAN_INTERVAL = "scan_interval"   # minutes
CONF_GAS_UNIT = "gas_unit"
CONF_IMPORT_STATS = "import_statistics"

DEFAULT_SCAN_INTERVAL = 30
MIN_SCAN_INTERVAL = 15
GAS_UNIT_M3 = "m3"
GAS_UNIT_KWH = "kwh"

HISTORY_DAYS = 7          # how far back to fetch half-hourly data each poll
TELEMETRY_INTERVAL = 60   # seconds, only used if live telemetry works

ELECTRICITY = "electricity"
GAS = "gas"
