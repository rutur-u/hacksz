import {
  WEEKDAYS,
  escapeHtml,
  formatDate,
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
let eventMessage = "";
let openSignupsId = null;
const signupLists = new Map();

function canManage() {
  const user = session?.user;
  if (!user || !course) return false;
  return user.role === "superadmin"
    || (course.created_by_id != null && course.created_by_id === user.id);
}

function signupListHtml(meeting) {
  const entry = signupLists.get(meeting.id);
  if (!entry) return "";
  if (entry.loading) return `<p class="muted">${escapeHtml(t("js.admin.loading_signups"))}</p>`;
  if (entry.error) return `<p class="muted">${escapeHtml(entry.error)}</p>`;
  if (!entry.items.length) return `<p class="muted">${escapeHtml(t("js.admin.no_signups"))}</p>`;
  return `<ul class="signup-list">${entry.items.map((item) => `
    <li>
      <strong>${escapeHtml(item.full_name)}</strong>
      <span class="muted">${escapeHtml(item.email)}</span>
      <span class="muted">${escapeHtml(tf("js.admin.signup_time", { date: formatDate(item.created_at) }))}</span>
    </li>`).join("")}</ul>`;
}

function roleLabel(role) {
  return role === "member" ? t("js.my.member") : t("js.my.visitor");
}

function localDateString() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

function managerSignups(meeting) {
  if (!canManage()) return "";
  return `<div class="event-signups">
    <button class="btn btn-ghost btn-sm" type="button" data-event-signups="${meeting.id}">
      ${escapeHtml(t(openSignupsId === meeting.id ? "js.admin.close" : "js.admin.view_signups"))}
    </button>
    ${openSignupsId === meeting.id ? signupListHtml(meeting) : ""}
  </div>`;
}

function signupControl(meeting) {
  const past = Boolean(meeting.date) && meeting.date < localDateString();
  const count = Number(meeting.signup_count || 0);
  const countLabel = tf("js.detail.signups_count", { count });
  if (past) {
    return `<span class="pill">${escapeHtml(t("js.detail.event_past"))}</span>
      <span class="muted">${escapeHtml(countLabel)}</span>`;
  }
  if (!session?.user) {
    const next = encodeURIComponent(`/classes/${classId}`);
    return `<a class="btn btn-ghost btn-sm" href="/register?next=${next}#login">${escapeHtml(t("js.detail.signin_event"))}</a>
      <span class="muted">${escapeHtml(countLabel)}</span>`;
  }
  if (meeting.viewer_signed_up) {
    return `<button class="btn btn-ghost btn-sm" type="button" data-event-cancel="${meeting.id}">${escapeHtml(t("js.detail.cancel_signup"))}</button>
      <span class="muted">${escapeHtml(countLabel)}</span>`;
  }
  return `<button class="btn btn-primary btn-sm" type="button" data-event-signup="${meeting.id}">${escapeHtml(t("js.detail.signup"))}</button>
    <span class="muted">${escapeHtml(countLabel)}</span>`;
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
  const allMeetings = course.meetings || [];
  const meetings = allMeetings
    .filter((meeting) => !meeting.date)
    .sort((a, b) => a.weekday - b.weekday || a.start_time.localeCompare(b.start_time));
  const events = allMeetings
    .filter((meeting) => meeting.date)
    .sort((a, b) => a.date.localeCompare(b.date) || a.start_time.localeCompare(b.start_time));
  const gallery = (course.images || []).map((url) => `
    <figure class="class-gallery-item">
      <img src="${escapeHtml(url)}" alt="" loading="lazy" decoding="async">
    </figure>`).join("");
  mount.innerHTML = `
    <article class="class-detail-card">
      <header class="class-detail-header">
        <div>
          ${course.category ? `<p class="eyebrow">${escapeHtml(course.category)}</p>` : ""}
          <h1>${escapeHtml(course.title)}</h1>
          <p class="lead">${escapeHtml(tf("js.classes.led_by", { name: course.teacher_name }))}</p>
        </div>
        <span class="pill pill-${escapeHtml(course.status)}">${escapeHtml(formatStatus(course.status))}</span>
      </header>
      <div class="class-detail-body">
        <section aria-labelledby="about-class">
          <h2 id="about-class">${escapeHtml(t("js.detail.about"))}</h2>
          <p class="pre-line">${escapeHtml(course.description || t("js.detail.no_description"))}</p>
          ${gallery ? `<div class="class-gallery">${gallery}</div>` : ""}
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
              <li class="event-item">
                <div class="event-main">
                  <strong>${escapeHtml(WEEKDAYS[meeting.weekday])}</strong>
                  <span>${escapeHtml(formatTime(meeting.start_time))}–${escapeHtml(formatTime(meeting.end_time))}</span>
                  <span>${escapeHtml(meeting.room || t("common.room_tbd"))}</span>
                  ${meeting.audience === "members" ? `<span class="pill">${escapeHtml(t("common.members_only"))}</span>` : ""}
                  ${meeting.note ? `<p class="muted">${escapeHtml(meeting.note)}</p>` : ""}
                  ${managerSignups(meeting)}
                </div>
                <div class="event-actions">${signupControl(meeting)}</div>
              </li>`).join("")}
          </ul>` : state(t("js.detail.no_slots"), "empty")}
      </section>
      ${events.length ? `
        <section class="meeting-section event-section" aria-labelledby="event-title">
          <h2 id="event-title">${escapeHtml(t("js.detail.events"))}</h2>
          ${eventMessage ? state(eventMessage, "error") : ""}
          <ul class="schedule-list event-list">
            ${events.map((meeting) => `
              <li class="event-item">
                <div class="event-main">
                  <strong>${escapeHtml(formatDate(`${meeting.date}T12:00:00`))}</strong>
                  <span>${escapeHtml(WEEKDAYS[meeting.weekday])}, ${escapeHtml(formatTime(meeting.start_time))}–${escapeHtml(formatTime(meeting.end_time))}</span>
                  <span>${escapeHtml(meeting.room || t("common.room_tbd"))}</span>
                  ${meeting.audience === "members" ? `<span class="pill">${escapeHtml(t("common.members_only"))}</span>` : ""}
                  ${meeting.note ? `<p class="muted">${escapeHtml(meeting.note)}</p>` : ""}
                  ${managerSignups(meeting)}
                </div>
                <div class="event-actions">${signupControl(meeting)}</div>
              </li>`).join("")}
          </ul>
        </section>` : ""}
    </article>`;
  document.title = `${course.title} · smbuclubs`;
}

