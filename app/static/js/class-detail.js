import {
  WEEKDAYS,
  escapeHtml,
  formatTime,
  getMe,
  request,
  setBusy,
  state,
  t,
} from "./api.js";

const page = document.querySelector("[data-class-id]");
const mount = document.querySelector("#class-detail");
const classId = Number(page.dataset.classId);
let course = null;
let session = null;
let membership = null;
let roleUnavailable = false;
let joinMessage = "";

function joinArea() {
  const next = encodeURIComponent(`/classes/${classId}`);
  if (!session?.user) {
    return `<a class="btn btn-primary" href="/register?next=${next}#login">${t("class_detail.sign_in")}</a>`;
  }
  if (membership) {
    return state(
      t("class_detail.joined", { role: t(`club_role.${membership.role}`) }),
      "success",
    );
  }
  if (roleUnavailable) {
    return state(t("class_detail.already_role"), "info");
  }
  if (course.status !== "published") {
    return state(t("class_detail.not_open"), "info");
  }
  return `
    ${joinMessage ? state(joinMessage, "error") : ""}
    <button class="btn btn-primary" type="button" data-join-class>${t("class_detail.join")}</button>
    <p class="muted join-note">${t("class_detail.join_note")}</p>`;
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
          <p class="lead">${t("classes.led_by", { name: escapeHtml(course.teacher_name) })}</p>
        </div>
        <span class="pill pill-${escapeHtml(course.status)}">${t(`status.${course.status}`)}</span>
      </header>
      <div class="class-detail-body">
        <section aria-labelledby="about-class">
          <h2 id="about-class">${t("class_detail.about")}</h2>
          <p class="pre-line">${escapeHtml(course.description || t("class_detail.no_description"))}</p>
          <p class="muted">${course.capacity ? t("class_detail.capacity", { count: course.capacity }) : t("class_detail.no_capacity")}</p>
        </section>
        <aside class="join-panel" aria-label="${t("class_detail.take_part")}">
          <h2>${t("class_detail.take_part")}</h2>
          ${joinArea()}
        </aside>
      </div>
      <section class="meeting-section" aria-labelledby="meeting-title">
        <h2 id="meeting-title">${t("class_detail.weekly")}</h2>
        ${meetings.length ? `
          <ul class="schedule-list">
            ${meetings.map((meeting) => `
              <li>
                <strong>${escapeHtml(WEEKDAYS[meeting.weekday])}</strong>
                <span>${escapeHtml(formatTime(meeting.start_time))}–${escapeHtml(formatTime(meeting.end_time))}</span>
                <span>${escapeHtml(meeting.room || t("class_detail.room_tba"))}</span>
                ${meeting.audience === "members" ? `<span class="pill">${t("classes.members_only")}</span>` : ""}
                ${meeting.note ? `<p class="muted">${escapeHtml(meeting.note)}</p>` : ""}
              </li>`).join("")}
          </ul>` : state(t("class_detail.no_meetings"), "empty")}
      </section>
    </article>`;
  document.title = `${course.title} · ${t("site.name")}`;
}

async function join(button) {
  setBusy(button, true, t("class_detail.joining"));
  joinMessage = "";
  try {
    membership = await request(`/api/classes/${classId}/membership`, { method: "POST" });
  } catch (error) {
    if (error.status === 409 && error.message.includes("already have a role")) {
      roleUnavailable = true;
    } else {
      joinMessage = error.message;
    }
  }
  render();
}

mount.addEventListener("click", (event) => {
  const button = event.target.closest("[data-join-class]");
  if (button) join(button);
});

async function load() {
  mount.innerHTML = state(t("class_detail.loading"));
  const [courseResult, sessionResult] = await Promise.allSettled([
    request(`/api/classes/${classId}`),
    getMe(),
  ]);
  if (courseResult.status === "rejected") {
    mount.innerHTML = `${state(courseResult.reason.message, "error")}
      <a class="btn btn-ghost" href="/classes">${t("class_detail.back")}</a>`;
    return;
  }
  course = courseResult.value;
  session = sessionResult.status === "fulfilled" ? sessionResult.value : null;
  render();
}

window.addEventListener("auth:changed", (event) => {
  session = event.detail;
  membership = null;
  roleUnavailable = false;
  if (course) render();
});

load();
