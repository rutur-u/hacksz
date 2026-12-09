import {
  WEEKDAYS,
  escapeHtml,
  formatTime,
  getMe,
  request,
  state,
  t,
} from "./api.js";

const mount = document.querySelector("#my-classes");

function meetingText(meeting) {
  return `${WEEKDAYS[meeting.weekday]} ${formatTime(meeting.start_time)}–${formatTime(meeting.end_time)}${meeting.room ? ` · ${meeting.room}` : ""}`;
}

function classCard(course) {
  return `
    <article class="catalogue-card">
      <div class="catalogue-card-head">
        <div>
          <p class="card-eyebrow">${escapeHtml(course.code)}</p>
          <h2><a href="/classes/${course.id}">${escapeHtml(course.title)}</a></h2>
        </div>
        <span class="pill pill-${escapeHtml(course.status)}">${t(`status.${course.status}`)}</span>
      </div>
      <ul class="meeting-summary">
        ${course.meetings.length
          ? course.meetings.map((meeting) => `<li>${escapeHtml(meetingText(meeting))}${meeting.audience === "members" ? ` · ${t("classes.members_only")}` : ""}</li>`).join("")
          : `<li>${t("classes.no_schedule")}</li>`}
      </ul>
      <div class="catalogue-card-foot">
        <a class="card-more" href="/classes/${course.id}">${t("classes.view")} <span aria-hidden="true">→</span></a>
      </div>
    </article>`;
}

function signedOut() {
  mount.innerHTML = `
    <section class="empty-panel">
      <h2>${t("my_classes.signed_out_title")}</h2>
      <p>${t("my_classes.signed_out_body")}</p>
      <a class="btn btn-primary" href="/register?next=%2Fmy-classes#login">${t("auth.sign_in")}</a>
    </section>`;
}

function render(session) {
  if (!session?.user) {
    signedOut();
    return;
  }
  load();
}

async function load() {
  mount.innerHTML = state(t("my_classes.loading"));
  try {
    const data = await request("/api/classes/mine");
    mount.innerHTML = data.items.length
      ? `<div class="catalogue-grid">${data.items.map(classCard).join("")}</div>`
      : `<section class="empty-panel">
          <h2>${t("my_classes.empty_title")}</h2>
          <p>${t("my_classes.empty_body")}</p>
          <a class="btn btn-primary" href="/classes">${t("my_classes.browse")}</a>
        </section>`;
  } catch (error) {
    mount.innerHTML = state(error.message, "error");
  }
}

window.addEventListener("auth:changed", (event) => render(event.detail));
getMe().then(render).catch((error) => {
  mount.innerHTML = state(error.message, "error");
});
