"""Base entities for VicEmergency."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .aemo_coordinator import AemoCoordinator
from .const import AEMO_ATTRIBUTION, ATTRIBUTION, DOMAIN, MANUFACTURER
from .coordinator import VicEmergencyCoordinator
from .feed.entry import VicEmergencyIncident
from .feed.radio import cfa_radio_url


def zone_device_info(entry: ConfigEntry, zone_name: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=f"VicEmergency {zone_name}",
        manufacturer=MANUFACTURER,
        entry_type=DeviceEntryType.SERVICE,
        configuration_url="https://emergency.vic.gov.au",
    )


def incident_summary(i: VicEmergencyIncident) -> dict[str, Any]:
    """Compact incident description for sensor attributes and the card."""
    data: dict[str, Any] = {
        "id": i.id,
        "title": i.display_title,
        "category": i.display_category,
        "event_type": i.event_type,
        "status": i.status,
        "status_class": i.status_class,
        "location": i.location,
        "feedtype": i.feedtype,
        "resources": i.resources,
        "distance_km": round(i.distance_km, 1) if i.distance_km is not None else None,
        "bearing": i.bearing,
        "issued": i.issued.isoformat() if i.issued else None,
        "agency": i.agency,
        "latitude": round(i.latitude, 5),
        "longitude": round(i.longitude, 5),
        "category_key": i.event_type or i.category1,
    }
    if radio := cfa_radio_url(i.source_org, i.latitude, i.longitude):
        data["cfa_radio"] = radio
    if i.source_org == "DTP" and i.description:
        data["advice"] = i.description
    if i.warning_level:
        data["warning_level"] = i.warning_level
        data["action"] = i.action
        data["home_inside"] = i.home_inside
    if i.link:
        data["link"] = i.link
    if i.magnitude is not None:
        data["magnitude"] = round(i.magnitude, 1)
        data["felt_reports"] = i.felt_reports
    return data


class VicEmergencyZoneEntity(CoordinatorEntity[VicEmergencyCoordinator]):
    """Base for entities describing one monitoring zone."""

    _attr_has_entity_name = True
    _attr_attribution = ATTRIBUTION

    def __init__(self, coordinator: VicEmergencyCoordinator, entry: ConfigEntry, zone_name: str) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._zone_name = zone_name
        self._attr_device_info = zone_device_info(entry, zone_name)

    @property
    def available(self) -> bool:
        # Stay available on last good data while polls fail; staleness is
        # reported by the feed status / feed stale entities instead
        return self.coordinator.has_data

    def _get_incidents(self) -> list[VicEmergencyIncident]:
        return self.coordinator.get_zone_incidents(self._entry.entry_id)


class AemoEntity(CoordinatorEntity[AemoCoordinator]):
    """Base for the Victorian grid (AEMO) entities of a zone entry."""

    _attr_has_entity_name = True
    _attr_attribution = AEMO_ATTRIBUTION

    def __init__(self, coordinator: AemoCoordinator, entry: ConfigEntry, zone_name: str, key: str) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_aemo_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_aemo")},
            name=f"VicEmergency {zone_name} Grid",
            manufacturer="AEMO NEMWeb",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://nemweb.com.au/Reports/Current/",
        )

    @property
    def _data(self) -> dict[str, Any]:
        return self.coordinator.data or {}

    @property
    def available(self) -> bool:
        return self._data.get("time") is not None
