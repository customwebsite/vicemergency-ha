"""Geo-location platform for the VicEmergency integration.

Creates a GeolocationEvent entity for each active incident in a zone.
These appear on the Home Assistant map and are dynamically created/removed.
"""

from __future__ import annotations

import logging
from typing import Any

from collections.abc import Callable

from homeassistant.components.geo_location import GeolocationEvent
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfLength
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import VicEmergencyConfigEntry
from .const import (
    ATTRIBUTION,
    CATEGORY_ICONS,
    DEFAULT_ICON,
    GROUP_ICONS,
    QUAKE_ATTRIBUTION,
)
from .coordinator import VicEmergencyCoordinator
from .feed.entry import VicEmergencyIncident
from .feed.radio import cfa_radio_url

WARNING_ICONS = {
    "advice": "mdi:alert-circle-outline",
    "watch_and_act": "mdi:alert",
    "emergency_warning": "mdi:alert-octagon",
}

_LOGGER = logging.getLogger(__name__)
SOURCE = "vicemergency"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VicEmergencyConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data.coordinator
    manager = GeoLocationManager(coordinator, entry, async_add_entities)
    unsub = manager.start()
    entry.async_on_unload(unsub)


class GeoLocationManager:
    """Manage the lifecycle of geo-location entities for one zone."""

    def __init__(self, coordinator, entry, async_add_entities):
        self._coordinator = coordinator
        self._entry = entry
        self._async_add_entities = async_add_entities
        self._tracked: dict[str, VicEmergencyGeoLocation] = {}

    def start(self) -> Callable[[], None]:
        """Start listening and return the unsubscribe callback."""
        self._process_update()
        return self._coordinator.async_add_listener(self._on_coordinator_update)

    @callback
    def _on_coordinator_update(self) -> None:
        self._process_update()

    def _process_update(self) -> None:
        incidents = self._coordinator.get_zone_incidents(self._entry.entry_id)
        current_ids = {i.id for i in incidents}
        incident_map = {i.id: i for i in incidents}

        # Remove entities for ended incidents
        for incident_id in set(self._tracked.keys()) - current_ids:
            entity = self._tracked.pop(incident_id, None)
            if entity is not None:
                entity.async_remove_self()

        # Update existing entities
        for incident_id in set(self._tracked.keys()) & current_ids:
            self._tracked[incident_id].update_incident(incident_map[incident_id])

        # Create entities for new incidents
        new_entities: list[VicEmergencyGeoLocation] = []
        for incident_id in current_ids - set(self._tracked.keys()):
            entity = VicEmergencyGeoLocation(
                self._coordinator, self._entry, incident_map[incident_id],
            )
            self._tracked[incident_id] = entity
            new_entities.append(entity)

        if new_entities:
            self._async_add_entities(new_entities)


class VicEmergencyGeoLocation(CoordinatorEntity[VicEmergencyCoordinator], GeolocationEvent):
    """A geo-location entity representing one active incident."""

    _attr_unit_of_measurement = UnitOfLength.KILOMETERS
    # Warning-area outlines are for the card / map only — keep them out of the recorder
    _unrecorded_attributes = frozenset({"polygons", "advice"})

    def __init__(self, coordinator, entry: ConfigEntry, incident: VicEmergencyIncident):
        super().__init__(coordinator)
        self._entry = entry
        self._incident = incident
        self._attr_unique_id = f"{entry.entry_id}_geo_{incident.id}"
        self._attr_attribution = QUAKE_ATTRIBUTION if incident.is_quake else ATTRIBUTION
        self._removed = False

    def update_incident(self, incident: VicEmergencyIncident) -> None:
        self._incident = incident
        if self.hass is not None and self.entity_id:
            self.async_write_ha_state()

    def async_remove_self(self) -> None:
        self._removed = True
        if self.hass is not None:
            self.hass.async_create_task(self.async_remove())

    @property
    def available(self) -> bool:
        return not self._removed and self.coordinator.has_data

    @property
    def name(self) -> str:
        return self._incident.display_title

    @property
    def source(self) -> str:
        return SOURCE

    @property
    def latitude(self) -> float | None:
        return self._incident.latitude

    @property
    def longitude(self) -> float | None:
        return self._incident.longitude

    @property
    def distance(self) -> float | None:
        return self._incident.distance_km

    @property
    def icon(self) -> str:
        i = self._incident
        for key in (i.category1, i.event_type, i.category2):
            if key and key in CATEGORY_ICONS and key != "Advice":
                return CATEGORY_ICONS[key]
        if i.warning_level:
            return WARNING_ICONS.get(i.warning_level, DEFAULT_ICON)
        return GROUP_ICONS.get(i.category_group, DEFAULT_ICON)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        i = self._incident
        attrs: dict[str, Any] = {
            "incident_id": i.id,
            "category": i.display_category,
            "category1": i.category1,
            "category2": i.category2,
            "category_group": i.category_group,
            "feedtype": i.feedtype,
            "status": i.status,
            "status_class": i.status_class,
            "source_org": i.source_org,
            "agency": i.agency,
            "location": i.location,
            "bearing": i.bearing,
        }
        if i.event_type:
            attrs["event_type"] = i.event_type
        if i.size_formatted:
            attrs["size"] = i.size_formatted
        if i.resources:
            attrs["resources"] = i.resources
        if i.updated:
            attrs["updated"] = i.updated.isoformat()
        if i.issued:
            attrs["issued"] = i.issued.isoformat()
        if i.link:
            attrs["link"] = i.link
        if i.warning_level:
            attrs["warning_level"] = i.warning_level
            attrs["warning_label"] = i.warning_label
            attrs["action"] = i.action
            attrs["advice"] = i.advice
            attrs["home_inside"] = i.home_inside
            if i.polygons:
                attrs["polygons"] = i.polygons_thinned()
        if i.magnitude is not None:
            attrs["magnitude"] = round(i.magnitude, 1)
            attrs["felt_reports"] = i.felt_reports
        if radio := cfa_radio_url(i.source_org, i.latitude, i.longitude):
            attrs["cfa_radio"] = radio
        return attrs
