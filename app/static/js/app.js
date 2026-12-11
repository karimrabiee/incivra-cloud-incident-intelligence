// INCIVRA dashboard behaviour. No framework, no inline script (strict CSP).
// Data shown on the page is rendered by the server; this file only refreshes it,
// handles the forms, and never writes untrusted text through innerHTML.
"use strict";

const REFRESH_MS = 15000;
const ERROR_WORDS = {
  dns: "Host name not found", connect: "Connection refused", timeout: "Timed out",
  tls: "TLS certificate problem", blocked: "Blocked: not a public address",
  http_status: "Bad HTTP status", protocol: "Invalid response",
};

const $ = (sel, root = document) => root.querySelector(sel);

// ---------------------------------------------------------------- time ----
function ago(iso) {
  const seconds = Math.floor((Date.now() - Date.parse(iso)) / 1000);
  if (seconds < 5) return "just now";
  if (seconds < 60) return `${seconds} s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  return `${Math.floor(seconds / 86400)} d ago`;
}

function updateRelativeTimes() {
  document.querySelectorAll("time[data-relative]").forEach((el) => {
    el.textContent = ago(el.getAttribute("datetime"));
  });
}

// ----------------------------------------------------- connection banner ----
const banner = () => $("[data-connection-banner]");
let lastGoodRefresh = new Date();

function showBanner(message) {
  const el = banner();
  if (!el) return;
  el.textContent = message;
  el.hidden = false;
}
function hideBanner() {
  const el = banner();
  if (el) el.hidden = true;
}

// -------------------------------------------------------------- refresh ----
function rowStatuses(root) {
  const map = new Map();
  root.querySelectorAll(".monitors tbody tr").forEach((tr) => {
    const link = tr.querySelector(".monitor-link");
    if (link) map.set(link.getAttribute("href"), tr.className);
  });
  return map;
}

async function refresh() {
  const container = $("[data-refresh]");
  if (!container || document.hidden || document.querySelector("dialog[open]")) return;
  try {
    const response = await fetch(container.dataset.refresh, { headers: { Accept: "text/html" } });
    if (response.status === 401) { window.location.assign("/login"); return; }
    if (response.status === 404) { window.location.assign("/"); return; }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const html = await response.text();
    const fresh = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html").body.firstElementChild;
    const before = rowStatuses(container);
    container.replaceChildren(...fresh.childNodes);
    // Briefly mark rows whose status changed since the last refresh.
    container.querySelectorAll(".monitors tbody tr").forEach((tr) => {
      const href = tr.querySelector(".monitor-link")?.getAttribute("href");
      if (href && before.has(href) && before.get(href) !== tr.className) tr.classList.add("flash");
    });
    const h1 = $("h1.headline", container);
    if (h1) document.title = `${h1.textContent.trim()} | INCIVRA`;
    lastGoodRefresh = new Date();
    hideBanner();
    updateRelativeTimes();
  } catch {
    showBanner(
      `Can't reach the INCIVRA server. Showing data from ${lastGoodRefresh.toLocaleTimeString()}; retrying every 15 seconds.`,
    );
  }
}

// --------------------------------------------------------------- API ----
async function api(method, url, body) {
  const options = { method, headers: { Accept: "application/json" } };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    return { ok: false, status: 0, data: { detail: "Can't reach the server. Check that the API is running." } };
  }
  if (response.status === 401 && !url.startsWith("/api/auth/")) {
    window.location.assign("/login");
    return { ok: false, status: 401, data: { detail: "Signed out." } };
  }
  const data = response.status === 204 ? null : await response.json().catch(() => null);
  return { ok: response.ok, status: response.status, data };
}

function messageFrom(result) {
  const detail = result.data && result.data.detail;
  if (typeof detail === "string") return detail;
  if (result.status === 0) return "Can't reach the server.";
  return `The server returned an error (HTTP ${result.status}). Try again.`;
}

// ------------------------------------------------------- monitor form ----
const dialog = () => $("[data-monitor-dialog]");
const form = () => $("[data-monitor-form]");

function clearErrors() {
  form().querySelectorAll("[data-error-for]").forEach((el) => { el.textContent = ""; });
  form().querySelectorAll("[aria-invalid]").forEach((el) => el.removeAttribute("aria-invalid"));
  $("[data-form-error]", form()).textContent = "";
}

function openForm(monitor) {
  const f = form();
  f.reset();
  clearErrors();
  const editing = Boolean(monitor);
  f.elements.id.value = editing ? monitor.id : "";
  if (editing) {
    f.elements.name.value = monitor.name;
    f.elements.url.value = monitor.url;
    const select = f.elements.interval_seconds;
    const value = String(monitor.interval_seconds);
    if (![...select.options].some((o) => o.value === value)) {
      select.add(new Option(`${monitor.interval_seconds} seconds`, value));
    }
    select.value = value;
  }
  $("[data-form-title]", f).textContent = editing ? "Edit monitor" : "Add monitor";
  $("[data-submit-label]", f).textContent = editing ? "Save changes" : "Add monitor";
  dialog().showModal();
  f.elements.name.focus();
}

function showFieldErrors(detail) {
  let placed = false;
  for (const item of detail) {
    const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : null;
    const slot = field && form().querySelector(`[data-error-for="${field}"]`);
    const msg = String(item.msg || "Invalid value").replace(/^Value error, /, "");
    if (slot) {
      slot.textContent = msg.charAt(0).toUpperCase() + msg.slice(1) + ".";
      form().elements[field]?.setAttribute("aria-invalid", "true");
      placed = true;
    }
  }
  if (!placed) $("[data-form-error]", form()).textContent = "Some values are not valid.";
}

