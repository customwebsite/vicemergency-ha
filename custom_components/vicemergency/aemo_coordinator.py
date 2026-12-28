"""Coordinator for AEMO data: Victorian coal generators and Lack of Reserve.

Separate from the incident coordinator, with its own polling interval.
Downloaded NEMWeb data is kept (and saved to .storage) until a newer file has
been downloaded and parsed completely: an interrupted or damaged download never
replaces good data, and the file is tried again on the next poll.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.sun import is_up
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    DEFAULT_AEMO_SCAN_INTERVAL,
    DOMAIN,
    NEMWEB_DISPATCHIS_DIR,
    NEMWEB_MTPASA_DIR,
    NEMWEB_NOTICE_DIR,
    NEMWEB_ROOFTOP_DIR,
    NEMWEB_SCADA_DIR,
)
from .feed.aemo import (
    DISPATCHIS_PREFIX,
    MTPASA_PREFIX,
    ROOFTOP_PREFIX,
    SCADA_PREFIX,
    AemoParseError,
    latest_file,
    notice_files,
    parse_dispatchis_zip,
    parse_market_notice,
    parse_mtpasa_zip,
    parse_rooftop_zip,
    parse_scada_zip,
    summarise,
    summarise_sources,
)

_LOGGER = logging.getLogger(__name__)

STORE_VERSION = 1
STORE_KEY = f"{DOMAIN}.aemo"

INDEX_TIMEOUT = aiohttp.ClientTimeout(total=30)
SCADA_TIMEOUT = aiohttp.ClientTimeout(total=30)
NOTICE_TIMEOUT = aiohttp.ClientTimeout(total=20)
MTPASA_TIMEOUT = aiohttp.ClientTimeout(total=180)  # ~3 MB, a few times a day

NOTICES_PER_POLL = 100  # as the widget: at most the 100 newest notices per poll
NOTICES_KEPT = 200
NOTICE_CONCURRENCY = 8  # as the widget (xargs -P 8)


class AemoCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Poll NEMWeb for coal unit output, outages and reserve notices."""

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=None,  # shared by every zone entry that shows it
            name=f"{DOMAIN}_aemo",
            update_interval=timedelta(seconds=DEFAULT_AEMO_SCAN_INTERVAL),
        )
        self._session = async_get_clientsession(hass)
        self._store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, STORE_KEY)
        self._state: dict[str, Any] = {
            "scada": None,
            "scada_name": None,
            "flows": None,
            "flows_name": None,
            "rooftop": None,
            "rooftop_name": None,
            "outage": None,
            "outage_name": None,
            "notices": [],
            "notice_last": 0,
            "notices_ok": False,
        }
        self._loaded = False
        self._intervals: dict[str, int] = {}
        self.errors: dict[str, str] = {}
        self.last_success: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Users (zone entries with AEMO enabled)
    # ------------------------------------------------------------------

    def add_user(self, entry_id: str, interval: int) -> None:
        self._intervals[entry_id] = interval
        self.update_interval = timedelta(seconds=min(self._intervals.values()))

    def remove_user(self, entry_id: str) -> None:
        self._intervals.pop(entry_id, None)
        if self._intervals:
            self.update_interval = timedelta(seconds=min(self._intervals.values()))

    @property
    def is_empty(self) -> bool:
        return not self._intervals

    @property
    def source_files(self) -> dict[str, Any]:
        return {
            "scada": self._state.get("scada_name"),
            "mtpasa": self._state.get("outage_name"),
            "last_notice": self._state.get("notice_last"),
            "reserve_notices_kept": len(self._state.get("notices") or []),
        }

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    async def _async_update_data(self) -> dict[str, Any]:
        if not self._loaded:
            stored = await self._store.async_load()
            if isinstance(stored, dict):
                self._state.update(stored)
            self._loaded = True

        now = dt_util.utcnow()
        changed = False
        for name, step in (
            ("scada", self._update_scada),
            ("interstate", self._update_flows),
            ("rooftop", self._update_rooftop),
            ("notices", self._update_notices),
            ("mtpasa", self._update_mtpasa),
        ):
            try:
                changed |= await step(now)
            except (aiohttp.ClientError, TimeoutError, AemoParseError, ValueError) as err:
                # Keep what we had; try again next poll
                self.errors[name] = str(err) or type(err).__name__
                _LOGGER.debug("AEMO %s update failed, keeping previous data: %s", name, err)
            else:
                self.errors.pop(name, None)
                self.last_success[name] = now.isoformat()

        if changed:
            self._store.async_delay_save(lambda: self._state, 30)

        summary = summarise(
            self._state.get("scada"),
            self._state.get("outage"),
            self._state.get("notices") if self._state.get("notices_ok") else None,
            now,
        )
        summary["errors"] = dict(self.errors)
        summary["power_sources"] = summarise_sources(
            self._state.get("scada"),
            self._state.get("flows"),
            self._state.get("rooftop"),
            now,
            dark=not is_up(self.hass, now),
        )
        return summary

    async def _get(self, url: str, timeout: aiohttp.ClientTimeout) -> bytes:
        async with self._session.get(url, timeout=timeout) as resp:
            resp.raise_for_status()
            # read() raises ClientPayloadError if the body is cut off
            return await resp.read()

    async def _get_text(self, url: str, timeout: aiohttp.ClientTimeout) -> str:
        return (await self._get(url, timeout)).decode("utf-8", errors="replace")

    async def _update_scada(self, now: datetime) -> bool:
        index = await self._get_text(NEMWEB_SCADA_DIR, INDEX_TIMEOUT)
        name = latest_file(index, SCADA_PREFIX)
        if not name:
            raise AemoParseError("no SCADA file in listing")
        if name == self._state.get("scada_name"):
            return False
        data = await self._get(NEMWEB_SCADA_DIR + name, SCADA_TIMEOUT)
        parsed = await self.hass.async_add_executor_job(parse_scada_zip, data)
        # Only now that the new file is complete and parsed, replace the old data
        self._state["scada"] = parsed
        self._state["scada_name"] = name
        return True

    async def _update_report(self, key: str, url: str, prefix: str, parser: Any) -> bool:
        """Fetch the newest file of a small report when it has changed."""
        name = latest_file(await self._get_text(url, INDEX_TIMEOUT), prefix)
        if not name:
            raise AemoParseError(f"no {key} file in listing")
        if name == self._state.get(f"{key}_name"):
            return False
        data = await self._get(url + name, SCADA_TIMEOUT)
        self._state[key] = await self.hass.async_add_executor_job(parser, data)
        self._state[f"{key}_name"] = name
        return True

    async def _update_flows(self, now: datetime) -> bool:
        return await self._update_report(
            "flows", NEMWEB_DISPATCHIS_DIR, DISPATCHIS_PREFIX, parse_dispatchis_zip
        )

    async def _update_rooftop(self, now: datetime) -> bool:
        return await self._update_report(
            "rooftop", NEMWEB_ROOFTOP_DIR, ROOFTOP_PREFIX, parse_rooftop_zip
        )

    async def _update_mtpasa(self, now: datetime) -> bool:
        index = await self._get_text(NEMWEB_MTPASA_DIR, INDEX_TIMEOUT)
        name = latest_file(index, MTPASA_PREFIX)
        if not name:
            raise AemoParseError("no MTPASA file in listing")
        if name != self._state.get("outage_name"):
            data = await self._get(NEMWEB_MTPASA_DIR + name, MTPASA_TIMEOUT)
            rows = await self.hass.async_add_executor_job(parse_mtpasa_zip, data)
            self._state["outage"] = rows
            self._state["outage_name"] = name
            return True
        return False

    async def _update_notices(self, now: datetime) -> bool:
        index = await self._get_text(NEMWEB_NOTICE_DIR, INDEX_TIMEOUT)
        files = notice_files(index)
        if not files:
            raise AemoParseError("no market notices in listing")
        last = int(self._state.get("notice_last") or 0)
        new = [f for f in files if f[0] > last][-NOTICES_PER_POLL:]
        changed = not self._state.get("notices_ok")
        self._state["notices_ok"] = True
        if not new:
            return changed

        sem = asyncio.Semaphore(NOTICE_CONCURRENCY)

        async def fetch(name: str) -> str | None:
            async with sem:
                try:
                    return await self._get_text(NEMWEB_NOTICE_DIR + name, NOTICE_TIMEOUT)
                except (aiohttp.ClientError, TimeoutError) as err:
                    _LOGGER.debug("Market notice %s not downloaded: %s", name, err)
                    return None

        texts = await asyncio.gather(*(fetch(name) for _, name in new))

        notices: list[list[str]] = list(self._state.get("notices") or [])
        known = {n[0] for n in notices}
        for text in texts:
            if text is None:
                continue
            parsed = parse_market_notice(text)
            if parsed and parsed[0] not in known:
                notices.append(parsed)
                known.add(parsed[0])
        # As the widget: the newest notice in the listing is now "seen"
        self._state["notices"] = notices[-NOTICES_KEPT:]
        self._state["notice_last"] = new[-1][0]
        return True
