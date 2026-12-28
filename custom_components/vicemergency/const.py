"""Constants for the VicEmergency integration."""

from __future__ import annotations

DOMAIN = "vicemergency"
MANUFACTURER = "Customwebsite"
ATTRIBUTION = (
    "Data provided by the State of Victoria, Australia under "
    "Creative Commons Attribution 3.0 Australia"
)

# ---------------------------------------------------------------------------
# Configuration keys
# ---------------------------------------------------------------------------

CONF_NAME = "name"
CONF_LOCATION = "location"
CONF_RADIUS = "radius"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_EXCLUDE_CATEGORIES = "exclude_categories"
CONF_INCLUDE_STATEWIDE = "include_statewide"
CONF_SHOW_EARTHQUAKES = "show_earthquakes"
CONF_QUAKE_MIN_MAG = "quake_min_magnitude"
CONF_QUAKE_MAX_AGE_H = "quake_max_age_hours"
CONF_ALERT_LEVEL = "alert_level"
CONF_AEMO_ENABLED = "aemo_enabled"
CONF_AEMO_SCAN_INTERVAL = "aemo_scan_interval"
CONF_ROADS_KEY = "roads_key"
CONF_EPA_KEY = "epa_key"

DEFAULT_NAME = "VicEmergency"
DEFAULT_RADIUS = 50.0  # km
DEFAULT_SCAN_INTERVAL = 300  # 5 minutes
MIN_SCAN_INTERVAL = 120  # 2 minutes
MAX_SCAN_INTERVAL = 86400  # 24 hours

DEFAULT_SHOW_EARTHQUAKES = True
DEFAULT_QUAKE_MIN_MAG = 2.0
DEFAULT_QUAKE_MAX_AGE_H = 72  # the GA feed covers 7 days
DEFAULT_ALERT_LEVEL = "watch_and_act"
DEFAULT_AEMO_ENABLED = True
DEFAULT_AEMO_SCAN_INTERVAL = 300  # AEMO dispatch SCADA is published every 5 minutes
MIN_AEMO_SCAN_INTERVAL = 300
MAX_AEMO_SCAN_INTERVAL = 3600

# ---------------------------------------------------------------------------
# Feed endpoints
# ---------------------------------------------------------------------------

FEED_URL_PRIMARY = (
    "https://emergency.vic.gov.au/public/osom-geojson.json"
)
FEED_URL_FALLBACK_JSON = (
    "https://data.emergency.vic.gov.au/Show?pageId=getIncidentJSON"
)
FEED_URL_FALLBACK_XML = (
    "https://data.emergency.vic.gov.au/Show?pageId=getIncidentXML"
)

# Geoscience Australia earthquakes — past 7 days, GeoJSON (WFS)
QUAKE_FEED_URL = (
    "https://earthquakes.ga.gov.au/geoserver/earthquakes/wfs?service=WFS"
    "&request=getfeature&typeNames=earthquakes:earthquakes_seven_days"
    "&outputFormat=application/json"
)
QUAKE_ATTRIBUTION = (
    "Earthquake data © Commonwealth of Australia (Geoscience Australia), CC BY 4.0"
)

# AEMO NEMWeb public reports
NEMWEB_BASE = "https://nemweb.com.au/Reports/Current"
NEMWEB_SCADA_DIR = f"{NEMWEB_BASE}/Dispatch_SCADA/"
NEMWEB_DISPATCHIS_DIR = f"{NEMWEB_BASE}/DispatchIS_Reports/"
NEMWEB_ROOFTOP_DIR = f"{NEMWEB_BASE}/ROOFTOP_PV/ACTUAL/"
NEMWEB_MTPASA_DIR = f"{NEMWEB_BASE}/MTPASA_DUIDAvailability/"
NEMWEB_NOTICE_DIR = f"{NEMWEB_BASE}/Market_Notice/"
AEMO_ATTRIBUTION = "Data from AEMO NEMWeb (Australian Energy Market Operator)"

