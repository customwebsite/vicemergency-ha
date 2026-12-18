"""Dataclass representing a single VicEmergency incident, warning or earthquake."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import datetime
from math import atan2, cos, degrees, radians, sin, sqrt
from typing import Any

from ..const import (
    AGENCIES,
    CATEGORY_GROUPS,
    FEEDTYPE_WARNING_MAP,
    STATUS_RESPONDING,
    STATUS_SAFE,
    STATUS_UNDER_CONTROL,
    WARNING_LABELS,
    WARNING_LEVELS,
)

# Incident status → how prominently it is shown (same rules as the widget)
_STATUS_ACTIVE = re.compile(
    r"respond|going|not yet under control|request for assistance|warning|en route|on scene",
    re.IGNORECASE,
)
_STATUS_FINISHED = re.compile(
    r"^(safe|patrolled|complete|completed|minor|closed)$", re.IGNORECASE
)
_AGENCY_PATTERNS = [(re.compile(p, re.IGNORECASE), name) for p, name in AGENCIES]

# A ring is a list of [lon, lat] pairs (GeoJSON order)
Ring = list[list[float]]


@dataclass
class VicEmergencyIncident:
    """Represents a single incident or warning from the VicEmergency feed."""

    # --- Identifiers ---
    id: str
    source_title: str

    # --- Classification ---
    category1: str
    category2: str
    feedtype: str
    status: str
    source_org: str

    # --- Location ---
    location: str
    latitude: float
    longitude: float

    # --- Content ---
    description: str = ""
    size: str | None = None
    size_formatted: str | None = None
    resources: str | None = None
    statewide: bool = False
    updated: datetime | None = None
    created: datetime | None = None
    esta_id: str | None = None
    event_type: str | None = None  # From cap.event (e.g. "Flash Flood", "Riverine Flood")

    # --- Warnings (Australian Warning System) ---
    action: str | None = None  # recommended action, e.g. "Stay Informed", "Leave Now"
    advice: str | None = None  # first ~300 characters of the warning text
    link: str | None = None  # full warning / incident page
    polygons: list[Ring] = field(default_factory=list, repr=False)

    # --- Earthquakes (Geoscience Australia) ---
    magnitude: float | None = None
    felt_reports: int | None = None

    # --- Group set by the source (road disruptions → transport) ---
    group: str | None = None

    # --- Computed fields (set per zone, on a per-zone copy) ---
    distance_km: float | None = field(default=None, repr=False)
    bearing: str | None = field(default=None, repr=False)
    home_inside: bool = field(default=False, repr=False)

    # ------------------------------------------------------------------
    # Derived properties
    # ------------------------------------------------------------------

    @property
    def category_group(self) -> str:
        """Map to a summary group key.

        category1 maps directly for incidents ("Fire" -> "fire"). Warnings and
        notices use a generic category1 ("Advice", "Community Update"), so fall
        back to the CAP event type, then to category2 (the hazard).
        """
        if self.group:
            return self.group
        for key in (self.category1, self.event_type, self.category2):
            if key and (group := CATEGORY_GROUPS.get(key)):
                return group
        return "other"

    @property
    def is_warning(self) -> bool:
        return self.feedtype not in ("incident", "burn-area", "")

    @property
    def is_quake(self) -> bool:
        return self.magnitude is not None

    @property
    def display_title(self) -> str:
        """Human-readable title, preferring location over empty/meaningless sourceTitle."""
        valid_title = (
            self.source_title
            if self.source_title and self.source_title.lower() != "undefined"
            else ""
        )
        if self.warning_level:
            return self.location or self.event_type or valid_title or "Warning"
        return self.location or valid_title or self.category1 or "Unknown"

    @property
    def display_category(self) -> str:
        """What kind of event this is, e.g. "Grass Fire", "M3.1 Earthquake"."""
        if self.magnitude is not None:
            return f"M{self.magnitude:.1f} Earthquake"
        if self.event_type:
            return self.event_type
        if self.category1 in ("Advice", "Community Update", "Other") and self.category2:
            return self.category2
        return self.category1 or self.category2 or ""

    @property
    def warning_level(self) -> str | None:
        """Australian Warning System level derived from the feed type."""
        return FEEDTYPE_WARNING_MAP.get(self.feedtype)

    @property
    def warning_rank(self) -> int:
        return WARNING_LEVELS.get(self.warning_level or "", 0)

    @property
    def warning_label(self) -> str | None:
        return WARNING_LABELS.get(self.warning_level or "")

    @property
    def status_class(self) -> str:
        """responding / under_control / safe (as drawn by the widget)."""
        status = self.status or ""
        if _STATUS_FINISHED.match(status):
            return STATUS_SAFE
        if _STATUS_ACTIVE.search(status):
            return STATUS_RESPONDING
        return STATUS_UNDER_CONTROL

    @property
    def agency(self) -> str:
        """Full name of the responsible agency."""
        org = self.source_org or ""
        if not org:
            return ""
        for pattern, name in _AGENCY_PATTERNS:
            if pattern.search(org):
                return name
        return re.sub(r"^[A-Z]+/", "", org)

    @property
    def issued(self) -> datetime | None:
        """When the warning was issued / the incident last updated."""
        return self.updated or self.created

    # ------------------------------------------------------------------
    # Per-zone view
    # ------------------------------------------------------------------

    def for_zone(self, home_lat: float, home_lon: float) -> VicEmergencyIncident:
        """Return a copy with distance, bearing and home-inside set for a zone.

        For warnings with an area, the distance is to the nearest edge of the
        warning area (0 when home is inside it), as in the widget.
        """
        dist = haversine(home_lat, home_lon, self.latitude, self.longitude)
        inside = False
        if self.is_warning and self.polygons:
            inside = any(point_in_ring(home_lat, home_lon, ring) for ring in self.polygons)
            if inside:
                dist = 0.0
            else:
                for ring in self.polygons:
                    step = max(1, -(-len(ring) // 400))
                    for lon, lat, *_ in ring[::step]:
                        dist = min(dist, haversine(home_lat, home_lon, lat, lon))
        return replace(
            self,
            distance_km=dist,
            bearing=compass_bearing(home_lat, home_lon, self.latitude, self.longitude),
            home_inside=inside,
        )

    def compute_distance(self, home_lat: float, home_lon: float) -> None:
        """Set distance and bearing in place (kept for backwards compatibility)."""
        self.distance_km = haversine(home_lat, home_lon, self.latitude, self.longitude)
        self.bearing = compass_bearing(home_lat, home_lon, self.latitude, self.longitude)

    def polygons_thinned(self, max_points: int = 60, max_rings: int = 4) -> list[list[list[float]]]:
        """Warning-area outlines as [[lat, lon], ...] thinned for drawing."""
        out: list[list[list[float]]] = []
        for ring in self.polygons[:max_rings]:
            step = max(1, -(-len(ring) // max_points))
            out.append([[round(p[1], 5), round(p[0], 5)] for p in ring[::step]])
        return out

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dictionary of all fields (no polygons)."""
        return {
            "id": self.id,
            "source_title": self.source_title,
            "display_title": self.display_title,
            "category": self.display_category,
            "category1": self.category1,
            "category2": self.category2,
            "category_group": self.category_group,
            "feedtype": self.feedtype,
            "status": self.status,
            "status_class": self.status_class,
            "source_org": self.source_org,
            "agency": self.agency,
            "location": self.location,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "description": self.description,
            "size": self.size,
            "size_formatted": self.size_formatted,
            "resources": self.resources,
            "statewide": self.statewide,
            "updated": self.updated.isoformat() if self.updated else None,
            "created": self.created.isoformat() if self.created else None,
            "issued": self.issued.isoformat() if self.issued else None,
            "esta_id": self.esta_id,
            "event_type": self.event_type,
            "distance_km": round(self.distance_km, 2) if self.distance_km is not None else None,
            "bearing": self.bearing,
            "warning_level": self.warning_level,
            "warning_label": self.warning_label,
            "action": self.action,
            "advice": self.advice,
            "link": self.link,
            "home_inside": self.home_inside,
            "has_area": bool(self.polygons),
            "magnitude": round(self.magnitude, 1) if self.magnitude is not None else None,
            "felt_reports": self.felt_reports,
        }


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

