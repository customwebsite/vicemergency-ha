"""Async HTTP client for the VicEmergency data feeds.

Implements the widget's three-tier fallback: GeoJSON -> JSON -> XML, trying
the primary feed first on every poll.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime

import aiohttp

from ..const import (
    FEED_URL_FALLBACK_JSON,
    FEED_URL_FALLBACK_XML,
    FEED_URL_PRIMARY,
    PRIMARY_FAIL_THRESHOLD,
    QUAKE_FEED_URL,
)
from .entry import VicEmergencyIncident
from .parser import (
    geojson_last_updated,
    parse_geojson,
    parse_json_fallback,
    parse_xml_fallback,
)
from .quakes import parse_quakes

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=30)


class FeedFetchError(Exception):
    """All tiers of the fallback chain failed."""


class VicEmergencyFeedClient:
    """Async client with three-tier fallback and failure counting."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session
        self._primary_fail_count: int = 0
        self._cycle_count: int = 0
        self._last_error: str | None = None
        self._active_endpoint: str = "primary"
        self._fallback_active: bool = False
        self._last_published: datetime | None = None

    @property
    def primary_fail_count(self) -> int:
        return self._primary_fail_count

    @property
    def active_endpoint(self) -> str:
        return self._active_endpoint

    @property
    def fallback_active(self) -> bool:
        return self._fallback_active

    @property
    def last_error(self) -> str | None:
        return self._last_error

    @property
    def last_published(self) -> datetime | None:
        """When VicEmergency last published the primary feed (None on fallbacks)."""
        return self._last_published

    async def fetch(self) -> list[VicEmergencyIncident]:
        """Fetch incidents from the best available endpoint."""
        self._cycle_count += 1

        if self._should_try_primary():
            try:
                incidents = await self._fetch_primary()
                self._on_primary_success()
                return incidents
            except Exception as err:
                self._on_primary_failure(err)

        return await self._fetch_fallbacks()

    async def _fetch_primary(self) -> list[VicEmergencyIncident]:
        _LOGGER.debug("Fetching primary GeoJSON endpoint")
        text = await self._http_get(FEED_URL_PRIMARY)
        raw = json.loads(text)
        incidents = parse_geojson(raw)
        self._validate_response(incidents, "primary")
        self._last_published = geojson_last_updated(raw)
        return incidents

    async def _fetch_fallbacks(self) -> list[VicEmergencyIncident]:
        # Tier 2: JSON fallback
        try:
            _LOGGER.debug("Trying JSON fallback endpoint")
            text = await self._http_get(FEED_URL_FALLBACK_JSON)
            raw = json.loads(text)
            incidents = parse_json_fallback(raw)
            self._validate_response(incidents, "fallback_json")
            self._active_endpoint = "fallback_json"
            self._fallback_active = True
            self._last_published = None
            return incidents
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("JSON fallback failed: %s", err)

        # Tier 3: XML fallback
        try:
            _LOGGER.debug("Trying XML fallback endpoint")
            text = await self._http_get(FEED_URL_FALLBACK_XML)
            incidents = parse_xml_fallback(text)
            self._validate_response(incidents, "fallback_xml")
            self._active_endpoint = "fallback_xml"
            self._fallback_active = True
            self._last_published = None
            return incidents
        except Exception as err:  # noqa: BLE001
            self._last_error = f"All feed tiers failed. Last: {err}"
            _LOGGER.warning("All VicEmergency feed endpoints failed: %s", err)
            raise FeedFetchError(self._last_error) from err

    async def fetch_quakes(self, now: datetime) -> list[VicEmergencyIncident]:
        """Fetch Geoscience Australia's 7-day earthquake feed (all of it)."""
        text = await self._http_get(QUAKE_FEED_URL)
        return parse_quakes(json.loads(text), now)

    async def _http_get(self, url: str) -> str:
        async with self._session.get(url, timeout=_TIMEOUT) as resp:
            if resp.status != 200:
                raise aiohttp.ClientResponseError(
                    resp.request_info,
                    resp.history,
                    status=resp.status,
                    message=f"HTTP {resp.status} from {url}",
                )
            return await resp.text()

    @staticmethod
    def _validate_response(incidents: list[VicEmergencyIncident], source: str) -> None:
        if not incidents:
            _LOGGER.info(
                "Feed endpoint '%s' returned zero incidents "
                "(may be valid during quiet periods)",
                source,
            )

    def _should_try_primary(self) -> bool:
        # As the widget: try the primary GeoJSON feed first on every poll, so
        # it is used again as soon as it recovers
        return True

    def _on_primary_success(self) -> None:
        if self._primary_fail_count > 0:
            _LOGGER.info("Primary endpoint recovered after %d failures", self._primary_fail_count)
        self._primary_fail_count = 0
        self._active_endpoint = "primary"
        self._fallback_active = False
        self._last_error = None

    def _on_primary_failure(self, err: Exception) -> None:
        self._primary_fail_count += 1
        self._last_error = str(err)
        if self._primary_fail_count == PRIMARY_FAIL_THRESHOLD:
            _LOGGER.warning(
                "Primary endpoint failed %d times — entering sustained fallback. Error: %s",
                PRIMARY_FAIL_THRESHOLD, err,
            )
        elif self._primary_fail_count < PRIMARY_FAIL_THRESHOLD:
            _LOGGER.debug("Primary failed (%d/%d): %s", self._primary_fail_count, PRIMARY_FAIL_THRESHOLD, err)
