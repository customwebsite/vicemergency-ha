"""Decide which warnings are new or escalated (alert once per warning).

Same rules as the widget's desktop alerts: a warning alerts when it first
appears at or above the alert level, again only if it escalates, and always
when home is inside its area. The integration fires a Home Assistant event
instead of sending a notification.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..const import WARNING_LABELS, WARNING_LEVELS
from .entry import VicEmergencyIncident

HOME_INSIDE_BONUS = 10


def _level_of(value: int) -> str | None:
    rank = value % HOME_INSIDE_BONUS
    return next((lvl for lvl, r in WARNING_LEVELS.items() if r == rank), None)


class WarningAlertTracker:
    """Remember the highest alert value sent per warning for one zone."""

    def __init__(self, state: dict[str, int] | None = None) -> None:
        self._state: dict[str, int] = dict(state or {})
        # Like the widget's in-memory backup of its state file: everything
        # alerted since Home Assistant started (not saved)
        self._session: dict[str, int] = dict(self._state)

    @property
    def state(self) -> dict[str, int]:
        return dict(self._state)

    def evaluate(
        self, incidents: Iterable[VicEmergencyIncident], min_level: str
    ) -> list[dict[str, Any]]:
        """Return one payload per new or escalated warning and update state.

        Warnings that are no longer in the feed are forgotten.
        """
        min_rank = WARNING_LEVELS.get(min_level, WARNING_LEVELS["watch_and_act"])
        new_state: dict[str, int] = {}
        alerts: list[dict[str, Any]] = []
        for inc in incidents:
            level = inc.warning_level
            if not level:
                continue
            rank = WARNING_LEVELS.get(level, 0)
            if not inc.home_inside and rank < min_rank:
                continue
            key = f"w:{inc.id}"
            value = rank + (HOME_INSIDE_BONUS if inc.home_inside else 0)
            before = self._state.get(key) or self._session.get(key, 0)
            new_state[key] = max(value, before)
            if value > before:
                alerts.append(self._payload(inc, before))
        self._state = new_state
        self._session.update(new_state)
        return alerts

    @staticmethod
    def _payload(inc: VicEmergencyIncident, before: int) -> dict[str, Any]:
        label = inc.warning_label or "Warning"
        # Same wording as the widget's desktop notification
        what = inc.event_type or inc.category2 or inc.category1
        where = inc.location or inc.source_title or ""
        action = inc.action or ""
        dist = round(inc.distance_km, 1) if inc.distance_km is not None else None
        if inc.home_inside:
            message = f"Your location is inside this warning area: {what} — {where}. {action}"
        else:
            message = f"{what} — {where}, {dist} km {inc.bearing}. {action}"
        previous_level = _level_of(before) if before else None
        return {
            "incident_id": inc.id,
            "warning_level": inc.warning_level,
            "warning_label": label,
            "previous_level": previous_level,
            "escalated": before > 0,
            "home_inside": inc.home_inside,
            "title": f"VicEmergency — {WARNING_LABELS.get(inc.warning_level or '', label)}",
            "message": message.strip(),
            "category": what,
            "category_group": inc.category_group,
            "location": inc.location,
            "distance_km": dist,
            "bearing": inc.bearing,
            "action": inc.action,
            "advice": inc.advice,
            "link": inc.link,
            "issued": inc.issued.isoformat() if inc.issued else None,
            "agency": inc.agency,
        }