async function toggleSignup(button, meeting, signingUp) {
  setBusy(button, true, t("js.detail.saving"));
  eventMessage = "";
  try {
    const result = await request(
      `/api/classes/${classId}/meetings/${meeting.id}/signup`,
      { method: signingUp ? "POST" : "DELETE" },
    );
    meeting.viewer_signed_up = result.signed_up;
    meeting.signup_count = result.signup_count;
    signupLists.delete(meeting.id);
  } catch (error) {
    eventMessage = error.message;
  }
  render();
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

mount.addEventListener("click", async (event) => {
  const joinButton = event.target.closest("[data-join-class]");
  if (joinButton) {
    join(joinButton);
    return;
  }
  const leaveButton = event.target.closest("[data-leave-class]");
  if (leaveButton) {
    leave(leaveButton);
    return;
  }
  const signupsButton = event.target.closest("[data-event-signups]");
  if (signupsButton) {
    const meetingId = Number(signupsButton.dataset.eventSignups);
    if (openSignupsId === meetingId) {
      openSignupsId = null;
      render();
      return;
    }
    openSignupsId = meetingId;
    if (!signupLists.has(meetingId)) {
      signupLists.set(meetingId, { loading: true });
      render();
      try {
        const data = await request(`/api/classes/${classId}/meetings/${meetingId}/signups`);
        signupLists.set(meetingId, { items: data.items });
      } catch (error) {
        signupLists.set(meetingId, { error: error.message });
      }
    }
    render();
    return;
  }
  const signupButton = event.target.closest("[data-event-signup]");
  if (signupButton) {
    const meeting = course?.meetings.find((item) => item.id === Number(signupButton.dataset.eventSignup));
    if (meeting) toggleSignup(signupButton, meeting, true);
    return;
  }
  const cancelButton = event.target.closest("[data-event-cancel]");
  if (cancelButton) {
    const meeting = course?.meetings.find((item) => item.id === Number(cancelButton.dataset.eventCancel));
    if (meeting) toggleSignup(cancelButton, meeting, false);
  }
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
