/**
 * VicEmergency Card for Home Assistant
 * 
 * Custom Lovelace card displaying emergency incidents from the
 * VicEmergency integration with warning level indicators, category
 * breakdowns, and a scrollable incident list.
 *
 * Configuration:
 *   type: custom:vicemergency-card
 *   entity: sensor.vicemergency_home_total_incidents
 *   title: VicEmergency          # optional
 *   max_incidents: 10            # optional
 *   compact: false               # optional — hides incident list
 *   show_map_link: true          # optional — VicEmergency + emergency radio links
 *   show_coal: true              # optional — Victorian coal / LOR tile (needs AEMO enabled)
 *   coal_entity: sensor.vicemergency_home_grid_coal_output  # optional override
 *   coal_only: false             # optional — show only the coal / LOR report, always open
 *                                #   (e.g. on an energy prices dashboard; same code as the tile)
 *   sources_only: false          # optional — show only Victoria's power sources and state flows
 *
 * @version 1.8.3
 */

const CARD_VERSION = "1.8.3";

console.info(
  `%c VICEMERGENCY %c v${CARD_VERSION} `,
  "color: white; background: #CC0000; font-weight: 700; padding: 2px 6px; border-radius: 4px 0 0 4px;",
  "color: #CC0000; background: #f5f5f5; font-weight: 700; padding: 2px 6px; border-radius: 0 4px 4px 0;"
);

// ───────────────────────────────────────────────────────────────
// Constants
// ───────────────────────────────────────────────────────────────

const WARNING_META = {
  none:              { label: "All Clear",          colour: "#4CAF50", bg: "rgba(76,175,80,0.08)",  icon: "mdi:check-circle" },
  active:            { label: "Active",             colour: "#78909C", bg: "rgba(120,144,156,0.08)", icon: "mdi:alert-circle-outline" },
  advice:            { label: "Advice",             colour: "#FFC107", bg: "rgba(255,193,7,0.10)",  icon: "mdi:information" },
  watch_and_act:     { label: "Watch & Act",        colour: "#FF6D00", bg: "rgba(255,109,0,0.10)",  icon: "mdi:alert" },
  emergency_warning: { label: "Emergency Warning",  colour: "#D50000", bg: "rgba(213,0,0,0.12)",    icon: "mdi:alert-octagon" },
};

const GROUP_META = {
  fire:             { label: "Fire",              icon: "mdi:fire",              colour: "#E53935" },
  flood:            { label: "Flood",             icon: "mdi:flood",             colour: "#1E88E5" },
  storm_weather:    { label: "Storm",             icon: "mdi:weather-lightning", colour: "#7E57C2" },
  transport:        { label: "Transport",         icon: "mdi:car-emergency",     colour: "#FB8C00" },
  hazmat_health:    { label: "Hazmat",            icon: "mdi:biohazard",         colour: "#43A047" },
  outages_closures: { label: "Outages",           icon: "mdi:flash-off",         colour: "#757575" },
  quake:            { label: "Quake",             icon: "mdi:earth",             colour: "#A1887F" },
  other:            { label: "Other",             icon: "mdi:alert-circle-outline", colour: "#78909C" },
};

const FEEDTYPE_META = {
  incident:            { label: "Incident",          dot: "#78909C" },
  warning:             { label: "Advice",            dot: "#FFC107" },
  "watch-and-act":     { label: "Watch & Act",       dot: "#FF6D00" },
  "emergency-warning": { label: "Emergency Warning", dot: "#D50000" },
};

const LEVEL_RANK = { advice: 1, watch_and_act: 2, emergency_warning: 3 };

const LOR_META = {
  0: { label: "No reserve warnings", colour: "#8E8E93" },
  1: { label: "LOR1 — reserves tightening, early watch", colour: "#B0BEC5" },
  2: { label: "LOR2 — one major outage from power cuts", colour: "#FF9800" },
  3: { label: "LOR3 — power cuts under way", colour: "#D50000" },
};

const FEED_META = {
  ok:       { dot: "#4CAF50", label: "Feed OK" },
  degraded: { dot: "#FFC107", label: "Backup feed in use" },
  stale:    { dot: "#FF9800", label: "Feed stale" },
  failed:   { dot: "#F44336", label: "Feed error" },
};

const MEL_TZ = { timeZone: "Australia/Melbourne" };

// "10:42 am" today, otherwise "24 Oct, 5:23 pm" (Melbourne time)
function whenText(iso) {
  const t = iso ? new Date(iso) : null;
  if (!t || isNaN(t)) return "";
  const time = t.toLocaleTimeString("en-AU", { ...MEL_TZ, hour: "numeric", minute: "2-digit" });
  const sameDay = t.toLocaleDateString("en-CA", MEL_TZ) === new Date().toLocaleDateString("en-CA", MEL_TZ);
  return sameDay ? time : `${t.toLocaleDateString("en-AU", { ...MEL_TZ, day: "numeric", month: "short" })}, ${time}`;
}

function agoText(iso) {
  const t = iso ? Date.parse(iso) : NaN;
  if (isNaN(t)) return "";
  const h = (Date.now() - t) / 3600000;
  return h < 1 ? "<1 h ago" : h < 48 ? `${Math.round(h)} h ago` : `${Math.round(h / 24)} days ago`;
}

// Entity id for a zone sensor. Newer Home Assistant may put the area in front
// ("sensor.syren_vicemergency_home_other_incidents"), so fall back to any id
// that ends with the expected name.
function findEntity(states, domain, prefix, suffix) {
  const id = `${domain}.${prefix}_${suffix}`;
  if (states[id]) return id;
  const tail = `_${prefix}_${suffix}`;
  return Object.keys(states).find((k) => k.startsWith(`${domain}.`) && k.endsWith(tail)) || id;
}

// Duplicate reports grouped, as in the widget: same type, within 3 km and
// 30 minutes, none finished. Warnings, earthquakes and finished incidents are
// never grouped. Every original report is kept in .reports.
const GROUP_KM = 3;
const GROUP_MIN = 30;
const STATE_RANK = { responding: 2, under_control: 1, safe: 0 };

