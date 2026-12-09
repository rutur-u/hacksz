import {
  WEEKDAYS,
  escapeHtml,
  formatStatus,
  formatTime,
  getMe,
  localizeItem,
  refreshMe,
  request,
  setBusy,
  state,
  t,
  tf,
} from "./api.js";

const page = document.querySelector("[data-class-id]");
const mount = document.querySelector("#class-detail");
const classId = Number(page.dataset.classId);
let course = null;
let session = null;
let joinMessage = "";
let leaveMessage = "";

function roleLabel(role) {
  return role === "member" ? t("js.my.member") : t("js.my.visitor");
}

function joinArea() {
  const next = encodeURIComponent(`/classes/${classId}`);
  if (!session?.user) {
    return `<a class="btn btn-primary" href="/register?next=${next}#login">${escapeHtml(t("js.detail.signin_join"))}</a>`;
  }
  if (course.viewer_role) {
    return `
      <div class="membership-card">
        <p class="muted">${escapeHtml(t("js.detail.you_are_in"))}</p>
        <span class="pill pill-${escapeHtml(course.viewer_role)}">${escapeHtml(roleLabel(course.viewer_role))}</span>
        <p class="muted">${escapeHtml(course.viewer_role === "visitor" ? t("js.detail.visitor_note") : t("js.detail.member_note"))}</p>
        <button class="btn btn-ghost" type="button" data-leave-class>${escapeHtml(t("js.detail.leave"))}</button>
        ${leaveMessage ? state(leaveMessage, "error") : ""}
      </div>`;
  }
  if (course.status !== "published") {
    return state(t("js.detail.not_open"), "info");
  }
  return `
    ${joinMessage ? state(joinMessage, "error") : ""}
    <button class="btn btn-primary" type="button" data-join-class>${escapeHtml(t("js.detail.join"))}</button>
    <p class="muted join-note">${escapeHtml(t("js.detail.join_note"))}</p>`;
}

function render() {
  const meetings = [...course.meetings].sort((a, b) =>
    a.weekday - b.weekday || a.start_time.localeCompare(b.start_time));
  mount.innerHTML = `
    <article class="class-detail-card">
      <header class="class-detail-header">
        <div>
          <p class="eyebrow">${escapeHtml(course.code)}${course.category ? ` · ${escapeHtml(course.category)}` : ""}</p>
          <h1>${escapeHtml(course.title)}</h1>
          <p class="lead">${escapeHtml(tf("js.classes.led_by", { name: course.teacher_name }))}</p>
        </div>
        <span class="pill pill-${escapeHtml(course.status)}">${escapeHtml(formatStatus(course.status))}</span>
      </header>
      <div class="class-detail-body">
        <section aria-labelledby="about-class">
          <h2 id="about-class">${escapeHtml(t("js.detail.about"))}</h2>
          <p class="pre-line">${escapeHtml(course.description || t("js.detail.no_description"))}</p>
          <p class="muted">${escapeHtml(course.capacity ? tf("js.detail.capacity", { count: course.capacity }) : t("js.detail.no_capacity"))}</p>
        </section>
        <aside class="join-panel" aria-label="${escapeHtml(t("js.detail.take_part"))}">
          <h2>${escapeHtml(t("js.detail.take_part"))}</h2>
          ${joinArea()}
        </aside>
      </div>
      <section class="meeting-section" aria-labelledby="meeting-title">
        <h2 id="meeting-title">${escapeHtml(t("js.detail.weekly"))}</h2>
        ${meetings.length ? `
          <ul class="schedule-list">
            ${meetings.map((meeting) => `
              <li>
                <strong>${escapeHtml(WEEKDAYS[meeting.weekday])}</strong>
                <span>${escapeHtml(formatTime(meeting.start_time))}–${escapeHtml(formatTime(meeting.end_time))}</span>
                <span>${escapeHtml(meeting.room || t("common.room_tbd"))}</span>
                ${meeting.audience === "members" ? `<span class="pill">${escapeHtml(t("common.members_only"))}</span>` : ""}
                ${meeting.note ? `<p class="muted">${escapeHtml(meeting.note)}</p>` : ""}
              </li>`).join("")}
          </ul>` : state(t("js.detail.no_slots"), "empty")}
      </section>
    </article>`;
  document.title = `${course.title} · smbuclubs`;
}

async function join(button) {
  setBusy(button, true, t("js.detail.joining"));
  joinMessage = "";
  leaveMessage = "";
  try {
    const membership = await request(`/api/classes/${classId}/membership`, { method: "POST" });
    course.viewer_role = membership.role;
    await refreshMe();
  } catch (error) {
    joinMessage = error.message;
  }
  render();
}

async function leave(button) {
  if (!window.confirm(t("js.detail.confirm_leave"))) return;
  setBusy(button, true, t("js.detail.leaving"));
  leaveMessage = "";
  joinMessage = "";
  try {
    await request(`/api/classes/${classId}/membership`, { method: "DELETE" });
    course.viewer_role = null;
    await refreshMe();
  } catch (error) {
    leaveMessage = error.message;
  }
  render();
}

mount.addEventListener("click", (event) => {
  const joinButton = event.target.closest("[data-join-class]");
  if (joinButton) {
    join(joinButton);
    return;
  }
  const leaveButton = event.target.closest("[data-leave-class]");
  if (leaveButton) leave(leaveButton);
});

async function load() {
  mount.innerHTML = state(t("js.detail.loading"));
  const [courseResult, sessionResult] = await Promise.allSettled([
    request(`/api/classes/${classId}`),
    getMe(),
  ]);
  if (courseResult.status === "rejected") {
    mount.innerHTML = `${state(courseResult.reason.message, "error")}
      <a class="btn btn-ghost" href="/classes">${escapeHtml(t("js.detail.back"))}</a>`;
    return;
  }
  course = localizeItem(courseResult.value);
  session = sessionResult.status === "fulfilled" ? sessionResult.value : null;
  render();
}

window.addEventListener("auth:changed", (event) => {
  session = event.detail;
  if (course) render();
});

load();
