"""Sensor platform for the VicEmergency integration.

Per zone: total count, per-group counts (7 groups incl. earthquakes), highest
warning, nearest incident, latest earthquake, feed status and publish time.
Per zone with AEMO enabled: Victorian coal output (total and per station) and
Lack of Reserve level.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfLength, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VicEmergencyConfigEntry
from .const import (
    AIRWATCH_URL,
    FEED_STALE_MINUTES,
    GROUP_FRIENDLY_NAMES,
    GROUP_ICONS,
    QUAKE_ATTRIBUTION,
    SUMMARY_GROUPS,
    WARNING_COLOURS,
    WARNING_LABELS,
    WARNING_LEVELS,
)
from .coordinator import VicEmergencyCoordinator
from .entity import AemoEntity, VicEmergencyZoneEntity, incident_summary
from .feed.aemo import COAL_SITES
from .feed.radio import cfa_radio_url

LIST_LIMIT = 10


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VicEmergencyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up VicEmergency sensors from a config entry."""
    runtime = entry.runtime_data
    coordinator = runtime.coordinator
    zone_name = runtime.zone_config.name

    entities: list[SensorEntity] = [
        VicEmergencyTotalCountSensor(coordinator, entry, zone_name),
        *(
            VicEmergencyGroupCountSensor(coordinator, entry, zone_name, group)
            for group in SUMMARY_GROUPS
        ),
        VicEmergencyHighestWarningSensor(coordinator, entry, zone_name),
        VicEmergencyNearestSensor(coordinator, entry, zone_name),
        VicEmergencyLatestQuakeSensor(coordinator, entry, zone_name),
        VicEmergencyFeedStatusSensor(coordinator, entry, zone_name),
        VicEmergencyFeedPublishedSensor(coordinator, entry, zone_name),
    ]

    # Optional air quality (only when this zone has an EPA key)
    if runtime.zone_config.epa_key:
        entities.append(VicEmergencyAirQualitySensor(coordinator, entry, zone_name))

    if runtime.aemo is not None:
        entities.append(AemoCoalOutputSensor(runtime.aemo, entry, zone_name))
        entities.extend(
            AemoStationOutputSensor(runtime.aemo, entry, zone_name, key, name)
            for key, name, *_ in COAL_SITES
        )
        entities.append(AemoLorSensor(runtime.aemo, entry, zone_name))
        entities.append(AemoPowerSourcesSensor(runtime.aemo, entry, zone_name))

    async_add_entities(entities)


class VicEmergencyBaseSensor(VicEmergencyZoneEntity, SensorEntity):
    """Base class for all zone sensors."""