_EARTH_RADIUS_KM = 6371.0

_COMPASS_POINTS = [
    "N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
]


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in km between two lat/lon points."""
    rlat1, rlon1, rlat2, rlon2 = map(radians, (lat1, lon1, lat2, lon2))
    dlat = rlat2 - rlat1
    dlon = rlon2 - rlon1
    a = sin(dlat / 2) ** 2 + cos(rlat1) * cos(rlat2) * sin(dlon / 2) ** 2
    return _EARTH_RADIUS_KM * 2 * atan2(sqrt(a), sqrt(1 - a))


def compass_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> str:
    """Return 16-point compass bearing from point 1 to point 2."""
    rlat1, rlon1, rlat2, rlon2 = map(radians, (lat1, lon1, lat2, lon2))
    dlon = rlon2 - rlon1
    x = sin(dlon) * cos(rlat2)
    y = cos(rlat1) * sin(rlat2) - sin(rlat1) * cos(rlat2) * cos(dlon)
    bearing_deg = (degrees(atan2(x, y)) + 360) % 360
    idx = int((bearing_deg + 11.25) / 22.5) % 16
    return _COMPASS_POINTS[idx]


def point_in_ring(lat: float, lon: float, ring: Ring) -> bool:
    """Ray-casting point-in-polygon test; ring is [[lon, lat], ...]."""
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


# Backwards-compatible private aliases
_haversine = haversine
_compass_bearing = compass_bearing
