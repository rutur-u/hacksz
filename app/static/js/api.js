export class ApiError extends Error {
  constructor(message, status, payload = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.payload = payload;
  }
}

const _i18nNode = document.querySelector("#i18n-data");
const _dictionary = _i18nNode ? JSON.parse(_i18nNode.textContent || "{}") : {};

export function t(key, fallback = "") {
  const text = _dictionary[key];
  return text === undefined ? fallback || key : text;
}

export function currentLocale() {
  return (document.documentElement.lang || "en").toLowerCase().slice(0, 2);
}

/** Return a locale-aware version of a dynamic item (club/news/etc).
 *
 * Replaces `title`, `description`, `body`, `excerpt`, `name` with their
 * locale-specific translations from `item.i18n`, falling back through
 * the default-locale translation and finally to the original value.
 * Mutates and returns the same object for convenience.
 */
export function localizeItem(item, locale = currentLocale()) {
  if (!item || typeof item !== "object") return item;
  const dict = item.i18n && typeof item.i18n === "object" ? item.i18n : null;
  const defaultLocale = "en";
  const fields = ["title", "description", "body", "excerpt", "name"];
  for (const field of fields) {
    const base = item[field];
    if (!base) continue;
    let translated = null;
    if (dict) {
      for (const candidateLocale of [locale, defaultLocale]) {
        try { translated = dict[candidateLocale]?.[field]; } catch { translated = null; }
        if (translated && String(translated).trim()) break;
      }
    }
    if (translated) item[field] = translated;
  }
  return item;
}

export function localizeList(items) {
  if (!Array.isArray(items)) return items;
  items.forEach((it) => localizeItem(it));
  return items;
}

export function tf(key, values = {}, fallback = "") {
  return t(key, fallback).replace(/\{(\w+)\}/g, (_, name) =>
    values[name] === undefined ? "" : String(values[name]));
}

export function formatStatus(status) {
  return t(`status.${status}`, status);
}

function detailMessage(payload, fallback) {
  if (typeof payload?.detail === "string") return payload.detail;
  if (Array.isArray(payload?.detail)) {
    return payload.detail.map((item) => item.msg || "Invalid value").join("; ");
  }
  return fallback;
}

export async function request(path, { method = "GET", body } = {}) {
  const options = {
    method,
    credentials: "same-origin",
    headers: { Accept: "application/json" },
  };
  if (body !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }

  const response = await fetch(path, options);
  let payload = null;
  if (response.status !== 204) {
    const text = await response.text();
    if (text) {
      try {
        payload = JSON.parse(text);
      } catch {
        payload = text;
      }
    }
  }
  if (!response.ok) {
    throw new ApiError(
      detailMessage(payload, `Request failed (${response.status})`),
      response.status,
      payload,
    );
  }
  return payload;
}

export async function upload(path, file, fieldName = "image") {
  const form = new FormData();
  form.append(fieldName, file);
  const response = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: { Accept: "application/json" },
    body: form,
  });
  let payload = null;
  const text = await response.text();
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }
  if (!response.ok) {
    throw new ApiError(
      detailMessage(payload, `Upload failed (${response.status})`),
      response.status,
      payload,
    );
  }
  return payload;
}

let mePromise = null;

export function getMe(force = false) {
  if (!mePromise || force) {
    mePromise = request("/api/auth/me").catch((error) => {
      if (error.status === 401) return null;
      mePromise = null;
      throw error;
    });
  }
  return mePromise;
}

export async function refreshMe() {
  const session = await getMe(true);
  window.dispatchEvent(new CustomEvent("auth:changed", { detail: session }));
  return session;
}

export function query(params) {
  const search = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== "" && value !== null && value !== undefined) {
      search.set(key, String(value));
    }
  });
  const result = search.toString();
  return result ? `?${result}` : "";
}

export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#039;",
  })[character]);
}