async function submitForm(event) {
  event.preventDefault();
  const f = form();
  clearErrors();
  const id = f.elements.id.value;
  const payload = {
    name: f.elements.name.value,
    url: f.elements.url.value.trim(),
    interval_seconds: Number(f.elements.interval_seconds.value),
  };
  const submit = $("[data-submit-label]", f);
  submit.setAttribute("aria-busy", "true");
  submit.disabled = true;
  const result = id
    ? await api("PATCH", `/api/monitors/${id}`, payload)
    : await api("POST", "/api/monitors", payload);
  submit.removeAttribute("aria-busy");
  submit.disabled = false;

  if (result.ok) {
    dialog().close();
    if (!id) { window.location.assign(`/monitors/${result.data.id}`); return; }
    refresh();
  } else if (result.status === 422 && Array.isArray(result.data?.detail)) {
    showFieldErrors(result.data.detail);
  } else {
    $("[data-form-error]", f).textContent = messageFrom(result);
  }
}

// ------------------------------------------------------- confirm dialog ----
function confirmDelete(name) {
  const d = $("[data-confirm-dialog]");
  $("[data-confirm-title]", d).textContent = `Delete ${name}?`;
  $("[data-confirm-text]", d).textContent =
    "Its check history and incidents are deleted too. This cannot be undone.";
  d.returnValue = "";
  d.showModal();
  return new Promise((resolve) => {
    d.addEventListener("close", () => resolve(d.returnValue === "confirm"), { once: true });
  });
}

// --------------------------------------------------------- older checks ----
function checkRow(c) {
  const tr = document.createElement("tr");
  const cell = (text, cls) => {
    const td = document.createElement("td");
    if (cls) td.className = cls;
    td.textContent = text;
    tr.append(td);
    return td;
  };
  const when = new Date(c.checked_at).toISOString().replace("T", " ").slice(0, 19);
  cell(when);
  const result = cell("");
  const span = document.createElement("span");
  span.className = `result result--${c.is_up ? "up" : "down"}`;
  span.textContent = c.is_up ? "Up" : "Down";
  result.append(span);
  cell(c.status_code ?? "–", "num");
  cell(c.response_time_ms != null ? `${c.response_time_ms.toLocaleString()} ms` : "–", "num");
  let detail = "";
  if (!c.is_up) {
    detail = (c.error_kind === "http_status" || c.error_kind === "tls") && c.error_detail
      ? c.error_detail : ERROR_WORDS[c.error_kind] || c.error_kind || "Failed";
  }
  cell(detail, "detail-cell");
  return tr;
}

async function loadOlder(button) {
  button.disabled = true;
  button.textContent = "Loading…";
  const params = new URLSearchParams({ limit: "50", before: button.dataset.before });
  const result = await api("GET", `/api/monitors/${button.dataset.monitorId}/checks?${params}`);
  if (!result.ok) {
    button.disabled = false;
    button.textContent = "Couldn't load. Try again";
    return;
  }
  const body = $("[data-checks-body]");
  result.data.items.forEach((c) => body.append(checkRow(c)));
  if (result.data.next_before) {
    button.dataset.before = result.data.next_before;
    button.disabled = false;
    button.textContent = "Show older checks";
  } else {
    button.parentElement.remove();
  }
}

// --------------------------------------------------------------- events ----
function currentMonitor() {
  const holder = $("[data-monitor]");
  return holder ? JSON.parse(holder.dataset.monitor) : null;
}

async function submitLogin(event) {
  event.preventDefault();
  const f = event.currentTarget;
  const error = $("[data-form-error]", f);
  error.textContent = "";
  const button = $("[data-submit-label]", f);
  button.disabled = true;
  const result = await api("POST", "/api/auth/login", {
    username: f.elements.username.value,
    password: f.elements.password.value,
  });
  button.disabled = false;
  if (result.ok) { window.location.assign("/"); return; }
  error.textContent = messageFrom(result);
  f.elements.password.value = "";
}

document.addEventListener("click", async (event) => {
  const target = event.target.closest("button, [data-open-monitor-form]");
  if (!target) return;

  if (target.matches("[data-logout]")) {
    await api("POST", "/api/auth/logout", {});
    window.location.assign("/login");
  } else if (target.matches("[data-open-monitor-form]")) openForm(null);
  else if (target.matches("[data-close-dialog]")) target.closest("dialog").close();
  else if (target.matches("[data-edit-monitor]")) openForm(currentMonitor());
  else if (target.matches("[data-load-older]")) loadOlder(target);
  else if (target.matches("[data-toggle-monitor]")) {
    const monitor = currentMonitor();
    target.disabled = true;
    const result = await api("PATCH", `/api/monitors/${monitor.id}`, {
      enabled: target.dataset.enabled === "true",
    });
    if (!result.ok) showBanner(messageFrom(result));
    await refresh();
  } else if (target.matches("[data-delete-monitor]")) {
    const monitor = currentMonitor();
    if (!(await confirmDelete(monitor.name))) return;
    const result = await api("DELETE", `/api/monitors/${monitor.id}`);
    if (result.ok) window.location.assign("/");
    else showBanner(messageFrom(result));
  }
});

document.addEventListener("DOMContentLoaded", () => {
  form()?.addEventListener("submit", submitForm);
  $("[data-login-form]")?.addEventListener("submit", submitLogin);
  updateRelativeTimes();
  setInterval(updateRelativeTimes, 10000);
  setInterval(refresh, REFRESH_MS);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
});
