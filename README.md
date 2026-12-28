# VicEmergency Incidents for Home Assistant

[![Marketplace Validation](https://github.com/customwebsite/vicemergency-ha/actions/workflows/marketplace-validate.yml/badge.svg)](https://github.com/customwebsite/vicemergency-ha/actions/workflows/marketplace-validate.yml)
[![Hassfest](https://github.com/customwebsite/vicemergency-ha/actions/workflows/hassfest.yml/badge.svg)](https://github.com/customwebsite/vicemergency-ha/actions/workflows/hassfest.yml)

[![Open your Home Assistant instance and show this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=customwebsite&repository=vicemergency-ha&category=integration)

Monitor Victorian emergency incidents and warnings in Home Assistant using the official [VicEmergency](https://emergency.vic.gov.au) GeoJSON data feed.

Track fires, floods, storms, transport incidents, hazmat events, and service outages within a configurable radius of any location in Victoria, Australia. Incidents appear as entities you can use in automations, notifications, and dashboards.

---

## Features

Since v1.5.0 the integration matches the [VicEmergency Übersicht widget](https://github.com/customwebsite/ubersicht-vicemergency-widget) v1.9.1 (same feeds, parsing and decision rules), exposed as Home Assistant entities and events.

- **Map-based zone setup** — interactive map with draggable pin and radius overlay (no manual coordinates)
- **Australian Warning System** — Advice, Watch & Act and Emergency Warning, with the recommended action (e.g. *Stay Informed*, *Leave Now*), the start of the advice text and a link to the full warning
- **Warning areas** — warning polygons are checked against your zone location: *Inside Warning Area* turns on when home is inside one; distance to a warning is measured to the nearest edge of its area
- **Warning events** — `vicemergency_warning` fires once per new or escalated warning at or above your alert level (default Watch & Act), and always when home is inside a warning area — no notification is sent by the integration itself; see [Automations](#automations)
- **Issue times, status and agency** — when each warning was issued / incident updated, status class (responding / under control / safe) and the responsible agency (CFA, FFMVic, VICSES, …)
- **7 category groups** — Fire, Flood, Storm & Weather, Transport, Hazmat & Health, Outages & Closures, Quake — with counts and ON/OFF sensors
- **Earthquakes** — recent quakes from Geoscience Australia within your radius (magnitude, time, felt reports) as geo-location entities, in the Quake group and a *Latest Earthquake* sensor
- **Nearest incident** — distance and 16-point compass bearing
- **Victorian coal generators & reserve (AEMO)** — Yallourn, Loy Yang A and Loy Yang B output as % of capacity, unit outages with expected return dates, and AEMO's Lack of Reserve (LOR) level and forecast notices for Victoria, on their own polling interval
- **Emergency radio** — the ABC emergency broadcaster (and any local community emergency broadcaster) for your zone, and the CFA district dispatch channel (Broadcastify) on CFA incidents, as attributes
- **Three-tier feed fallback** — GeoJSON → JSON → XML; the primary feed is tried first on every poll, so it is used again as soon as it recovers
- **Feed health & resilience** — when a poll fails the last good data is kept and shown as *stale* instead of every entity going unavailable; the feed status shows when VicEmergency last published, whether a backup feed is in use and whether the earthquake feed is down
- **Lovelace card** — warning colours, inside-warning banner, category chips with counts (click to filter), warning advice and issue times, earthquake rows, coal/LOR tile, local emergency radio link
- **Multi-zone support** — monitor multiple locations with independent settings
- **Zero dependencies** — uses only HA built-in libraries, works on all installation types

---

## Installation

### Home Assistant Marketplace (Recommended)

Requires Home Assistant 2026.11 or later.

[![Open your Home Assistant instance and show this repository in the Marketplace.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=customwebsite&repository=vicemergency-ha&category=integration)

1. Click the badge above, or go to **Settings → Marketplace**, select **Add from link** in the upper-right corner, enter `https://github.com/customwebsite/vicemergency-ha` and select **Add**. If asked, choose **Integration** as the type
2. Open **VicEmergency Incidents** in the Marketplace and install it
3. Restart Home Assistant
4. Go to **Settings → Devices & Services → Add Integration → VicEmergency**

### Manual

1. Download the latest release from [GitHub](https://github.com/customwebsite/vicemergency-ha/releases)
2. Copy the `custom_components/vicemergency` folder to your `config/custom_components/` directory
3. Restart Home Assistant
4. Go to **Settings → Devices & Services → Add Integration → VicEmergency**

---

## Configuration

### Setup (Config Flow)

When adding the integration you'll see an interactive map centred on your Home Assistant location:

- **Zone name** — a friendly name for this monitoring zone (e.g. "Home", "Work", "Farm")
- **Location** — drag the pin and adjust the radius to define your monitoring area

The integration tests connectivity to the VicEmergency feed before completing setup.

### Options

After setup, you can adjust these settings via **Settings → Devices & Services → VicEmergency → Configure**:

| Option | Default | Description |
|---|---|---|
| Watch zone radius | from setup | Incidents, warning areas and earthquakes within this distance |
| Update interval | 300 s | How often to poll VicEmergency and Geoscience Australia (minimum 120 s) |
| Exclude categories | None | Category groups to ignore |
| Include statewide | Yes | Whether to include incidents flagged as statewide |
| Lowest warning level that alerts | Watch and Act | For the *Warning Alert* binary sensor and the `vicemergency_warning` event. A warning covering your location always alerts |
| Include earthquakes | Yes | Geoscience Australia 7-day feed |
| Smallest earthquake magnitude | 2.0 | |
| Earthquakes from the last (hours) | 72 | The feed covers 7 days |
| Victorian coal generators and reserve (AEMO) | Yes | Adds a *Grid* device. With several zones, enable it on one only |
| AEMO update interval | 300 s | NEMWeb dispatch data is published every 5 minutes; use a longer interval on a slow or busy network |

---

## Entities

Each zone creates the following entities, grouped under a device *VicEmergency &lt;zone&gt;* (entity ids below are for a zone named "Home").

### Sensors

| Entity | Description |
|---|---|
| `sensor.vicemergency_home_total_incidents` | Incidents, warnings and earthquakes in the zone. Attributes: count per group, `warnings`, `home_inside_warning`, `stale`, `emergency_radio` (+ frequency, url, stream), `local_emergency_radio` |
| `sensor.vicemergency_home_<group>_incidents` | Count per group: `fire`, `flood`, `storm_weather`, `transport`, `hazmat_health`, `outages_closures`, `quake`. Attribute `incidents` (up to 10, nearest first) with category, status, status class, warning level, action, issue time, agency, link, distance, bearing, magnitude, felt reports |
| `sensor.vicemergency_home_highest_warning_level` | `none` / `advice` / `watch_and_act` / `emergency_warning`. Attributes: `label`, `colour`, `warnings` (with advice text and link), `home_inside_warning` |
| `sensor.vicemergency_home_nearest_incident` | Distance (km, 0 inside a warning area) with bearing and details; `cfa_radio` for CFA incidents |
| `sensor.vicemergency_home_latest_earthquake` | Magnitude of the most recent quake in range; time, location, distance, bearing, felt reports |
| `sensor.vicemergency_home_feed_status` | Diagnostic: `ok`, `degraded` (backup feed), `stale` (last poll failed or feed older than 30 min — last good data kept), `failed` (no data yet). Attributes: active endpoint, last published, last success, consecutive failures, earthquake feed state |
| `sensor.vicemergency_home_feed_published` | Diagnostic: when VicEmergency last published its feed |

### Binary Sensors

| Entity | ON when |
|---|---|
| `binary_sensor.vicemergency_home_<group>_active` | Any incident of that group in the zone (7 groups, incl. `quake`) |
| `binary_sensor.vicemergency_home_inside_warning_area` | Your zone location is inside a warning area |
| `binary_sensor.vicemergency_home_warning_alert` | A warning at or above the alert level is within the radius, or home is inside any warning area |
| `binary_sensor.vicemergency_home_feed_stale` | Diagnostic: the data shown is not current |

### Victorian grid (AEMO) — device *VicEmergency &lt;zone&gt; Grid*

| Entity | Description |
|---|---|
| `sensor.vicemergency_home_grid_coal_output` | Yallourn + Loy Yang A + Loy Yang B output, % of 4,890 MW. Attributes: total MW, units running, units down with planned/unplanned outage and expected return date, data time, `stale` (data older than 20 min) |
| `sensor.vicemergency_home_grid_yallourn_output` / `_loy_yang_a_output` / `_loy_yang_b_output` | Per-station %, with each unit's MW, %, outage and return date |
| `sensor.vicemergency_home_grid_lack_of_reserve` | `none` / `lor1` / `lor2` / `lor3` — AEMO's declared *actual* LOR for Victoria (counts for 12 h). Attribute `forecast`: upcoming forecast LOR notices |
| `sensor.vicemergency_home_grid_power_sources` | Power supplied in Victoria (MW). Attributes: `sources` (coal, wind, hydro, grid batteries, gas, rooftop solar, solar farms, net from other states, each with MW and %), `states` (flow to or from each state), `net_import_mw`, data time, `stale` |
| `binary_sensor.vicemergency_home_grid_reserve_warning` | Actual LOR2 or LOR3 declared for Victoria |
| `binary_sensor.vicemergency_home_grid_coal_unit_outage` | At least one coal unit is down (under 10 MW) |

A unit that is down with no outage declared shows as "Just dropped out – reason not yet published". AEMO's MTPASA availability file starts a few days ahead, so a unit that has just tripped often shows that way.

### Geo-Location Entities

Each active incident, warning and earthquake within the zone creates a `geo_location` entity (source `vicemergency`) that appears on the map, shows the distance from the zone centre and carries the details above as attributes. Warnings also carry their area outline as `polygons` (not recorded in history). Entities are removed when the incident ends.

### Events

| Event | Fired |
|---|---|
| `vicemergency_warning` | Once per new or escalated warning at or above the alert level, or whose area covers your location. Data: `zone`, `entry_id`, `incident_id`, `warning_level`, `warning_label`, `previous_level`, `escalated`, `home_inside`, `title`, `message`, `category`, `location`, `distance_km`, `bearing`, `action`, `advice`, `link`, `issued`, `agency`. What has been alerted is remembered across restarts |
| `vicemergency_incident_new` / `_updated` / `_removed` | Incident lifecycle (all incident fields) |

---

## Dashboard Examples

### Summary card only

```yaml
type: custom:vicemergency-card
entity: sensor.vicemergency_home_total_incidents
```

### Summary card with auto-showing map

The map appears only when there are active incidents and hides when all clear:

```yaml
type: vertical-stack
cards:
  - type: custom:vicemergency-card
    entity: sensor.vicemergency_home_total_incidents
  - type: conditional
    conditions:
      - entity: sensor.vicemergency_home_total_incidents
        state_not: "0"
    card:
      type: map
      geo_location_sources:
        - vicemergency
      default_zoom: 10
      hours_to_show: 0
```

### Map with small incident pins and a home pin

The lock card keeps the map still until it is tapped, so scrolling the page never moves it. Clicking an incident in the summary card's list moves this map to it and colours its pin red; clicking the same incident again goes back to the normal view.

```yaml
type: custom:vicemergency-lock-card
relock_seconds: 30    # optional
marker_size: 28       # optional: incident pin size in px (Home Assistant's default is 48)
home_pin: true        # optional: draw zones as a pin
incident_zoom: 11     # optional: zoom when an incident is clicked
card:
  type: map
  entities:
    - zone.home
  geo_location_sources:
    - source: vicemergency
      label_mode: icon   # the incident's icon instead of letters
      focus: false       # keep the map centred on home
  default_zoom: 8
  hours_to_show: 0
```

### Compact mode (no incident list)

```yaml
type: custom:vicemergency-card
entity: sensor.vicemergency_home_total_incidents
compact: true
```

### Coal generators only (e.g. on an energy prices dashboard)

Shows just the Victorian coal generator and Lack of Reserve report, always open — the same report the coal tile opens on the full card, drawn by the same code, so both stay in step. Needs AEMO grid data turned on in the integration options.

```yaml
type: custom:vicemergency-card
entity: sensor.vicemergency_home_total_incidents
coal_only: true
title: Victorian coal generators   # optional
```

### Victoria's power sources only

Victoria's power by source, and the flows to and from other states. Needs AEMO grid data turned on in the integration options.

```yaml
type: custom:vicemergency-card
entity: sensor.vicemergency_home_total_incidents
sources_only: true
title: Victoria's power   # optional
```

---

## Automations

### Phone notification for new or escalated warnings (as the widget's desktop alert)

```yaml
automation:
  - alias: "VicEmergency - Warning"
    triggers:
      - trigger: event
        event_type: vicemergency_warning
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: "{{ trigger.event.data.title }}"
          message: "{{ trigger.event.data.message }}"
          data:
            url: "{{ trigger.event.data.link }}"
            push:
              sound:
                name: default
                critical: "{{ 1 if trigger.event.data.home_inside or trigger.event.data.warning_level == 'emergency_warning' else 0 }}"
                volume: 1.0
```

### Your location is inside a warning area

```yaml
automation:
  - alias: "VicEmergency - Home inside warning area"
    triggers:
      - trigger: state
        entity_id: binary_sensor.vicemergency_home_inside_warning_area
        to: "on"
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: "VicEmergency — your location is inside a warning area"
          message: >
            {% set w = state_attr('binary_sensor.vicemergency_home_inside_warning_area', 'warnings')[0] %}
            {{ w.warning_label }} — {{ w.category }}: {{ w.action }}
```

### New fire nearby

```yaml
automation:
  - alias: "VicEmergency - New fire alert"
    triggers:
      - trigger: event
        event_type: vicemergency_incident_new
        event_data:
          category_group: fire
    conditions:
      - condition: template
        value_template: "{{ trigger.event.data.distance_km < 20 }}"
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: "New fire near {{ trigger.event.data.zone }}"
          message: >
            {{ trigger.event.data.display_title }}
            {{ trigger.event.data.distance_km }} km {{ trigger.event.data.bearing }}
            Status: {{ trigger.event.data.status }}
```

### Feed stale for an hour

```yaml
automation:
  - alias: "VicEmergency - Feed stale"
    triggers:
      - trigger: state
        entity_id: binary_sensor.vicemergency_home_feed_stale
        to: "on"
        for:
          hours: 1
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: "VicEmergency data is not current"
          message: "Showing data from {{ state_attr('binary_sensor.vicemergency_home_feed_stale', 'last_success') }}. Check emergency.vic.gov.au."
```

### Lack of Reserve declared

```yaml
automation:
  - alias: "VicEmergency - LOR2/LOR3"
    triggers:
      - trigger: state
        entity_id: binary_sensor.vicemergency_home_grid_reserve_warning
        to: "on"
    actions:
      - action: notify.mobile_app_my_phone
        data:
          title: "AEMO reserve warning for Victoria"
          message: "{{ state_attr('sensor.vicemergency_home_grid_lack_of_reserve', 'label') }}"
```

---

## ⚠️ Important Safety Notice

**This integration is an informational tool only.** It is not a replacement for official emergency warnings and should never be relied upon as your sole source of emergency information.

During an emergency, always:

- Visit **[emergency.vic.gov.au](https://emergency.vic.gov.au)** for official warnings and updates
- Tune in to your local **ABC Radio** emergency broadcaster — ABC Melbourne 774 AM in Melbourne ([listen live](https://www.abc.net.au/listen/live/melbourne)); the `emergency_radio` attribute and the card footer show the station for your zone
- Call **000** for life-threatening emergencies
- Follow instructions from emergency services personnel
- Monitor the **VicEmergency app** on your mobile device

Data feeds may be delayed, incomplete, or unavailable during major events. Sensor and card states may not reflect the current situation on the ground. Always verify critical information through official channels before making safety decisions.

---

## Data Source

This integration uses the official VicEmergency GeoJSON feed at `emergency.vic.gov.au/public/osom-geojson.json`, published by Emergency Management Victoria under Creative Commons Attribution 3.0 Australia.

The feed aggregates incidents from 9 source agencies including CFA, VICSES, BOM, Parks Victoria, VicRoads, ESTA, Melbourne Water, DELWP, and Ambulance Victoria.

### Fallback Chain

If the primary GeoJSON endpoint fails:

1. **Primary:** `emergency.vic.gov.au/public/osom-geojson.json` (full geometry, CAP warnings, publish time)
2. **Fallback JSON:** `data.emergency.vic.gov.au/Show?pageId=getIncidentJSON` (flat lat/lon, incidents only)
3. **Fallback XML:** `data.emergency.vic.gov.au/Show?pageId=getIncidentXML` (flat lat/lon, incidents only)

The primary is tried first on every poll. Fallback feeds have no warning areas, CAP event types or publish time. If all three fail the last good data is kept and reported as stale.

### Earthquakes

Geoscience Australia [Earthquakes@GA](https://earthquakes.ga.gov.au) 7-day feed:
`earthquakes.ga.gov.au/geoserver/earthquakes/wfs?service=WFS&request=getfeature&typeNames=earthquakes:earthquakes_seven_days&outputFormat=application/json`.
If it is unavailable the integration carries on with VicEmergency data (and the last earthquake data).

### Victorian Coal Generators & Reserve

From AEMO's public [NEMWeb](https://nemweb.com.au/Reports/Current/) reports, saved in `.storage/vicemergency.aemo`:

- **Unit output** — `Dispatch_SCADA` (every 5 minutes). Full capacity is each station's published capacity split evenly between its units (Yallourn 1,480 MW, Loy Yang A 2,210 MW, Loy Yang B 1,200 MW). A unit under 10 MW counts as down
- **Outage status** — `MTPASA_DUIDAvailability` (a ~3 MB zip, downloaded only when a new one is published): owners' declared planned / unplanned outages and the first day the unit is available again
- **Reserve warnings** — AEMO `Market_Notice` reserve notices for Victoria. Only declared actual LOR notices set the level; declared forecasts are listed with their times

A download that is cut off or damaged never replaces the data already held; the file is tried again on the next poll.

---

## Category Groups

| Group | Example incident types |
|---|---|
| 🔥 Fire | Bushfire, Planned Burn, Burn Area, Burn Advice |
| 🌊 Flood | Flood, Riverine Flood, Flash Flood, Coastal Flood, Dam Failure |
| ⛈️ Storm & Weather | Storm, Severe Storm, Severe Thunderstorm, Severe Weather, Damaging Winds, Tsunami, Landslide |
| 🚗 Transport | Vehicle/Aircraft/Rail/Marine Accident, Rescue |
| ☣️ Hazmat & Health | Hazardous Material, Medical, Shark Sighting, Water Pollution |
| 🚧 Outages & Closures | Power/Gas/Water Outage, Road Closed, School/Beach/Park Closure |
| 🌏 Quake | Earthquakes from Geoscience Australia (and VicEmergency "Earthquake" incidents) |

Warnings and notices whose category is generic ("Advice", "Community Update") are grouped by their CAP event type, then by their second category (the hazard).

---

## License

MIT License — see [LICENSE](LICENSE) for details.

Data sourced from the State of Victoria under [Creative Commons Attribution 3.0 Australia](https://creativecommons.org/licenses/by/3.0/au/). Earthquake data © Commonwealth of Australia (Geoscience Australia), [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/). Generator and reserve data from AEMO NEMWeb.
