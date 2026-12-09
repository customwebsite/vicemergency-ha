"""Parser for Geoscience Australia's 7-day earthquake feed (Earthquakes@GA).

Earthquakes are turned into VicEmergencyIncident objects (category
"Earthquake", group "quake") so they flow through the same sensors,
geo_location entities and events as VicEmergency incidents.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from .entry import VicEmergencyIncident
from .parser import parse_datetime

_LOGGER = logging.getLogger(__name__)

QUAKE_ORG = "Geoscience Australia"


def parse_quakes(raw: Any, now: datetime) -> list[VicEmergencyIncident]:
    """Parse the GA GeoJSON feature collection (unfiltered by distance)."""
    features = raw.get("features") if isinstance(raw, dict) else None
    if not isinstance(features, list):
        raise ValueError("Earthquake feed has no 'features' list")

    quakes: list[VicEmergencyIncident] = []
    for feature in features:
        try:
            quake = _parse_quake(feature, now)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Skipping malformed earthquake feature", exc_info=True)
            continue
        if quake is not None:
            quakes.append(quake)
    return quakes


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return None if result != result else result  # NaN


def _parse_quake(feature: dict[str, Any], now: datetime) -> VicEmergencyIncident | None:
    props = feature.get("properties") or {}
    coords = (feature.get("geometry") or {}).get("coordinates") or []

    lat = _num(props.get("latitude") if props.get("latitude") is not None else (coords[1] if len(coords) > 1 else None))
    lon = _num(props.get("longitude") if props.get("longitude") is not None else (coords[0] if coords else None))
    mag = _num(props.get("preferred_magnitude"))
    # Same rule as the widget: no position or no magnitude → skip
    # (drops the feed's placeholder rows at 0,0)
    if not lat or not lon or mag is None:
        return None

    origin = parse_datetime(props.get("origin_time") or props.get("epicentral_time"))

    event_id = props.get("event_id") or props.get("earthquake_id") or feature.get("id")
    if not event_id:
        return None

    felt = props.get("felt_reports_count")
    try:
        felt_count = int(felt) if felt is not None else 0
    except (TypeError, ValueError):
        felt_count = 0

    description = str(props.get("description") or "")
    status = f"{felt_count} felt report{'s' if felt_count != 1 else ''}" if felt_count else ""

    return VicEmergencyIncident(
        id=f"ga-{event_id}",
        source_title=description,
        category1="Earthquake",
        category2="",
        feedtype="incident",
        status=status,
        source_org=QUAKE_ORG,
        location=description,
        latitude=lat,
        longitude=lon,
        updated=origin,
        created=origin,
        event_type=f"M{mag:.1f} Earthquake",
        magnitude=mag,
        felt_reports=felt_count,
    )


def quake_age_hours(quake: VicEmergencyIncident, now: datetime) -> float | None:
    if quake.created is None:
        return None
    return (now - quake.created).total_seconds() / 3600
