"use strict";

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => Array.from(document.querySelectorAll(selector));
const palette = ["#129486", "#e89455", "#527ca1", "#9d68bd", "#d65f5f", "#628a58"];
let activeProfile = null;
let dashboard = null;
let metrics = [];
let currentTab = "home";
let newPicturePath = "";
let settingsPicturePath = "";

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
      <p class="chart-summary">${esc(describeMetric(item))}</p>
      <canvas class="chart-canvas" data-chart="${index}" aria-label="${esc(item.label)} trend chart"></canvas>
    </article>`).join("");
  container.querySelectorAll("canvas").forEach((canvas) => {
    const item = items[Number(canvas.dataset.chart)];
    canvas.chartSeries = item.series;
    canvas.chartColor = palette[Number(canvas.dataset.chart) % palette.length];
    drawChart(canvas, canvas.chartSeries, canvas.chartColor);
  });
}

function describeMetric(item) {
  const series = item.series || [];
  if (!series.length) return `No ${item.label || "health metric"} measurements were found for this period.`;
  const first = Number(series[0].value);
  const latest = Number(series[series.length - 1].value);
  const unit = item.unit || item.aggregation || "records";
  const dailyValue = item.aggregation === "average" ? "daily average" :
    item.aggregation === "count" ? "daily count" : "daily total";
  let summary = `${item.label} has ${Number(item.count).toLocaleString()} recorded sample${Number(item.count) === 1 ? "" : "s"} across ${series.length} day${series.length === 1 ? "" : "s"}; the latest ${dailyValue} was ${latest.toLocaleString(undefined, {maximumFractionDigits: 2})} ${unit} on ${series[series.length - 1].date}.`;
  if (series.length > 1) {
    const change = latest - first;
    if (first !== 0) {
      const percentage = Math.abs(change / first * 100);
      summary += ` That is ${percentage.toFixed(1)}% ${change > 0 ? "higher" : change < 0 ? "lower" : "unchanged"} than the first daily value in this period.`;
    } else if (change !== 0) {
      summary += ` The daily value changed by ${Math.abs(change).toLocaleString(undefined, {maximumFractionDigits: 2})} ${unit} from its first value in this period.`;
    } else {
      summary += " The first and latest daily values are the same.";
    }
  }
  return summary;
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

function profileDetails(prefix, picturePath = "", cityId = `${prefix}-city`) {
  const firstName = $(`#${prefix}-first-name`).value.trim();
  const lastName = $(`#${prefix}-last-name`).value.trim();
  return {
    first_name: firstName,
    last_name: lastName,
    age: $(`#${prefix}-age`).value || null,
    city: $(`#${cityId}`).value.trim(),
    country: $(`#${prefix}-country`).value.trim(),
    email: $(`#${prefix}-email`).value.trim(),
    picture_path: picturePath
  };
}

function showPicture(previewId, dataUrl) {
  const preview = $(`#${previewId}`);
  if (dataUrl) {
    preview.src = dataUrl;
    preview.classList.remove("hidden");
  } else {
    preview.removeAttribute("src");
    preview.classList.add("hidden");
  }
}

