"""VicEmergency integration for Home Assistant.

Monitors incidents and warnings from the VicEmergency GeoJSON feed (plus
Geoscience Australia earthquakes) with support for multiple monitoring zones,
and optionally Victoria's coal generators and Lack of Reserve notices from AEMO.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .aemo_coordinator import AemoCoordinator
from .const import (
    CONF_AEMO_ENABLED,
    CONF_AEMO_SCAN_INTERVAL,
    CONF_ALERT_LEVEL,
    CONF_EXCLUDE_CATEGORIES,
    CONF_INCLUDE_STATEWIDE,
    CONF_NAME,
    CONF_QUAKE_MAX_AGE_H,
    CONF_QUAKE_MIN_MAG,
    CONF_RADIUS,
    CONF_SCAN_INTERVAL,
    CONF_SHOW_EARTHQUAKES,
    CONF_EPA_KEY,
    CONF_ROADS_KEY,
    DEFAULT_AEMO_ENABLED,
    DEFAULT_AEMO_SCAN_INTERVAL,
    DEFAULT_ALERT_LEVEL,
    DEFAULT_NAME,
    DEFAULT_QUAKE_MAX_AGE_H,
    DEFAULT_QUAKE_MIN_MAG,
    DEFAULT_RADIUS,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SHOW_EARTHQUAKES,
    DOMAIN,
)
from .coordinator import (
    ALERT_STORE_KEY,
    ALERT_STORE_VERSION,
    VicEmergencyCoordinator,
    ZoneConfig,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.GEO_LOCATION,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class VicEmergencyRuntimeData:
    """Per-entry runtime data."""

    coordinator: VicEmergencyCoordinator
    zone_config: ZoneConfig
    aemo: AemoCoordinator | None


type VicEmergencyConfigEntry = ConfigEntry[VicEmergencyRuntimeData]


def _domain_data(hass: HomeAssistant) -> dict:
    return hass.data.setdefault(
        DOMAIN,
        {"coordinator": None, "aemo": None, "entries": {}, "card_registered": False},
    )


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the VicEmergency integration (once, not per entry)."""
    _domain_data(hass)
    return True


async def _async_ensure_card_registered(hass: HomeAssistant) -> None:
    """Register the Lovelace card static path and resource (once)."""
    data = _domain_data(hass)
    if data.get("card_registered"):
        return

    card_dir = Path(__file__).parent / "www"
    if not await hass.async_add_executor_job(card_dir.is_dir):
        return

    url_path = f"/{DOMAIN}_ui"
    # Versioned URL so browsers and the iPhone app fetch the new card after an upgrade
    from homeassistant.loader import async_get_integration

    version = (await async_get_integration(hass, DOMAIN)).version
    card_url = f"{url_path}/vicemergency-card.js?v={version}"

    try:
        from homeassistant.components.http import StaticPathConfig

        await hass.http.async_register_static_paths(
            [StaticPathConfig(url_path, str(card_dir), True)]
        )
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Static path registration failed — add card resource manually", exc_info=True)
        return

    # Auto-register as a Lovelace resource
    try:
        from homeassistant.components.lovelace.resources import (
            ResourceStorageCollection,
        )

        resources = hass.data.get("lovelace_resources")
        if resources is None:
            lovelace = hass.data.get("lovelace")
            resources = getattr(lovelace, "resources", None)
        if isinstance(resources, ResourceStorageCollection):
            if not resources.loaded:
                await resources.async_load()
                resources.loaded = True
            for item in resources.async_items():
                if item.get("url", "").startswith(f"/{DOMAIN}_ui/"):
                    if item["url"] != card_url:
                        await resources.async_update_item(
                            item["id"], {"res_type": "module", "url": card_url}
                        )
                    data["card_registered"] = True
                    return

            await resources.async_create_item({"res_type": "module", "url": card_url})
            _LOGGER.debug("Auto-registered Lovelace resource: %s", card_url)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Could not auto-register card resource", exc_info=True)

    data["card_registered"] = True


