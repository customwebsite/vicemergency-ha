"""Diagnostics support for VicEmergency.

The home location is redacted. Incident lists are left out on purpose:
distances and bearings to several incidents would reveal the home location.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import VicEmergencyConfigEntry

TO_REDACT = {"latitude", "longitude", "location", "roads_key", "epa_key"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VicEmergencyConfigEntry
) -> dict[str, Any]:
    diag: dict[str, Any] = {
        "config": async_redact_data(dict(entry.data), TO_REDACT),
        "options": async_redact_data(dict(entry.options), TO_REDACT),
    }

    runtime = getattr(entry, "runtime_data", None)
    if runtime is None:
        return diag

    coordinator = runtime.coordinator
    client = coordinator.feed_client
    incidents = coordinator.get_zone_incidents(entry.entry_id)
    diag["coordinator"] = {
        "health": coordinator.health,
        "active_endpoint": client.active_endpoint,
        "primary_fail_count": client.primary_fail_count,
        "fallback_active": client.fallback_active,
        "last_error": client.last_error,
        "last_published": client.last_published.isoformat() if client.last_published else None,
        "last_success": coordinator.last_success.isoformat() if coordinator.last_success else None,
        "consecutive_failures": coordinator.consecutive_failures,
        "update_interval_s": coordinator.update_interval.total_seconds()
        if coordinator.update_interval
        else None,
        "total_zones": len(coordinator.zones),
        "all_incidents_count": len(coordinator.all_incidents),
        "all_quakes_count": len(coordinator.all_quakes),
        "quake_feed_ok": coordinator.quake_feed_ok,
        "quake_last_error": coordinator.quake_last_error,
        "warning_events_fired": coordinator.warning_events_fired,
        "zone_incidents_count": len(incidents),
        "zone_group_counts": dict(Counter(i.category_group for i in incidents)),
        "zone_warning_levels": dict(Counter(i.warning_level for i in incidents if i.warning_level)),
        "zone_home_inside_warning": any(i.home_inside for i in incidents),
        "last_update_success": coordinator.last_update_success,
    }

    aemo = runtime.aemo
    if aemo is not None:
        data = aemo.data or {}
        diag["aemo"] = {
            "update_interval_s": aemo.update_interval.total_seconds() if aemo.update_interval else None,
            "source_files": aemo.source_files,
            "errors": dict(aemo.errors),
            "last_success": dict(aemo.last_success),
            "data_time": data.get("time"),
            "stale": data.get("stale"),
            "coal_pct": data.get("pct"),
            "lor_level": data.get("lor_level"),
            "lor_forecast_count": len(data.get("lor_forecast") or []),
            "units_down": [u.get("duid") for u in data.get("units", []) if u.get("down")],
        }

    return diag
