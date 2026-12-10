"""AEMO NEMWeb parsing: Victorian coal generators and Lack of Reserve notices.

Ported from the Übersicht widget (v1.9.1). Pure Python, no Home Assistant
imports, so it can be tested offline against real NEMWeb files.

Sources (https://nemweb.com.au/Reports/Current/):
- Dispatch_SCADA            unit output, every 5 minutes
- MTPASA_DUIDAvailability   owners' declared availability per day (outages)
- Market_Notice             AEMO market notices, incl. LOR reserve notices
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any

# AEMO times are NEM time: AEST, UTC+10, no daylight saving
NEM_TZ = timezone(timedelta(hours=10))

# (DUID, name, full capacity MW): each station's published capacity split
# evenly between its units
COAL_UNITS: list[tuple[str, str, float]] = [
    ("YWPS1", "Yallourn 1", 370), ("YWPS2", "Yallourn 2", 370),
    ("YWPS3", "Yallourn 3", 370), ("YWPS4", "Yallourn 4", 370),
    ("LYA1", "Loy Yang A1", 552.5), ("LYA2", "Loy Yang A2", 552.5),
    ("LYA3", "Loy Yang A3", 552.5), ("LYA4", "Loy Yang A4", 552.5),
    ("LOYYB1", "Loy Yang B1", 600), ("LOYYB2", "Loy Yang B2", 600),
]
COAL_DUIDS = frozenset(u[0] for u in COAL_UNITS)

# key, name, DUID prefix, lat, lon
COAL_SITES: list[tuple[str, str, str, float, float]] = [
    ("yallourn", "Yallourn", "YWPS", -38.177284, 146.344210),
    ("loy_yang_a", "Loy Yang A", "LYA", -38.252414, 146.575334),
    ("loy_yang_b", "Loy Yang B", "LOYYB", -38.255503, 146.586018),
]
COAL_CAPACITY = sum(u[2] for u in COAL_UNITS)  # 4,890 MW
COAL_DOWN_MW = 10  # below this a unit counts as down
SCADA_STALE_MINUTES = 20
OUTAGE_DAYS_PER_UNIT = 60

LOR_LABELS = {
    0: "No reserve warnings",
    1: "LOR1 — reserves tightening, early watch",
    2: "LOR2 — one major outage from power cuts",
    3: "LOR3 — power cuts under way",
}
LOR_COLOURS = {0: "#8E8E93", 1: "#B0BEC5", 2: "#FF9800", 3: "#D50000"}

SCADA_PREFIX = "PUBLIC_DISPATCHSCADA_"
MTPASA_PREFIX = "PUBLIC_MTPASADUIDAVAILABILITY_"
# Errors a truncated or corrupt zip raises while it is being read
_ZIP_ERRORS = (zipfile.BadZipFile, EOFError, OSError, zlib.error, UnicodeError)
_NOTICE_RE = re.compile(r"NEMITWEB1_MKTNOTICE_\d+\.R(\d+)")


class AemoParseError(Exception):
    """A NEMWeb file was missing, cut off or had no data we need."""


# ---------------------------------------------------------------------------
# Directory listings
# ---------------------------------------------------------------------------


def latest_file(index_html: str, prefix: str) -> str | None:
    """Newest zip in a NEMWeb directory listing (names sort by timestamp)."""
    names = set(re.findall(re.escape(prefix) + r"[0-9_]+\.zip", index_html))
    return max(names) if names else None


def notice_files(index_html: str) -> list[tuple[int, str]]:
    """All market notice files in the listing as (sequence, name), oldest first."""
    found = {int(m.group(1)): m.group(0) for m in _NOTICE_RE.finditer(index_html)}
    return sorted(found.items())


# ---------------------------------------------------------------------------
# Zip files
# ---------------------------------------------------------------------------


def _open_single_csv(data: bytes) -> tuple[zipfile.ZipFile, str]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        names = [n for n in zf.namelist() if n.upper().endswith(".CSV")]
        if not names:
            raise AemoParseError("zip has no CSV")
    except (zipfile.BadZipFile, EOFError, OSError) as err:
        # A download cut off part way gives a truncated zip
        raise AemoParseError(f"incomplete zip: {err}") from err
    return zf, names[0]


def parse_scada_zip(data: bytes) -> dict[str, Any]:
    """Coal unit output from a Dispatch_SCADA zip.

    Returns {"time": "YYYY/MM/DD HH:MM:SS", "units": {DUID: MW}}.
    Raises AemoParseError when the file is damaged or has no coal units, so
    the caller keeps the previous good data.
    """
    zf, name = _open_single_csv(data)
    units: dict[str, float] = {}
    when: str | None = None
    try:
        with zf, zf.open(name) as fh:
            for row in csv.reader(io.TextIOWrapper(fh, "ascii", errors="replace")):
                if len(row) < 7 or row[0] != "D" or row[2] != "UNIT_SCADA":
                    continue
                if row[5] in COAL_DUIDS:
                    try:
                        units[row[5]] = float(row[6])
                    except ValueError:
                        continue
                    when = when or row[4]
    except _ZIP_ERRORS as err:
        raise AemoParseError(f"damaged SCADA zip: {err}") from err
    if not units or not when:
        raise AemoParseError("no coal units in SCADA file")
    return {"time": when, "units": units}


def parse_mtpasa_zip(data: bytes) -> list[list[Any]]:
    """Declared availability rows for the coal units from an MTPASA zip.

    Returns [[DUID, "YYYY/MM/DD", availability MW, unit state], ...] with
    the first OUTAGE_DAYS_PER_UNIT days per unit. The file is ~40 MB
    uncompressed; it is streamed, never held in memory as text.
    """
    zf, name = _open_single_csv(data)
    rows: list[list[Any]] = []
    per_unit: dict[str, int] = {}
    col: dict[str, int] = {}
    try:
        with zf, zf.open(name) as fh:
            for line in io.TextIOWrapper(fh, "ascii", errors="replace"):
                if line.startswith("I,MTPASA,DUIDAVAILABILITY"):
                    header = next(csv.reader([line]))
                    col = {h: i for i, h in enumerate(header)}
                    continue
                if not col or not line.startswith("D,MTPASA,DUIDAVAILABILITY"):
                    continue
                if not any(f",{duid}," in line for duid in COAL_DUIDS):
                    continue
                row = next(csv.reader([line]))
                try:
                    duid = row[col["DUID"]]
                    if duid not in COAL_DUIDS or per_unit.get(duid, 0) >= OUTAGE_DAYS_PER_UNIT:
                        continue
                    day = row[col["DAY"]][:10]
                    avail = float(row[col["PASAAVAILABILITY"]] or 0)
                    state = row[col["PASAUNITSTATE"]]
                except (KeyError, IndexError, ValueError):
                    continue
                per_unit[duid] = per_unit.get(duid, 0) + 1
                rows.append([duid, day, avail, state])
    except _ZIP_ERRORS as err:
        raise AemoParseError(f"damaged MTPASA zip: {err}") from err
    if not rows:
        raise AemoParseError("no coal units in MTPASA file")
    return rows


# ---------------------------------------------------------------------------
# Market notices
# ---------------------------------------------------------------------------

_FIELD_RE = {
    "id": re.compile(r"^Notice ID\s*:\s*(.*)$", re.MULTILINE),
    "type": re.compile(r"^Notice Type ID\s*:\s*(.*)$", re.MULTILINE),
    "created": re.compile(r"^Creation Date\s*:\s*(.*)$", re.MULTILINE),
    "ref": re.compile(r"^External Reference\s*:\s*(.*)$", re.MULTILINE),
}
_PERIOD_LINE = re.compile(r"^.*From \d{4} hrs.*$", re.MULTILINE)


def parse_market_notice(text: str) -> list[str] | None:
    """Reserve notice → [id, created, external reference, first period, last period].

    Returns None for notices that are not reserve notices.
    """
    if "RESERVE NOTICE" not in text:
        return None

    def field(key: str) -> str:
        m = _FIELD_RE[key].search(text)
        return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""

    notice_id = field("id")
    if not notice_id:
        return None
    periods = [re.sub(r"\s+", " ", p).strip() for p in _PERIOD_LINE.findall(text)]
    return [
        notice_id,
        field("created"),
        field("ref"),
        periods[0] if periods else "",
        periods[-1] if periods else "",
    ]


# ---------------------------------------------------------------------------
# Summary (as shown on the widget's coal tile)
# ---------------------------------------------------------------------------


def nem_time(value: str) -> datetime | None:
    """'2026/12/09 10:40:00' (NEM time) → aware datetime."""
    try:
        return datetime.strptime(value.strip(), "%Y/%m/%d %H:%M:%S").replace(tzinfo=NEM_TZ)
    except (AttributeError, ValueError):
        return None


def _dmy(day: str, hm: str = "00:00") -> datetime | None:
    m = re.search(r"(\d\d)/(\d\d)/(\d{4})", day or "")
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(3)}-{m.group(2)}-{m.group(1)} {hm}", "%Y-%m-%d %H:%M").replace(
            tzinfo=NEM_TZ
        )
    except ValueError:
        return None


_PERIOD_RE = re.compile(
    r"From (\d\d)(\d\d) hrs (\d\d/\d\d/\d{4}) to (\d\d)(\d\d) hrs (\d\d/\d\d/\d{4})"
)


def _period(text: str) -> tuple[datetime | None, datetime | None] | None:
    m = _PERIOD_RE.search(text or "")
    if not m:
        return None
    return _dmy(m.group(3), f"{m.group(1)}:{m.group(2)}"), _dmy(m.group(6), f"{m.group(4)}:{m.group(5)}")


def lor_status(notices: list[list[str]] | None, now: datetime) -> tuple[int | None, list[dict[str, Any]]]:
    """Current actual LOR level for Victoria and upcoming forecast notices.

    The latest notice for each condition wins; cancelled conditions are
    dropped. An actual LOR counts for 12 hours after its notice.
    Returns (None, []) when notices are unavailable.
    """
    if notices is None:
        return None, []
    latest: dict[str, dict[str, Any]] = {}

    def sort_key(n: list[str]) -> int:
        try:
            return int(n[0])
        except (ValueError, IndexError):
            return 0

    for n in sorted(notices, key=sort_key):
        ref = str(n[2] if len(n) > 2 else "")
        level = re.search(r"LOR\s*([123])", ref)
        if not level or not re.search(r"\bVIC\b|Victoria", ref, re.IGNORECASE):
            continue
        actual = bool(re.search(r"Actual", ref, re.IGNORECASE)) and not re.search(
            r"Forecast", ref, re.IGNORECASE
        )
        day_m = re.search(r"\d\d/\d\d/\d{4}", ref)
        day = day_m.group(0) if day_m else ""
        key = f"{'A' if actual else 'F'}{level.group(1)}{'' if actual else day}"
        created_raw = str(n[1] if len(n) > 1 else "")
        created_parts = created_raw.split()
        created = _dmy(created_raw, created_parts[1][:5] if len(created_parts) > 1 else "00:00")
        first = _period(n[3] if len(n) > 3 else "")
        last = _period(n[4] if len(n) > 4 else "")
        start = first[0] if first else _dmy(day)
        end = last[1] if last else (_dmy(day) + timedelta(days=1) if _dmy(day) else None)
        latest[key] = {
            "actual": actual,
            "level": int(level.group(1)),
            "cancelled": bool(re.search(r"Cancel", ref, re.IGNORECASE)),
            "created": created,
            "start": start,
            "end": end,
            "notice_id": n[0],
            "reference": ref,
        }

    lor_now = 0
    forecast: list[dict[str, Any]] = []
    for cond in latest.values():
        if cond["cancelled"]:
            continue
        if cond["actual"]:
            if cond["created"] and now - cond["created"] < timedelta(hours=12):
                lor_now = max(lor_now, cond["level"])
        elif cond["end"] and cond["end"] > now:
            forecast.append(cond)
    forecast.sort(key=lambda c: c["start"] or datetime.min.replace(tzinfo=NEM_TZ))
    return lor_now, [
        {
            "level": c["level"],
            "start": c["start"].isoformat() if c["start"] else None,
            "end": c["end"].isoformat() if c["end"] else None,
            "notice_id": c["notice_id"],
            "reference": c["reference"],
        }
        for c in forecast[:3]
    ]


def summarise(
    scada: dict[str, Any] | None,
    outage_rows: list[list[Any]] | None,
    notices: list[list[str]] | None,
    now: datetime,
) -> dict[str, Any]:
    """Coal output, unit outages and reserve level, as on the widget's tile."""
    lor_now, forecast = lor_status(notices, now)
    result: dict[str, Any] = {
        "lor_level": lor_now,
        "lor_label": LOR_LABELS.get(lor_now) if lor_now is not None else None,
        "lor_colour": LOR_COLOURS.get(lor_now) if lor_now is not None else None,
        "lor_forecast": forecast,
        "capacity_mw": COAL_CAPACITY,
        "time": None,
        "stale": True,
        "units": [],
        "stations": {},
        "total_mw": None,
        "pct": None,
        "running": None,
        "unit_count": len(COAL_UNITS),
        "outages_known": bool(outage_rows),
    }
    when = nem_time(scada.get("time", "")) if scada else None
    if not scada or when is None:
        return result

    values = scada.get("units") or {}
    rows = outage_rows or []
    nem_day = (now.astimezone(NEM_TZ)).strftime("%Y/%m/%d")
    units: list[dict[str, Any]] = []
    for duid, name, cap in COAL_UNITS:
        raw = values.get(duid)
        mw = max(0.0, float(raw)) if isinstance(raw, (int, float)) else None
        unit: dict[str, Any] = {
            "duid": duid,
            "name": name,
            "capacity_mw": cap,
            "mw": round(mw, 1) if mw is not None else None,
            "pct": min(100, round(mw / cap * 100)) if mw is not None else None,
            "down": mw is not None and mw < COAL_DOWN_MW,
            "outage": None,
            "returns": None,
            "note": None,
        }
        if unit["down"]:
            mine = sorted((r for r in rows if r[0] == duid), key=lambda r: r[1])
            today = next((r for r in mine if r[1] == nem_day), None) or next(
                (r for r in mine if r[1] > nem_day), None
            )
            state = str(today[3]) if today else ""
            if not rows:
                outage = None
            elif state.startswith("OUTAGEPLAN"):
                outage = "planned"
            elif state.startswith("OUTAGEUNPLAN"):
                outage = "unplanned"
            else:
                outage = "undeclared"  # just dropped out, reason not yet published
            unit["outage"] = outage
            if state.startswith("OUTAGE"):
                back = next((r for r in mine if r[1] > nem_day and float(r[2]) > 0), None)
                unit["returns"] = back[1].replace("/", "-") if back else None
            unit["note"] = {
                "planned": "Planned",
                "unplanned": "Unplanned",
                "undeclared": "Just dropped out – reason not yet published",
                None: None,
            }[outage]
            if state.startswith("OUTAGE"):
                unit["note"] += f" · back ~{unit['returns']}" if unit["returns"] else " · return date not given"
        units.append(unit)

    total = sum(u["mw"] or 0 for u in units)
    stations: dict[str, Any] = {}
    for key, name, prefix, lat, lon in COAL_SITES:
        mine = [u for u in units if u["duid"].startswith(prefix)]
        cap = sum(u["capacity_mw"] for u in mine)
        mw = sum(u["mw"] or 0 for u in mine)
        stations[key] = {
            "name": name,
            "latitude": lat,
            "longitude": lon,
            "capacity_mw": cap,
            "mw": round(mw, 1),
            "pct": round(min(mw, cap) / cap * 100) if cap else None,
            "running": sum(1 for u in mine if u["mw"] is not None and not u["down"]),
            "unit_count": len(mine),
            "units": mine,
        }

    result.update(
        time=when.isoformat(),
        stale=(now - when) > timedelta(minutes=SCADA_STALE_MINUTES),
        units=units,
        stations=stations,
        total_mw=round(total, 1),
        pct=round(min(total, COAL_CAPACITY) / COAL_CAPACITY * 100),
        running=sum(1 for u in units if u["mw"] is not None and not u["down"]),
    )
    return result