function distKm(lat1, lon1, lat2, lon2) {
  const r = (d) => d * Math.PI / 180;
  const a = Math.sin(r(lat2 - lat1) / 2) ** 2 + Math.cos(r(lat1)) * Math.cos(r(lat2)) * Math.sin(r(lon2 - lon1) / 2) ** 2;
  return 6371 * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

function groupable(inc) {
  return (inc.feedtype || "incident") === "incident" && !inc.warning_level && !inc.home_inside
    && (inc.magnitude === undefined || inc.magnitude === null)
    && inc.status_class !== "safe" && isFinite(inc.latitude) && isFinite(inc.longitude);
}

function sameIncident(a, b) {
  if ((a.category_key || a.category) !== (b.category_key || b.category)) return false;
  const ta = Date.parse(a.issued), tb = Date.parse(b.issued);
  if (isNaN(ta) || isNaN(tb) || Math.abs(ta - tb) > GROUP_MIN * 60000) return false;
  return distKm(a.latitude, a.longitude, b.latitude, b.longitude) <= GROUP_KM;
}

function groupReports(incidents) {
  const out = [];
  const used = new Set();
  incidents.forEach((a, i) => {
    if (used.has(i)) return;
    used.add(i);
    const members = [a];
    if (groupable(a)) {
      for (let j = i + 1; j < incidents.length; j++) {
        const b = incidents[j];
        if (used.has(j) || !groupable(b)) continue;
        if (members.some((m) => sameIncident(m, b))) { members.push(b); used.add(j); }
      }
    }
    if (members.length === 1) { out.push(a); return; }
    const nearest = members[0];  // list is sorted nearest first
    const place = members.map((m) => m.location || "").sort((x, y) => y.length - x.length)[0];
    const earliest = members.map((m) => m.issued).filter(Boolean).sort((x, y) => Date.parse(x) - Date.parse(y))[0];
    const worst = members.slice().sort((x, y) => (STATE_RANK[y.status_class] ?? 1) - (STATE_RANK[x.status_class] ?? 1))[0];
    out.push({
      ...nearest,
      id: "grp-" + members.map((m) => m.id).sort().join("+"),
      location: place || nearest.location,
      issued: earliest || nearest.issued,
      status: worst.status,
      status_class: worst.status_class,
      resources: members.reduce((n, m) => n + (parseInt(m.resources, 10) || 0), 0),
      link: members.map((m) => m.link).find(Boolean) || null,
      cfa_radio: members.map((m) => m.cfa_radio).find(Boolean) || null,
      agency: [...new Set(members.map((m) => m.agency).filter(Boolean))].join(", "),
      reports: members,
    });
  });
  return out;
}

function safeUrl(url) {
  return typeof url === "string" && /^https:\/\//.test(url) ? url : null;
}

// ───────────────────────────────────────────────────────────────
// Card element
// ───────────────────────────────────────────────────────────────

class VicEmergencyCard extends HTMLElement {

  static getConfigElement() {
    return document.createElement("vicemergency-card-editor");
  }

  static getStubConfig() {
    return { entity: "", title: "VicEmergency", show_map_link: true, max_incidents: 10, show_coal: true };
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;
    this._render();
  }

  setConfig(config) {
    if (!config.entity) {
      throw new Error("Please define an 'entity' (total incidents sensor)");
    }
    this._config = {
      title: "VicEmergency",
      show_map_link: true,
      max_incidents: 10,
      compact: false,
      show_coal: true,
      coal_only: false,
      ...config,
    };
    if (this._config.coal_only) {
      this._config.show_coal = true;
      if (!config.title) this._config.title = "Victorian coal generators";
    }
    if (this._config.sources_only && !config.title) this._config.title = "Victoria's power";
    this._renderKey = null;
    if (this._hass) this._render();
  }

  getCardSize() {
    if (this._config?.coal_only || this._config?.sources_only) return 6;
    return this._config?.compact ? 3 : 5;
  }

  // ─── Rendering ───────────────────────────────────────────────

  _relatedEntityIds(prefix) {
    if (this._config.sources_only) return [this._sourcesEntityId(prefix)];
    if (this._config.coal_only) return [this._config.entity, ...this._coalEntityIds(prefix)];
    const s = this._hass.states;
    const ids = [this._config.entity];
    for (const key of Object.keys(GROUP_META)) {
      ids.push(findEntity(s, "sensor", prefix, `${key}_incidents`));
    }
    ids.push(
      findEntity(s, "sensor", prefix, "highest_warning_level"),
      findEntity(s, "sensor", prefix, "nearest_incident"),
      findEntity(s, "sensor", prefix, "feed_status"),
      findEntity(s, "sensor", prefix, "air_quality"),
      findEntity(s, "binary_sensor", prefix, "inside_warning_area"),
    );
    if (this._config.show_coal) ids.push(...this._coalEntityIds(prefix));
    return ids;
  }

  _sourcesEntityId(prefix) {
    return this._config.sources_entity || `sensor.${prefix}_grid_power_sources`;
  }

  _coalEntityIds(prefix) {
    const coal = this._config.coal_entity || `sensor.${prefix}_grid_coal_output`;
    const base = coal.replace(/_coal_output$/, "");
    return [coal, `${base}_lack_of_reserve`];
  }

  _render(force = false) {
    if (!this._config || !this._hass) return;

    const entityId = this._config.entity;
    const state = this._hass.states[entityId];

    if (!state) {
      this._renderError(`Entity not found: ${entityId}`);
      return;
    }

    // Derive the entry prefix from the entity id
    // e.g. sensor.vicemergency_home_total_incidents -> vicemergency_home
    const prefix = entityId.replace("sensor.", "").replace("_total_incidents", "");

    // Only re-render when one of our entities changed
    const key = this._relatedEntityIds(prefix)
      .map((id) => this._hass.states[id]?.last_updated || "-").join("|")
      + `|${this._hass.themes?.darkMode ? 1 : 0}|${this._groupFilter || ""}|${this._coalOpen ? 1 : 0}|${[...(this._openGroups || [])].join(",")}`;
    if (!force && key === this._renderKey) return;
    this._renderKey = key;

    // Sources-only mode: Victoria's power by source, and flows between states
    if (this._config.sources_only) {
      this.innerHTML = `
        <ha-card>
          <style>${this._styles()}</style>
          <div class="ve-card">
            ${this._renderSourcesPanel(this._hass.states[this._sourcesEntityId(prefix)])}
          </div>
        </ha-card>
      `;
      return;
    }

    // Gather all related entities
    const data = this._gatherData(prefix, state);
    if (this._groupFilter && !(data.groups[this._groupFilter]?.count > 0)) this._groupFilter = null;

    // Build card HTML — override "none" with "active" when incidents exist
    // Coal-only mode: just the coal / Lack of Reserve report, always open
    if (this._config.coal_only) {
      this.innerHTML = `
        <ha-card>
          <style>${this._styles()}</style>
          <div class="ve-card">
            ${this._config.title ? `<div class="ve-coal-title">${this._esc(this._config.title)}</div>` : ""}
            ${data.coal ? this._renderCoalPanel(data.coal)
              : `<div class="ve-empty"><ha-icon icon="mdi:transmission-tower-off"></ha-icon><span>No coal data — turn on AEMO grid data in the VicEmergency integration options</span></div>`}
          </div>
        </ha-card>
      `;
      return;
    }

    const badgeLevel = (data.warningLevel === "none" && data.total > 0) ? "active" : data.warningLevel;
    const warning = WARNING_META[badgeLevel] || WARNING_META.none;

    this.innerHTML = `
      <ha-card>
        <style>${this._styles()}</style>
        <div class="ve-card">
          ${this._renderHeader(data, warning)}
          ${this._renderCategoryBar(data)}
          ${this._coalOpen && data.coal ? this._renderCoalPanel(data.coal) : ""}
          ${this._config.compact ? "" : this._renderIncidentList(data)}
          ${this._renderFooter(data)}
        </div>
      </ha-card>
    `;

    // Incident rows → scroll to the map card below
    this.querySelectorAll('[data-action="map"]').forEach((el) => {
      el.addEventListener("click", (e) => {
        if (e.target.closest("a")) return;
        // A map in the lock card takes over: it moves to this incident and marks its pin
        const { incidentId: id, lat, lon } = el.dataset;
        if (lat && lon) {
          const ev = new CustomEvent("vicemergency-show-incident", {
            detail: { id, latitude: Number(lat), longitude: Number(lon) }, cancelable: true,
          });
          if (!window.dispatchEvent(ev)) return;
        }
        let sibling = this.nextElementSibling;
        if (!sibling) sibling = this.parentElement?.nextElementSibling;
        if (sibling) sibling.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    });

    // Category chips filter the list; click again to show everything
    this.querySelectorAll(".ve-chip[data-group]").forEach((el) => {
      el.addEventListener("click", () => {
        const group = el.dataset.group;
        if (!(data.groups[group]?.count > 0)) return;
        this._groupFilter = this._groupFilter === group ? null : group;
        this._render(true);
      });
    });
    this.querySelectorAll(".ve-reports-toggle").forEach((el) => {
      el.addEventListener("click", (e) => {
        e.stopPropagation();
        this._openGroups = this._openGroups || new Set();
        const id = el.dataset.groupId;
        if (this._openGroups.has(id)) this._openGroups.delete(id); else this._openGroups.add(id);
        this._render(true);
      });
    });
    this.querySelector(".ve-coal-chip")?.addEventListener("click", () => {
      this._coalOpen = !this._coalOpen;
      this._render(true);
    });
    this.querySelector(".ve-filter-clear")?.addEventListener("click", () => {
      this._groupFilter = null;
      this._render(true);
    });
  }

  _gatherData(prefix, totalState) {
    const s = this._hass.states;
    const val = (suffix) => s[findEntity(s, "sensor", prefix, suffix)];
    const bval = (suffix) => s[findEntity(s, "binary_sensor", prefix, suffix)];
    const usable = (st) => st && st.state !== "unknown" && st.state !== "unavailable";

    // Group counts (fall back to the total sensor's attributes)
    const groups = {};
    for (const key of Object.keys(GROUP_META)) {
      const entity = val(`${key}_incidents`);
      const count = usable(entity) ? parseInt(entity.state, 10) || 0 : (totalState.attributes?.[key] || 0);
      groups[key] = { count, incidents: entity?.attributes?.incidents || [] };
    }

    // Warning level and warnings (with advice text)
    const warningEntity = val("highest_warning_level");
    const warningLevel = usable(warningEntity) ? warningEntity.state : "none";
    const advice = {};
    for (const w of warningEntity?.attributes?.warnings || []) advice[w.id] = w;

    // Home inside a warning area
    const insideEntity = bval("inside_warning_area");
    const inside = insideEntity?.state === "on" ? (insideEntity.attributes?.warnings || []) : [];

    // Nearest
    const nearestEntity = val("nearest_incident");
    const nearest = usable(nearestEntity) ? {
      distance: parseFloat(nearestEntity.state),
      ...nearestEntity.attributes,
    } : null;

    // Feed status
    const feedEntity = val("feed_status");
    const feed = {
      status: feedEntity?.state || "unknown",
      published: feedEntity?.attributes?.last_published || null,
      lastSuccess: feedEntity?.attributes?.last_success || null,
      quakeOk: feedEntity?.attributes?.earthquake_feed_ok,
      roadsError: feedEntity?.attributes?.road_disruptions_feed_error || null,
      airError: feedEntity?.attributes?.air_quality_feed_error || null,
    };

    // Air quality (optional — only when the zone has an EPA key)
    const airEntity = val("air_quality");
    const air = usable(airEntity) ? { rating: airEntity.state, ...airEntity.attributes } : null;

    const total = parseInt(totalState.state, 10) || 0;
    const attrs = totalState.attributes || {};
    const radio = attrs.emergency_radio ? {
      name: attrs.emergency_radio, freq: attrs.emergency_radio_frequency, url: attrs.emergency_radio_url,
    } : null;

    // Flat incident list: warnings covering home first, then nearest
    const incidents = [];
    for (const [key, group] of Object.entries(groups)) {
      for (const inc of group.incidents) incidents.push({ ...(advice[inc.id] || {}), ...inc, group: key });
    }
    incidents.sort((a, b) => (b.home_inside ? 1 : 0) - (a.home_inside ? 1 : 0)
      || (a.distance_km ?? 9999) - (b.distance_km ?? 9999));

    // Victorian coal generators + Lack of Reserve
    let coal = null;
    if (this._config.show_coal) {
      const [coalId, lorId] = this._coalEntityIds(prefix);
      const c = s[coalId];
      const lor = s[lorId];
      if (c) {
        const stations = [];
        const base = coalId.replace(/_coal_output$/, "");
        for (const st of ["yallourn", "loy_yang_a", "loy_yang_b"]) {
          const e = s[`${base}_${st}_output`];
          if (e) stations.push({ name: e.attributes.friendly_name?.replace(/^.*Grid\s*/, "").replace(/ Output$/, "") || st,
                                 pct: usable(e) ? e.state : null, ...e.attributes });
        }
        coal = {
          pct: usable(c) ? c.state : null,
          attrs: c.attributes || {},
          lor: usable(lor) ? (lor.attributes?.level ?? 0) : null,
          forecast: lor?.attributes?.forecast || [],
          stations,
        };
      }
    }

    return { total, groups, warningLevel, inside, nearest, feed, incidents, prefix, radio, coal, air };
  }

  // ─── Header ──────────────────────────────────────────────────

  _renderHeader(data, warning) {
    const title = this._config.title || "VicEmergency";
    const countText = data.total === 0
      ? "No active incidents"
      : `${data.total} active incident${data.total !== 1 ? "s" : ""}`;

    const inside = data.inside[0];
    const insideBanner = inside ? `
      <div class="ve-inside" style="--inside-colour: ${(WARNING_META[inside.warning_level] || WARNING_META.emergency_warning).colour}">
        <ha-icon icon="mdi:home-alert"></ha-icon>
        <span>
          <strong>Your location is inside a warning area</strong>
          <span class="ve-inside-detail">
            ${this._esc(inside.warning_label || "Warning")} — ${this._esc(inside.category || "")}
            ${inside.action ? ` — ${this._esc(inside.action)}` : ""}
            ${data.inside.length > 1 ? ` (+${data.inside.length - 1} more)` : ""}
          </span>
        </span>
        ${safeUrl(inside.link) ? `<a class="ve-inside-link" href="${this._esc(inside.link)}" target="_blank" rel="noopener">Details</a>` : ""}
      </div>` : "";

    return `
      <div class="ve-header">
        <div class="ve-header-top">
          <div class="ve-title-group">
            <span class="ve-title">${this._esc(title)}</span>
            <span class="ve-count">${countText}</span>
          </div>
          <div class="ve-warning-badge" style="--badge-colour: ${warning.colour}; --badge-bg: ${warning.bg}">
            <ha-icon icon="${warning.icon}"></ha-icon>
            <span>${warning.label}</span>
          </div>
        </div>
        ${insideBanner}
        ${data.nearest && !isNaN(data.nearest.distance) ? `
          <div class="ve-nearest" data-action="map">
            <ha-icon icon="mdi:map-marker-distance"></ha-icon>
            <span>Nearest: <strong>${data.nearest.distance} km ${data.nearest.bearing || ""}</strong></span>
            <span class="ve-nearest-detail">${this._esc(data.nearest.category || data.nearest.title || "")}${data.nearest.location ? ` — ${this._esc(data.nearest.location)}` : ""}</span>
          </div>
        ` : ""}
        ${data.air ? `
          <a class="ve-air" href="${this._esc(safeUrl(data.air.airwatch_url) || "https://www.epa.vic.gov.au/check-air-and-water-quality")}" target="_blank" rel="noopener"
             style="--air-colour: ${this._esc(/^#[0-9a-f]{3,8}$/i.test(data.air.colour || "") ? data.air.colour : "#90A4AE")}"
             title="EPA air quality at ${this._esc(data.air.site || "")} (${this._esc(String(data.air.distance_km ?? ""))} km)${data.air.parameter ? ` — ${this._esc(data.air.parameter)}` : ""}${data.air.value != null ? ` ${this._esc(String(data.air.value))} ${this._esc(data.air.unit || "")}` : ""} — open EPA AirWatch">
            <ha-icon icon="mdi:air-filter"></ha-icon>
            <span>Air: <strong>${this._esc(data.air.rating)}</strong></span>
            <span class="ve-air-site">${this._esc(data.air.site || "")}${data.air.distance_km != null ? ` · ${this._esc(String(data.air.distance_km))} km` : ""}</span>
          </a>` : ""}
      </div>
    `;
  }

  // ─── Category chips (+ coal tile) ────────────────────────────

  _renderCategoryBar(data) {
    const chips = Object.entries(GROUP_META).map(([key, meta]) => {
      const g = data.groups[key];
      const active = g && g.count > 0;
      const selected = this._groupFilter === key;
      const dimmed = this._groupFilter && !selected;
      return `
        <div class="ve-chip ${active ? "ve-chip--active" : ""} ${selected ? "ve-chip--selected" : ""} ${dimmed ? "ve-chip--dimmed" : ""}"
             data-group="${key}" style="--chip-colour: ${meta.colour}"
             title="${active ? (selected ? "Show all" : `Show only ${meta.label}`) : meta.label}">
          <ha-icon icon="${meta.icon}"></ha-icon>
          <span class="ve-chip-count">${g ? g.count : 0}</span>
          <span class="ve-chip-label">${meta.label}</span>
        </div>
      `;
    }).join("");

    let coalChip = "";
    if (data.coal) {
      const lvl = data.coal.lor || 0;
      const colour = lvl >= 2 ? LOR_META[lvl].colour : "#90A4AE";
      coalChip = `
        <div class="ve-chip ve-chip--active ve-coal-chip ${this._coalOpen ? "ve-chip--selected" : ""}"
             style="--chip-colour: ${colour}" title="Victorian coal generators — click for each unit">
          <ha-icon icon="mdi:factory"></ha-icon>
          <span class="ve-chip-count">${data.coal.pct !== null ? `${data.coal.pct}%` : "–"}</span>
          <span class="ve-chip-label">${lvl >= 1 ? `LOR${lvl}` : "Coal"}</span>
        </div>`;
    }

    const filterBar = this._groupFilter ? `
      <div class="ve-filter-bar">
        Showing ${this._esc(GROUP_META[this._groupFilter]?.label || this._groupFilter)} only
        <span class="ve-filter-clear">✕ Show all</span>
      </div>` : "";

    return `<div class="ve-categories">${chips}${coalChip}</div>${filterBar}`;
  }

  // ─── Coal / reserve panel ────────────────────────────────────

  _renderSourcesPanel(e) {
    const a = e?.attributes || {};
    const title = this._config.title ? this._esc(this._config.title) : "";
    if (!e || !(a.sources || []).length) {
      return `<div class="ve-coal-title">${title}</div><div class="ve-empty"><ha-icon icon="mdi:transmission-tower-off"></ha-icon><span>No power source data from AEMO yet</span></div>`;
    }
    const LOOK = {
      coal: ["mdi:factory", "#8197A1"], wind: ["mdi:wind-turbine", "#64B5F6"],
      hydro: ["mdi:hydro-power", "#1E78D0"], battery: ["mdi:battery-high", "#9C8ADE"],
      gas: ["mdi:fire", "#E9724C"], rooftop: ["mdi:home-roof", "#F4B400"],
      solar: ["mdi:solar-panel-large", "#F4B400"], interstate: ["mdi:transmission-tower-import", "var(--ve-in)"],
    };
    const mw = (v) => `${Math.abs(Math.round(v)).toLocaleString("en-AU")} MW`;
    const hhmm = (iso) => new Date(iso).toLocaleTimeString("en-AU", { ...MEL_TZ, hour: "numeric", minute: "2-digit" });
    const list = (names) => names.map((n, i) => this._esc(i ? n.toLowerCase() : n)).join(", ");
    const known = (s) => s.mw !== null && s.mw !== undefined;
    const total = a.sources.reduce((t, s) => t + Math.max(0, s.mw || 0), 0);
    const share = (s) => (total ? Math.max(0, s.mw || 0) / total * 100 : 0);

    // Headline: the overall balance with the other states
    const net = known({ mw: a.net_import_mw }) ? a.net_import_mw : null;
    const made = mw(total - Math.max(0, net || 0));
    let head = `<div class="ve-src-head">Making ${made}</div><div class="ve-src-sub">Flows between states unavailable</div>`;
    if (net !== null && net <= -1) {
      head = `<div class="ve-src-head ve-out">Exporting ${mw(net)}</div><div class="ve-src-sub">Making ${made}, more than it needs</div>`;
    } else if (net !== null && net >= 1) {
      head = `<div class="ve-src-head ve-in">Importing ${mw(net)}</div><div class="ve-src-sub">Making ${made}, the rest comes from other states</div>`;
    } else if (net !== null) {
      head = `<div class="ve-src-head">In balance</div><div class="ve-src-sub">Making ${made}, about what it needs</div>`;
    }

    // Largest first; sources making almost nothing share one line
    const active = a.sources.filter((s) => share(s) >= 0.5).sort((x, y) => y.mw - x.mw);
    const rows = active.map((s) => {
      const [icon, colour] = LOOK[s.key] || ["mdi:flash", "#9E9E9E"];
      return `
        <div class="ve-src">
          <ha-icon icon="${icon}" style="color: ${colour}"></ha-icon>
          <span class="ve-src-main">
            <span class="ve-src-top"><span>${s.key === "interstate" ? "From other states" : this._esc(s.name)}</span><span class="ve-src-mw">${mw(s.mw)}</span></span>
            <span class="ve-src-bar"><span style="width: ${Math.min(100, share(s))}%; background: ${colour}"></span></span>
          </span>
          <span class="ve-src-pct">${Math.round(share(s))}%</span>
        </div>`;
    }).join("");
    const rest = a.sources.filter((s) => s.key !== "interstate" && !active.includes(s));
    const charging = rest.find((s) => s.key === "battery" && known(s) && s.mw <= -10);
    const idle = rest.filter((s) => known(s) && s !== charging).map((s) => s.name);
    const missing = rest.filter((s) => !known(s)).map((s) => s.name);
    const notes = [
      charging ? `Grid batteries are charging: ${mw(charging.mw)}` : "",
      idle.length ? `Little or nothing now: ${list(idle)}` : "",
      missing.length ? `No data: ${list(missing)}` : "",
      a.rooftop_time && active.some((s) => s.key === "rooftop") ? `Rooftop solar is an estimate for ${hhmm(a.rooftop_time)}` : "",
    ].filter(Boolean).map((n) => `<div class="ve-src-note">${n}</div>`).join("");

    // One bar per state with zero in the middle: exports to the left, imports to the right
    const links = [...(a.states || [])].sort((x, y) => Math.abs(y.mw) - Math.abs(x.mw));
    const scale = Math.max(1000, ...links.map((s) => Math.abs(s.mw)));
    const states = links.map((s) => {
      const cls = s.mw <= -1 ? "ve-out" : s.mw >= 1 ? "ve-in" : "";
      const width = cls ? Math.abs(s.mw) / scale * 50 : 0;
      return `
        <div class="ve-link">
          <span class="ve-src-top"><span>${this._esc(s.name)}</span><span class="ve-link-mw ${cls}">${cls ? `${mw(s.mw)} ${s.mw < 0 ? "out" : "in"}` : "no flow"}</span></span>
          <span class="ve-link-bar"><span class="${cls}" style="width: ${width}%; ${s.mw < 0 ? "right" : "left"}: 50%"></span></span>
        </div>`;
    }).join("");
    return `<div class="ve-sources ${this._hass?.themes?.darkMode ? "ve-sources--dark" : ""}">
      <div class="ve-src-title"><span>${title}</span><span class="ve-src-mw">${a.data_time ? hhmm(a.data_time) : ""}${a.stale ? " (old data)" : ""}</span></div>
      ${head}${rows}${notes}
      ${states ? `<div class="ve-links">
        <div class="ve-src-title"><span>Between states</span></div>
        <div class="ve-links-key"><span class="ve-out">← Exporting</span><span class="ve-in">Importing →</span></div>
        ${states}
      </div>` : ""}
    </div>`;
  }

  _renderCoalPanel(coal) {
    const a = coal.attrs;
    const lor = coal.lor;
    const lorLine = lor === null
      ? `<div class="ve-coal-lor">Reserve status unavailable</div>`
      : `<div class="ve-coal-lor" style="color: ${LOR_META[lor].colour}; font-weight: ${lor >= 2 ? 700 : 400}">${LOR_META[lor].label}</div>`;
    const dayTime = (iso) => new Date(iso).toLocaleString("en-AU", { ...MEL_TZ, weekday: "short", hour: "2-digit", minute: "2-digit" });
    const hhmm = (iso) => new Date(iso).toLocaleTimeString("en-AU", { ...MEL_TZ, hour: "2-digit", minute: "2-digit" });
    const forecast = coal.forecast.map((w) =>
      `<div class="ve-coal-forecast">Forecast LOR${w.level}${w.start ? ` ${dayTime(w.start)}` : ""}${w.end ? `–${hhmm(w.end)}` : ""}</div>`).join("");
    const units = coal.stations.flatMap((st) => (st.units || []).map((u) => `
      <div class="ve-coal-unit ${u.down ? "ve-coal-down" : ""}">
        <span class="ve-coal-name">${this._esc(u.name)}${((o) => o ? `<span class="ve-coal-owner">${o[1]}</span>` : "")([["YWPS", "EnergyAustralia"], ["LYA", "AGL"], ["LOYYB", "Alinta"]].find(([p]) => String(u.duid || "").startsWith(p)))}</span>
        <span class="ve-coal-bar"><span style="width: ${Math.max(0, Math.min(100, u.pct || 0))}%"></span></span>
        <span class="ve-coal-pct">${u.pct !== null && u.pct !== undefined ? `${u.pct}%` : "–"}</span>
        ${u.down && u.note ? `<div class="ve-coal-note">${this._esc(u.note)}</div>` : ""}
      </div>`)).join("");
    const summary = coal.pct !== null
      ? `Coal ${coal.pct}% of ${Number(a.capacity_mw || 4890).toLocaleString("en-AU")} MW · ${a.units_running ?? "?"} of ${a.unit_count ?? 10} units running${a.data_time ? ` · ${hhmm(a.data_time)}` : ""}${a.stale ? " (old data)" : ""}`
      : "AEMO generator data unavailable";
    return `<div class="ve-coal-panel">${lorLine}${forecast}<div class="ve-coal-summary">${summary}</div>${units}</div>`;
  }

  // ─── Incident list ───────────────────────────────────────────

  _renderIncidentList(data) {
    if (data.incidents.length === 0 && data.total === 0) {
      return `<div class="ve-empty">
        <ha-icon icon="mdi:shield-check"></ha-icon>
        <span>No incidents in this watch zone</span>
      </div>`;
    }

    if (data.incidents.length === 0 && data.total > 0) {
      return `<div class="ve-empty">
        <ha-icon icon="mdi:information-outline"></ha-icon>
        <span>${data.total} uncategorised incident${data.total !== 1 ? "s" : ""} in zone</span>
      </div>`;
    }

    const list = groupReports(this._groupFilter ? data.incidents.filter((i) => i.group === this._groupFilter) : data.incidents);
    const max = this._config.max_incidents || 10;
    const shown = list.slice(0, max);
    const remaining = list.length - shown.length;

    const rows = shown.map((inc) => {
      const open = inc.reports && this._openGroups?.has(inc.id);
      return this._renderRow(inc, false)
        + (open ? `<div class="ve-reports">${inc.reports.map((m) => this._renderRow(m, true)).join("")}</div>` : "");
    }).join("");

    const moreRow = remaining > 0
      ? `<div class="ve-more">+ ${remaining} more incident${remaining !== 1 ? "s" : ""}</div>`
      : "";

    return `<div class="ve-incidents">${rows}${moreRow}</div>`;
  }

  _renderRow(inc, isMember) {
    {
      const groupMeta = GROUP_META[inc.group] || {};
      const ft = FEEDTYPE_META[inc.feedtype] || FEEDTYPE_META.incident;
      const level = inc.warning_level;
      const lm = level ? WARNING_META[level] : null;
      const dist = inc.home_inside ? "Here" : (inc.distance_km != null ? `${inc.distance_km} km ${inc.bearing || ""}` : "");
      const isWarning = !!level;
      const isQuake = inc.magnitude !== undefined && inc.magnitude !== null;
      const validTitle = inc.title && inc.title !== "Undefined" && inc.title !== "undefined" ? inc.title : "";
      const displayTitle = isWarning
        ? (inc.location || inc.event_type || validTitle || "Warning")
        : (inc.location || validTitle || inc.category || "Unknown");
      const displayCat = inc.category || inc.event_type || "";
      let meta;
      if (isWarning) {
        meta = `<span class="ve-level" style="--level-colour: ${lm.colour}">${lm.label}</span>
                ${inc.action ? `<span class="ve-action">${this._esc(inc.action)}</span>` : ""}`;
      } else if (isQuake) {
        meta = [agoText(inc.issued), inc.felt_reports ? `${inc.felt_reports} felt report${inc.felt_reports !== 1 ? "s" : ""}` : ""]
          .filter(Boolean).map((t) => `<span class="ve-incident-status">${this._esc(t)}</span>`).join("");
      } else {
        meta = inc.status ? `<span class="ve-incident-status">${this._esc(inc.status)}</span>` : "";
      }
      const when = isQuake ? "" : whenText(inc.issued);
      const link = safeUrl(inc.link);
      const showAdvice = isWarning || String(inc.id || "").startsWith("dtp-");
      const adviceText = showAdvice && inc.advice ? inc.advice.slice(0, 160) + (inc.advice.length > 160 ? "…" : "") : "";
      const radio = safeUrl(inc.cfa_radio);
      const reportsToggle = inc.reports && !isMember
        ? `<span class="ve-reports-toggle" data-group-id="${this._esc(inc.id)}">${inc.reports.length} reports ${this._openGroups?.has(inc.id) ? "▾" : "▸"}</span>` : "";
      const statusClass = isWarning ? "" : `ve-status-${inc.status_class || "under_control"}`;
      const dotColour = isWarning ? lm.colour : (isQuake ? groupMeta.colour : ft.dot);

      return `
        <div class="ve-incident ${statusClass} ${inc.home_inside ? "ve-incident--inside" : ""} ${isMember ? "ve-incident--member" : ""}" data-action="map" data-incident-id="${this._esc((inc.reports?.[0] || inc).id)}" data-lat="${this._esc(inc.latitude ?? "")}" data-lon="${this._esc(inc.longitude ?? "")}"
             title="${this._esc(inc.agency || "")}">
          <div class="ve-incident-dot ${isWarning ? "ve-dot-warning" : ""}" style="--dot-colour: ${dotColour}"></div>
          <div class="ve-incident-body">
            <div class="ve-incident-title">${this._esc(displayTitle)}${reportsToggle ? ` · ${reportsToggle}` : ""}</div>
            <div class="ve-incident-meta">
              <span class="ve-incident-cat" style="color: ${groupMeta.colour || "#666"}">${this._esc(displayCat)}</span>
              ${meta}
              ${dist ? `<span class="ve-incident-dist">${this._esc(dist)}</span>` : ""}
              ${parseInt(inc.resources, 10) > 0 ? `<span class="ve-incident-resources">🚒 ${this._esc(inc.resources)}</span>` : ""}
            </div>
            ${adviceText ? `<div class="ve-advice">${this._esc(adviceText)}</div>` : ""}
            ${when || link || radio ? `<div class="ve-incident-sub">
              ${when ? `<span>${isWarning ? "Issued" : "Updated"} ${this._esc(when)}</span>` : ""}
              ${link ? `<a href="${this._esc(link)}" target="_blank" rel="noopener">${isWarning ? "Full warning" : (isQuake ? "Details" : "More info")}</a>` : ""}
              ${radio ? `<a href="${this._esc(radio)}" target="_blank" rel="noopener" title="CFA dispatch channel for this district (free Broadcastify account needed)"><ha-icon class="ve-sub-icon" icon="mdi:radio-handheld"></ha-icon>CFA radio</a>` : ""}
            </div>` : ""}
          </div>
        </div>
      `;
    }
  }

  // ─── Footer ──────────────────────────────────────────────────

  _renderFooter(data) {
    const fm = FEED_META[data.feed.status] || FEED_META.failed;
    const notes = [
      data.feed.published ? `VicEmergency published ${whenText(data.feed.published)}` : null,
      data.feed.status === "stale" && data.feed.lastSuccess ? `last good update ${whenText(data.feed.lastSuccess)}` : null,
      data.feed.quakeOk === false ? "earthquake feed unavailable" : null,
      data.feed.roadsError ? `road disruptions feed not answering (${data.feed.roadsError})` : null,
      data.feed.airError ? `EPA air quality feed not answering (${data.feed.airError})` : null,
    ].filter(Boolean).join(" · ");
    const optWarn = data.feed.roadsError || data.feed.airError;

    const radio = data.radio || { name: "ABC Melbourne", freq: "774 AM", url: "https://www.abc.net.au/listen/live/melbourne" };
    const links = this._config.show_map_link
      ? `<a class="ve-footer-link" href="https://emergency.vic.gov.au" target="_blank" rel="noopener">
           <ha-icon icon="mdi:open-in-new"></ha-icon> VicEmergency
         </a>
         <a class="ve-footer-link" href="${this._esc(safeUrl(radio.url) || "https://www.abc.net.au/listen/live/melbourne")}" target="_blank" rel="noopener"
            title="Official emergency broadcaster for this zone">
           <ha-icon icon="mdi:radio"></ha-icon> ${this._esc(radio.name.replace(/^ABC /, "ABC "))} ${this._esc(radio.freq || "")}
         </a>`
      : "";

    return `
      <div class="ve-footer">
        <div class="ve-feed-status" title="${this._esc(notes)}">
          <span class="ve-feed-dot" style="background: ${fm.dot}"></span>
          <span>${fm.label}${data.feed.published && data.feed.status !== "ok" ? ` · ${this._esc(whenText(data.feed.published))}` : ""}${optWarn ? " ⚠️" : ""}</span>
        </div>
        <div class="ve-footer-links">
          ${links}
        </div>
      </div>
    `;
  }

  // ─── Error state ─────────────────────────────────────────────

  _renderError(msg) {
    this.innerHTML = `
      <ha-card>
        <div style="padding: 16px; color: var(--error-color, #D50000);">
          <ha-icon icon="mdi:alert-circle"></ha-icon>
          <span style="margin-left: 8px;">${this._esc(msg)}</span>
        </div>
      </ha-card>
    `;
  }

  // ─── Helpers ─────────────────────────────────────────────────

  _esc(str) {
    const d = document.createElement("div");
    d.textContent = str;
    return d.innerHTML;
  }

  // ─── Styles ──────────────────────────────────────────────────

  _styles() {
    return `
      .ve-card {
        padding: 16px;
        font-family: var(--ha-card-header-font-family, inherit);
      }

      /* ── Air quality ── */
      .ve-air {
        display: flex; align-items: center; gap: 8px; margin-top: 8px;
        padding: 6px 10px; border-radius: 8px; text-decoration: none;
        border: 1px solid var(--air-colour); color: var(--primary-text-color);
        font-size: 0.85em;
      }
      .ve-air ha-icon { --mdc-icon-size: 18px; color: var(--air-colour); }
      .ve-air strong { color: var(--air-colour); }
      .ve-air-site { margin-left: auto; color: var(--secondary-text-color); font-size: 0.9em; }

      /* ── Grouped reports ── */
      .ve-reports-toggle { cursor: pointer; color: var(--primary-color); font-weight: 400; white-space: nowrap; }
      .ve-reports { margin-left: 18px; border-left: 2px solid var(--divider-color, #444); padding-left: 6px; }
      .ve-incident--member { opacity: 0.85; }
      .ve-sub-icon { --mdc-icon-size: 14px; vertical-align: -2px; margin-right: 2px; }

      /* ── Header ── */
      .ve-header { margin-bottom: 16px; }

      .ve-header-top {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 12px;
      }

      .ve-title-group {
        display: flex;
        flex-direction: column;
        gap: 2px;
      }

      .ve-title {
        font-size: 1.1em;
        font-weight: 600;
        color: var(--primary-text-color);
      }

      .ve-count {
        font-size: 0.85em;
        color: var(--secondary-text-color);
      }

      .ve-warning-badge {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 4px 10px;
        border-radius: 20px;
        font-size: 0.8em;
        font-weight: 600;
        color: var(--badge-colour);
        background: var(--badge-bg);
        border: 1px solid color-mix(in srgb, var(--badge-colour) 25%, transparent);
        white-space: nowrap;
        flex-shrink: 0;
      }

      .ve-warning-badge ha-icon {
        --mdc-icon-size: 16px;
        color: var(--badge-colour);
      }

      .ve-nearest {
        display: flex;
        align-items: center;
        gap: 6px;
        margin-top: 10px;
        padding: 8px 10px;
        border-radius: 8px;
        background: var(--card-background-color, var(--ha-card-background, #fff));
        border: 1px solid var(--divider-color, #e0e0e0);
        font-size: 0.85em;
        color: var(--primary-text-color);
        cursor: pointer;
        transition: background 0.15s;
      }

      .ve-nearest:hover {
        background: var(--secondary-background-color, rgba(0,0,0,0.04));
      }

      .ve-nearest ha-icon {
        --mdc-icon-size: 18px;
        color: var(--secondary-text-color);
        flex-shrink: 0;
      }

      .ve-nearest-detail {
        color: var(--secondary-text-color);
        margin-left: auto;
        text-align: right;
        font-size: 0.9em;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        max-width: 45%;
      }

      /* ── Category chips ── */
      .ve-categories {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 8px;
        margin-bottom: 16px;
      }

      .ve-chip {
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 8px 10px;
        border-radius: 10px;
        background: var(--card-background-color, var(--ha-card-background, #fff));
        border: 1px solid var(--divider-color, #e0e0e0);
        opacity: 0.45;
        transition: opacity 0.2s, border-color 0.2s;
      }

      .ve-chip--active {
        opacity: 1;
        border-color: color-mix(in srgb, var(--chip-colour) 40%, transparent);
        background: color-mix(in srgb, var(--chip-colour) 6%, var(--card-background-color, #fff));
      }

      .ve-chip ha-icon {
        --mdc-icon-size: 18px;
        color: var(--chip-colour);
        flex-shrink: 0;
      }

      .ve-chip-count {
        font-weight: 700;
        font-size: 1em;
        color: var(--primary-text-color);
      }

      .ve-chip-label {
        font-size: 0.7em;
        color: var(--secondary-text-color);
        display: none;
      }

      @media (min-width: 400px) {
        .ve-chip-label { display: inline; }
      }

      /* ── Empty state ── */
      .ve-empty {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 8px;
        padding: 24px 16px;
        color: var(--secondary-text-color);
        font-size: 0.9em;
      }

      .ve-empty ha-icon {
        --mdc-icon-size: 24px;
        color: #4CAF50;
      }

      /* ── Incident list ── */
      .ve-incidents {
        margin-bottom: 12px;
      }

      .ve-incident {
        display: flex;
        align-items: flex-start;
        gap: 10px;
        padding: 10px 0;
        border-bottom: 1px solid var(--divider-color, #e0e0e0);
        cursor: pointer;
        transition: background 0.15s;
        margin: 0 -16px;
        padding-left: 16px;
        padding-right: 16px;
      }

      .ve-incident:hover {
        background: var(--secondary-background-color, rgba(0,0,0,0.04));
      }

      .ve-incident:last-child {
        border-bottom: none;
      }

      .ve-incident-dot {
        width: 10px;
        height: 10px;
        border-radius: 50%;
        margin-top: 5px;
        flex-shrink: 0;
      }

      .ve-incident-body {
        flex: 1;
        min-width: 0;
      }

      .ve-incident-title {
        font-size: 0.9em;
        font-weight: 500;
        color: var(--primary-text-color);
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
      }

      .ve-incident-meta {
        display: flex;
        gap: 8px;
        font-size: 0.78em;
        margin-top: 2px;
      }

      .ve-incident-cat {
        font-weight: 600;
      }

      .ve-incident-status {
        color: var(--secondary-text-color);
      }

      .ve-incident-right {
        display: flex;
        flex-direction: column;
        align-items: flex-end;
        gap: 2px;
        flex-shrink: 0;
        margin-top: 2px;
      }

      .ve-incident-dist {
        font-size: 0.82em;
        font-weight: 600;
        color: var(--secondary-text-color);
        white-space: nowrap;
      }

      .ve-incident-resources {
        font-size: 0.75em;
        color: #FB8C00;
        white-space: nowrap;
      }

      .ve-more {
        text-align: center;
        padding: 8px;
        font-size: 0.82em;
        color: var(--secondary-text-color);
      }

      /* ── Footer ── */
      .ve-footer {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 12px;
        padding-top: 8px;
        border-top: 1px solid var(--divider-color, #e0e0e0);
        font-size: 0.78em;
        color: var(--secondary-text-color);
      }

      .ve-feed-status {
        display: flex;
        align-items: center;
        gap: 6px;
      }

      .ve-footer-links {
        display: flex;
        align-items: center;
        gap: 12px;
      }

      .ve-feed-dot {
        width: 8px;
        height: 8px;
        border-radius: 50%;
        flex-shrink: 0;
      }

      .ve-footer-link {
        display: flex;
        align-items: center;
        gap: 4px;
        color: var(--secondary-text-color);
        text-decoration: none;
        transition: color 0.15s;
      }

      .ve-footer-link:hover {
        color: var(--primary-text-color);
      }

      .ve-footer-link ha-icon {
        --mdc-icon-size: 14px;
      }

      /* ── Inside warning banner ── */
      .ve-inside {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-top: 10px;
        padding: 8px 10px;
        border-radius: 8px;
        background: color-mix(in srgb, var(--inside-colour) 14%, transparent);
        border: 1px solid var(--inside-colour);
        font-size: 0.85em;
        color: var(--primary-text-color);
      }
      .ve-inside ha-icon { --mdc-icon-size: 20px; color: var(--inside-colour); flex-shrink: 0; }
      .ve-inside-detail { display: block; color: var(--secondary-text-color); font-size: 0.92em; }
      .ve-inside-link { margin-left: auto; color: var(--primary-color); white-space: nowrap; }

      /* ── Chip filter / coal tile ── */
      .ve-categories { grid-template-columns: repeat(4, 1fr); }
      .ve-chip--active { cursor: pointer; }
      .ve-chip--selected { box-shadow: 0 0 0 2px var(--chip-colour); }
      .ve-chip--dimmed { opacity: 0.35; }
      .ve-filter-bar {
        display: flex; justify-content: space-between; align-items: center;
        margin: -8px 0 12px; font-size: 0.8em; color: var(--secondary-text-color);
      }
      .ve-filter-clear { cursor: pointer; color: var(--primary-color); }
      .ve-coal-panel {
        margin: -4px 0 14px; padding: 10px 12px; border-radius: 10px;
        border: 1px solid var(--divider-color, #e0e0e0); font-size: 0.82em;
      }
      .ve-coal-lor { margin-bottom: 4px; }
      .ve-coal-title { font-size: 1.1em; font-weight: 500; margin-bottom: 10px; }
      .ve-coal-title + .ve-coal-panel, .ve-card > .ve-coal-panel:first-child { margin: 0; }
      .ve-coal-forecast { color: #FF9800; font-size: 0.92em; }
      .ve-coal-summary { color: var(--secondary-text-color); margin: 4px 0 8px; }
      .ve-coal-unit {
        display: grid; grid-template-columns: 7.5em 1fr 3em; align-items: center; gap: 8px; margin: 3px 0;
      }
      .ve-coal-bar { height: 6px; border-radius: 3px; background: var(--divider-color, #e0e0e0); overflow: hidden; }
      .ve-coal-bar span { display: block; height: 100%; background: #78909C; }
      .ve-coal-pct { text-align: right; font-variant-numeric: tabular-nums; }
      .ve-coal-down .ve-coal-name, .ve-coal-down .ve-coal-pct { color: #FF3B30; font-weight: 600; }
      .ve-coal-owner { display: block; font-size: 0.8em; font-weight: 400; color: var(--secondary-text-color); }
      .ve-coal-note { grid-column: 1 / -1; color: var(--secondary-text-color); font-size: 0.9em; margin-top: -2px; }

      .ve-sources { --ve-out: #3B7A12; --ve-in: #B45F00; font-family: Verdana, sans-serif; font-size: 18px; line-height: 1.35; }
      .ve-sources--dark { --ve-out: #97C459; --ve-in: #EF9F27; }
      .ve-sources .ve-out { color: var(--ve-out); }
      .ve-sources .ve-in { color: var(--ve-in); }
      .ve-src-title { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; font-weight: 700; }
      .ve-src-head { font-size: 22px; margin-top: 10px; }
      .ve-src-sub, .ve-src-note { font-size: 15px; color: var(--secondary-text-color); margin-top: 4px; line-height: 1.45; }
      .ve-src { display: grid; grid-template-columns: 26px minmax(0, 1fr) 2.9em; align-items: center; gap: 10px; margin: 16px 0; }
      .ve-src ha-icon { --mdc-icon-size: 25px; }
      .ve-src-main { display: block; min-width: 0; }
      .ve-src-top { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-bottom: 5px; }
      .ve-src-mw { color: var(--secondary-text-color); font-size: 15px; font-weight: 400; white-space: nowrap; }
      .ve-src-bar { display: block; height: 11px; border-radius: 5px; background: var(--divider-color, #e0e0e0); overflow: hidden; }
      .ve-src-bar span { display: block; height: 100%; }
      .ve-src-pct { font-size: 21px; text-align: right; font-variant-numeric: tabular-nums; }
      .ve-links { border-top: 1px solid var(--divider-color, #e0e0e0); margin-top: 18px; padding-top: 16px; }
      .ve-links-key { display: flex; justify-content: space-between; font-size: 15px; margin-top: 6px; }
      .ve-link { margin-top: 14px; }
      .ve-link-mw { font-size: 16px; white-space: nowrap; color: var(--secondary-text-color); }
      .ve-link-bar { display: block; position: relative; height: 11px; border-radius: 5px; background: var(--divider-color, #e0e0e0); }
      .ve-link-bar span { position: absolute; top: 0; height: 100%; background: currentColor; }
      .ve-link-bar::after { content: ""; position: absolute; left: 50%; top: -3px; bottom: -3px; width: 2px; margin-left: -1px; background: var(--primary-text-color); }

      /* ── Warning rows, status and issue times ── */
      .ve-incident-dot { background: var(--dot-colour); }
      .ve-dot-warning {
        border-radius: 0; width: 0; height: 0; background: none;
        border-left: 6px solid transparent; border-right: 6px solid transparent;
        border-bottom: 11px solid var(--dot-colour);
      }
      .ve-status-under_control .ve-incident-dot { opacity: 0.55; }
      .ve-status-safe { opacity: 0.6; }
      .ve-status-safe .ve-incident-dot { background: none; border: 1.5px dashed var(--dot-colour); width: 8px; height: 8px; }
      .ve-incident--inside { background: rgba(213,0,0,0.06); }
      .ve-level {
        font-weight: 700; color: var(--level-colour);
      }
      .ve-action { color: var(--primary-text-color); font-weight: 500; }
      .ve-advice {
        font-size: 0.78em; color: var(--secondary-text-color); margin-top: 3px;
        display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden;
      }
      .ve-incident-sub {
        display: flex; gap: 10px; font-size: 0.72em; color: var(--secondary-text-color); margin-top: 2px;
      }
      .ve-incident-sub a { color: var(--primary-color); text-decoration: none; }

      /* ── Narrow screens (iPhone): nothing may spill past the card ── */
      vicemergency-card { display: block; container-type: inline-size; }
      vicemergency-card ha-card { overflow: hidden; }
      /* Category tiles: always show their name; 2 per row on a phone, 4 when wide */
      .ve-categories { grid-template-columns: repeat(auto-fit, minmax(128px, 1fr)); }
      .ve-chip { min-width: 0; overflow: hidden; padding: 10px 12px; gap: 8px; }
      .ve-chip ha-icon { --mdc-icon-size: 22px; }
      .ve-chip-count { font-size: 1.15em; }
      .ve-chip-label { display: inline; min-width: 0; font-size: 0.9em; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .ve-chip:not(.ve-chip--active) { opacity: 0.7; }
      .ve-chip-label { color: var(--primary-text-color); }
      .ve-incident { min-width: 0; }
      .ve-incident-meta { flex-wrap: wrap; row-gap: 2px; min-width: 0; }
      .ve-incident-meta > * { min-width: 0; overflow-wrap: anywhere; }
      .ve-incident-right { max-width: 34%; }
      .ve-incident-dist, .ve-incident-resources { white-space: normal; text-align: right; }
      .ve-header, .ve-footer, .ve-footer-links, .ve-filter-bar, .ve-inside { flex-wrap: wrap; min-width: 0; }
      .ve-inside-link { white-space: normal; }
      .ve-coal-unit { grid-template-columns: minmax(0, 7.5em) minmax(0, 1fr) 3em; }
      .ve-coal-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .ve-incident-sub { flex-wrap: wrap; }
      .ve-incident-body, .ve-incident-body * { overflow-wrap: anywhere; }
      /* Readable titles: full width, wrap instead of "…", larger text */
      .ve-incident-title { font-size: 1.05em; font-weight: 600; line-height: 1.3; white-space: normal; overflow: visible; text-overflow: clip; }
      .ve-incident-meta { font-size: 0.85em; align-items: baseline; }
      .ve-incident-meta .ve-incident-dist { margin-left: auto; font-size: 1em; }
      .ve-advice { font-size: 0.85em; }
      .ve-incident-sub { font-size: 0.8em; }
    `;
  }
}

// ───────────────────────────────────────────────────────────────
// Visual card editor
// ───────────────────────────────────────────────────────────────

class VicEmergencyCardEditor extends HTMLElement {

  set hass(hass) {
    this._hass = hass;
    if (!this._rendered) this._render();
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  _render() {
    if (!this._hass) return;
    this._rendered = true;

    // Find all vicemergency total_incidents sensors
    const entities = Object.keys(this._hass.states)
      .filter(e => e.startsWith("sensor.vicemergency_") && e.endsWith("_total_incidents"))
      .sort();

    const options = entities.map(e => {
      const friendly = this._hass.states[e]?.attributes?.friendly_name || e;
      return `<option value="${e}" ${e === this._config.entity ? "selected" : ""}>${friendly} (${e})</option>`;
    }).join("");

    const entitySelector = entities.length > 0
      ? `<select id="entity">${options}</select>`
      : `<input id="entity" value="${this._config.entity || ""}"
               placeholder="sensor.vicemergency_home_total_incidents">`;

    const hint = entities.length === 0
      ? `<div style="font-size:0.8em;color:var(--error-color,#D50000);margin-top:4px;">
           No VicEmergency zones found. Add the integration first via Settings → Devices & Services.
         </div>`
      : "";

    this.innerHTML = `
      <style>
        .editor-row { margin-bottom: 12px; }
        .editor-row label {
          display: block; font-size: 0.85em; margin-bottom: 4px;
          color: var(--secondary-text-color);
        }
        .editor-row input, .editor-row select {
          width: 100%; padding: 8px;
          border: 1px solid var(--divider-color, #ccc);
          border-radius: 6px;
          background: var(--card-background-color, #fff);
          color: var(--primary-text-color);
          font-size: 0.9em; box-sizing: border-box;
        }
        .editor-row-check {
          display: flex; align-items: center; gap: 8px; margin-bottom: 8px;
        }
        .editor-row-check label { margin: 0; font-size: 0.9em; }
      </style>

      <div class="editor-row">
        <label>Monitoring Zone *</label>
        ${entitySelector}
        ${hint}
      </div>
      <div class="editor-row">
        <label>Title</label>
        <input id="title" value="${this._config.title || "VicEmergency"}">
      </div>
      <div class="editor-row">
        <label>Max incidents shown</label>
        <input id="max_incidents" type="number" min="1" max="50"
               value="${this._config.max_incidents || 10}">
      </div>
      <div class="editor-row-check">
        <input type="checkbox" id="compact" ${this._config.compact ? "checked" : ""}>
        <label for="compact">Compact mode (hide incident list)</label>
      </div>
      <div class="editor-row-check">
        <input type="checkbox" id="show_map_link" ${this._config.show_map_link !== false ? "checked" : ""}>
        <label for="show_map_link">Show VicEmergency and emergency radio links</label>
      </div>
      <div class="editor-row-check">
        <input type="checkbox" id="show_coal" ${this._config.show_coal !== false ? "checked" : ""}>
        <label for="show_coal">Show Victorian coal generators / reserve tile</label>
      </div>
    `;

    const fire = () => {
      this.dispatchEvent(new CustomEvent("config-changed", {
        detail: { config: this._config },
        bubbles: true,
        composed: true,
      }));
    };

    this.querySelector("#entity").addEventListener(entities.length > 0 ? "change" : "input", (e) => {
      this._config.entity = e.target.value; fire();
    });

    // Auto-select first entity if none configured
    if (!this._config.entity && entities.length > 0) {
      this._config.entity = entities[0];
      fire();
    }

    this.querySelector("#title").addEventListener("input", (e) => {
      this._config.title = e.target.value; fire();
    });
    this.querySelector("#max_incidents").addEventListener("input", (e) => {
      this._config.max_incidents = parseInt(e.target.value, 10) || 10; fire();
    });
    this.querySelector("#compact").addEventListener("change", (e) => {
      this._config.compact = e.target.checked; fire();
    });
    this.querySelector("#show_map_link").addEventListener("change", (e) => {
      this._config.show_map_link = e.target.checked; fire();
    });
    this.querySelector("#show_coal").addEventListener("change", (e) => {
      this._config.show_coal = e.target.checked; fire();
    });
  }
}


// ───────────────────────────────────────────────────────────────
// Tap-to-unlock wrapper: holds any card (e.g. the map) still until the
// user taps it, so scrolling the page on a phone never pans or zooms it.
// Locks again after 30 s without interaction or on a tap elsewhere.
//   type: custom:vicemergency-lock-card
//   card: { type: map, ... }
//   relock_seconds: 30   (optional)
//   marker_size: 28      (optional, map cards: incident pin size in px)
//   home_pin: true       (optional, map cards: draw zones as a pin)
//   incident_zoom: 11    (optional, map cards: zoom when an incident is clicked in the list)
// ───────────────────────────────────────────────────────────────

class VicEmergencyLockCard extends HTMLElement {
  setConfig(config) {
    if (!config || !config.card) throw new Error("Please define 'card' (the card to lock)");
    this._config = config;
    this._relockMs = (config.relock_seconds ?? 30) * 1000;
    this._card = null;
    this._build();
  }

  set hass(hass) {
    this._hass = hass;
    if (this._card) this._card.hass = hass;
  }

  getCardSize() {
    return this._card && this._card.getCardSize ? this._card.getCardSize() : 6;
  }

  getGridOptions() {
    return this._card && this._card.getGridOptions ? this._card.getGridOptions() : { columns: 12, rows: 6 };
  }

  async _build() {
    this.innerHTML = `
      <style>
        vicemergency-lock-card { display: block; height: 100%; }
        .ve-lock { position: relative; height: 100%; }
        .ve-lock-cover {
          position: absolute; inset: 0; z-index: 5; cursor: pointer;
          display: flex; align-items: flex-end; justify-content: center;
          padding-bottom: 12px; background: transparent; border-radius: var(--ha-card-border-radius, 12px);
        }
        .ve-lock-hint {
          font-size: 0.8em; padding: 4px 10px; border-radius: 12px;
          background: rgba(0,0,0,0.55); color: #fff; pointer-events: none;
        }
        .ve-lock--open .ve-lock-cover { display: none; }
      </style>
      <div class="ve-lock"><div class="ve-lock-cover"><span class="ve-lock-hint">Tap to move the map</span></div></div>`;
    const wrap = this.querySelector(".ve-lock");
    this.querySelector(".ve-lock-cover").addEventListener("click", (e) => {
      e.stopPropagation();
      this._unlock();
    });
    ["pointerdown", "wheel", "touchstart"].forEach((t) =>
      wrap.addEventListener(t, () => this._armRelock(), { passive: true }));
    this._outside = (e) => {
      if (wrap.classList.contains("ve-lock--open") && !e.composedPath().includes(this)) this._lock();
    };
    const helpers = await window.loadCardHelpers();
    this._card = await helpers.createCardElement(this._config.card);
    if (this._hass) this._card.hass = this._hass;
    wrap.prepend(this._card);
    this._styleMap();
  }

  // Map cards only: smaller incident pins (marker_size) and a real pin for home (home_pin)
  async _styleMap() {
    const { marker_size: size, home_pin: pin } = this._config;
    const card = this._card;
    if (!size && !pin) return;
    // Set on the card itself: the map reads this size to place the pin tip
    if (size) card.style.setProperty("--ha-marker-size", `${size}px`);
    let root;
    for (let i = 0; i < 100 && !root; i++) {
      root = card.shadowRoot?.querySelector("ha-map")?.shadowRoot;
      if (!root) await new Promise((r) => setTimeout(r, 100));
    }
    if (!root || card !== this._card) return;
    const style = document.createElement("style");
    style.textContent = `
      ${size ? `ha-entity-marker {
        --mdc-icon-size: ${Math.round(size * 0.64)}px;
        --ha-marker-font-size: ${Math.round(size * 0.4)}px;
        --ha-marker-border-width: 2px;
      }` : ""}
      ${pin ? `.zone-circle {
        background: none !important; border: 0 !important; box-shadow: none !important; overflow: visible !important;
        filter: drop-shadow(0 1px 2px rgba(0,0,0,0.45)); z-index: 2;
      }
      .zone-circle::before {
        content: ""; position: absolute; box-sizing: border-box;
        width: 30px; height: 30px; left: 3px; top: -18px;
        background: var(--primary-color, #009ac7); border: 2px solid #fff;
        border-radius: 50% 50% 50% 0; transform: rotate(-45deg);
      }
      .zone-circle ha-icon {
        --mdc-icon-size: 18px; position: absolute; left: 9px; top: -12px;
        width: 18px; height: 18px; display: flex; color: #fff;
      }` : ""}`;
    root.appendChild(style);
  }

  connectedCallback() {
    this._onShow = this._onShow || ((e) => this._showIncident(e));
    window.addEventListener("vicemergency-show-incident", this._onShow);
  }

  // Incident clicked in the list: centre the map on it and colour its pin.
  // The same incident again goes back to the normal view.
  _showIncident(e) {
    const map = this._card?.shadowRoot?.querySelector("ha-map");
    if (!map?.setView || !this.offsetParent) return;
    e.preventDefault();
    const { id, latitude, longitude } = e.detail;
    const again = this._shownId === id;
    this._shownId = again ? null : id;
    const states = this._hass?.states || {};
    const entity = again ? null : Object.keys(states).find((k) =>
      k.startsWith("geo_location.") && String(states[k].attributes.incident_id) === id);
    this._hitStyle?.remove();
    if (entity) {
      this._hitStyle = document.createElement("style");
      this._hitStyle.textContent = `ha-entity-marker[entity-id="${entity}"] {
        --ha-marker-color: #d32f2f; --ha-marker-background: #d32f2f; --primary-text-color: #fff; z-index: 3;
      }`;
      map.shadowRoot.appendChild(this._hitStyle);
    }
    if (again) map.fitMap({ unpause_autofit: true });
    else map.setView([latitude, longitude], this._config.incident_zoom ?? 11);
    this.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  _unlock() {
    this.querySelector(".ve-lock").classList.add("ve-lock--open");
    document.addEventListener("pointerdown", this._outside, true);
    this._armRelock();
  }

  _lock() {
    clearTimeout(this._timer);
    this.querySelector(".ve-lock")?.classList.remove("ve-lock--open");
    document.removeEventListener("pointerdown", this._outside, true);
  }

  _armRelock() {
    clearTimeout(this._timer);
    if (this._relockMs > 0) this._timer = setTimeout(() => this._lock(), this._relockMs);
  }

  disconnectedCallback() {
    window.removeEventListener("vicemergency-show-incident", this._onShow);
    this._lock();
  }
}

// ───────────────────────────────────────────────────────────────
// Registration
// ───────────────────────────────────────────────────────────────

customElements.define("vicemergency-card", VicEmergencyCard);
customElements.define("vicemergency-card-editor", VicEmergencyCardEditor);
customElements.define("vicemergency-lock-card", VicEmergencyLockCard);

window.customCards = window.customCards || [];
window.customCards.push({
  type: "vicemergency-card",
  name: "VicEmergency Card",
  preview: true,
  description: "Victorian emergency incidents and warnings, earthquakes, category breakdown, and coal generator / reserve status.",
});

window.customCards.push({
  type: "vicemergency-lock-card",
  name: "VicEmergency tap-to-unlock wrapper",
  description: "Holds a card (e.g. a map) still until tapped, so page scrolling never moves it.",
});
