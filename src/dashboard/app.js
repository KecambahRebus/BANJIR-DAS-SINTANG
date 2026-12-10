/* SIGAP KAPUAS — Command Center dashboard logic
 * Semua data diambil dari API lokal (/api/*). Tidak ada data hard-coded
 * selain label & format. Bagian bertanda SIMULASI berasal dari node simulasi.
 */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const WIB = "Asia/Jakarta";
  const RANK = { NORMAL: 0, ALARM: 1, WASPADA: 1, SIAGA: 2, AWAS: 3 };
  const SCENARIO_LABEL = { waspada: "WASPADA", siaga: "SIAGA", awas: "AWAS" };

  const state = {
    scenario: null,
    dashboardSource: "glofas",
    chartSource: "glofas",
    stations: [],
    mapWokwi: [],
    selected: null,
    status: null,
    kpi: null,
    alerts: null,
    model: null,
    timeseries: null,
    layers: {},
    map: null,
    fitted: false,
    spatialLoaded: false,
    apiDown: false,
    refreshing: false,
    refreshPending: false,
    tilesFailed: false,
  };

  // ------------------------------------------------------------------ format
  const nf = (v, d = 0) =>
    v === null || v === undefined || Number.isNaN(Number(v))
      ? "—"
      : Number(v).toLocaleString("id-ID", { maximumFractionDigits: d, minimumFractionDigits: d });

  const pct = (v) =>
    v === null || v === undefined || Number.isNaN(Number(v)) ? "—" : `${Math.round(Number(v) * 100)}%`;

  const modelPct = (v) => {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const percent = Number(v) * 100;
    return `${percent > 0 && percent < 1 ? nf(percent, 2) : Math.round(percent)}%`;
  };

  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function parseTs(s) {
    if (!s) return null;
    const d = new Date(s);
    return Number.isNaN(d.getTime()) ? null : d;
  }

  function wibTime(s, withDate = false) {
    const d = parseTs(s);
    if (!d) return "—";
    const opt = { timeZone: WIB, hour: "2-digit", minute: "2-digit", hour12: false };
    if (withDate) Object.assign(opt, { day: "2-digit", month: "short" });
    return d.toLocaleString("id-ID", opt).replace(/\./g, ":");
  }

  function wibAxisTime(timestamp, withDate = false) {
    const date = new Date(timestamp);
    const time = date.toLocaleTimeString("id-ID", {
      timeZone: WIB,
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    }).replace(/\./g, ":");
    if (!withDate) return time;
    const day = date.toLocaleDateString("id-ID", {
      timeZone: WIB,
      day: "2-digit",
      month: "short",
    });
    return `${day} ${time}`;
  }

  function wibClock() {
    return new Date()
      .toLocaleTimeString("id-ID", {
        timeZone: WIB, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false,
      })
      .replace(/\./g, ":");
  }

  function ageText(seconds) {
    if (seconds === null || seconds === undefined || Number.isNaN(Number(seconds))) return "—";
    const s = Math.max(0, Math.round(Number(seconds)));
    if (s < 60) return `${s} dtk`;
    if (s < 3600) return `${Math.floor(s / 60)} mnt`;
    if (s < 86400) return `${Math.floor(s / 3600)} jam`;
    return `${Math.floor(s / 86400)} hari`;
  }

  function ageFrom(iso) {
    const d = parseTs(iso);
    return d ? ageText((Date.now() - d.getTime()) / 1000) : "—";
  }

  function levelClass(level) {
    return `lv-${String(level || "normal").toLowerCase()}`;
  }

  function shapeClass(level) {
    return `shape-${String(level || "normal").toLowerCase()}`;
  }

  // ------------------------------------------------------------------ fetch
  async function api(path, opts = {}) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), opts.timeout || 25000);
    try {
      const r = await fetch(path, { signal: ctrl.signal, headers: { Accept: "application/json" } });
      if (!r.ok) {
        let detail = `HTTP ${r.status}`;
        try {
          const body = await r.json();
          if (typeof body.detail === "string") detail = body.detail;
        } catch {
          // Non-JSON error responses retain the HTTP status.
        }
        throw new Error(detail);
      }
      return await r.json();
    } finally {
      clearTimeout(timer);
    }
  }

  function setApiDown(down) {
    state.apiDown = down;
    $("apiBanner").hidden = !down;
    if (down) {
      $("conn").className = "conn conn-bad";
      $("connText").textContent = "API TERPUTUS";
    }
  }

  // ------------------------------------------------------------------ map
  function initMap() {
    const map = L.map("map", {
      zoomControl: true,
      attributionControl: true,
      minZoom: 7,
      maxZoom: 16,
      preferCanvas: true,
    }).setView([0.16, 111.4], 10);

    // Esri Dark Gray Canvas: basemap gelap tanpa API key (atribusi wajib).
    const dark = L.tileLayer(
      "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
      {
        maxZoom: 16,
        attribution:
          "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ · " +
          '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
      }
    );
    dark.on("tileerror", () => {
      if (state.tilesFailed) return;
      state.tilesFailed = true;
      map.removeLayer(dark);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      }).addTo(map);
    });
    dark.addTo(map);
    state.map = map;

    // Skala
    L.control.scale({ imperial: false, position: "bottomright" }).addTo(map);

    loadBaseLayers();
    bindToggles();
  }

  async function loadBaseLayers() {
    try {
      const [river, kab] = await Promise.all([
        api("/api/geojson/river"),
        api("/api/geojson/kabupaten"),
      ]);
      if (state.layers.kabupaten) state.map.removeLayer(state.layers.kabupaten);
      if (state.layers.river) state.map.removeLayer(state.layers.river);

      state.layers.kabupaten = L.geoJSON(kab, {
        style: { color: "#7dd3fc", weight: 1.4, dashArray: "6 6", opacity: 0.55, fill: false },
        interactive: false,
      }).addTo(state.map);

      state.layers.river = L.geoJSON(river, {
        style: { color: "#38bdf8", weight: 2.4, opacity: 0.85 },
        interactive: false,
      }).addTo(state.map);

      if (!state.fitted && state.layers.river.getBounds().isValid()) {
        state.map.fitBounds(state.layers.river.getBounds(), { padding: [26, 26] });
        state.fitted = true;
      }
    } catch (e) {
      console.warn("layer dasar gagal", e);
    }
  }

  function addOrReplace(key, layer) {
    if (state.layers[key]) state.map.removeLayer(state.layers[key]);
    state.layers[key] = layer;
    layer.addTo(state.map);
    applyVisibility(key);
  }

  function applyVisibility(key) {
    const box = document.querySelector(`#layerToggles input[data-layer="${key}"]`);
    const layer = state.layers[key];
    if (!box || !layer) return;
    if (box.checked) {
      if (!state.map.hasLayer(layer)) layer.addTo(state.map);
    } else if (state.map.hasLayer(layer)) {
      state.map.removeLayer(layer);
    }
  }

  function bindToggles() {
    document.querySelectorAll("#layerToggles input").forEach((box) => {
      box.addEventListener("change", () => applyVisibility(box.dataset.layer));
    });
  }

  function floodStyle(level) {
    const c = level === "awas" ? "#ff4d4f" : level === "waspada" ? "#f5c542" : "#ff8a3d";
    return { color: c, weight: 1.4, opacity: 0.9, fillColor: c, fillOpacity: 0.28 };
  }

  async function loadSpatial() {
    try {
      const activeScenario = SCENARIO_LABEL[state.scenario] ? state.scenario : null;
      const bundle = activeScenario
        ? await api(`/api/spatial?level=${encodeURIComponent(activeScenario)}`)
        : { villages: [], facilities: [], warning_zone: null, villages_affected: 0, facilities_within_3km: 0 };
      const affected = new Set((bundle.villages || []).map((v) => v.village_id));
      const near = new Map((bundle.facilities || []).map((f) => [f.facility_id, f.distance_m]));

      // genangan
      if (activeScenario) {
        const flood = await api(`/api/geojson/flood?level=${encodeURIComponent(activeScenario)}`);
        addOrReplace(
          "flood",
          L.geoJSON(flood, {
            style: floodStyle(activeScenario),
            onEachFeature: (f, lyr) => {
              lyr.bindTooltip(
                `Genangan ${SCENARIO_LABEL[activeScenario]} (SIMULASI)<br>lebar buffer ${nf(f.properties.scenario_width_m)} m`,
                { sticky: true }
              );
            },
          })
        );
      } else {
        addOrReplace("flood", L.layerGroup());
      }

      // zona peringatan 2 km
      if (activeScenario && bundle.warning_zone && bundle.warning_zone.geojson) {
        addOrReplace(
          "zone",
          L.geoJSON(
            { type: "Feature", properties: {}, geometry: bundle.warning_zone.geojson },
            { style: { color: "#7dd3fc", weight: 1.2, dashArray: "4 5", fill: false, opacity: 0.75 } }
          )
        );
      } else {
        addOrReplace("zone", L.layerGroup());
      }

      // desa
      const villages = await api("/api/geojson/villages");
      addOrReplace(
        "villages",
        L.geoJSON(villages, {
          style: (f) => {
            const hit = affected.has(f.properties.village_id);
            return {
              color: hit ? "#ff8a3d" : "#3b5b7d",
              weight: hit ? 1.5 : 0.8,
              opacity: hit ? 0.95 : 0.55,
              fillColor: hit ? "#ff8a3d" : "#2a405e",
              fillOpacity: hit ? 0.22 : 0.06,
            };
          },
          onEachFeature: (f, lyr) => {
            const p = f.properties;
            const hit = affected.has(p.village_id);
            lyr.bindTooltip(
              `<b>${esc(p.name)}</b><br>${hit ? "Terdampak genangan" : "Tidak terdampak"} · ${esc(p.station_id || "")}<br>` +
                `<span style="opacity:.7">Batas desa: ${esc(p.boundary_source || "SIMULASI")}</span>`,
              { sticky: true }
            );
          },
        })
      );

      // fasilitas (nyata, OSM)
      const facilities = await api("/api/geojson/facilities");
      addOrReplace(
        "facilities",
        L.geoJSON(facilities, {
          pointToLayer: (f, latlng) => {
            const critical = !!f.properties.critical;
            return L.circleMarker(latlng, {
              radius: critical ? 7 : 5,
              color: critical ? "#ffb27a" : "#7dd3fc",
              weight: 1.6,
              fillColor: critical ? "#ff8a3d" : "#0b2a3d",
              fillOpacity: 0.95,
            });
          },
          onEachFeature: (f, lyr) => {
            const p = f.properties;
            const d = near.get(p.facility_id);
            lyr.bindPopup(
              `<b>${esc(p.name)}</b><br>${esc(p.type_label || p.type)}` +
                `${p.critical ? " · <b>KRITIS</b>" : ""}<br>` +
                (d !== undefined
                  ? `Jarak ke genangan: <b>${nf(d)} m</b>`
                  : "Di luar 3 km dari genangan") +
                `<br><span style="opacity:.65">Sumber: OpenStreetMap</span>`
            );
          },
        })
      );

      $("mapScenarioNote").textContent = activeScenario
        ? `Genangan otomatis ${SCENARIO_LABEL[activeScenario]} · ${bundle.villages_affected} desa, ` +
          `${bundle.facilities_within_3km} fasilitas ≤3 km · SIMULASI`
        : "Tidak ada status stasiun di atas NORMAL; genangan simulasi tidak ditampilkan.";
      state.spatialLoaded = true;
    } catch (e) {
      console.warn("spatial gagal", e);
      setApiDown(true);
    }
  }

  function stationIcon(s) {
    const cls = shapeClass(s.level);
    const isWokwi = s.source === "SIMULASI (Wokwi)";
    const isStaleWokwi = isWokwi && s.is_live === false;
    return L.divIcon({
      className: "",
      html:
        `<div class="station-marker${isWokwi ? " wokwi" : ""}${isStaleWokwi ? " stale" : ""}">` +
        `<span class="shape ${cls}"></span>` +
        `<span class="lbl">${esc(isWokwi ? (isStaleWokwi ? "Wokwi (simulasi, lama)" : "Wokwi (simulasi)") : s.short || s.name)}</span></div>`,
      iconSize: [0, 0],
      iconAnchor: [0, 0],
    });
  }

  function renderStationMarkers() {
    if (!state.map) return;
    const group = L.layerGroup();
    [...state.stations, ...state.mapWokwi].forEach((s) => {
      if (s.lat === null || s.lon === null) return;
      const m = L.marker([s.lat, s.lon], { icon: stationIcon(s), keyboard: true });
      const source = s.source || "tidak tersedia";
      const isWokwi = source === "SIMULASI (Wokwi)";
      const freshnessNote = isWokwi && s.is_live === false
        ? `Data terakhir: ${esc(ageFrom(s.received_at))} · tidak live<br>`
        : "";
      const rainfallNote = isWokwi && s.rainfall_mm_per_hour !== null
        ? `Hujan: <b>${nf(s.rainfall_mm_per_hour, 2)} mm/jam</b><br>`
        : "";
      m.bindPopup(
        `<b>${esc(isWokwi ? "Wokwi (simulasi)" : s.name)}</b> · ${esc(s.station_id)}<br>` +
          `Kec. ${esc(s.kecamatan || "—")} · desa ${esc(s.nearest_village || "—")}<br>` +
          `Debit air: <b>${nf(s.discharge_m3s, isWokwi ? 2 : 0)} m³/s</b><br>` +
          rainfallNote +
          `Status pembacaan: <b>${esc(s.level_sensor)}</b> · model: ${esc(s.level_model || "—")}<br>` +
          (isWokwi
            ? `Ambang: WASPADA ${nf(s.q_thresholds && s.q_thresholds.waspada)} · ` +
              `SIAGA ${nf(s.q_thresholds && s.q_thresholds.siaga)} · ` +
              `AWAS ${nf(s.q_thresholds && s.q_thresholds.awas)} m³/s<br>`
            : `Ambang SIAGA: ${nf(s.thresholds && s.thresholds.siaga, 2)} m<br>`) +
          freshnessNote +
          `<span style="opacity:.65">Sumber data: ${esc(source)}</span>`
      );
      group.addLayer(m);
    });
    addOrReplace("stations", group);
  }

  // ------------------------------------------------------------------ status & KPI
  function renderStatus(st) {
    state.status = st;
    const live = st.data_status === "LIVE";
    $("conn").className = `conn ${live ? "conn-ok" : "conn-bad"}`;
    $("connText").textContent = live
      ? "LIVE"
      : st.data_status || "TIDAK ADA DATA";
    $("conn").title = "Kesegaran sumber data terpilih; koneksi MQTT ditampilkan terpisah.";

    $("freshness").textContent = st.data_age_s === null ? "—" : `${ageText(st.data_age_s)} lalu`;
    $("freshness").className = st.stale ? "warn" : "good";

    $("mqttState").textContent = st.mqtt_connected ? "Tersambung" : "Terputus";
    $("mqttState").className = st.mqtt_connected ? "good" : "bad";

    const buf = st.buffer || {};
    const buffers = buf.nodes || [];
    const pendingBuffers = buffers.filter((node) => (node.outbox || 0) > 0).length;
    $("bufferState").textContent =
      `${nf(buf.total_outbox)} pesan · ${nf(pendingBuffers)} buffer`;
    $("bufferState").className = (buf.total_outbox || 0) > 0 ? "warn" : "good";
    $("bufferState").title =
      `${nf(buf.total_outbox)} pesan lokal belum mendapat ACK di ${nf(pendingBuffers)} ` +
      `dari ${nf(buffers.length)} buffer node tersimpan. Buffer tetap ada saat node berhenti; ` +
      `MQTT tersambung tidak berarti antrean sudah terkirim. ` +
      `${nf(buf.total_unsent_alarms)} alarm belum terkirim; ` +
      `usia pesan tertua ${ageText(buf.max_outbox_age_s)}.`;

    const sources = st.sources || [];
    $("sourceState").textContent = `${nf(sources.length)} entri`;
    $("sourceState").className = sources.length ? "" : "warn";
    $("sourceState").title =
      "Jumlah sumber yang tercatat di database; bukan jumlah node aktif atau pemeriksaan koneksi real-time.";
  }

  function renderKpi(k) {
    state.kpi = k;
    const lvl = k.status_level || "NORMAL";
    const nodeMode = k.selected_source === "node";

    $("statusHero").className = `status-hero ${levelClass(lvl)}`;
    $("statusShape").className = `status-shape shape ${shapeClass(lvl)}`;
    $("statusLevel").textContent = lvl;
    $("statusSub").textContent =
      `${nf(k.n_stations_siaga)} ${nodeMode ? "node" : "stasiun"} ≥ SIAGA · ` +
      `sensor ${k.data_status || "—"} · skenario ${k.scenario}: ` +
      `${nf(k.n_villages_affected)} desa (SIMULASI)`;

    $("kpiStationsLabel").textContent = nodeMode ? "Node ≥ SIAGA" : "Stasiun ≥ SIAGA";
    $("kpiStations").textContent = nf(k.n_stations_siaga);
    $("kpiStations").className =
      RANK[lvl] === undefined ? "warn" : RANK[lvl] >= 2 ? "bad" : RANK[lvl] === 1 ? "warn" : "good";
    $("kpiStationsSub").textContent = nodeMode
      ? `${nf(k.n_stations_active ?? k.n_stations)} aktif dari ${nf(k.n_stations)} node Wokwi`
      : `dari ${nf(k.n_stations)} stasiun`;

    $("kpiVillages").textContent = nf(k.n_villages_affected);
    $("kpiVillagesSub").textContent = `skenario ${k.scenario} · SIMULASI`;

    $("kpiFacilities").textContent = nf(k.n_facilities_within_3km);
    $("kpiCritical").textContent = nf(k.n_critical_facilities);
    $("kpiCritical").className = k.n_critical_facilities > 0 ? "warn" : "";

    $("kpiProb").textContent = modelPct(k.max_probability_3d);
    $("kpiProb").className = (k.max_probability_3d || 0) >= 0.5 ? "bad" : (k.max_probability_3d || 0) >= 0.3 ? "warn" : "";

    $("kpiAge").textContent = k.data_age_s === null ? "—" : ageText(k.data_age_s);
    $("kpiAge").className = k.stale ? "warn" : "good";
    $("kpiAgeSub").textContent = nodeMode
      ? `${k.data_status || "menunggu node"} · waktu diterima`
      : `${k.data_status || "—"} · waktu observasi`;
  }

  // ------------------------------------------------------------------ stations
  function renderStationTable() {
    const rows = state.stations.map((s) => {
      const model = s.model || {};
      const prob = model.probability_3d;
      const batt = s.battery_pct;
      const isWokwi = s.source === "SIMULASI (Wokwi)";
      const rainfall = isWokwi && s.rainfall_mm_per_hour !== null
        ? `<span class="st-sub">Hujan ${nf(s.rainfall_mm_per_hour, 2)} mm/jam</span>`
        : "";
      const modelTier = s.level_model
        ? `${esc(s.level_model)}${isWokwi ? " (simulasi)" : ""}`
        : "—";
      const battW = batt === null || batt === undefined ? 0 : Math.max(0, Math.min(100, batt));
      const on = s.station_id === state.selected ? " class=\"on\"" : "";
      return `<tr data-sid="${esc(s.station_id)}"${on} tabindex="0">
        <td><span class="st-name">${esc(s.short || s.name)}</span><span class="st-sub">${esc(s.station_id)} · Kec. ${esc(s.kecamatan || "—")}</span></td>
        <td class="st-num"><strong>${nf(s.discharge_m3s, isWokwi ? 2 : 0)} m³/s</strong>${rainfall}</td>
        <td><span class="level-badge ${levelClass(s.level)}"><span class="shape ${shapeClass(s.level)}"></span>${esc(s.level)}</span><span class="st-sub">sensor: ${esc(s.level_sensor)}</span></td>
        <td class="st-num">${modelPct(prob)}<span class="st-sub">${modelTier}</span></td>
        <td><span class="batt" title="${nf(batt, 0)}%"><i style="width:${battW}%"></i></span>${batt === null || batt === undefined ? "—" : `${nf(batt, 0)}%`}</td>
        <td class="st-num">${ageFrom(s.ts_utc)}<span class="st-sub">${wibTime(s.ts_utc)} WIB</span></td>
      </tr>`;
    });
    $("stationRows").innerHTML =
      rows.join("") || `<tr><td colspan="6" class="muted">Belum ada data stasiun.</td></tr>`;

    $("stationRows").querySelectorAll("tr[data-sid]").forEach((tr) => {
      const pick = () => selectStation(tr.dataset.sid);
      tr.addEventListener("click", pick);
      tr.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          pick();
        }
      });
    });
  }

  function renderTabs() {
    $("stationTabs").innerHTML = state.stations
      .map(
        (s) =>
          `<button type="button" role="tab" aria-selected="${s.station_id === state.selected}" ` +
          `data-sid="${esc(s.station_id)}" class="${s.station_id === state.selected ? "on" : ""}">` +
          `${esc(s.short || s.name)}</button>`
      )
      .join("");
    $("stationTabs").querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => selectStation(b.dataset.sid));
    });
  }

  function renderStationNote(sel) {
    if (sel && sel.source === "SIMULASI (Wokwi)") {
      const model = sel.model || {};
      const q = sel.q_thresholds || {};
      const days = model.data_days_available ?? "—";
      const imputed = model.imputed_feature_count ?? "—";
      $("stationNote").textContent =
        `Telemetri Wokwi langsung dari Supabase. Level debit: WASPADA ≥ ${nf(q.waspada)}; ` +
        `SIAGA ≥ ${nf(q.siaga)}; AWAS ≥ ${nf(q.awas)} m³/s. ` +
        `local_alarm_triggered menjadi fallback bila debit kosong. Prediksi 3H IT_Banjir memakai ` +
        `${days} hari data dan mengimputasi ${imputed} fitur yang belum tersedia; ` +
        `hasil eksperimental (simulasi).`;
    } else if (sel) {
      $("stationNote").textContent =
        `Ambang ${sel.short}: WASPADA ${nf(sel.thresholds.waspada, 2)} m · ` +
        `SIAGA ${nf(sel.thresholds.siaga, 2)} m · AWAS ${nf(sel.thresholds.awas, 2)} m. ` +
        `Debit SIAGA ${nf(sel.q_thresholds.siaga)} m³/s.` +
        (sel.model && typeof sel.model.probability_3d === "number"
          ? " Prediksi 3H menggunakan model IT_Banjir pada debit GloFAS Sintang."
          : "");
    } else if (state.dashboardSource === "node") {
      $("stationNote").textContent =
        "Belum ada telemetri Wokwi live untuk stasiun; prediksi model tetap eksperimental (simulasi).";
    } else {
      $("stationNote").textContent = "";
    }
  }

  async function refreshStations() {
    const stale = state.dashboardSource === "node" ? "&include_stale_wokwi=true" : "";
    const j = await api(
      `/api/stations?source=${encodeURIComponent(state.dashboardSource)}${stale}`
    );
    state.stations = j.stations || [];
    state.mapWokwi = [];
    if (!state.selected || !state.stations.some((s) => s.station_id === state.selected)) {
      state.selected = state.stations.length ? state.stations[0].station_id : null;
    }
    renderStationTable();
    renderTabs();
    renderStationMarkers();
    const sel = state.stations.find((s) => s.station_id === state.selected);
    renderStationNote(sel);
  }

  function selectStation(sid) {
    if (!sid || sid === state.selected) return;
    state.selected = sid;
    renderStationTable();
    renderTabs();
    renderStationNote(state.stations.find((s) => s.station_id === sid));
    loadTimeseries();
  }

  // ------------------------------------------------------------------ charts
  const SVGNS = "http://www.w3.org/2000/svg";

  function svgEl(tag, attrs = {}, text) {
    const e = document.createElementNS(SVGNS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function scale(domain, range) {
    const [d0, d1] = domain;
    const [r0, r1] = range;
    const span = d1 - d0 || 1;
    return (v) => r0 + ((v - d0) / span) * (r1 - r0);
  }

  function pathFor(points, x, y) {
    return points
      .map((p, i) => `${i === 0 ? "M" : "L"}${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`)
      .join(" ");
  }

  function drawAxes(svg, m, W, H, xd, yd, yTicks, xTicks, fmtX) {
    const x = scale(xd, [m.l, W - m.r]);
    const y = scale(yd, [H - m.b, m.t]);
    const g = svgEl("g");
    yTicks.forEach((v) => {
      const yy = y(v);
      g.appendChild(svgEl("line", { x1: m.l, x2: W - m.r, y1: yy, y2: yy, class: "gridline" }));
      g.appendChild(svgEl("text", { x: m.l - 7, y: yy + 3.5, class: "axis", "text-anchor": "end" }, nf(v, 1)));
    });
    xTicks.forEach((t) => {
      const xx = x(t);
      g.appendChild(svgEl("line", { x1: xx, x2: xx, y1: H - m.b, y2: H - m.b + 4, class: "gridline" }));
      g.appendChild(
        svgEl("text", { x: xx, y: H - m.b + 15, class: "axis", "text-anchor": "middle" }, fmtX(t))
      );
    });
    svg.appendChild(g);
    return { x, y };
  }

  function drawThresholds(svg, y, thresholds, W, m, yValues, unit) {
    const defs = [
      ["waspada", "#f5c542"],
      ["siaga", "#ff8a3d"],
      ["awas", "#ff4d4f"],
    ];
    defs.forEach(([k, color]) => {
      const v = thresholds && thresholds[k];
      if (v === null || v === undefined) return;
      if (v < yValues[0] || v > yValues[1]) return;
      const yy = y(v);
      svg.appendChild(
        svgEl("line", { x1: m.l, x2: W - m.r, y1: yy, y2: yy, class: "thr", stroke: color })
      );
      svg.appendChild(
        svgEl(
          "text",
          { x: W - m.r - 4, y: yy - 3, class: "axis", "text-anchor": "end", fill: color },
          `${k.toUpperCase()} ${nf(v, 2)} ${unit}`
        )
      );
    });
  }

  function drawYAxisLabel(svg, label, H) {
    const cy = H / 2;
    svg.appendChild(
      svgEl("text", {
        x: 13,
        y: cy,
        class: "axis",
        "text-anchor": "middle",
        transform: `rotate(-90 13 ${cy})`,
      }, label)
    );
  }

  function emptyChart(svg, text, W, H) {
    svg.innerHTML = "";
    svg.appendChild(
      svgEl(
        "text",
        { x: W / 2, y: H / 2, class: "axis", "text-anchor": "middle" },
        text
      )
    );
  }

  function valueDomain(values, metric) {
    const finite = values.map(Number).filter(Number.isFinite);
    if (!finite.length) return [0, 1];

    const lo = Math.min(...finite);
    const hi = Math.max(...finite);
    const span = hi - lo;
    const minPad = metric === "discharge_m3s" ? 1 : 0.05;
    const pad = Math.max(minPad, span * 0.12, Math.max(Math.abs(lo), Math.abs(hi)) * 0.02);
    const lower = Math.max(0, lo - pad);
    return [lower, Math.max(hi + pad, lower + minPad * 2)];
  }

  function renderHistory(data) {
    const svg = $("chartHistory");
    const W = 900, H = 260;
    const m = { l: 72, r: 18, t: 16, b: 34 };
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.innerHTML = "";

    const metric = data.metric || "discharge_m3s";
    const unit = data.unit || "m³/s";
    const thresholds = metric === "discharge_m3s"
      ? (data.q_thresholds || {})
      : (data.thresholds || {});
    const seriesAll = (data.series || [])
      .map((r) => ({ t: parseTs(r.ts_utc), v: r[metric], source: r.source || "" }))
      .filter((p) => p.t && p.v !== null && p.v !== undefined && Number.isFinite(Number(p.v)));
    const isGlo = (p) => /GloFAS/i.test(p.source);
    const glo = seriesAll.filter(isGlo);
    const live = seriesAll.filter((p) => !isGlo(p));
    const showGlo = state.chartSource !== "node";
    const showLive = state.chartSource !== "glofas";
    const fc = (state.chartSource === "node" ? [] : (data.forecast || []))
      .map((f) => ({
        t: parseTs(`${f.date}T00:00:00Z`),
        v: metric === "discharge_m3s" ? f.discharge_max : f.water_level_m,
      }))
      .filter((p) => p.t && p.v !== null && p.v !== undefined && Number.isFinite(Number(p.v)));

    const all = [...(showGlo ? glo : []), ...(showLive ? live : []), ...fc];
    if (!all.length) {
      emptyChart(svg, "Belum ada data untuk sumber dan periode yang dipilih.", W, H);
      return;
    }

    const t0 = Math.min(...all.map((p) => p.t.getTime()));
    const t1 = Math.max(...all.map((p) => p.t.getTime()));
    const xd = [t0, t1 === t0 ? t0 + 86400000 : t1];

    const yd = valueDomain(all.map((p) => p.v), metric);

    const yTicks = [];
    for (let i = 0; i <= 4; i++) yTicks.push(yd[0] + ((yd[1] - yd[0]) * i) / 4);
    const xTicks = [];
    for (let i = 0; i <= 4; i++) xTicks.push(xd[0] + ((xd[1] - xd[0]) * i) / 4);

    const { x, y } = drawAxes(svg, m, W, H, xd, yd, yTicks, xTicks, (t) => wibAxisTime(t, true));

    drawYAxisLabel(svg, `${data.metric_label || "Debit air"} (${unit})`, H);
    drawThresholds(svg, y, thresholds, W, m, yd, unit);

    const byTime = (a, b) => a.t - b.t;
    if (showGlo && glo.length > 1) {
      svg.appendChild(
        svgEl("path", {
          d: pathFor([...glo].sort(byTime), x, y),
          fill: "none",
          stroke: "#38bdf8",
          "stroke-width": 2,
          opacity: 0.95,
        })
      );
    }
    if (showLive && live.length > 1) {
      svg.appendChild(
        svgEl("path", {
          d: pathFor([...live].sort(byTime), x, y),
          fill: "none",
          stroke: "#a7f3d0",
          "stroke-width": 1.8,
          opacity: 0.9,
        })
      );
    }
    if (fc.length > 1) {
      svg.appendChild(
        svgEl("path", {
          d: pathFor(fc, x, y),
          fill: "none",
          stroke: "#ffb27a",
          "stroke-width": 2,
          "stroke-dasharray": "6 4",
        })
      );
    }

    // titik GloFAS (maks 40 agar tidak padat)
    if (showGlo) {
      const step = Math.max(1, Math.ceil(glo.length / 40));
      glo.forEach((p, i) => {
        if (i % step) return;
        const c = svgEl("circle", { cx: x(p.t.getTime()), cy: y(p.v), r: 2.2, fill: "#38bdf8" });
        c.appendChild(svgEl("title", {}, `${wibTime(p.t)} WIB · ${nf(p.v, 2)} ${unit} (GloFAS)`));
        svg.appendChild(c);
      });
    }
    if (showLive) {
      live.forEach((p) => {
        const c = svgEl("circle", { cx: x(p.t.getTime()), cy: y(p.v), r: 2.6, fill: "#a7f3d0" });
        c.appendChild(svgEl("title", {}, `${wibTime(p.t)} WIB · ${nf(p.v, 2)} ${unit} (${p.source || "SIMULASI"})`));
        svg.appendChild(c);
      });
    }
    fc.forEach((p) => {
      const c = svgEl("circle", { cx: x(p.t.getTime()), cy: y(p.v), r: 3, fill: "#ffb27a" });
      c.appendChild(svgEl("title", {}, `${wibTime(p.t, true)} WIB · prakiraan ${nf(p.v, 2)} ${unit}`));
      svg.appendChild(c);
    });

    // label nilai terakhir
    const last = [...(showGlo ? glo : []), ...(showLive ? live : [])].sort(byTime).pop();
    if (last) {
      svg.appendChild(
        svgEl(
          "text",
          {
            x: Math.min(W - m.r - 4, x(last.t.getTime()) + 6),
            y: Math.max(m.t + 10, y(last.v) - 7),
            class: "axis",
            fill: "#dff2ff",
            "text-anchor": "end",
          },
          `${nf(last.v, 2)} ${unit}`
        )
      );
    }
  }

  function renderLive(data) {
    const svg = $("chartLive");
    const W = 900, H = 170;
    const m = { l: 72, r: 18, t: 12, b: 30 };
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.innerHTML = "";

    const metric = data.metric || "discharge_m3s";
    const unit = data.unit || "m³/s";
    const thresholds = metric === "discharge_m3s"
      ? (data.q_thresholds || {})
      : (data.thresholds || {});
    const now = Date.now();
    const windowStart = now - 15 * 60 * 1000;
    const points = (data.series || [])
      .filter((r) => {
        const isGlofas = /GloFAS/i.test(r.source || "");
        return state.chartSource === "all" ||
          (state.chartSource === "glofas" ? isGlofas : !isGlofas);
      })
      .map((r) => ({ t: parseTs(r.ts_utc), v: r[metric], source: r.source }))
      .filter((p) => p.t && p.t.getTime() >= windowStart && p.v !== null &&
        p.v !== undefined && Number.isFinite(Number(p.v)));

    if (!points.length) {
      const sourceLabel = state.chartSource === "glofas"
        ? "GloFAS"
        : state.chartSource === "node" ? "Node SIMULASI" : "sumber yang dipilih";
      emptyChart(svg, `Tidak ada pembacaan ${sourceLabel} dalam 15 menit terakhir.`, W, H);
      return;
    }

    const xd = [windowStart, now];

    const yd = valueDomain(points.map((p) => p.v), metric);

    const yTicks = [];
    for (let i = 0; i <= 3; i++) yTicks.push(yd[0] + ((yd[1] - yd[0]) * i) / 3);
    const xTicks = [windowStart, windowStart + 7.5 * 60 * 1000, now];

    const { x, y } = drawAxes(svg, m, W, H, xd, yd, yTicks, xTicks, (t) => wibAxisTime(t));

    drawYAxisLabel(svg, `${data.metric_label || "Debit air"} (${unit})`, H);
    drawThresholds(svg, y, thresholds, W, m, yd, unit);

    if (points.length > 1) {
      svg.appendChild(
        svgEl("path", {
          d: pathFor(points, x, y),
          fill: "none",
          stroke: "#a7f3d0",
          "stroke-width": 2,
        })
      );
    }
    points.forEach((p) => {
      const c = svgEl("circle", { cx: x(p.t.getTime()), cy: y(p.v), r: 2.6, fill: "#a7f3d0" });
      c.appendChild(svgEl("title", {}, `${wibTime(p.t)} WIB · ${nf(p.v, 2)} ${unit} (${p.source})`));
      svg.appendChild(c);
    });
  }

  function renderLastReading(data) {
    const metric = data.metric || "discharge_m3s";
    const hasValue = (row) =>
      row && row[metric] !== null && row[metric] !== undefined &&
      Number.isFinite(Number(row[metric]));
    const reading = hasValue(data.last_reading)
      ? data.last_reading
      : (data.series || [])
        .filter((row) => {
          const timestamp = row.received_at || row.ts_utc;
          return parseTs(timestamp) && hasValue(row);
        })
        .sort((a, b) => (
          parseTs(a.received_at || a.ts_utc) - parseTs(b.received_at || b.ts_utc)
        ))
        .pop();
    if (!reading) {
      $("chartLatest").textContent = "Data terakhir Supabase: belum tersedia.";
      return;
    }
    const unit = data.unit || "m³/s";
    const timestamp = reading.received_at || reading.ts_utc;
    const value = reading[metric];
    $("chartLatest").innerHTML =
      `Data terakhir Supabase: <strong>${esc(wibTime(timestamp, true))} WIB</strong> · ` +
      `${esc(data.metric_label || "Debit air")}: ` +
      `<strong>${nf(value, 2)} ${esc(unit)}</strong> · diterima ${esc(ageFrom(timestamp))} lalu`;
  }

  function updateLiveMetricLabel(data) {
    const sourceLabel = state.chartSource === "glofas"
      ? "GloFAS"
      : state.chartSource === "node" ? "Node SIMULASI" : "gabungan";
    $("liveMetricLabel").textContent =
      `Live 15 menit · ${data.metric_label || "Debit air"} (${data.unit || "m³/s"}) · ${sourceLabel}`;
  }

  async function loadTimeseries() {
    if (!state.selected) return;
    try {
      const data = await api(`/api/timeseries/${encodeURIComponent(state.selected)}?days=14`);
      state.timeseries = data;
      const sel = state.stations.find((s) => s.station_id === state.selected);
      const metricLabel = data.metric_label || "Debit air";
      const unit = data.unit || "m³/s";
      $("chartHeading").textContent = metricLabel;
      $("historyMetricLabel").textContent = `14 hari terakhir · ${metricLabel} (${unit})`;
      updateLiveMetricLabel(data);
      $("chartSub").textContent =
        `${sel ? sel.name : data.name} · ${data.note || "Debit dari Supabase"} · waktu ditampilkan dalam WIB`;
      renderLastReading(data);
      renderHistory(data);
      renderLive(data);
    } catch (e) {
      console.warn("timeseries gagal", e);
      setApiDown(true);
    }
  }

  // ------------------------------------------------------------------ alerts
  function renderAlerts(j) {
    state.alerts = j;
    $("alerts").classList.remove("empty-alert");
    $("alerts").classList.remove("alert-error");
    const alerts = j.alerts || [];
    $("alertCount").textContent = nf(j.total || alerts.length);

    $("alertAgg").innerHTML = (j.aggregated || [])
      .map(
        (a) =>
          `<span class="agg-chip agg-${a.level.toLowerCase()}">${nf(a.count)}× ${esc(a.level)} · ${esc(a.stations)}</span>`
      )
      .join("");

    if (!alerts.length) {
      $("alerts").innerHTML =
        `<div class="empty-alert"><span class="shape shape-normal"></span><br>` +
        `<b>Tidak ada alert aktif.</b><br>Semua stasiun di bawah ambang dan tidak ada prakiraan melewati ambang.</div>`;
      return;
    }

    $("alerts").innerHTML = alerts
      .map((a) => {
        const cap = a.cap || {};
        return `<article class="alert-card ${levelClass(a.level)}">
          <div class="alert-top">
            <span class="level-badge ${levelClass(a.level)}"><span class="shape ${shapeClass(a.level)}"></span>${esc(a.level)}</span>
            <span class="alert-time">${wibTime(a.created_at, true)} WIB</span>
          </div>
          <h3>${esc(a.headline || cap.apa || "—")}</h3>
          <div class="cap">
            <div><b>DI MANA</b>${esc(a.area_desc || cap.di_mana || "—")}</div>
            <div><b>KEPASTIAN</b>${esc(a.certainty || cap.kepastian || "—")}</div>
            <div><b>TINDAKAN</b><span class="action">${esc(a.instruction || cap.tindakan || "—")}</span></div>
            <div><b>BERLAKU SAMPAI</b>${wibTime(a.valid_until, true)} WIB</div>
          </div>
          <div class="alert-foot">
            <span>${esc(a.station_id)} · ${esc(a.source || "—")}</span>
            <span>${esc(a.sim_label || "SIMULASI")}</span>
          </div>
        </article>`;
      })
      .join("");
  }

  // ------------------------------------------------------------------ sources
  function renderSources(j) {
    const rows = (j.sources || []).map((s) => {
      const dot = ["ok", "stale", "error"].includes(s.status) ? s.status : "";
      const sim = s.is_simulated ? " · <b>SIMULASI</b>" : "";
      const when = s.last_success_utc ? `${ageFrom(s.last_success_utc)} lalu` : "—";
      const attribution = s.source === "MQTT broker (fog/posko)"
        ? "Jalur uji node edge → Mosquitto → gateway → kapuas.readings; terpisah dari telemetri Wokwi di public.simulated_telemetry."
        : s.attribution || "";
      const title = s.source === "MQTT broker (fog/posko)"
        ? `${s.url || ""} · Koneksi broker saja tidak memastikan pesan sudah masuk database.`
        : s.url || "";
      return `<div class="src-row" title="${esc(title)}">
        <span class="src-dot ${dot}"></span>
        <div>
          <div class="src-name">${esc(s.source)}${sim}</div>
          <div class="src-attr">${esc(attribution)}</div>
        </div>
        <div class="src-time">${esc(when)}</div>
      </div>`;
    });
    $("sources").innerHTML = rows.join("") || `<div class="muted">Belum ada sumber.</div>`;
  }

  // ------------------------------------------------------------------ IT_Banjir model
  function renderModel(m) {
    state.model = m;
    const isWokwi = m && m.input_source === "Wokwi SIMULASI";
    $("modelSub").textContent = isWokwi
      ? "Mode Node SIMULASI · prediksi eksperimental dari debit Wokwi"
      : "Mode GloFAS · risiko debit melewati P90 dalam 3 hari";
    if (!m || m.available === false) {
      $("modelBox").innerHTML =
        `<div class="model-note">${esc(m && m.reason || "Prediksi IT_Banjir belum tersedia.")}</div>`;
      return;
    }
    const th = m.thresholds_m3s || {};
    const tier = String(m.tier || "NORMAL").toUpperCase();
    const imputed = Number(m.imputed_feature_count || 0);
    const featureTotal = 19;
    const forecastValue = m.forecast_max_3d_m3s === null ||
      m.forecast_max_3d_m3s === undefined
      ? "Tidak tersedia"
      : `${nf(m.forecast_max_3d_m3s, 0)} m³/s`;
    const inputFreshness = m.data_live
      ? "Input Wokwi live."
      : `Input Wokwi tidak live; data terakhir ${ageText(m.data_age_s)} lalu.`;
    const inputNote = isWokwi
      ? `Input debit harian maksimum dari POS-SINTANG-01: ${nf(m.data_days_available, 0)} hari tersedia; ` +
        `${nf(imputed, 0)} dari ${featureTotal} fitur diimputasi dengan median training. ` +
        `${inputFreshness} Karena model dilatih dari GloFAS, hasil ini eksperimental dan bukan prediksi sensor tervalidasi (simulasi).`
      : `Input debit GloFAS Sintang; fitur GLOFAS-KH yang tidak tersedia diimputasi median.`;
    $("modelBox").innerHTML = `
      <div class="model-head">
        <span class="model-name">${esc(m.model || "IT_Banjir Logistic Regression")}</span>
        <span class="pill tier-${tier.toLowerCase()}">${esc(tier)}</span>
      </div>
      <div class="model-metrics">
        <div class="mm"><span>Probabilitas 3 hari</span><strong>${modelPct(m.probability_3d)}</strong></div>
        <div class="mm"><span>Debit harian input</span><strong>${nf(m.current_q_stg_m3s, 2)} m³/s</strong></div>
        <div class="mm"><span>${isWokwi ? "Prakiraan debit numerik" : "Prakiraan maks. GloFAS"}</span><strong>${forecastValue}</strong></div>
      </div>
      <table class="model-table">
        <thead><tr><th>Ambang debit training</th><th>Nilai (m³/s)</th></tr></thead>
        <tbody>
          <tr><td>WASPADA · P75</td><td>${nf(th.waspada_p75, 1)}</td></tr>
          <tr><td>SIAGA · P90</td><td>${nf(th.siaga_p90, 1)}</td></tr>
          <tr><td>AWAS · P95</td><td>${nf(th.awas_p95, 1)}</td></tr>
        </tbody>
      </table>
      <div class="model-note">
        Target: peluang debit maksimum GloFAS Sintang melewati P90 dalam 3 hari.
        Ambang keputusan P ≥ ${nf(m.decision_threshold, 3)} · per tanggal ${esc(m.as_of_date || "—")}.
        ${inputNote}
        <span class="muted">Versi ${esc(m.model_version || "—")} · ${esc(m.source_model_file || "flood_model.pkl")}</span>
      </div>`;
  }

  // ------------------------------------------------------------------ BMKG
  const DAYS = ["Min", "Sen", "Sel", "Rab", "Kam", "Jum", "Sab"];

  function bmkgTime(s) {
    if (!s) return "—";
    const d = new Date(String(s).replace(" ", "T") + "+07:00");
    if (Number.isNaN(d.getTime())) return String(s).slice(11, 16);
    return `${DAYS[d.getDay()]} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  }

  function renderBmkg(j) {
    const loc = j.lokasi || {};
    $("bmkgLoc").textContent = `Desa ${loc.desa || "—"}, Kec. ${loc.kecamatan || "—"}, ${loc.kotkab || "—"}`;
    $("bmkg").innerHTML = (j.forecast || [])
      .map(
        (f) => `<div class="bm-row">
          <span class="bm-time">${bmkgTime(f.local_datetime)}</span>
          <span class="bm-wx">${esc(f.weather || "—")}</span>
          <span class="bm-temp">${f.temp_c === null || f.temp_c === undefined ? "—" : `${nf(f.temp_c)}°C`}</span>
          <span class="bm-rain">${f.rain_mm === null || f.rain_mm === undefined ? "—" : `${nf(f.rain_mm, 1)} mm`}</span>
        </div>`
      )
      .join("");
    $("bmkgAttrib").textContent = `${j.attribution || "BMKG"} · diambil ${ageFrom(j.fetched_at_utc)} lalu`;
  }

  // ------------------------------------------------------------------ refresh
  async function refreshStatus() {
    const st = await api(`/api/status?source=${encodeURIComponent(state.dashboardSource)}`);
    renderStatus(st);
    setApiDown(false);
  }

  async function refreshKpi() {
    const k = await api(`/api/kpi?source=${encodeURIComponent(state.dashboardSource)}`);
    renderKpi(k);
    const scenario = SCENARIO_LABEL[k.scenario] ? k.scenario : null;
    if (scenario !== state.scenario || !state.spatialLoaded) {
      state.scenario = scenario;
      await loadSpatial();
    }
  }

  async function refreshAlerts() {
    try {
      const j = await api(`/api/alerts?limit=30&source=${encodeURIComponent(state.dashboardSource)}`);
      renderAlerts(j);
    } catch (error) {
      state.alerts = null;
      $("alertCount").textContent = "!";
      $("alertAgg").replaceChildren();
      $("alerts").classList.add("alert-error");
      $("alerts").textContent = `Gagal memuat alert: ${error instanceof Error ? error.message : String(error)}`;
    }
  }

  async function refreshSources() {
    const j = await api("/api/sources");
    renderSources(j);
  }

  async function refreshModel() {
    try {
      const m = await api(
        `/api/model/it-banjir?source=${encodeURIComponent(state.dashboardSource)}`
      );
      renderModel(m);
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      $("modelBox").innerHTML =
        `<div class="model-note">Gagal memuat model IT_Banjir: ${esc(detail)}</div>`;
    }
  }

  async function refreshBmkg() {
    const j = await api("/api/bmkg");
    renderBmkg(j);
  }

  async function fastRefresh() {
    if (state.refreshing) {
      state.refreshPending = true;
      return;
    }
    state.refreshing = true;
    try {
      const results = await Promise.allSettled([
        refreshStatus(),
        refreshKpi(),
        refreshStations(),
        refreshAlerts(),
      ]);
      if (results.some((r) => r.status === "rejected")) setApiDown(true);
      else setApiDown(false);
      if (state.selected) await loadTimeseries();
    } finally {
      state.refreshing = false;
      if (state.refreshPending) {
        state.refreshPending = false;
        fastRefresh();
      }
    }
  }

  async function slowRefresh() {
    await Promise.allSettled([refreshSources(), refreshModel()]);
  }

  // ------------------------------------------------------------------ sumber grafik
  function bindSource() {
    const seg = $("sourceSeg");
    if (!seg) return;
    seg.querySelectorAll("button").forEach((b) => {
      b.addEventListener("click", () => {
        const src = b.dataset.source;
        if (!src || src === state.chartSource) return;
        state.chartSource = src;
        seg.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
        if (state.timeseries) {
          renderHistory(state.timeseries);
          renderLive(state.timeseries);
          updateLiveMetricLabel(state.timeseries);
        }
      });
    });
  }

  function bindDashboardSource() {
    const toggle = $("sourceToggle");
    if (!toggle) return;
    toggle.addEventListener("change", () => {
      state.dashboardSource = toggle.checked ? "node" : "glofas";
      state.chartSource = state.dashboardSource;
      $("sourceGlofasLabel").classList.toggle("on", !toggle.checked);
      $("sourceNodeLabel").classList.toggle("on", toggle.checked);
      $("sourceSeg").querySelectorAll("button").forEach((button) => {
        button.classList.toggle("on", button.dataset.source === state.chartSource);
      });
      if (state.timeseries) {
        renderHistory(state.timeseries);
        renderLive(state.timeseries);
        updateLiveMetricLabel(state.timeseries);
      }
      Promise.allSettled([fastRefresh(), refreshModel()]);
    });
  }

  // ------------------------------------------------------------------ init
  function tickClock() {
    $("clock").textContent = wibClock();
  }

  async function init() {
    tickClock();
    setInterval(tickClock, 1000);
    initMap();
    bindSource();
    bindDashboardSource();

    await fastRefresh();
    await slowRefresh();
    await refreshBmkg();

    setInterval(fastRefresh, 25000);
    setInterval(slowRefresh, 60000);
    setInterval(refreshBmkg, 300000);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
