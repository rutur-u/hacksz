import { WEEKDAYS, escapeHtml, formatDate, formatStatus, formatTime, getMe, localizeList, request, state, t } from "./api.js";

const mount = document.querySelector("#my-classes");
const toggle = document.querySelector("#view-toggle");
let view = "calendar"; // "calendar" | "list"
let cached = null;

// Weekday keys 0..6 per the database (Mon..Sun), matching WEEKDAYS in api.js.
const ORDER = [0, 1, 2, 3, 4, 5, 6];

function weekdayShort(weekday) {
  return (WEEKDAYS[weekday] ?? `Day ${weekday}`).slice(0, 3);
}
function weekdayLong(weekday) {
  return WEEKDAYS[weekday] ?? weekdayShort(weekday);
}

function emptyState() {
  return `
    <section class="empty-panel">
      <h2>${escapeHtml(t("js.my.empty_title"))}</h2>
      <p>${escapeHtml(t("js.my.empty_body"))}</p>
      <a class="btn btn-primary" href="/classes">${escapeHtml(t("js.my.browse"))}</a>
    </section>`;
}

function signInState() {
  return `
    <section class="empty-panel">
      <h2>${escapeHtml(t("js.my.signin_title"))}</h2>
      <p>${escapeHtml(t("js.my.signin_body"))}</p>
      <a class="btn btn-primary" href="/register?next=%2Fmy-classes#login">${escapeHtml(t("js.my.signin_cta"))}</a>
    </section>`;
}

function groupMeetingsByWeekday(classList) {
  const byDay = Object.fromEntries(ORDER.map((d) => [d, []]));
  for (const course of classList.items) {
    for (const meeting of course.meetings) {
      if (meeting.date) continue;
      (byDay[meeting.weekday] || []).push({ course, meeting });
    }
  }
  for (const day of ORDER) {
    byDay[day].sort((a, b) => a.meeting.start_time.localeCompare(b.meeting.start_time));
  }
  return byDay;
}

function calendarView(classList) {
  const byDay = groupMeetingsByWeekday(classList);
  const hasAny = classList.items.some((c) => c.meetings.some((m) => !m.date));
  if (!hasAny) {
    return `<section class="empty-panel"><h2>${escapeHtml(t("js.my.no_meetings"))}</h2><p>${escapeHtml(t("js.my.no_meetings_body"))}</p></section>`;
  }
  return `
    <div class="calendar-grid" role="grid" aria-label="${escapeHtml(t("js.my.calendar_view"))}">
      ${ORDER.map((day) => `
        <div class="calendar-col" role="column">
          <div class="calendar-col-head">${escapeHtml(weekdayShort(day))}</div>
          <div class="calendar-cells">
            ${byDay[day].map(({ course, meeting }) => `
              <article class="calendar-event" style="--class-tint: ${tintFor(course)}">
                <span class="calendar-time">${escapeHtml(formatTime(meeting.start_time))}</span>
                <strong class="calendar-title">${escapeHtml(course.title)}</strong>
                <span class="calendar-room">${escapeHtml(meeting.room || t("common.room_tbd"))}</span>
                ${meeting.audience === "members" ? `<span class="pill">${escapeHtml(t("common.members_only"))}</span>` : ""}
              </article>`).join("")}
          </div>
        </div>`).join("")}
    </div>`;
}

function listView(classList) {
  if (!classList.items.length) return emptyState();
  const html = classList.items.map((course) => {
    const sorted = [...course.meetings].sort(
      (a, b) => (a.date || "").localeCompare(b.date || "") || a.weekday - b.weekday || a.start_time.localeCompare(b.start_time));
    const meetings = sorted.length
      ? sorted.map((m) => `
        <li>
          <strong>${escapeHtml(m.date ? formatDate(`${m.date}T12:00:00`) : weekdayLong(m.weekday))}</strong>
          <span>${escapeHtml(formatTime(m.start_time))}–${escapeHtml(formatTime(m.end_time))}</span>
          ${m.room ? `<span>${escapeHtml(m.room)}</span>` : `<span class="muted">${escapeHtml(t("common.room_tbd"))}</span>`}
          ${m.audience === "members" ? `<span class="pill">${escapeHtml(t("common.members_only"))}</span>` : ""}
        </li>`).join("")
      : `<li class="muted">${escapeHtml(t("js.my.no_slots"))}</li>`;
    return `
      <article class="list-row">
        <div class="list-row-main">
          <div class="list-row-title">
            <h3><a href="/classes/${course.id}">${escapeHtml(course.title)}</a></h3>
            ${course.viewer_role ? `<span class="pill pill-${escapeHtml(course.viewer_role)}">${escapeHtml(course.viewer_role === "member" ? t("js.my.member") : t("js.my.visitor"))}</span>` : ""}
            <span class="pill pill-${escapeHtml(course.status)}">${escapeHtml(formatStatus(course.status))}</span>
          </div>
          <p class="muted">${escapeHtml(course.teacher_name)}</p>
          <ul class="schedule-list">${meetings}</ul>
        </div>
      </article>`;
  }).join("");
  return `<div class="admin-list">${html}</div>`;
}

// Deterministic colour tint per class id so cards are distinguishable.
function tintFor(course) {
  const palette = ["#a26283", "#6b4a63", "#4a6b5a", "#8a6b4a", "#5a4a6b", "#6b5a4a"];
  return palette[course.id % palette.length];
}

function render(classList) {
  cached = classList;
  toggle.hidden = !classList?.items?.length;
  mount.innerHTML = classList.items.length
    ? (view === "calendar" ? calendarView(classList) : listView(classList))
    : emptyState();
}

toggle?.addEventListener("click", () => {
  view = view === "calendar" ? "list" : "calendar";
  toggle.textContent = view === "calendar" ? t("js.my.list_view") : t("js.my.calendar_view");
  if (cached) render(cached);
});

window.addEventListener("auth:changed", () => load());

async function load() {
  mount.innerHTML = state(t("js.my.checking"));
  let session;
  try {
    session = await getMe();
  } catch {
    mount.innerHTML = signInState();
    return;
  }
  if (!session?.user) {
    mount.innerHTML = signInState();
    return;
  }
  try {
    const data = await request("/api/classes/mine");
    if (data.items) data.items = localizeList(data.items);
    render(data);
  } catch (error) {
    mount.innerHTML = state(error.message, "error");
  }
}

load();