export function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("en", {
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(date);
}

export function formatTime(value) {
  return String(value ?? "").slice(0, 5);
}

export const WEEKDAYS = Array.from({ length: 7 }, (_, index) => t(`weekday.${index}`));

export function setBusy(button, busy, busyLabel = "Working…") {
  if (busy) {
    button.dataset.label = button.textContent;
    button.textContent = busyLabel;
  } else if (button.dataset.label) {
    button.textContent = button.dataset.label;
    delete button.dataset.label;
  }
  button.disabled = busy;
  button.setAttribute("aria-busy", String(busy));
}

export function state(message, kind = "loading") {
  return `<div class="state state-${kind}" role="${kind === "error" ? "alert" : "status"}">${escapeHtml(message)}</div>`;
}

// ---------------------------------------------------------------------------
// Styled modal confirm — replaces native window.confirm()
// ---------------------------------------------------------------------------

let _modalRoot = null;

function _ensureModalRoot() {
  if (_modalRoot && document.body.contains(_modalRoot)) return _modalRoot;
  _modalRoot = document.createElement("div");
  _modalRoot.id = "confirm-modal-root";
  document.body.appendChild(_modalRoot);
  return _modalRoot;
}

export function showConfirm({ title, message, confirmLabel, cancelLabel, danger = false } = {}) {
  return new Promise((resolve) => {
    const root = _ensureModalRoot();
    root.innerHTML = `
      <div class="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="modal-title" tabindex="-1">
        <div class="modal-card">
          <h3 id="modal-title" class="modal-title">${escapeHtml(title || t("js.modal.title"))}</h3>
          ${message ? `<p class="modal-message">${escapeHtml(message)}</p>` : ""}
          <div class="modal-actions">
            <button class="btn btn-ghost" data-modal-action="cancel" type="button">
              ${escapeHtml(cancelLabel || t("js.modal.cancel"))}
            </button>
            <button class="btn ${danger ? "btn-danger" : "btn-primary"}" data-modal-action="confirm" type="button">
              ${escapeHtml(confirmLabel || t("js.modal.confirm"))}
            </button>
          </div>
        </div>
      </div>`;
    const backdrop = root.firstElementChild;
    const close = (result) => {
      if (document.body.contains(root)) root.removeChild(backdrop);
      resolve(result);
    };
    backdrop.addEventListener("click", (event) => {
      const action = event.target.closest("[data-modal-action]")?.dataset.modalAction;
      if (action === "confirm") close(true);
      else if (action === "cancel") close(false);
      else if (event.target === backdrop) close(false);
    });
    const onKey = (event) => {
      if (event.key === "Escape") {
        close(false);
        document.removeEventListener("keydown", onKey);
      } else if (event.key === "Enter") {
        const confirmBtn = backdrop.querySelector('[data-modal-action="confirm"]');
        if (confirmBtn && document.activeElement !== backdrop.querySelector('[data-modal-action="cancel"]')) {
          event.preventDefault();
          close(true);
          document.removeEventListener("keydown", onKey);
        }
      }
    };
    document.addEventListener("keydown", onKey);
    backdrop.querySelector('[data-modal-action="cancel"]').focus();
  });
}

// ---------------------------------------------------------------------------
// Human-friendly relative timestamp ("5 minutes ago", "2 дня назад")
// ---------------------------------------------------------------------------

const _AGO_RU = {
  just_now: "только что",
  seconds_one: "секунду назад",
  seconds_few: "{n} секунды назад",
  seconds_many: "{n} секунд назад",
  minutes_one: "минуту назад",
  minutes_few: "{n} минуты назад",
  minutes_many: "{n} минут назад",
  hours_one: "час назад",
  hours_few: "{n} часа назад",
  hours_many: "{n} часов назад",
  days_one: "день назад",
  days_few: "{n} дня назад",
  days_many: "{n} дней назад",
  weeks_one: "неделю назад",
  weeks_few: "{n} недели назад",
  weeks_many: "{n} недель назад",
  months_one: "месяц назад",
  months_few: "{n} месяца назад",
  months_many: "{n} месяцев назад",
};

const _AGO_EN = {
  just_now: "just now",
  seconds_one: "a second ago",
  seconds_few: "{n} seconds ago",
  seconds_many: "{n} seconds ago",
  minutes_one: "a minute ago",
  minutes_few: "{n} minutes ago",
  minutes_many: "{n} minutes ago",
  hours_one: "an hour ago",
  hours_few: "{n} hours ago",
  hours_many: "{n} hours ago",
  days_one: "a day ago",
  days_few: "{n} days ago",
  days_many: "{n} days ago",
  weeks_one: "a week ago",
  weeks_few: "{n} weeks ago",
  weeks_many: "{n} weeks ago",
  months_one: "a month ago",
  months_few: "{n} months ago",
  months_many: "{n} months ago",
};

function _ruPlural(n, one, few, many) {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return one;
  if ([2, 3, 4].includes(mod10) && !(mod100 >= 12 && mod100 <= 14)) return few;
  return many;
}

export function timeAgo(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const locale = document.documentElement.lang || "ru";
  const dict = locale.startsWith("ru") ? _AGO_RU : _AGO_EN;
  const diffMs = (Date.now() - date.getTime()) / 1000;
  if (diffMs < 5) return dict.just_now;
  if (diffMs < 60) {
    const n = Math.floor(diffMs);
    const key = locale.startsWith("ru")
      ? _ruPlural(n, "seconds_one", "seconds_few", "seconds_many")
      : (n === 1 ? "seconds_one" : n < 60 ? "seconds_few" : "seconds_many");
    return dict[key].replace("{n}", String(n));
  }
  const minutes = Math.floor(diffMs / 60);
  if (minutes < 60) {
    const key = locale.startsWith("ru")
      ? _ruPlural(minutes, "minutes_one", "minutes_few", "minutes_many")
      : (minutes === 1 ? "minutes_one" : "minutes_few");
    return dict[key].replace("{n}", String(minutes));
  }
  const hours = Math.floor(minutes / 60);
  if (hours < 24) {
    const key = locale.startsWith("ru")
      ? _ruPlural(hours, "hours_one", "hours_few", "hours_many")
      : (hours === 1 ? "hours_one" : "hours_few");
    return dict[key].replace("{n}", String(hours));
  }
  const days = Math.floor(hours / 24);
  if (days < 7) {
    const key = locale.startsWith("ru")
      ? _ruPlural(days, "days_one", "days_few", "days_many")
      : (days === 1 ? "days_one" : "days_few");
    return dict[key].replace("{n}", String(days));
  }
  const weeks = Math.floor(days / 7);
  if (weeks < 5) {
    const key = locale.startsWith("ru")
      ? _ruPlural(weeks, "weeks_one", "weeks_few", "weeks_many")
      : (weeks === 1 ? "weeks_one" : "weeks_few");
    return dict[key].replace("{n}", String(weeks));
  }
  const months = Math.floor(days / 30);
  const key = locale.startsWith("ru")
    ? _ruPlural(months, "months_one", "months_few", "months_many")
    : (months === 1 ? "months_one" : "months_few");
  return dict[key].replace("{n}", String(months));
}