def _zone_config(entry: ConfigEntry) -> ZoneConfig:
    opts = entry.options
    return ZoneConfig(
        entry_id=entry.entry_id,
        name=entry.data.get(CONF_NAME, DEFAULT_NAME),
        latitude=entry.data["latitude"],
        longitude=entry.data["longitude"],
        radius_km=float(opts.get(CONF_RADIUS, entry.data.get(CONF_RADIUS, DEFAULT_RADIUS))),
        exclude_categories=list(opts.get(CONF_EXCLUDE_CATEGORIES, [])),
        include_statewide=opts.get(CONF_INCLUDE_STATEWIDE, True),
        scan_interval=int(opts.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        show_earthquakes=opts.get(CONF_SHOW_EARTHQUAKES, DEFAULT_SHOW_EARTHQUAKES),
        quake_min_magnitude=float(opts.get(CONF_QUAKE_MIN_MAG, DEFAULT_QUAKE_MIN_MAG)),
        quake_max_age_hours=float(opts.get(CONF_QUAKE_MAX_AGE_H, DEFAULT_QUAKE_MAX_AGE_H)),
        alert_level=opts.get(CONF_ALERT_LEVEL, DEFAULT_ALERT_LEVEL),
        roads_key=str(opts.get(CONF_ROADS_KEY) or "").strip(),
        epa_key=str(opts.get(CONF_EPA_KEY) or "").strip(),
    )


async def async_setup_entry(hass: HomeAssistant, entry: VicEmergencyConfigEntry) -> bool:
    """Set up a VicEmergency zone from a config entry."""
    data = _domain_data(hass)

    # Register the card (once, never blocks loading)
    try:
        await _async_ensure_card_registered(hass)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Card registration skipped", exc_info=True)

    zone_config = _zone_config(entry)

    coordinator: VicEmergencyCoordinator | None = data["coordinator"]
    if coordinator is None:
        coordinator = VicEmergencyCoordinator(hass, zone_config.scan_interval)
        data["coordinator"] = coordinator

    await coordinator.async_add_zone(zone_config)
    await coordinator.async_refresh()
    if not coordinator.has_data:
        coordinator.remove_zone(entry.entry_id)
        if coordinator.is_empty:
            await coordinator.async_shutdown()
            data["coordinator"] = None
        raise ConfigEntryNotReady(
            f"VicEmergency feed unavailable: {coordinator.feed_client.last_error}"
        )

    # AEMO (Victorian coal generators + Lack of Reserve): own coordinator and interval
    aemo: AemoCoordinator | None = None
    if entry.options.get(CONF_AEMO_ENABLED, DEFAULT_AEMO_ENABLED):
        aemo = data["aemo"]
        if aemo is None:
            aemo = AemoCoordinator(hass)
            data["aemo"] = aemo
        aemo.add_user(
            entry.entry_id,
            int(entry.options.get(CONF_AEMO_SCAN_INTERVAL, DEFAULT_AEMO_SCAN_INTERVAL)),
        )
        if aemo.data is None:
            # NEMWeb downloads can be slow on a busy link — never block setup on them
            entry.async_create_background_task(
                hass, aemo.async_refresh(), f"{DOMAIN}_aemo_first_refresh"
            )

    entry.runtime_data = VicEmergencyRuntimeData(
        coordinator=coordinator, zone_config=zone_config, aemo=aemo
    )
    data["entries"][entry.entry_id] = entry.runtime_data

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    return True


async def async_unload_entry(hass: HomeAssistant, entry: VicEmergencyConfigEntry) -> bool:
    """Unload a VicEmergency zone."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if not unload_ok:
        return False

    data = _domain_data(hass)
    coordinator: VicEmergencyCoordinator | None = data["coordinator"]
    if coordinator is not None:
        coordinator.remove_zone(entry.entry_id)
        if coordinator.is_empty:
            await coordinator.async_shutdown()
            data["coordinator"] = None

    aemo: AemoCoordinator | None = data["aemo"]
    if aemo is not None:
        aemo.remove_user(entry.entry_id)
        if aemo.is_empty:
            await aemo.async_shutdown()
            data["aemo"] = None

    data["entries"].pop(entry.entry_id, None)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Forget a deleted zone's alert history."""
    coordinator: VicEmergencyCoordinator | None = _domain_data(hass)["coordinator"]
    if coordinator is not None:
        await coordinator.async_remove_zone_state(entry.entry_id)
        return
    store: Store[dict] = Store(hass, ALERT_STORE_VERSION, ALERT_STORE_KEY)
    state = await store.async_load() or {}
    if state.pop(entry.entry_id, None) is not None:
        await store.async_save(state)


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
