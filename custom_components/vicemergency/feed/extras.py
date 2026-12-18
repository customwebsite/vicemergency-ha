"""Optional feeds that need the user's own free key.

- Road disruptions: Department of Transport and Planning (Transport Victoria
  Open Data Portal), unplanned disruptions on state and council roads.
  Joined to the Transport group.
- Air quality: EPA Victoria Environment Monitoring API, current health
  rating at each air monitoring site.

Same sources, rules and limits as the Übersicht widget. With no key nothing
is fetched and nothing is shown.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from typing import Any

import aiohttp

from homeassistant.util import dt as dt_util

from ..const import AIR_MAX_KM, ROADS_URL, AIR_URL
from .entry import VicEmergencyIncident, haversine

_TIMEOUT = aiohttp.ClientTimeout(total=20)
_TAG = re.compile(r"<[^>]+>")

AIR_COLOURS = {
    "good": "#4CAF50",
    "fair": "#FFC107",
    "moderate": "#FFC107",
    "poor": "#FF9800",
    "very poor": "#E53935",
    "extremely poor": "#7B1FA2",
}


class OptionalFeedError(Exception):
    """An optional feed did not answer; the message is shown to the user."""


def _text(value: Any) -> str:
    return html.unescape(_TAG.sub(" ", str(value or ""))).strip()


def _unit(value: Any) -> str:
    u = str(value or "")
    for ent, ch in (("&micro;", "µ"), ("&sup2;", "²"), ("&sup3;", "³"), ("&deg;", "°")):
        u = u.replace(ent, ch)
    return _text(u)


def _parse_time(value: Any) -> datetime | None:
    if not value:
        return None
    return dt_util.parse_datetime(str(value))


async def _get_json(session: aiohttp.ClientSession, url: str, headers: dict[str, str]) -> Any:
    try:
        async with session.get(url, headers=headers, timeout=_TIMEOUT) as resp:
            if resp.status in (401, 403):
                raise OptionalFeedError("key not accepted")
            if resp.status != 200:
                raise OptionalFeedError(f"HTTP {resp.status}")
            return await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError) as err:
        raise OptionalFeedError(str(err) or type(err).__name__) from err
    except ValueError as err:
        raise OptionalFeedError("bad response") from err


# ---------------------------------------------------------------------------
# Road disruptions
# ---------------------------------------------------------------------------


async def fetch_roads(session: aiohttp.ClientSession, key: str) -> list[VicEmergencyIncident]:
    data = await _get_json(session, ROADS_URL, {"KeyId": key})
    if not isinstance(data, dict):
        raise OptionalFeedError("bad response")
    feats = (data.get("data") or {}).get("features") if isinstance(data.get("data"), dict) else None
    if feats is None:
        feats = data.get("features")
    if not isinstance(feats, list):
        raise OptionalFeedError("bad response")
    return parse_roads(feats)


def _coords(geom: dict) -> tuple[float, float] | None:
    gtype = geom.get("type")
    c = geom.get("coordinates")
    try:
        if gtype == "Point":
            return float(c[1]), float(c[0])
        if gtype == "LineString" and c:
            mid = c[len(c) // 2]
            return float(mid[1]), float(mid[0])
        if gtype == "MultiLineString" and c and c[0]:
            mid = c[0][len(c[0]) // 2]
            return float(mid[1]), float(mid[0])
        if gtype == "Polygon" and c and c[0]:
            ring = c[0]
            return sum(p[1] for p in ring) / len(ring), sum(p[0] for p in ring) / len(ring)
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        return None
    return None


def parse_roads(features: list) -> list[VicEmergencyIncident]:
    out: list[VicEmergencyIncident] = []
    for f in features:
        if not isinstance(f, dict):
            continue
        p = f.get("properties") or {}
        if re.search("inactive", str(p.get("eventLocationStatus") or ""), re.I):
            continue
        coords = _coords(f.get("geometry") or {})
        if coords is None:
            continue
        lat, lon = coords
        ref = p.get("reference") or {}
        kind = " ".join(str(x) for x in (p.get("eventType"), p.get("eventSubType")) if x)
        crash = bool(re.search(r"crash|collision|accident|incident", kind, re.I))
        road = p.get("closedRoadName") or p.get("declaredRoadName") or ref.get("localRoadName") or ""
        town = ref.get("startIntersectionLocality") or ref.get("endIntersectionLocality") or ""
        lanes = p.get("numberLanesImpacted")
        access = " · ".join(
            x for x in (
                p.get("roadAccessType") or "",
                f"{lanes} lane{'' if str(lanes) == '1' else 's'} affected" if lanes else "",
            ) if x
        )
        status = (
            "Reopened" if p.get("eventLocationStatus") == "Reopened"
            else (p.get("status") or p.get("eventLocationStatus") or "")
        )
        link = p.get("weblinkURL")
        out.append(
            VicEmergencyIncident(
                id=f"dtp-{p.get('id') or p.get('impactId') or p.get('eventId')}",
                source_title=road,
                category1="Accident / Rescue" if crash else (p.get("eventSubType") or p.get("eventType") or "Road disruption"),
                category2="",
                feedtype="incident",
                status=str(status),
                source_org="DTP",
                location=", ".join(x for x in (road, town) if x),
                latitude=lat,
                longitude=lon,
                description=" — ".join(x for x in (access, _text(p.get("description"))) if x)[:300],
                resources="0",
                created=_parse_time(p.get("created")),
                updated=_parse_time(p.get("lastUpdated")) or _parse_time(p.get("created")),
                link=link if isinstance(link, str) and link.startswith(("http://", "https://")) else None,
                group="transport",
            )
        )
    return out


# ---------------------------------------------------------------------------
# Air quality
# ---------------------------------------------------------------------------


async def fetch_air(session: aiohttp.ClientSession, key: str) -> list[dict]:
    data = await _get_json(session, AIR_URL, {"X-API-Key": key})
    recs = data.get("records") if isinstance(data, dict) else None
    if not isinstance(recs, list):
        raise OptionalFeedError("bad response")
    return recs


def nearest_air(records: list[dict], home_lat: float, home_lon: float) -> dict | None:
    """Nearest monitoring site within AIR_MAX_KM that has a current rating."""
    best: dict | None = None
    for r in records:
        c = ((r.get("geometry") or {}).get("coordinates")) or []
        try:
            lat, lon = float(c[0]), float(c[1])
        except (TypeError, ValueError, IndexError):
            continue
        if lat > 0:  # accept [lon, lat] as well as [lat, lon]
            lat, lon = lon, lat
        advices = [a for a in (r.get("siteHealthAdvices") or []) if a and a.get("healthAdvice")]
        if not advices:
            continue
        pick = next(
            (a for a in advices if re.search(r"PM2\.?5", a.get("healthParameter") or "", re.I)),
            advices[0],
        )
        dist = haversine(home_lat, home_lon, lat, lon)
        if dist > AIR_MAX_KM:
            continue
        if best is None or dist < best["distance_km"]:
            epa_colour = pick.get("healthAdviceColor") or ""
            rating = str(pick.get("healthAdvice"))
            best = {
                "rating": rating,
                "site": r.get("siteName") or "",
                "distance_km": round(dist, 1),
                "parameter": pick.get("healthParameter") or "",
                "value": pick.get("averageValue"),
                "unit": _unit(pick.get("unit")),
                "since": pick.get("since"),
                "colour": epa_colour if re.match(r"^#[0-9a-f]{3,8}$", epa_colour, re.I)
                else AIR_COLOURS.get(rating.lower(), "#90A4AE"),
                "latitude": lat,
                "longitude": lon,
            }
    return best
