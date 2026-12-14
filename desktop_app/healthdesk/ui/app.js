"use strict";

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));
const palette = ["#129486", "#e89455", "#527ca1", "#9d68bd", "#d65f5f", "#628a58"];
let activeProfile = null;
let dashboard = null;
let metrics = [];
let currentTab = "home";

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

function message(text, isError = false) {
  const box = $("#notice");
  box.textContent = text;
  box.classList.toggle("error", isError);
  box.classList.remove("hidden");
  window.setTimeout(() => box.classList.add("hidden"), 7000);
}

function todayString() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

function rangeStart() {
  const date = new Date();
  date.setDate(date.getDate() - 89);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function setDefaultDates() {
  ["custom-start", "report-start"].forEach((id) => { $(`#${id}`).value = rangeStart(); });
  ["custom-end", "report-end"].forEach((id) => { $(`#${id}`).value = todayString(); });
}

function setTab(tab) {
  currentTab = tab;
  $$(".nav-item[data-tab]").forEach((button) => button.classList.toggle("active", button.dataset.tab === tab));
  $$(".page").forEach((section) => section.classList.toggle("active", section.id === `page-${tab}`));
  $("#page-title").textContent = ({
    home: "Home", history: "Health History", analyze: "Analyze New Data",
    custom: "Custom View of Health", reports: "Export PDF Reports", settings: "Settings & Audit"
  })[tab] || "Home";
  if (activeProfile) {
    window.pywebview.api.record_interaction(`${tab}_opened`).catch(() => {});
    if (tab === "history") renderHistory();
    if (tab === "settings") renderSettings();
    if (tab === "custom" || tab === "reports") renderMetricChecks();
  }
}

function drawChart(canvas, series, color) {
  const context = canvas.getContext("2d");
  const width = canvas.clientWidth || 420;
  const height = 166;
  const scale = window.devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  context.scale(scale, scale);
  context.clearRect(0, 0, width, height);
  const left = 40, right = 12, top = 14, bottom = 25;
  const graphWidth = width - left - right, graphHeight = height - top - bottom;
  const values = series.map((item) => Number(item.value)).filter(Number.isFinite);
  if (!values.length) return;
  let low = Math.min(...values), high = Math.max(...values);
  if (low === high) { low -= Math.abs(low * 0.1) || 1; high += Math.abs(high * 0.1) || 1; }
  const pad = (high - low) * 0.12;
  low -= pad; high += pad;
  context.font = "10px Segoe UI, sans-serif";
  context.strokeStyle = "#e9eff0";
  context.fillStyle = "#829398";
  context.lineWidth = 1;
  for (let tick = 0; tick <= 3; tick++) {
    const y = top + graphHeight * tick / 3;
    const value = high - (high - low) * tick / 3;
    context.beginPath(); context.moveTo(left, y); context.lineTo(width - right, y); context.stroke();
    context.textAlign = "right";
    context.fillText(value >= 1000 ? `${(value / 1000).toFixed(1)}k` : value.toFixed(value % 1 ? 1 : 0), left - 6, y + 3);
  }
  context.beginPath();
  series.forEach((point, index) => {
    const x = left + (series.length === 1 ? graphWidth / 2 : graphWidth * index / (series.length - 1));
    const y = top + graphHeight * (high - Number(point.value)) / (high - low);
    if (index === 0) context.moveTo(x, y); else context.lineTo(x, y);
  });
  context.strokeStyle = color; context.lineWidth = 2.2; context.lineJoin = "round"; context.stroke();
  context.lineTo(left + graphWidth, top + graphHeight); context.lineTo(left, top + graphHeight); context.closePath();
  context.fillStyle = `${color}14`; context.fill();
  series.forEach((point, index) => {
    const x = left + (series.length === 1 ? graphWidth / 2 : graphWidth * index / (series.length - 1));
    const y = top + graphHeight * (high - Number(point.value)) / (high - low);
    if (index === 0 || index === series.length - 1 || series.length < 20) {
      context.beginPath(); context.arc(x, y, 2.5, 0, Math.PI * 2); context.fillStyle = color; context.fill();
    }
  });
  context.textAlign = "left";
  context.fillText(series[0].date, left, height - 5);
  context.textAlign = "right";
  context.fillText(series[series.length - 1].date, width - right, height - 5);
}

function renderCharts(container, items) {
  if (!items.length) {
    container.innerHTML = '<div class="empty-state">No chartable metrics for this date range. Import an Apple Health export or choose another period.</div>';
    return;
  }
  container.innerHTML = items.map((item, index) => `
    <article class="chart-card">
      <div class="chart-title"><h3>${esc(item.label)}</h3><span>${esc(item.unit || item.aggregation)} · ${Number(item.count).toLocaleString()} records</span></div>
      <canvas class="chart-canvas" data-chart="${index}" aria-label="${esc(item.label)} trend chart"></canvas>
    </article>`).join("");
  container.querySelectorAll("canvas").forEach((canvas) => {
    const item = items[Number(canvas.dataset.chart)];
    canvas.chartSeries = item.series;
    canvas.chartColor = palette[Number(canvas.dataset.chart) % palette.length];
    drawChart(canvas, canvas.chartSeries, canvas.chartColor);
  });
}

function renderRoutes(routes) {
  const target = $("#home-routes");
  if (!routes.length) {
    target.innerHTML = '<div class="empty-state">Workout routes from Apple Health will appear here when the export includes GPS route data.</div>';
    return;
  }
  target.innerHTML = routes.map((route, index) => {
    const points = route.points || [];
    const lats = points.map((point) => point[0]), lons = points.map((point) => point[1]);
    const minLat = Math.min(...lats), maxLat = Math.max(...lats), minLon = Math.min(...lons), maxLon = Math.max(...lons);
    const coords = points.map((point) => {
      const x = 8 + ((point[1] - minLon) / ((maxLon - minLon) || 1)) * 184;
      const y = 8 + (1 - (point[0] - minLat) / ((maxLat - minLat) || 1)) * 104;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(" ");
    const dateLabel = route.started_at ? new Date(route.started_at).toLocaleDateString() : "Date not recorded";
    return `<article class="route-card"><h4>${esc(route.name)}</h4><p>${esc(dateLabel)} · ${points.length} route points</p>
      <svg class="route-map" viewBox="0 0 200 120" role="img" aria-label="Offline workout route map">
        <polyline points="${coords}" fill="none" stroke="${palette[index % palette.length]}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="${coords.split(" ")[0]?.split(",")[0] || 8}" cy="${coords.split(" ")[0]?.split(",")[1] || 8}" r="3" fill="#27a77e"/>
      </svg></article>`;
  }).join("");
}

function renderDashboard(data) {
  dashboard = data;
  const total = data.totals || {};
  const latest = total.latest ? new Date(total.latest).toLocaleDateString() : "No data yet";
  const span = total.first && total.latest
    ? `${new Date(total.first).toLocaleDateString()} — ${new Date(total.latest).toLocaleDateString()}` : "Import an export to get started";
  const cards = [
    ["Health records", Number(total.records || 0).toLocaleString(), "processed for this profile"],
    ["Imports", Number(data.imports.filter((item) => item.status === "completed" || item.status === "duplicate").length), "export files in history"],
    ["Metrics available", data.types.length, "Apple Health parameters"],
    ["Latest data", latest, "most recent measurement"]
  ];
  $("#home-stats").innerHTML = cards.map(([label, value, note]) =>
    `<article class="stat-card"><div class="stat-label">${esc(label)}</div><div class="stat-value ${String(value).length > 12 ? "small" : ""}">${esc(value)}</div><div class="stat-note">${esc(note)}</div></article>`
  ).join("");
  $("#hello").textContent = `Welcome back, ${activeProfile.name}`;
  renderCharts($("#home-charts"), data.charts || []);
  renderRoutes(data.routes || []);
  $("#welcome-copy").textContent = `Your health history covers ${span}. All records are stored privately for this profile on this device.`;
}

function renderHistory() {
  if (!dashboard) return;
  const rows = dashboard.imports;
  $("#history-table").innerHTML = rows.length ? `<table class="data-table"><thead><tr><th>FILE</th><th>UPLOADED</th><th>DATA PERIOD</th><th>RECORDS</th><th>STATUS</th></tr></thead><tbody>${rows.map((item) => {
    const state = item.status === "completed" ? "Processed" : item.status === "duplicate" ? "Duplicate" : item.status;
    const badge = item.status === "failed" ? "failed" : item.status === "processing" ? "processing" : "";
    const period = item.period_start ? `${new Date(item.period_start).toLocaleDateString()} — ${new Date(item.period_end).toLocaleDateString()}` : "—";
    return `<tr><td>${esc(item.filename)}</td><td>${esc(new Date(item.uploaded_at).toLocaleString())}</td><td>${esc(period)}</td><td>${Number(item.record_count).toLocaleString()}</td><td><span class="badge ${badge}">${esc(state)}</span></td></tr>`;
  }).join("")}</tbody></table>` : '<div class="empty-state">No exports have been processed for this profile yet.</div>';
  renderCharts($("#history-charts"), dashboard.charts || []);
}

function renderMetricChecks() {
  const available = metrics.filter((item) => Number(item.count) > 0);
  for (const id of ["metric-checks", "report-checks"]) {
    const target = $(`#${id}`);
    target.innerHTML = available.length ? available.map((item) =>
      `<label class="metric-option"><input type="checkbox" value="${esc(item.record_type)}"><span>${esc(item.record_type.replace(/^HK(?:Quantity|Category)TypeIdentifier|^HKWorkoutActivityType/, "").replace(/([a-z])([A-Z])/g, "$1 $2"))}</span><small>${Number(item.count).toLocaleString()}</small></label>`
    ).join("") : '<div class="empty-state">Import Apple Health data to choose available metrics.</div>';
    target.querySelectorAll("input").forEach((input) => input.addEventListener("change", () => updateMetricCount(id)));
  }
  updateMetricCount("metric-checks");
  updateMetricCount("report-checks");
}

function updateMetricCount(containerId) {
  const count = $(`#${containerId}`).querySelectorAll("input:checked").length;
  if (containerId === "metric-checks") $("#metric-count").textContent = `${count} metric${count === 1 ? "" : "s"} selected`;
}

function selectedTypes(containerId) {
  return Array.from($(`#${containerId}`).querySelectorAll("input:checked")).map((input) => input.value);
}

function fillSettings() {
  $("#settings-city").value = activeProfile?.city || "";
}

async function loadProfileData() {
  if (!activeProfile) return;
  const profileId = activeProfile.id;
  try {
    const [health, availableMetrics] = await Promise.all([
      window.pywebview.api.get_dashboard(),
      window.pywebview.api.get_metrics()
    ]);
    if (activeProfile?.id !== profileId) return;
    renderDashboard(health);
    metrics = availableMetrics;
    renderMetricChecks();
    if (currentTab === "history") renderHistory();
    if (currentTab === "settings") renderSettings();
  } catch (error) {
    message(error.message || "Unable to load this profile.", true);
    return;
  }
  window.pywebview.api.get_weather().then((weather) => {
    if (activeProfile?.id !== profileId) return;
    $("#weather-temp").textContent = weather.available ? `${Math.round(weather.temperature)}°` : "—";
    $("#weather-description").textContent = weather.available ? weather.condition : weather.message;
    $("#weather-foot").textContent = weather.available ? `${weather.location} · ${weather.humidity}% humidity` : "";
  }).catch((error) => {
    if (activeProfile?.id !== profileId) return;
    $("#weather-temp").textContent = "—";
    $("#weather-description").textContent = "Weather unavailable.";
    $("#weather-foot").textContent = "";
    console.error("Weather lookup failed:", error);
  });
}

async function refreshState() {
  const state = await window.pywebview.api.get_state();
  const select = $("#profile-switch");
  select.innerHTML = state.profiles.map((profile) => `<option value="${esc(profile.id)}">${esc(profile.name)}</option>`).join("");
  const active = state.profiles.find((item) => item.id === state.active_profile_id) || null;
  activeProfile = active;
  if (active) {
    select.value = active.id;
    select.disabled = false;
    $("#avatar").textContent = active.name.slice(0, 1).toUpperCase();
    $("#workspace").classList.remove("hidden");
    $("#welcome").classList.add("hidden");
    fillSettings();
    await loadProfileData();
  } else {
    select.disabled = true;
    $("#workspace").classList.add("hidden");
    $("#welcome").classList.remove("hidden");
    $("#avatar").textContent = "—";
  }
}

async function renderSettings() {
  const profiles = await window.pywebview.api.get_state();
  $("#profile-list").innerHTML = profiles.profiles.map((profile) =>
    `<div class="profile-row"><span>${esc(profile.name)} <span class="muted">· ${Number(profile.import_count)} imports</span></span>${profile.id === activeProfile.id ? '<span class="current">CURRENT</span>' : `<button class="text-button switch-profile" data-id="${esc(profile.id)}">Switch</button>`}</div>`
  ).join("");
  $$(".switch-profile").forEach((button) => button.addEventListener("click", async () => {
    try { await window.pywebview.api.select_profile(button.dataset.id); await refreshState(); }
    catch (error) { message(error.message || "Unable to switch profile.", true); }
  }));
  const audit = await window.pywebview.api.get_audit();
  $("#audit-table").innerHTML = audit.length ? `<table class="data-table"><thead><tr><th>WHEN</th><th>PROFILE</th><th>ACTIVITY</th><th>DETAILS</th></tr></thead><tbody>${audit.map((entry) =>
    `<tr><td>${esc(new Date(entry.occurred_at).toLocaleString())}</td><td>${esc(entry.profile_name || "Application")}</td><td>${esc(entry.action.replaceAll("_", " "))}</td><td>${esc(JSON.stringify(entry.details || {}))}</td></tr>`
  ).join("")}</tbody></table>` : '<div class="empty-state">No activity has been recorded yet.</div>';
}

async function runCustom(containerId, outputId, startId, endId) {
  const types = selectedTypes(containerId);
  if (!types.length) return message("Select at least one health metric.", true);
  try {
    const result = await window.pywebview.api.get_custom_data($(`#${startId}`).value, $(`#${endId}`).value, types);
    renderCharts($(outputId), result);
    if (containerId === "metric-checks") $("#custom-export").classList.toggle("hidden", !result.length);
  } catch (error) {
    message(error.message || "Unable to create the custom view.", true);
  }
}

async function exportPdf(startId, endId, containerId, outputId) {
  const types = selectedTypes(containerId);
  if (!types.length) return message("Select at least one metric for your PDF.", true);
  try {
    const path = await window.pywebview.api.export_pdf($(`#${startId}`).value, $(`#${endId}`).value, types);
    if (path) $(outputId).innerHTML = `<div class="notice">PDF report saved to <strong>${esc(path)}</strong></div>`;
  } catch (error) {
    message(error.message || "Unable to create the PDF report.", true);
  }
}

document.addEventListener("click", (event) => {
  const button = event.target.closest("[data-tab]");
  if (button) setTab(button.dataset.tab);
});
$("#profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await window.pywebview.api.create_profile($("#profile-name").value, $("#profile-city").value);
    await refreshState();
  } catch (error) { message(error.message || "Could not create profile.", true); }
});
$("#settings-profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await window.pywebview.api.create_profile($("#new-profile-name").value, "");
    $("#new-profile-name").value = "";
    await refreshState();
    setTab("settings");
  } catch (error) { message(error.message || "Could not create profile.", true); }
});
$("#profile-switch").addEventListener("change", async (event) => {
  if (!event.target.value) return;
  try { await window.pywebview.api.select_profile(event.target.value); await refreshState(); }
  catch (error) { message(error.message || "Could not switch profile.", true); }
});
$("#city-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try { await window.pywebview.api.update_city($("#settings-city").value); await loadProfileData(); message("Weather location saved."); }
  catch (error) { message(error.message || "Could not save city.", true); }
});
$("#upload-button").addEventListener("click", async () => {
  const button = $("#upload-button");
  button.disabled = true; button.textContent = "Processing export…";
  try {
    const result = await window.pywebview.api.select_and_import();
    if (result) {
      const text = result.status === "duplicate" ? "This export was already processed for this profile." :
        `Import complete: ${Number(result.records).toLocaleString()} records and ${Number(result.routes).toLocaleString()} routes added.`;
      $("#import-result").innerHTML = `<div class="notice">${esc(text)}</div>`;
      await loadProfileData();
    }
  } catch (error) { message(error.message || "The export could not be processed.", true); }
  finally { button.disabled = false; button.innerHTML = 'Choose Apple Health export <span>→</span>'; }
});
$("#run-custom").addEventListener("click", () => runCustom("metric-checks", "#custom-results", "custom-start", "custom-end"));
$("#custom-pdf").addEventListener("click", () => exportPdf("custom-start", "custom-end", "metric-checks", "#custom-export"));
$("#create-pdf").addEventListener("click", () => exportPdf("report-start", "report-end", "report-checks", "#report-message"));
$("#select-all").addEventListener("click", () => {
  const boxes = $$("#metric-checks input");
  const checked = boxes.some((box) => !box.checked);
  boxes.forEach((box) => { box.checked = checked; });
  updateMetricCount("metric-checks");
});
$("#report-select-all").addEventListener("click", () => {
  const boxes = $$("#report-checks input");
  const checked = boxes.some((box) => !box.checked);
  boxes.forEach((box) => { box.checked = checked; });
});
window.addEventListener("resize", () => {
  $$(".chart-canvas").forEach((canvas) => {
    if (canvas.chartSeries) drawChart(canvas, canvas.chartSeries, canvas.chartColor);
  });
});
window.addEventListener("pywebviewready", () => {
  setDefaultDates();
  refreshState().catch((error) => message(error.message || "The application could not start.", true));
});
