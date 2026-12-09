"""Shared DataUpdateCoordinator for VicEmergency.

Single coordinator fetches the full feed (and the Geoscience Australia
earthquake feed) once per cycle. Each config entry (zone) registers itself and
receives a filtered, distance-sorted view of incidents within its radius.

Resilience: when a poll fails the last good data is kept and the failure is
exposed as staleness (feed status sensor), instead of every entity going
unavailable on one missed poll.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_ALERT_LEVEL,
    DEFAULT_EXCLUDED_FEEDTYPES,
    DEFAULT_QUAKE_MAX_AGE_H,
    DEFAULT_QUAKE_MIN_MAG,
    DOMAIN,
    EVENT_WARNING,
    FEED_STALE_MINUTES,
)
from .feed.alerts import WarningAlertTracker
from .feed.client import FeedFetchError, VicEmergencyFeedClient
from .feed.entry import VicEmergencyIncident
from .feed.manager import FeedDiff, FeedManager
from .feed.quakes import quake_age_hours
from .feed.radio import pick_radio

_LOGGER = logging.getLogger(__name__)

ALERT_STORE_VERSION = 1
ALERT_STORE_KEY = f"{DOMAIN}.alerted"


@dataclass
class ZoneConfig:
    """Configuration for a single monitoring zone."""

    entry_id: str
    name: str
    latitude: float
    longitude: float
    radius_km: float
    exclude_categories: list[str]
    include_statewide: bool
    scan_interval: int
    show_earthquakes: bool = True
    quake_min_magnitude: float = DEFAULT_QUAKE_MIN_MAG
    quake_max_age_hours: float = DEFAULT_QUAKE_MAX_AGE_H
    alert_level: str = DEFAULT_ALERT_LEVEL
    radio: dict[str, Any] = field(default_factory=dict)


class VicEmergencyCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Shared coordinator: one fetch, many zones."""

    def __init__(self, hass: HomeAssistant, scan_interval: int) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=None,  # shared by every zone entry
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )
        self._feed_client = VicEmergencyFeedClient(async_get_clientsession(hass))
        self._zones: dict[str, ZoneConfig] = {}
        self._feed_managers: dict[str, FeedManager] = {}
        self._alert_trackers: dict[str, WarningAlertTracker] = {}
        self._alert_store: Store[dict[str, dict[str, int]]] = Store(
            hass, ALERT_STORE_VERSION, ALERT_STORE_KEY
        )
        self._alert_state: dict[str, dict[str, int]] | None = None
        self._all_incidents: list[VicEmergencyIncident] = []
        self._all_quakes: list[VicEmergencyIncident] = []

        # Feed health
        self.last_success: datetime | None = None
        self.last_attempt: datetime | None = None
        self.consecutive_failures: int = 0
        self.quake_feed_ok: bool | None = None
        self.quake_last_success: datetime | None = None
        self.quake_last_error: str | None = None
        self.warning_events_fired: int = 0

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------

    @property
    def feed_client(self) -> VicEmergencyFeedClient:
        return self._feed_client

    @property
    def all_incidents(self) -> list[VicEmergencyIncident]:
        return self._all_incidents

    @property
    def all_quakes(self) -> list[VicEmergencyIncident]:
        return self._all_quakes

    @property
    def zones(self) -> dict[str, ZoneConfig]:
        return self._zones

    @property
    def is_empty(self) -> bool:
        return len(self._zones) == 0

    @property
    def has_data(self) -> bool:
        return self.last_success is not None

    @property
    def feed_published_age_minutes(self) -> float | None:
        published = self._feed_client.last_published
        if published is None:
            return None
        return (dt_util.utcnow() - published).total_seconds() / 60

    @property
    def is_stale(self) -> bool:
        """Data shown is not current: the last poll failed or the feed itself is old."""
        if self.consecutive_failures > 0:
            return True
        age = self.feed_published_age_minutes
        return age is not None and age > FEED_STALE_MINUTES

    @property
    def health(self) -> str:
        """ok / degraded (backup feed) / stale (last good data) / failed (no data)."""
        if not self.has_data:
            return "failed"
        if self.is_stale:
            return "stale"
        if self._feed_client.fallback_active:
            return "degraded"
        return "ok"

    def get_zone_incidents(self, entry_id: str) -> list[VicEmergencyIncident]:
        if entry_id not in self._zones or self.data is None:
            return []
        return self.data.get(entry_id, {}).get("incidents", [])

    def get_zone_diff(self, entry_id: str) -> FeedDiff | None:
        if self.data is None:
            return None
        return self.data.get(entry_id, {}).get("diff")

    # ------------------------------------------------------------------
    # Zones
    # ------------------------------------------------------------------

    async def async_add_zone(self, config: ZoneConfig) -> None:
        if self._alert_state is None:
            self._alert_state = await self._alert_store.async_load() or {}
        config.radio = pick_radio(config.latitude, config.longitude)
        self._zones[config.entry_id] = config
        self._feed_managers[config.entry_id] = FeedManager()
        self._alert_trackers[config.entry_id] = WarningAlertTracker(
            self._alert_state.get(config.entry_id)
        )
        self._recalculate_interval()

    def remove_zone(self, entry_id: str) -> None:
        self._zones.pop(entry_id, None)
        manager = self._feed_managers.pop(entry_id, None)
        if manager:
            manager.reset()
        self._alert_trackers.pop(entry_id, None)
        self._recalculate_interval()

    async def async_remove_zone_state(self, entry_id: str) -> None:
        """Forget the alert history of a deleted zone."""
        if self._alert_state is None:
            self._alert_state = await self._alert_store.async_load() or {}
        if self._alert_state.pop(entry_id, None) is not None:
            await self._alert_store.async_save(self._alert_state)

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    async def _async_update_data(self) -> dict[str, Any]:
        now = dt_util.utcnow()
        self.last_attempt = now
        try:
            self._all_incidents = await self._feed_client.fetch()
        except FeedFetchError as err:
            self.consecutive_failures += 1
            if self.data is not None and self.last_success is not None:
                # Keep the last good data; the feed status sensor shows it is stale
                _LOGGER.warning(
                    "VicEmergency feed poll failed (%d in a row), keeping data from %s: %s",
                    self.consecutive_failures,
                    self.last_success.isoformat(timespec="minutes"),
                    err,
                )
                data = dict(self.data)
                for entry_id, zone in self._zones.items():
                    if entry_id not in data:  # zone added since the last good poll
                        data[entry_id] = {"incidents": self._filter_for_zone(zone, now), "diff": None}
                return data
            raise UpdateFailed(str(err)) from err

        if self.consecutive_failures:
            _LOGGER.info(
                "VicEmergency feed recovered after %d failed polls", self.consecutive_failures
            )
        self.consecutive_failures = 0
        self.last_success = now

        if any(z.show_earthquakes for z in self._zones.values()):
            await self._async_update_quakes(now)

        result: dict[str, Any] = {}
        for entry_id, zone in self._zones.items():
            filtered = self._filter_for_zone(zone, now)
            manager = self._feed_managers.get(entry_id)
            diff = manager.update(filtered) if manager else None
            if diff:
                self._fire_events(zone, diff)
            self._fire_warning_alerts(zone, filtered)
            result[entry_id] = {"incidents": filtered, "diff": diff}

        self._save_alert_state()
        return result

    async def _async_update_quakes(self, now: datetime) -> None:
        try:
            self._all_quakes = await self._feed_client.fetch_quakes(now)
        except Exception as err:  # noqa: BLE001 - quakes are optional
            self.quake_feed_ok = False
            self.quake_last_error = str(err) or type(err).__name__
            _LOGGER.debug("Earthquake feed unavailable, keeping last data: %s", err)
            return
        self.quake_feed_ok = True
        self.quake_last_error = None
        self.quake_last_success = now

    def _filter_for_zone(self, zone: ZoneConfig, now: datetime) -> list[VicEmergencyIncident]:
        filtered: list[VicEmergencyIncident] = []

        for incident in self._all_incidents:
            # Skip informational feedtypes (e.g. burn-area) that aren't active incidents
            if incident.feedtype in DEFAULT_EXCLUDED_FEEDTYPES:
                continue
            if incident.category_group in zone.exclude_categories:
                continue
            view = incident.for_zone(zone.latitude, zone.longitude)
            if (incident.statewide and zone.include_statewide) or (
                view.distance_km is not None and view.distance_km <= zone.radius_km
            ):
                filtered.append(view)

        if zone.show_earthquakes and "quake" not in zone.exclude_categories:
            for quake in self._all_quakes:
                if (quake.magnitude or 0) < zone.quake_min_magnitude:
                    continue
                age = quake_age_hours(quake, now)
                if age is not None and age > zone.quake_max_age_hours:
                    continue
                view = quake.for_zone(zone.latitude, zone.longitude)
                if view.distance_km is not None and view.distance_km <= zone.radius_km:
                    filtered.append(view)

        # Warnings covering home first, then nearest first
        filtered.sort(
            key=lambda i: (
                not i.home_inside,
                i.distance_km if i.distance_km is not None else float("inf"),
            )
        )
        return filtered

    def _fire_events(self, zone: ZoneConfig, diff: FeedDiff) -> None:
        for incident in diff.new:
            self.hass.bus.async_fire(
                f"{DOMAIN}_incident_new",
                {"zone": zone.name, "entry_id": zone.entry_id, **incident.as_dict()},
            )
        for incident, changed_fields in diff.updated:
            self.hass.bus.async_fire(
                f"{DOMAIN}_incident_updated",
                {
                    "zone": zone.name,
                    "entry_id": zone.entry_id,
                    "changed_fields": changed_fields,
                    **incident.as_dict(),
                },
            )
        for incident in diff.removed:
            self.hass.bus.async_fire(
                f"{DOMAIN}_incident_removed",
                {
                    "zone": zone.name,
                    "entry_id": zone.entry_id,
                    "incident_id": incident.id,
                    "category1": incident.category1,
                    "location": incident.location,
                },
            )

    def _fire_warning_alerts(self, zone: ZoneConfig, incidents: list[VicEmergencyIncident]) -> None:
        tracker = self._alert_trackers.get(zone.entry_id)
        if tracker is None:
            return
        for payload in tracker.evaluate(incidents, zone.alert_level):
            self.warning_events_fired += 1
            self.hass.bus.async_fire(
                EVENT_WARNING, {"zone": zone.name, "entry_id": zone.entry_id, **payload}
            )
        if self._alert_state is not None:
            self._alert_state[zone.entry_id] = tracker.state

    def _save_alert_state(self) -> None:
        if self._alert_state is not None:
            state = self._alert_state
            self._alert_store.async_delay_save(lambda: state, 10)

    def _recalculate_interval(self) -> None:
        if not self._zones:
            return
        shortest = min(z.scan_interval for z in self._zones.values())
        self.update_interval = timedelta(seconds=shortest)