# Optional feeds (each user's own free key) — same limits as the widget
ROADS_URL = (
    "https://api.opendata.transport.vic.gov.au/api/opendata/roads/disruptions/unplanned/v3"
    "?page=1&limit=500"
)
AIR_URL = (
    "https://gateway.api.epa.vic.gov.au/environmentMonitoring/v1/sites"
    "?environmentalSegment=air"
)
ROADS_SIGNUP_URL = "https://opendata-signup.transport.vic.gov.au/"
EPA_SIGNUP_URL = "https://portal.api.epa.vic.gov.au/"
AIRWATCH_URL = "https://www.epa.vic.gov.au/check-air-and-water-quality"
ROADS_MIN_INTERVAL = 240  # seconds between road disruption fetches
AIR_MIN_INTERVAL = 900  # seconds between air quality fetches
OPTIONAL_KEEP_MINUTES = 30  # last good answer is shown for this long
AIR_MAX_KM = 60

# A feed whose own "lastUpdated" is older than this is reported as stale
FEED_STALE_MINUTES = 30

# ---------------------------------------------------------------------------
# Feed types to exclude by default (informational, not active incidents)
# ---------------------------------------------------------------------------

DEFAULT_EXCLUDED_FEEDTYPES: set[str] = {
    "burn-area",
}

# ---------------------------------------------------------------------------
# Fallback strategy constants
# ---------------------------------------------------------------------------

PRIMARY_FAIL_THRESHOLD = 3
STALENESS_WINDOW = 3600  # 60 minutes

# ---------------------------------------------------------------------------
# Category group mapping
# ---------------------------------------------------------------------------

CATEGORY_GROUPS: dict[str, str] = {
    "Fire": "fire",
    "Bushfire": "fire",
    "Planned Burn": "fire",
    "Burn Area": "fire",
    "Burn Advice": "fire",
    "Flood": "flood",
    "Flooding": "flood",
    "Riverine Flood": "flood",
    "Flash Flood": "flood",
    "Coastal Flood": "flood",
    "Dam Failure": "flood",
    "Storm": "storm_weather",
    "Severe Storm": "storm_weather",
    "Severe Weather": "storm_weather",
    "Severe Thunderstorm": "storm_weather",
    "Damaging Winds": "storm_weather",
    "Tornado/Cyclone": "storm_weather",
    "Met": "storm_weather",
    "Earthquake": "quake",
    "Tsunami": "storm_weather",
    "Landslide": "storm_weather",
    "Vehicle Accident": "transport",
    "Aircraft Accident": "transport",
    "Rail Accident": "transport",
    "Marine Accident": "transport",
    "Rescue": "transport",
    "Accident / Rescue": "transport",
    "Hazardous Material": "hazmat_health",
    "Medical": "hazmat_health",
    "Animal Health": "hazmat_health",
    "Dangerous Animal": "hazmat_health",
    "Oiled Wildlife": "hazmat_health",
    "Animal Plague": "hazmat_health",
    "Insect Plague": "hazmat_health",
    "Shark Sighting": "hazmat_health",
    "Water Pollution": "hazmat_health",
    "Plant Health": "hazmat_health",
    "Env": "hazmat_health",
    "Tree Down": "outages_closures",
    "Building Damage": "outages_closures",
    "Fallen Power Lines": "outages_closures",
    "Road Closed": "outages_closures",
    "Road Affected": "outages_closures",
    "Rail Disruption": "outages_closures",
    "Power Outage": "outages_closures",
    "Gas Outage": "outages_closures",
    "Water Outage": "outages_closures",
    "Park/Forest Closure": "outages_closures",
    "Beach Closure": "outages_closures",
    "School Closure": "outages_closures",
}

SUMMARY_GROUPS: list[str] = [
    "fire",
    "flood",
    "storm_weather",
    "transport",
    "hazmat_health",
    "outages_closures",
    "quake",
    "other",
]

GROUP_FRIENDLY_NAMES: dict[str, str] = {
    "fire": "Fire",
    "flood": "Flood",
    "storm_weather": "Storm & Weather",
    "transport": "Transport",
    "hazmat_health": "Hazmat & Health",
    "outages_closures": "Outages & Closures",
    "quake": "Quake",
    "other": "Other",
}

# ---------------------------------------------------------------------------
# MDI icons
# ---------------------------------------------------------------------------

