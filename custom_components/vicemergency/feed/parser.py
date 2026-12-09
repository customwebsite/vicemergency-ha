"""Parsers for the VicEmergency feed formats.

Three endpoints, three parsers, one output type (VicEmergencyIncident).
Pure Python — no Home Assistant imports, so they can be tested offline.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import UTC, datetime
from typing import Any
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

from .entry import Ring, VicEmergencyIncident

_LOGGER = logging.getLogger(__name__)

MELBOURNE = ZoneInfo("Australia/Melbourne")
ADVICE_MAX_CHARS = 300


# ---------------------------------------------------------------------------
# GeoJSON (primary)
# ---------------------------------------------------------------------------


def parse_geojson(raw: dict[str, Any]) -> list[VicEmergencyIncident]:
    """Parse the primary GeoJSON FeatureCollection into incidents."""
    features = raw.get("features") if isinstance(raw, dict) else None
    if not isinstance(features, list):
        _LOGGER.warning(
            "GeoJSON response missing 'features' list (type=%s)",
            raw.get("type") if isinstance(raw, dict) else type(raw).__name__,
        )
        return []

    incidents: list[VicEmergencyIncident] = []
    for feature in features:
        try:
            incident = _parse_geojson_feature(feature)
            if incident is not None:
                incidents.append(incident)
        except Exception:  # noqa: BLE001 - one bad feature must not drop the feed
            _LOGGER.debug(
                "Skipping malformed GeoJSON feature: %s",
                (feature.get("properties") or {}).get("id", "unknown")
                if isinstance(feature, dict)
                else "unknown",
                exc_info=True,
            )
    return incidents


def geojson_last_updated(raw: dict[str, Any]) -> datetime | None:
    """When VicEmergency last published the GeoJSON feed (properties.lastUpdated)."""
    props = raw.get("properties") if isinstance(raw, dict) else None
    if not isinstance(props, dict):
        return None
    return parse_datetime(props.get("lastUpdated"))


def _parse_geojson_feature(feature: dict[str, Any]) -> VicEmergencyIncident | None:
    """Parse one GeoJSON Feature into an incident."""
    props = feature.get("properties") or {}
    geometry = feature.get("geometry") or {}

    lat, lon = _extract_coordinates(geometry)
    if lat is None or lon is None:
        return None

    incident_id = props.get("id")
    if not incident_id:
        return None

    # Extract event type from CAP-AU nested object (warnings only)
    cap = props.get("cap")
    event_type = cap.get("event") if isinstance(cap, dict) else None

    feedtype = props.get("feedType") or "incident"
    is_warning = feedtype not in ("incident", "burn-area")

    url = props.get("url")
    url = url if isinstance(url, str) and url.startswith(("http://", "https://")) else None

    return VicEmergencyIncident(
        id=str(incident_id),
        source_title=_str(props.get("sourceTitle")),
        category1=_str(props.get("category1")),
        category2=_str(props.get("category2")),
        feedtype=feedtype,
        status=_str(props.get("status")),
        source_org=_str(props.get("sourceOrg")),
        location=_str(props.get("location")),
        latitude=lat,
        longitude=lon,
        description=_str(props.get("description")),
        size=_str_or_none(props.get("size")),
        size_formatted=_str_or_none(props.get("sizeFmt") or props.get("sizeFormatted")),
        resources=_str_or_none(props.get("resources")),
        statewide=_parse_bool(props.get("statewide")),
        updated=parse_datetime(props.get("updated")),
        created=parse_datetime(props.get("created")),
        esta_id=_str_or_none(props.get("estaId") or props.get("id2")),
        event_type=event_type,
        action=_str_or_none(props.get("action")) if is_warning else None,
        advice=(
            html_to_text(props.get("webBody") or props.get("text"))[:ADVICE_MAX_CHARS] or None
            if is_warning
            else None
        ),
        link=warning_link(props) if is_warning else url,
        polygons=extract_rings(geometry) if is_warning else [],
    )


def _extract_coordinates(geometry: dict[str, Any]) -> tuple[float | None, float | None]:
    """Extract lat/lon from a GeoJSON geometry.

    Handles Point, Polygon, MultiPolygon, and GeometryCollection.
    For GeometryCollection (used by warnings with area boundaries),
    the first Point geometry is preferred; otherwise the first
    Polygon centroid is used.
    """
    geom_type = geometry.get("type", "")

    if geom_type == "GeometryCollection":
        return _extract_from_geometry_collection(geometry)

    coords = geometry.get("coordinates")
    if not coords:
        return None, None

    if geom_type == "Point":
        return float(coords[1]), float(coords[0])

    if geom_type == "Polygon":
        return _centroid(coords[0])

    if geom_type == "MultiPolygon":
        return _centroid(coords[0][0])

    return None, None


def _extract_from_geometry_collection(
    geometry: dict[str, Any],
) -> tuple[float | None, float | None]:
    """Prefer the Point of a warning; fall back to the first polygon centroid."""
    geometries = geometry.get("geometries")
    if not geometries:
        return None, None

    for geom in geometries:
        if geom.get("type") == "Point":
            coords = geom.get("coordinates")
            if coords and len(coords) >= 2:
                return float(coords[1]), float(coords[0])

    for geom in geometries:
        result = _extract_coordinates(geom)
        if result != (None, None):
            return result

    return None, None


def extract_rings(geometry: dict[str, Any] | None) -> list[Ring]:
    """All polygon outer rings in a geometry, as [[lon, lat], ...]."""
    if not isinstance(geometry, dict):
        return []
    geom_type = geometry.get("type")
    if geom_type == "GeometryCollection":
        rings: list[Ring] = []
        for geom in geometry.get("geometries") or []:
            rings.extend(extract_rings(geom))
        return rings
    coords = geometry.get("coordinates") or []
    if geom_type == "Polygon":
        return [coords[0]] if coords and len(coords[0]) >= 3 else []
    if geom_type == "MultiPolygon":
        return [poly[0] for poly in coords if poly and len(poly[0]) >= 3]
    return []


def _centroid(ring: list[list[float]]) -> tuple[float, float]:
    """Compute naive centroid of a coordinate ring."""
    lons = [p[0] for p in ring]
    lats = [p[1] for p in ring]
    return sum(lats) / len(lats), sum(lons) / len(lons)


def html_to_text(value: Any) -> str:
    """Strip HTML tags and entities, collapsing whitespace."""
    text = str(value or "")
    text = re.sub(r"</(p|div|li|br)>|<br\s*/?>", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text).replace(" ", " ")
    return re.sub(r"\s+", " ", text).strip()


_MORE_DETAILS = re.compile(r"More details at (https?://\S+)")


def warning_link(props: dict[str, Any]) -> str | None:
    """Link to the full warning on VicEmergency."""
    match = _MORE_DETAILS.search(str(props.get("text") or ""))
    if match:
        return re.sub(r"^http:", "https:", match.group(1))
    if props.get("sourceFeed") == "cop-cap" and props.get("sourceId"):
        return f"https://emergency.vic.gov.au/respond/#!/warning/{props['sourceId']}/moreinfo"
    url = props.get("url")
    if isinstance(url, str) and url.startswith(("http://", "https://")):
        return url
    return None


# ---------------------------------------------------------------------------
# JSON fallback parser
# ---------------------------------------------------------------------------


def parse_json_fallback(raw: Any) -> list[VicEmergencyIncident]:
    """Parse the legacy JSON API response (data.emergency.vic.gov.au)."""
    if isinstance(raw, list):
        results = raw
    elif isinstance(raw, dict):
        results = raw.get("results") or raw.get("incidents") or []
    else:
        results = []

    incidents: list[VicEmergencyIncident] = []
    for item in results:
        try:
            incident = _parse_flat_item(item)
            if incident is not None:
                incidents.append(incident)
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "Skipping malformed JSON fallback item: %s",
                item.get("incidentNo") or item.get("id", "unknown")
                if isinstance(item, dict)
                else "unknown",
                exc_info=True,
            )
    return incidents


def _parse_flat_item(item: dict[str, Any]) -> VicEmergencyIncident | None:
    """Parse one flat incident record (JSON fallback, or XML converted to a dict).

    The legacy API uses different field names from the GeoJSON feed:
      incidentNo (not id), latitude/longitude, name (not sourceTitle),
      incidentLocation (not location), agency (not sourceOrg), etc.
    """
    incident_id = item.get("incidentNo") or item.get("id")
    if not incident_id:
        return None

    lat = _safe_float(item.get("latitude") or item.get("lat"))
    lon = _safe_float(item.get("longitude") or item.get("lon") or item.get("long"))
    if lat is None or lon is None:
        return None

    updated = _epoch_ms(item.get("lastUpdatedDt")) or parse_datetime(
        item.get("lastUpdateDateTime") or item.get("updated")
    )
    created = _epoch_ms(item.get("createdDt")) or parse_datetime(
        item.get("originDateTime") or item.get("created")
    )

    return VicEmergencyIncident(
        id=str(incident_id),
        source_title=_str(item.get("name") or item.get("sourceTitle")),
        category1=_str(item.get("category1")),
        category2=_str(item.get("category2")),
        feedtype=_str(item.get("feedType")) or "incident",
        status=_str(item.get("incidentStatus") or item.get("status")),
        source_org=_str(item.get("agency") or item.get("sourceOrg")),
        location=_str(item.get("incidentLocation") or item.get("location")),
        latitude=lat,
        longitude=lon,
        description=_str(item.get("description")),
        size=_str_or_none(item.get("incidentSize") or item.get("size")),
        size_formatted=_str_or_none(
            item.get("incidentSizeFmt") or item.get("sizeFmt") or item.get("sizeFormatted")
        ),
        resources=_str_or_none(
            item.get("resourceCount") if item.get("resourceCount") is not None else item.get("resources")
        ),
        statewide=_parse_bool(item.get("statewide")),
        updated=updated,
        created=created,
        esta_id=_str_or_none(item.get("eventCode") or item.get("id2")),
    )


# ---------------------------------------------------------------------------
# XML fallback parser
# ---------------------------------------------------------------------------


def parse_xml_fallback(xml_text: str) -> list[VicEmergencyIncident]:
    """Parse the XML fallback endpoint.

    The live feed (<array-list><incident incident-no=".." latitude=".." ...>
    with kebab-case child elements) is converted to the JSON fallback's
    camelCase field names. The older layout with <id>/<lat>/<lon> children is
    still understood.
    """
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError:
        _LOGGER.warning("Failed to parse XML fallback response")
        return []

    incidents: list[VicEmergencyIncident] = []
    for elem in root.iter("incident"):
        try:
            incident = _parse_flat_item(_xml_to_dict(elem))
            if incident is not None:
                incidents.append(incident)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("Skipping malformed XML incident element", exc_info=True)
    return incidents


def _camel(name: str) -> str:
    head, *rest = name.split("-")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def _xml_to_dict(elem: ElementTree.Element) -> dict[str, str]:
    data: dict[str, str] = {_camel(k): v for k, v in elem.attrib.items()}
    for child in elem:
        if child.text and child.text.strip():
            data[_camel(child.tag)] = child.text.strip()
    return data


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def parse_datetime(value: Any) -> datetime | None:
    """Parse a feed timestamp into an aware datetime.

    Times without an offset are Melbourne local time.
    """
    if not value or not isinstance(value, str):
        return None
    value = value.strip()
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        for fmt in ("%Y/%m/%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M"):
            try:
                parsed = datetime.strptime(value, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=MELBOURNE)
    return parsed


def _epoch_ms(value: Any) -> datetime | None:
    try:
        ms = float(value)
    except (TypeError, ValueError):
        return None
    if ms <= 0:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=UTC)


def _parse_bool(value: Any) -> bool:
    """Parse a boolean value from various feed representations."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "y", "1")
    return bool(value) if value is not None else False


def _safe_float(value: Any) -> float | None:
    """Safely convert a value to float; 0 and junk become None."""
    if value is None:
        return None
    try:
        result = float(value)
    except (ValueError, TypeError):
        return None
    if result == 0.0 or result != result:  # zero or NaN
        return None
    return result


def _str(value: Any) -> str:
    return "" if value is None else str(value)


def _str_or_none(value: Any) -> str | None:
    """Return a non-empty string or None."""
    if value is None:
        return None
    s = str(value).strip()
    return s if s else None


# Backwards-compatible alias
_parse_datetime = parse_datetime