async function chooseProfilePicture(previewId, isSettings = false) {
  try {
    const picture = await window.pywebview.api.select_profile_picture();
    if (!picture) return;
    if (isSettings) settingsPicturePath = picture.path;
    else newPicturePath = picture.path;
    showPicture(previewId, picture.data_url);
  } catch (error) {
    message(error.message || "Could not read the selected profile picture.", true);
  }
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
    $("#avatar").textContent = active.first_name.slice(0, 1).toUpperCase();
    $("#workspace").classList.remove("hidden");
    $("#welcome").classList.add("hidden");
    fillSettings();
    const profileId = active.id;
    window.pywebview.api.get_profile_picture(profileId).then((picture) => {
      if (activeProfile?.id !== profileId) return;
      if (picture) $("#avatar").innerHTML = `<img src="${picture}" alt="">`;
    }).catch((error) => console.error("Profile picture could not be loaded:", error));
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
    `<div class="profile-row"><span>${esc(profile.name)} <span class="muted">· ${Number(profile.import_count)} imports</span></span><span class="profile-actions"><button class="text-button edit-profile" data-id="${esc(profile.id)}">Edit</button>${profile.id === activeProfile.id ? '<span class="current">CURRENT</span>' : `<button class="text-button switch-profile" data-id="${esc(profile.id)}">Switch</button>`}</span></div>`
  ).join("");
  $$(".switch-profile").forEach((button) => button.addEventListener("click", async () => {
    try { await window.pywebview.api.select_profile(button.dataset.id); await refreshState(); }
    catch (error) { message(error.message || "Unable to switch profile.", true); }
  }));
  $$(".edit-profile").forEach((button) => button.addEventListener("click", async () => {
    const profile = profiles.profiles.find((item) => item.id === button.dataset.id);
    if (!profile) return;
    $("#settings-edit-id").value = profile.id;
    $("#settings-first-name").value = profile.first_name || profile.name;
    $("#settings-last-name").value = profile.last_name || "";
    $("#settings-age").value = profile.age ?? "";
    $("#settings-profile-city").value = profile.city || "";
    $("#settings-country").value = profile.country || "";
    $("#settings-email").value = profile.email || "";
    settingsPicturePath = "";
    try {
      showPicture("settings-picture-preview", await window.pywebview.api.get_profile_picture(profile.id));
    } catch (error) {
      message(error.message || "Could not load the profile picture.", true);
    }
    $("#settings-profile-heading").textContent = `Edit ${profile.name}'s profile`;
    $("#settings-profile-submit").textContent = "Save profile";
    $("#settings-profile-cancel").classList.remove("hidden");
    $("#settings-profile-form").classList.remove("hidden");
    $("#settings-add-profile").classList.add("hidden");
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
    const details = profileDetails("profile", newPicturePath);
    await window.pywebview.api.create_profile(
      `${details.first_name} ${details.last_name}`.trim(),
      details.city,
      details
    );
    newPicturePath = "";
    $("#profile-form").reset();
    showPicture("profile-picture-preview", "");
    await refreshState();
  } catch (error) { message(error.message || "Could not create profile.", true); }
});
$("#settings-profile-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const details = profileDetails("settings", settingsPicturePath, "settings-profile-city");
    const profileId = $("#settings-edit-id").value;
    if (profileId) {
      await window.pywebview.api.update_profile(profileId, details);
    } else {
      await window.pywebview.api.create_profile(
        `${details.first_name} ${details.last_name}`.trim(),
        details.city,
        details
      );
    }
    resetSettingsProfileEditor();
    await refreshState();
    setTab("settings");
  } catch (error) { message(error.message || "Could not create profile.", true); }
});
function resetSettingsProfileEditor() {
  $("#settings-profile-form").reset();
  $("#settings-edit-id").value = "";
  $("#settings-profile-heading").textContent = "Add another user";
  $("#settings-profile-submit").textContent = "Add profile";
  $("#settings-profile-cancel").classList.add("hidden");
  $("#settings-profile-form").classList.add("hidden");
  $("#settings-add-profile").classList.remove("hidden");
  settingsPicturePath = "";
  showPicture("settings-picture-preview", "");
}
$("#settings-add-profile").addEventListener("click", () => {
  resetSettingsProfileEditor();
  $("#settings-profile-form").classList.remove("hidden");
  $("#settings-add-profile").classList.add("hidden");
});
$("#settings-profile-cancel").addEventListener("click", resetSettingsProfileEditor);
$("#profile-picture-choose").addEventListener("click", () =>
  chooseProfilePicture("profile-picture-preview")
);
$("#settings-picture-choose").addEventListener("click", () =>
  chooseProfilePicture("settings-picture-preview", true)
);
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
  const progress = $("#import-progress");
  const progressText = $("#import-progress-text");
  const startedAt = Date.now();
  const updateElapsed = () => {
    const elapsed = Math.floor((Date.now() - startedAt) / 1000);
    const minutes = String(Math.floor(elapsed / 60)).padStart(2, "0");
    const seconds = String(elapsed % 60).padStart(2, "0");
    progressText.textContent = `Processing export… Elapsed ${minutes}:${seconds}. Large exports may take a few minutes; please keep the app open.`;
  };
  button.disabled = true;
  button.textContent = "Processing export…";
  progress.classList.remove("hidden");
  progress.setAttribute("aria-busy", "true");
  updateElapsed();
  const timer = window.setInterval(updateElapsed, 1000);
  try {
    const result = await window.pywebview.api.select_and_import();
    if (result) {
      const text = result.status === "duplicate" ? "This export was already processed for this profile." :
        `Import complete: ${Number(result.records).toLocaleString()} new records added; ${Number(result.duplicates).toLocaleString()} overlapping records skipped to prevent duplicates; ${Number(result.routes).toLocaleString()} new routes added.`;
      $("#import-result").innerHTML = `<div class="notice">${esc(text)}</div>`;
      await loadProfileData();
    }
  } catch (error) { message(error.message || "The export could not be processed.", true); }
  finally {
    window.clearInterval(timer);
    progress.classList.add("hidden");
    progress.setAttribute("aria-busy", "false");
    button.disabled = false;
    button.innerHTML = 'Choose Apple Health export <span>→</span>';
  }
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
$("#launch-profile-open").addEventListener("click", async () => {
  const profileId = $("#launch-profile-select").value;
  if (!profileId) return message("Select a profile to continue.", true);
  try {
    await window.pywebview.api.select_profile(profileId);
    $("#profile-picker").classList.add("hidden");
    await refreshState();
  } catch (error) { message(error.message || "Could not open this profile.", true); }
});
$("#launch-create-profile").addEventListener("click", () => {
  $("#profile-picker").classList.add("hidden");
  $("#workspace").classList.add("hidden");
  $("#welcome").classList.remove("hidden");
  $("#profile-name").focus();
});
async function initializeApp() {
  const state = await window.pywebview.api.get_state();
  if (!state.profiles.length) {
    await refreshState();
    return;
  }
  const select = $("#launch-profile-select");
  select.innerHTML = state.profiles.map((profile) =>
    `<option value="${esc(profile.id)}">${esc(profile.name)}</option>`
  ).join("");
  const lastProfile = state.profiles.find((profile) => profile.id === state.active_profile_id);
  select.value = lastProfile ? lastProfile.id : state.profiles[0].id;
  $("#profile-picker").classList.remove("hidden");
}
window.addEventListener("pywebviewready", () => {
  setDefaultDates();
  initializeApp().catch((error) => message(error.message || "The application could not start.", true));
});