CATEGORY_ICONS: dict[str, str] = {
    "Fire": "mdi:fire",
    "Bushfire": "mdi:fire",
    "Planned Burn": "mdi:fire-alert",
    "Burn Area": "mdi:fire-alert",
    "Burn Advice": "mdi:fire-alert",
    "Flood": "mdi:flood",
    "Dam Failure": "mdi:flood",
    "Storm": "mdi:weather-lightning",
    "Damaging Winds": "mdi:weather-windy",
    "Tornado/Cyclone": "mdi:weather-tornado",
    "Met": "mdi:weather-partly-cloudy",
    "Earthquake": "mdi:earth",
    "Tsunami": "mdi:waves",
    "Landslide": "mdi:landslide",
    "Vehicle Accident": "mdi:car-emergency",
    "Aircraft Accident": "mdi:airplane-alert",
    "Rail Accident": "mdi:train-variant",
    "Marine Accident": "mdi:ferry",
    "Rescue": "mdi:ambulance",
    "Accident / Rescue": "mdi:ambulance",
    "Hazardous Material": "mdi:biohazard",
    "Medical": "mdi:hospital-box",
    "Animal Health": "mdi:paw",
    "Dangerous Animal": "mdi:alert-octagon",
    "Oiled Wildlife": "mdi:paw",
    "Animal Plague": "mdi:bug",
    "Insect Plague": "mdi:bug",
    "Shark Sighting": "mdi:shark-fin",
    "Water Pollution": "mdi:water-alert",
    "Plant Health": "mdi:sprout",
    "Env": "mdi:leaf",
    "Tree Down": "mdi:tree",
    "Building Damage": "mdi:home-alert",
    "Fallen Power Lines": "mdi:transmission-tower-off",
    "Road Closed": "mdi:road-variant",
    "Road Affected": "mdi:road-variant",
    "Rail Disruption": "mdi:train-variant",
    "Power Outage": "mdi:flash-off",
    "Gas Outage": "mdi:gas-burner",
    "Water Outage": "mdi:water-off",
    "Park/Forest Closure": "mdi:pine-tree",
    "Beach Closure": "mdi:beach",
    "School Closure": "mdi:school",
    "Community Update": "mdi:bullhorn",
    "Advice": "mdi:information",
    "Flooding": "mdi:flood",
}

DEFAULT_ICON = "mdi:alert"

GROUP_ICONS: dict[str, str] = {
    "fire": "mdi:fire",
    "flood": "mdi:flood",
    "storm_weather": "mdi:weather-lightning",
    "transport": "mdi:car-emergency",
    "hazmat_health": "mdi:biohazard",
    "outages_closures": "mdi:road-variant",
    "quake": "mdi:earth",
    "other": "mdi:alert-circle-outline",
}

# ---------------------------------------------------------------------------
# Australian Warning System levels
# ---------------------------------------------------------------------------

WARNING_LEVELS: dict[str, int] = {
    "advice": 1,
    "watch_and_act": 2,
    "emergency_warning": 3,
}

FEEDTYPE_WARNING_MAP: dict[str, str] = {
    "warning": "advice",
    "watch-and-act": "watch_and_act",
    "emergency-warning": "emergency_warning",
}

# Colours used by the Übersicht widget and the Lovelace card
WARNING_COLOURS: dict[str, str] = {
    "none": "#808080",
    "advice": "#FFC107",
    "watch_and_act": "#FF6D00",
    "emergency_warning": "#D50000",
}

WARNING_LABELS: dict[str, str] = {
    "advice": "Advice",
    "watch_and_act": "Watch and Act",
    "emergency_warning": "Emergency Warning",
}

# ---------------------------------------------------------------------------
# Incident status → how serious it still is
# ---------------------------------------------------------------------------

STATUS_RESPONDING = "responding"
STATUS_UNDER_CONTROL = "under_control"
STATUS_SAFE = "safe"

# ---------------------------------------------------------------------------
# Responsible agency (sourceOrg / agency code → full name)
# ---------------------------------------------------------------------------

AGENCIES: list[tuple[str, str]] = [
    (r"CFA", "CFA (Country Fire Authority)"),
    (r"DEECA|DELWP|FFMV", "Forest Fire Management Victoria (DEECA)"),
    (r"SES", "VICSES (State Emergency Service)"),
    (r"FRV|MFB", "FRV (Fire Rescue Victoria)"),
    (r"ESTA", "Triple Zero Victoria"),
    (r"EMV", "Emergency Management Victoria"),
    (r"BOM", "Bureau of Meteorology"),
    (r"EPA", "EPA Victoria"),
    (r"POL", "Victoria Police"),
    (r"DTP", "Department of Transport and Planning"),
]

# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------

EVENT_WARNING = f"{DOMAIN}_warning"
