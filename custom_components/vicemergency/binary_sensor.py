"""Binary sensor platform for the VicEmergency integration.

Per zone:
- one per category group: ON = at least one active incident of that type
- Inside Warning Area: ON = home is inside a warning area
- Warning Alert: ON = a warning at or above the alert level (default Watch
  and Act) is within the radius, or home is inside any warning area
- Feed Stale (diagnostic): ON = showing last good data / feed not current
Per zone with AEMO enabled:
- Reserve Warning: ON = AEMO has declared an actual LOR2 or LOR3 for Victoria
- Coal Unit Outage: ON = at least one coal unit is down
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import VicEmergencyConfigEntry
from .const import GROUP_FRIENDLY_NAMES, GROUP_ICONS, SUMMARY_GROUPS, WARNING_LEVELS
from .entity import AemoEntity, VicEmergencyZoneEntity, incident_summary


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VicEmergencyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    runtime = entry.runtime_data
    coordinator = runtime.coordinator
    zone_name = runtime.zone_config.name

    entities: list[BinarySensorEntity] = [
        *(
            VicEmergencyGroupBinarySensor(coordinator, entry, zone_name, group)
            for group in SUMMARY_GROUPS
        ),
        VicEmergencyHomeInsideBinarySensor(coordinator, entry, zone_name),
        VicEmergencyWarningAlertBinarySensor(coordinator, entry, zone_name),
        VicEmergencyFeedStaleBinarySensor(coordinator, entry, zone_name),
    ]
    if runtime.aemo is not None:
        entities.append(AemoReserveWarningBinarySensor(runtime.aemo, entry, zone_name))
        entities.append(AemoCoalUnitDownBinarySensor(runtime.aemo, entry, zone_name))

    async_add_entities(entities)


class VicEmergencyGroupBinarySensor(VicEmergencyZoneEntity, BinarySensorEntity):
    """Binary sensor — ON when any incident of a category group is active."""

    # No device class: an outside-world event, not a fault or safety sensor of
    # this home, so HA's Maintenance/Security summaries don't count it.
    _attr_device_class = None

    def __init__(self, coordinator, entry, zone_name: str, group: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._group = group
        friendly = GROUP_FRIENDLY_NAMES.get(group, group)
        self._attr_unique_id = f"{entry.entry_id}_{group}_active"
        self._attr_name = f"{friendly} Active"
        self._attr_icon = GROUP_ICONS.get(group, "mdi:alert")

    @property
    def is_on(self) -> bool:
        return any(i.category_group == self._group for i in self._get_incidents())


class VicEmergencyHomeInsideBinarySensor(VicEmergencyZoneEntity, BinarySensorEntity):
    """ON when the zone's location is inside any warning area."""

    # No device class: an outside-world event, not a fault or safety sensor of
    # this home, so HA's Maintenance/Security summaries don't count it.
    _attr_device_class = None
    _attr_icon = "mdi:home-alert"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_home_inside_warning"
        self._attr_name = "Inside Warning Area"

    def _inside(self):
        return [i for i in self._get_incidents() if i.home_inside]

    @property
    def is_on(self) -> bool:
        return bool(self._inside())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        inside = sorted(self._inside(), key=lambda i: -i.warning_rank)
        return {
            "warnings": [
                {**incident_summary(i), "warning_label": i.warning_label, "advice": i.advice}
                for i in inside
            ]
        }


class VicEmergencyWarningAlertBinarySensor(VicEmergencyZoneEntity, BinarySensorEntity):
    """ON when a warning at or above the zone's alert level applies."""

    # No device class: an outside-world event, not a fault or safety sensor of
    # this home, so HA's Maintenance/Security summaries don't count it.
    _attr_device_class = None
    _attr_icon = "mdi:alert"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_warning_alert"
        self._attr_name = "Warning Alert"

    def _alerting(self):
        zone = self.coordinator.zones.get(self._entry.entry_id)
        min_rank = WARNING_LEVELS.get(zone.alert_level if zone else "", WARNING_LEVELS["watch_and_act"])
        return [
            i
            for i in self._get_incidents()
            if i.warning_level and (i.home_inside or i.warning_rank >= min_rank)
        ]

    @property
    def is_on(self) -> bool:
        return bool(self._alerting())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        zone = self.coordinator.zones.get(self._entry.entry_id)
        alerting = sorted(self._alerting(), key=lambda i: (-i.warning_rank, not i.home_inside))
        return {
            "alert_level": zone.alert_level if zone else None,
            "warnings": [
                {**incident_summary(i), "warning_label": i.warning_label} for i in alerting[:10]
            ],
        }


class VicEmergencyFeedStaleBinarySensor(VicEmergencyZoneEntity, BinarySensorEntity):
    _attr_icon = "mdi:rss-off"
    """Diagnostic: ON when the incident data shown is not current."""

    # No device class: an outside-world event, not a fault or safety sensor of
    # this home, so HA's Maintenance/Security summaries don't count it.
    _attr_device_class = None
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name)
        self._attr_unique_id = f"{entry.entry_id}_feed_stale"
        self._attr_name = "Feed Stale"

    @property
    def available(self) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return not self.coordinator.has_data or self.coordinator.is_stale

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        return {
            "last_success": c.last_success.isoformat() if c.last_success else None,
            "consecutive_failures": c.consecutive_failures,
            "backup_feed_in_use": c.feed_client.fallback_active,
        }


class AemoReserveWarningBinarySensor(AemoEntity, BinarySensorEntity):
    """ON when AEMO has declared an actual LOR2/LOR3 for Victoria (last 12 h)."""

    # No device class: an outside-world event, not a fault or safety sensor of
    # this home, so HA's Maintenance/Security summaries don't count it.
    _attr_device_class = None
    _attr_icon = "mdi:transmission-tower-off"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name, "reserve_warning")
        self._attr_name = "Reserve Warning"

    @property
    def available(self) -> bool:
        return self._data.get("lor_level") is not None

    @property
    def is_on(self) -> bool:
        return (self._data.get("lor_level") or 0) >= 2

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "lor_level": self._data.get("lor_level"),
            "label": self._data.get("lor_label"),
            "forecast": self._data.get("lor_forecast") or [],
        }


class AemoCoalUnitDownBinarySensor(AemoEntity, BinarySensorEntity):
    """ON when at least one Victorian coal unit is down (< 10 MW)."""

    # No device class: an outside-world event, not a fault or safety sensor of
    # this home, so HA's Maintenance/Security summaries don't count it.
    _attr_device_class = None
    _attr_icon = "mdi:factory"

    def __init__(self, coordinator, entry, zone_name: str) -> None:
        super().__init__(coordinator, entry, zone_name, "coal_unit_down")
        self._attr_name = "Coal Unit Outage"

    def _down(self) -> list[dict[str, Any]]:
        return [u for u in self._data.get("units", []) if u.get("down")]

    @property
    def is_on(self) -> bool:
        return bool(self._down())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "units": [
                {k: u.get(k) for k in ("duid", "name", "outage", "returns", "note")}
                for u in self._down()
            ],
            "outages_known": self._data.get("outages_known"),
        }