class VicEmergencyTotalCountSensor(VicEmergencyBaseSensor):
    """Total number of active incidents (incl. warnings and earthquakes) in the zone."""

    def __init__(self, coordinator: VicEmergencyCoordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_total_incidents"
        self._attr_name = "Total Incidents"
        self._attr_icon = "mdi:alert-circle"
        self._attr_native_unit_of_measurement = "incidents"
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int:
        return len(self._get_incidents())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        incidents = self._get_incidents()
        attrs: dict[str, Any] = {}
        for group in SUMMARY_GROUPS:
            attrs[group] = sum(1 for i in incidents if i.category_group == group)
        other = sum(1 for i in incidents if i.category_group == "other")
        if other:
            attrs["other"] = other
        attrs["warnings"] = sum(1 for i in incidents if i.warning_level)
        attrs["home_inside_warning"] = any(i.home_inside for i in incidents)
        attrs["stale"] = self.coordinator.is_stale

        # Official emergency broadcaster for this zone (ABC Local Radio)
        zone = self.coordinator.zones.get(self._entry.entry_id)
        radio = zone.radio if zone else {}
        if abc := radio.get("abc"):
            attrs["emergency_radio"] = abc["name"]
            attrs["emergency_radio_frequency"] = abc["frequency"]
            attrs["emergency_radio_url"] = abc["url"]
            attrs["emergency_radio_stream"] = abc["stream"]
        if radio.get("local"):
            attrs["local_emergency_radio"] = radio["local"]
        return attrs


class VicEmergencyGroupCountSensor(VicEmergencyBaseSensor):
    """Count of incidents for a specific category group."""

    def __init__(self, coordinator, entry, zone_name: str, group: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._group = group
        friendly = GROUP_FRIENDLY_NAMES.get(group, group)
        self._attr_unique_id = f"{entry.entry_id}_{group}_count"
        self._attr_name = f"{friendly} Incidents"
        self._attr_icon = GROUP_ICONS.get(group, "mdi:alert")
        self._attr_native_unit_of_measurement = "incidents"
        self._attr_state_class = SensorStateClass.MEASUREMENT
        if group == "quake":
            self._attr_attribution = QUAKE_ATTRIBUTION

    def _matching(self):
        return [i for i in self._get_incidents() if i.category_group == self._group]

    @property
    def native_value(self) -> int:
        return len(self._matching())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        matching = self._matching()
        if not matching:
            return {}
        return {"incidents": [incident_summary(i) for i in matching[:LIST_LIMIT]]}


class VicEmergencyHighestWarningSensor(VicEmergencyBaseSensor):
    """Highest Australian Warning System level across all warnings in the zone."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["none", *WARNING_LEVELS]
    _attr_translation_key = "highest_warning"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_highest_warning"
        self._attr_name = "Highest Warning Level"

    def _warnings(self):
        return sorted(
            (i for i in self._get_incidents() if i.warning_level),
            key=lambda i: (-i.warning_rank, not i.home_inside, i.distance_km or 0),
        )

    @property
    def native_value(self) -> str:
        warnings = self._warnings()
        return warnings[0].warning_level if warnings else "none"

    @property
    def icon(self) -> str:
        return {
            "emergency_warning": "mdi:alert-octagon",
            "watch_and_act": "mdi:alert",
            "advice": "mdi:information",
        }.get(self.native_value, "mdi:check-circle")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        level = self.native_value
        warnings = self._warnings()
        return {
            "colour": WARNING_COLOURS.get(level, WARNING_COLOURS["none"]),
            "label": WARNING_LABELS.get(level, "None"),
            "warnings_count": len(warnings),
            "home_inside_warning": any(i.home_inside for i in warnings),
            "warnings": [
                {**incident_summary(i), "advice": i.advice, "warning_label": i.warning_label}
                for i in warnings[:LIST_LIMIT]
            ],
        }


class VicEmergencyNearestSensor(VicEmergencyBaseSensor):
    """Distance to the nearest incident in the zone (0 inside a warning area)."""

    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_native_unit_of_measurement = UnitOfLength.KILOMETERS
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_nearest_incident"
        self._attr_name = "Nearest Incident"
        self._attr_icon = "mdi:map-marker-distance"

    @property
    def native_value(self) -> float | None:
        incidents = self._get_incidents()
        if not incidents or incidents[0].distance_km is None:
            return None
        return round(incidents[0].distance_km, 1)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        incidents = self._get_incidents()
        if not incidents:
            return {}
        nearest = incidents[0]
        attrs = incident_summary(nearest)
        attrs["incident_id"] = attrs.pop("id")
        attrs["home_inside"] = nearest.home_inside
        if radio := cfa_radio_url(nearest.source_org, nearest.latitude, nearest.longitude):
            attrs["cfa_radio"] = radio
        return attrs


class VicEmergencyLatestQuakeSensor(VicEmergencyBaseSensor):
    """Magnitude of the most recent earthquake within the zone radius."""

    _attr_attribution = QUAKE_ATTRIBUTION
    _attr_icon = "mdi:earth"
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_latest_earthquake"
        self._attr_name = "Latest Earthquake"

    def _quakes(self):
        quakes = [i for i in self._get_incidents() if i.is_quake]
        return sorted(
            quakes, key=lambda q: q.created.timestamp() if q.created else 0.0, reverse=True
        )

    @property
    def native_value(self) -> float | None:
        quakes = self._quakes()
        return round(quakes[0].magnitude, 1) if quakes and quakes[0].magnitude else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        quakes = self._quakes()
        attrs: dict[str, Any] = {
            "count": len(quakes),
            "feed_ok": self.coordinator.quake_feed_ok,
        }
        if quakes:
            q = quakes[0]
            attrs.update(
                time=q.created.isoformat() if q.created else None,
                location=q.location,
                distance_km=round(q.distance_km, 1) if q.distance_km is not None else None,
                bearing=q.bearing,
                felt_reports=q.felt_reports,
            )
            attrs["largest_magnitude"] = round(max(x.magnitude or 0 for x in quakes), 1)
        return attrs


class VicEmergencyFeedStatusSensor(VicEmergencyBaseSensor):
    """Diagnostic: feed health (ok / degraded / stale / failed)."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["ok", "degraded", "stale", "failed"]
    _attr_translation_key = "feed_status"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_feed_status"
        self._attr_name = "Feed Status"

    @property
    def available(self) -> bool:
        return True  # reports "failed" itself

    @property
    def native_value(self) -> str:
        return self.coordinator.health

    @property
    def icon(self) -> str:
        return {
            "ok": "mdi:rss",
            "degraded": "mdi:alert-circle-outline",
            "stale": "mdi:clock-alert-outline",
        }.get(self.native_value, "mdi:alert-circle")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        client = c.feed_client
        age = c.feed_published_age_minutes
        attrs: dict[str, Any] = {
            "active_endpoint": client.active_endpoint,
            "backup_feed_in_use": client.fallback_active,
            "fallback_active": client.fallback_active,
            "primary_fail_count": client.primary_fail_count,
            "last_published": client.last_published.isoformat() if client.last_published else None,
            "published_age_minutes": round(age, 1) if age is not None else None,
            "stale_after_minutes": FEED_STALE_MINUTES,
            "last_success": c.last_success.isoformat() if c.last_success else None,
            "last_attempt": c.last_attempt.isoformat() if c.last_attempt else None,
            "consecutive_failures": c.consecutive_failures,
            "earthquake_feed_ok": c.quake_feed_ok,
        }
        if client.last_error:
            attrs["last_error"] = client.last_error
        if c.quake_last_error:
            attrs["earthquake_feed_error"] = c.quake_last_error
        # Optional feeds: shown only when switched on (a key is set)
        zone = c.zones.get(self._entry.entry_id)
        for feed, label, on in (
            ("roads", "road_disruptions", bool(zone and zone.roads_key)),
            ("air", "air_quality", bool(zone and zone.epa_key)),
        ):
            if not on:
                continue
            state = c.optional[feed]
            attrs[f"{label}_feed_ok"] = state["error"] is None and state["success"] is not None
            if state["success"]:
                attrs[f"{label}_last_success"] = state["success"].isoformat()
            if state["error"]:
                attrs[f"{label}_feed_error"] = state["error"]
        return attrs


class VicEmergencyAirQualitySensor(VicEmergencyBaseSensor):
    """Air quality rating at the nearest EPA Victoria monitoring site (optional)."""

    _attr_icon = "mdi:air-filter"
    _attr_attribution = "Air quality data © EPA Victoria"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_air_quality"
        self._attr_name = "Air Quality"

    @property
    def native_value(self) -> str | None:
        air = self.coordinator.get_zone_air(self._entry.entry_id)
        return air["rating"] if air else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        air = self.coordinator.get_zone_air(self._entry.entry_id)
        attrs: dict[str, Any] = {"airwatch_url": AIRWATCH_URL}
        if air:
            attrs.update(air)
        err = self.coordinator.optional["air"]["error"]
        if err:
            attrs["feed_error"] = err
        return attrs


class VicEmergencyFeedPublishedSensor(VicEmergencyBaseSensor):
    """Diagnostic: when VicEmergency last published its feed."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clock-outline"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_feed_last_published"
        self._attr_name = "Feed Published"

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.feed_client.last_published


# ---------------------------------------------------------------------------
# AEMO: Victorian coal generators and Lack of Reserve
# ---------------------------------------------------------------------------


class AemoCoalOutputSensor(AemoEntity, SensorEntity):
    """Yallourn + Loy Yang A + Loy Yang B output as % of full capacity."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:factory"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name, "coal_output")
        self._attr_name = "Coal Output"

    @property
    def native_value(self) -> int | None:
        return self._data.get("pct")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self._data
        down = [u for u in d.get("units", []) if u.get("down")]
        return {
            "total_mw": d.get("total_mw"),
            "capacity_mw": d.get("capacity_mw"),
            "units_running": d.get("running"),
            "unit_count": d.get("unit_count"),
            "units_down": [
                {k: u[k] for k in ("duid", "name", "outage", "returns", "note")} for u in down
            ],
            "data_time": d.get("time"),
            "stale": d.get("stale"),
            "lor_level": d.get("lor_level"),
            "stations": {
                key: {"pct": s["pct"], "mw": s["mw"], "running": s["running"], "unit_count": s["unit_count"]}
                for key, s in (d.get("stations") or {}).items()
            },
            "errors": d.get("errors") or None,
        }


class AemoStationOutputSensor(AemoEntity, SensorEntity):
    """One power station's output as % of its full capacity."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:factory"

    def __init__(self, coordinator, entry, zone_name: str, key: str, name: str) -> None:
        super().__init__(coordinator, entry, zone_name, f"{key}_output")
        self._key = key
        self._attr_name = f"{name} Output"

    @property
    def _station(self) -> dict[str, Any]:
        return (self._data.get("stations") or {}).get(self._key) or {}

    @property
    def native_value(self) -> int | None:
        return self._station.get("pct")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self._station
        return {
            "mw": s.get("mw"),
            "capacity_mw": s.get("capacity_mw"),
            "units_running": s.get("running"),
            "unit_count": s.get("unit_count"),
            "units": [
                {k: u.get(k) for k in ("duid", "name", "mw", "pct", "down", "outage", "returns", "note")}
                for u in s.get("units", [])
            ],
            "latitude": s.get("latitude"),
            "longitude": s.get("longitude"),
            "data_time": self._data.get("time"),
            "stale": self._data.get("stale"),
        }


class AemoPowerSourcesSensor(AemoEntity, SensorEntity):
    """Power supplied in Victoria (MW), by source, and flows to and from other states."""

    _attr_native_unit_of_measurement = UnitOfPower.MEGA_WATT
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:transmission-tower"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name, "power_sources")
        self._attr_name = "Power Sources"

    @property
    def _mix(self) -> dict[str, Any]:
        return self._data.get("power_sources") or {}

    @property
    def available(self) -> bool:
        return bool(self._mix)

    @property
    def native_value(self) -> int | None:
        return self._mix.get("total_mw")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        m = self._mix
        return {
            "sources": m.get("sources") or [],
            "states": m.get("states") or [],
            "net_import_mw": m.get("net_import_mw"),
            "rooftop_time": m.get("rooftop_time"),
            "data_time": m.get("time"),
            "stale": m.get("stale"),
        }


class AemoLorSensor(AemoEntity, SensorEntity):
    """AEMO's declared actual Lack of Reserve level for Victoria."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["none", "lor1", "lor2", "lor3"]
    _attr_translation_key = "lack_of_reserve"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name, "lor_level")
        self._attr_name = "Lack of Reserve"

    @property
    def available(self) -> bool:
        return self._data.get("lor_level") is not None

    @property
    def native_value(self) -> str | None:
        level = self._data.get("lor_level")
        if level is None:
            return None
        return "none" if level == 0 else f"lor{level}"

    @property
    def icon(self) -> str:
        level = self._data.get("lor_level") or 0
        return "mdi:transmission-tower-off" if level >= 2 else "mdi:transmission-tower"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self._data
        return {
            "level": d.get("lor_level"),
            "label": d.get("lor_label"),
            "colour": d.get("lor_colour"),
            "forecast": d.get("lor_forecast") or [],
        }
