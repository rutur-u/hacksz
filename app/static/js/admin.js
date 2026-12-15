import {
  WEEKDAYS,
  escapeHtml,
  formatDate,
  formatTime,
  getMe,
  localizeItem,
  localizeList,
  query,
  request,
  setBusy,
  showConfirm,
  state,
  t,
  tf,
  upload,
} from "./api.js";

const access = document.querySelector("#admin-access");
const workspace = document.querySelector("#admin-workspace");
const feedback = document.querySelector("#admin-feedback");
const classSelect = document.querySelector("#admin-class-select");
const classList = document.querySelector("#admin-class-list");
const classForm = document.querySelector("#class-form");
const ownerField = document.querySelector("#class-owner-field");
const ownerSelect = document.querySelector("#admin-class-owner");
const meetingForm = document.querySelector("#meeting-form");
const meetingList = document.querySelector("#meeting-list");
const membershipList = document.querySelector("#membership-list");
const newsForm = document.querySelector("#news-form");
const newsList = document.querySelector("#news-list");
const studentList = document.querySelector("#student-list");
const applicationList = document.querySelector("#admin-application-list");
const adminDirectory = document.querySelector("#admin-directory");
const myClassesList = document.querySelector("#my-classes-list");

const WEEKDAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

let currentUser = null;
let isSuperadmin = false;
let ownersLoaded = false;

async function loadOwners() {
  if (ownersLoaded) return;
  try {
    const data = await request("/api/admins?limit=100");
    ownerSelect.innerHTML = [
      `<option value="">${escapeHtml(t("js.admin.owner_none"))}</option>`,
      ...data.items.map(
        (admin) =>
          `<option value="${admin.id}">${escapeHtml(admin.full_name)} · ${escapeHtml(admin.role)}</option>`
      ),
    ].join("");
    ownersLoaded = true;
  } catch (error) {
    ownerSelect.innerHTML = `<option value="">${escapeHtml(error.message)}</option>`;
  }
}
let classes = [];
let newsItems = [];
let selectedClassId = null;
let membershipSequence = 0;

// Track weekday → time bindings for the schedule builder
let scheduleBindings = new Map(); // weekday (int) → time input element

function optional(value) {
  return value.trim() || null;
}

function roleLabel(role) {
  return role === "member" ? t("js.my.member") : t("js.my.visitor");
}

function showFeedback(message, kind = "success") {
  feedback.innerHTML = message ? state(message, kind) : "";
}

function selectedClass() {
  return classes.find((course) => course.id === selectedClassId) ?? null;
}

function showTab(name) {
  document.querySelectorAll("[data-tab]").forEach((button) => {
    const active = button.dataset.tab === name;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll("[data-panel]").forEach((panel) => {
    panel.hidden = panel.dataset.panel !== name;
  });
  if (name === "members") loadMemberships();
  if (name === "my-classes") loadMyClasses();
}

// ---------------------------------------------------------------------------
// Schedule builder: weekday checkboxes → time inputs + conflict warnings
// ---------------------------------------------------------------------------

function initScheduleBuilder() {
  const checkboxes = document.querySelectorAll("[data-weekday]");
  checkboxes.forEach((cb) => {
    cb.addEventListener("change", () => {
      renderScheduleTimeInputs();
      checkScheduleConflicts();
    });
  });
  // Live check on time input changes via delegation
  document.querySelector("#schedule-time-inputs").addEventListener("change", (event) => {
    if (event.target.matches('input[type="time"]')) checkScheduleConflicts();
  });
}

function renderScheduleTimeInputs(presetMeetings = []) {
  const container = document.querySelector("#schedule-time-inputs");
  container.innerHTML = "";
  scheduleBindings.clear();

  // Preset map from existing meetings (used when editing a class)
  const presetByDay = new Map();
  for (const m of presetMeetings) {
    if (m.start_time) presetByDay.set(m.weekday, m.start_time.slice(0, 5));
  }

  document.querySelectorAll("[data-weekday]").forEach((cb) => {
    if (!cb.checked) return;
    const dayEl = document.createElement("div");
    dayEl.className = "schedule-day-row";
    dayEl.dataset.day = cb.value;
    dayEl.innerHTML = `
      <span class="day-label">${WEEKDAY_ABBR[Number(cb.value)]}</span>
      <input type="time" class="schedule-time" data-time-input data-weekday="${cb.value}"
             ${presetByDay.get(Number(cb.value)) ? `value="${presetByDay.get(Number(cb.value))}"` : ""} required>
    `;
    container.appendChild(dayEl);
    scheduleBindings.set(Number(cb.value), dayEl.querySelector("[data-time-input]"));
  });
}

function getScheduleMeetings() {
  const meetings = [];
  scheduleBindings.forEach((input, weekday) => {
    if (!input.value) return;
    const [h, m] = input.value.split(":").map(Number);
    meetings.push({
      weekday,
      start_time: input.value,
      end_time: `${String(h).padStart(2, "0")}:${String((m + 50) % 60).padStart(2, "0")}`,
      room: null,
    });
  });
  return meetings;
}

async function checkScheduleConflicts(excludeClassId = null) {
  const warningEl = document.querySelector("#schedule-conflict-warning");
  warningEl.hidden = true;
  warningEl.textContent = "";
  const location = document.querySelector("#admin-class-location").value.trim();
  for (const meeting of getScheduleMeetings()) {
    try {
      const result = await request("/api/classes/conflicts", {
        method: "POST",
        body: {
          weekday: meeting.weekday,
          start_time: meeting.start_time,
          room: location || null,
          exclude_class_id: excludeClassId,
        },
      });
      if (result.has_conflict && result.conflicts.length) {
        const days = result.conflicts
          .map((c) => `${escapeHtml(c.class_title)} (${escapeHtml(WEEKDAY_ABBR[meeting.weekday])} ${escapeHtml(meeting.start_time)})`)
          .join(", ");
        warningEl.innerHTML = `${escapeHtml(t("admin.classes.schedule_conflict"))}: ${days}`;
        warningEl.hidden = false;
        return; // Show first conflict found
      }
    } catch {
      // Don't block form submit if conflict check fails
    }
  }
}

// ---------------------------------------------------------------------------
// Location suggestions (datalist)
// ---------------------------------------------------------------------------

async function fillLocationSuggestions() {
  const datalist = document.querySelector("#location-suggestions");
  if (!datalist.dataset.populated) {
    try {
      const data = await request("/api/classes?limit=100");
      const locations = new Set();
      for (const c of data.items) if (c.location) locations.add(c.location);
      datalist.innerHTML = [...locations]
        .sort()
        .map((loc) => `<option value="${escapeHtml(loc)}"></option>`)
        .join("");
      datalist.dataset.populated = "1";
    } catch {
      datalist.innerHTML = "";
    }
  }
}

// ---------------------------------------------------------------------------
// My Classes tab
// ---------------------------------------------------------------------------

async function loadMyClasses() {
  myClassesList.innerHTML = state(t("admin.my_classes.loading"));
  try {
    const data = await request("/api/classes/created-by-me");
    const classes = localizeList(data.items);
    if (!classes.length) {
      myClassesList.innerHTML = state(t("admin.my_classes.empty"), "empty");
      return;
    }
    myClassesList.innerHTML = classes.map((course) => {
      const creator = course.created_by_name
        ? `<span class="creator-pill">${escapeHtml(course.created_by_name)}</span>` : "";
      const capacity = course.capacity
        ? `${course.member_count}/${course.capacity}`
        : `${course.member_count}`;
      return `
      <article class="list-row" data-my-class="${course.id}">
        <div class="list-row-main">
          <div class="list-row-title">
            <h3>${escapeHtml(course.title)}</h3>
            <span class="pill pill-${escapeHtml(course.status)}">${escapeHtml(course.status)}</span>
            ${creator}
          </div>
          <p class="muted">${escapeHtml(course.code)} · ${escapeHtml(course.teacher_name)}${course.location ? ` · 📍 ${escapeHtml(course.location)}` : ""}</p>
          <p>${escapeHtml(course.description || "")}</p>
          <p class="muted">${course.meetings.length} ${escapeHtml(t("admin.classes.schedule_slots"))} · ${escapeHtml(capacity)} ${escapeHtml(t("admin.classes.members"))}</p>
        </div>
        <div class="row-actions">
          <a class="btn btn-ghost btn-sm" href="/classes/${course.id}">${escapeHtml(t("js.admin.view"))}</a>
        </div>
      </article>`;
    }).join("");
  } catch (error) {
    myClassesList.innerHTML = state(error.message, "error");
  }
}


function renderClassOptions() {
  const options = classes.map((course) =>
    `<option value="${course.id}">${escapeHtml(course.title)} (${escapeHtml(course.code)})</option>`).join("");
  classSelect.innerHTML = options || `<option value="">${escapeHtml(t("js.admin.no_classes"))}</option>`;
  classSelect.disabled = !classes.length;
  classSelect.value = selectedClassId ? String(selectedClassId) : "";

  const newsClass = newsForm.elements.class_id;
  const selected = newsClass.value;
  newsClass.innerHTML = `<option value="">${escapeHtml(t("js.admin.no_related_class"))}</option>${options}`;
  newsClass.value = selected;
}

function renderClasses() {
  classList.innerHTML = classes.length ? classes.map((course) => {
    const capacityInfo = course.capacity
      ? `<span class="capacity-counter${course.capacity && (course.member_count >= course.capacity) ? " is_full" : ""}">
          ${escapeHtml(String(course.member_count))}/${escapeHtml(String(course.capacity))} ${escapeHtml(t("admin.classes.spots"))}
        </span>`
      : `<span class="capacity-counter">${escapeHtml(String(course.member_count))} ${escapeHtml(t("admin.classes.members"))}</span>`;
    const creator = course.created_by_name
      ? `<span class="creator-pill">${escapeHtml(t("admin.classes.created_by"))} ${escapeHtml(course.created_by_name)}</span>`
      : "";
    // Mirrors the API rule: the creator or a superadmin may delete a class.
    const canDelete = isSuperadmin
      || (Boolean(course.created_by_id) && course.created_by_id === currentUser?.id);
    return `
    <article class="list-row${course.id === selectedClassId ? " is-selected" : ""}" data-class-row="${course.id}">
      <div class="list-row-main">
        <div class="list-row-title">
          <h3>${escapeHtml(course.title)}</h3>
          <span class="pill pill-${escapeHtml(course.status)}">${escapeHtml(course.status)}</span>
          ${creator}
        </div>
        <p class="muted">${escapeHtml(course.code)} · ${escapeHtml(course.teacher_name)}${course.category ? ` · ${escapeHtml(course.category)}` : ""}${course.location ? ` · 📍 ${escapeHtml(course.location)}` : ""}</p>
        <p>${escapeHtml(course.description || t("js.admin.no_description"))}</p>
        <p class="muted">${tf(course.meetings.length === 1 ? "js.admin.weekly_slots_one" : "js.admin.weekly_slots_many", { count: course.meetings.length })}${capacityInfo ? ` · ${capacityInfo}` : ""}${course.age_min || course.age_max ? ` · ${escapeHtml(t("admin.classes.age_range"))}: ${course.age_min ?? "?"}–${course.age_max ?? "?"}` : ""}</p>
      </div>
      <div class="row-actions">
        <button class="btn btn-ghost btn-sm" type="button" data-action="select" data-id="${course.id}">${escapeHtml(t("js.admin.select"))}</button>
        <a class="btn btn-ghost btn-sm" href="/classes/${course.id}">${escapeHtml(t("js.admin.view"))}</a>
        ${isSuperadmin ? `
          <button class="btn btn-ghost btn-sm" type="button" data-action="edit" data-id="${course.id}">${escapeHtml(t("js.admin.edit"))}</button>
          ${course.status !== "archived" ? `<button class="btn btn-danger btn-sm" type="button" data-action="archive" data-id="${course.id}">${escapeHtml(t("js.admin.archive"))}</button>` : ""}
        ` : ""}
        ${canDelete ? `<button class="btn btn-danger btn-sm" type="button" data-action="delete" data-id="${course.id}">${escapeHtml(t("js.admin.delete_class"))}</button>` : ""}
      </div>
    </article>`;
  }).join("") : state(t("js.admin.no_classes_yet"), "empty");
}

function renderMeetings() {
  const course = selectedClass();
  meetingForm.hidden = !course;
  if (!course) {
    meetingList.innerHTML = state(t("js.admin.select_class_for_meetings"), "empty");
    return;
  }
  const meetings = [...course.meetings].sort((a, b) =>
    a.weekday - b.weekday || a.start_time.localeCompare(b.start_time));
  meetingList.innerHTML = meetings.length ? meetings.map((meeting) => `
    <article class="list-row">
      <div class="list-row-main">
        <div class="list-row-title">
          <h3>${escapeHtml(WEEKDAYS[meeting.weekday])}, ${escapeHtml(formatTime(meeting.start_time))}–${escapeHtml(formatTime(meeting.end_time))}</h3>
          ${meeting.audience === "members" ? `<span class="pill">${escapeHtml(t("common.members_only"))}</span>` : ""}
        </div>
        <p>${escapeHtml(meeting.room || t("common.room_tbd"))}</p>
        ${meeting.note ? `<p class="muted">${escapeHtml(meeting.note)}</p>` : ""}
      </div>
      <div class="row-actions">
        <button class="btn btn-ghost btn-sm" type="button" data-meeting-action="edit" data-id="${meeting.id}">${escapeHtml(t("js.admin.edit"))}</button>
        <button class="btn btn-danger btn-sm" type="button" data-meeting-action="delete" data-id="${meeting.id}">${escapeHtml(t("js.admin.delete"))}</button>
      </div>
    </article>`).join("") : state(t("js.admin.no_meetings_yet"), "empty");
}

function renderNews() {
  newsList.innerHTML = newsItems.length ? newsItems.map((post) => {
    const course = classes.find((item) => item.id === post.class_id);
    const imageThumb = post.image_url
      ? `<img class="news-thumb" src="${escapeHtml(post.image_url)}" alt="" loading="lazy" decoding="async" width="80" height="60">`
      : "";
    return `
      <article class="list-row">
        <div class="list-row-main">
          ${imageThumb}
          <div class="list-row-title">
            <h3>${escapeHtml(post.title)}</h3>
            <span class="pill">${escapeHtml(post.audience === "members" ? t("common.members_only") : t("js.admin.public"))}</span>
          </div>
          ${post.excerpt ? `<p class="muted">${escapeHtml(post.excerpt)}</p>` : ""}
          <p class="pre-line">${escapeHtml(post.body)}</p>
          <p class="muted">${escapeHtml(formatDate(post.published_at))}${course ? ` · ${escapeHtml(course.title)}` : ""}${post.image_url ? ` · ${escapeHtml(t("js.admin.image_attached"))}` : ""}</p>
        </div>
        <div class="row-actions">
          <button class="btn btn-ghost btn-sm" type="button" data-news-action="edit" data-id="${post.id}">${escapeHtml(t("js.admin.edit"))}</button>
          <button class="btn btn-danger btn-sm" type="button" data-news-action="delete" data-id="${post.id}">${escapeHtml(t("js.admin.delete"))}</button>
        </div>
      </article>`;
  }).join("") : state(t("js.admin.no_news_yet"), "empty");
}

async function reloadClass(classId) {
  const updated = localizeItem(await request(`/api/classes/${classId}`));
  classes = classes.map((course) => course.id === classId ? updated : course);
  renderClasses();
  renderClassOptions();
  renderMeetings();
}

async function loadClasses() {
  classList.innerHTML = state(t("js.admin.loading_classes"));
  try {
    const data = await request("/api/classes?limit=100&scope=managed");
    classes = localizeList(data.items);
    if (!classes.some((course) => course.id === selectedClassId)) {
      selectedClassId = classes[0]?.id ?? null;
    }
    renderClasses();
    renderClassOptions();
    renderMeetings();
    renderNews();
  } catch (error) {
    classList.innerHTML = state(error.message, "error");
    meetingList.innerHTML = state(t("js.admin.meetings_need_catalogue"), "error");
  }
}

function openClassForm(course = null) {
  classForm.reset();
  classForm.hidden = false;
  classForm.elements.id.value = course?.id ?? "";
  const codeInput = classForm.elements.code;
  if (!course) {
    // Auto-fill next code from the highest existing club + 1 (backend may refill
    // on submit if there was a gap, but this gives the user a preview).
    const maxExistingCode = Math.max(
      0, ...classes.map((c) => parseInt(c.code, 10) || 0)
    );
    const preview = String(maxExistingCode + 1).padStart(4, "0");
    codeInput.value = preview;
    codeInput.disabled = true;
    codeInput.readOnly = true;
    codeInput.removeAttribute("required");
    // Keep the label visible as informational ("auto-assigned"); hint text below.
  } else {
    codeInput.value = course.code ?? "";
    codeInput.disabled = true;
    codeInput.readOnly = true;
  }
  document.querySelector("#class-code-field").hidden = Boolean(course);
  document.querySelector("#class-form-title").textContent = course ? t("js.admin.edit_class") : t("js.admin.create_class");

  ownerField.hidden = !isSuperadmin;
  if (isSuperadmin) {
    loadOwners().then(() => {
      ownerSelect.value = course?.created_by_id ? String(course.created_by_id) : "";
    });
  }

  // Reset weekday checkboxes + render empty schedule
  document.querySelectorAll("[data-weekday]").forEach((cb) => { cb.checked = false; });

  if (course) {
    ["title", "teacher_name", "teacher_contact", "category", "capacity",
     "location", "age_min", "age_max", "description", "status"].forEach((name) => {
      if (classForm.elements[name]) classForm.elements[name].value = course[name] ?? "";
    });
    // Pre-check weekdays that have meetings
    (course.meetings || []).forEach((m) => {
      const cb = document.querySelector(`[data-weekday][value="${m.weekday}"]`);
      if (cb) cb.checked = true;
    });
    renderScheduleTimeInputs(course.meetings || []);
  } else {
    renderScheduleTimeInputs([]);
  }
  classForm.scrollIntoView({ behavior: "smooth", block: "start" });
  classForm.elements.title.focus();
  fillLocationSuggestions();
  checkScheduleConflicts(course?.id ?? null);
}

classForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = classForm.querySelector("button[type=submit]");
  const data = new FormData(classForm);
  const id = data.get("id");

  // Frontend validation — required fields marked with *
  // NOTE: code is auto-assigned server-side; disabled inputs are excluded
  // from FormData, so we no longer validate it here.
  const errors = [];
  if (!data.get("title").trim()) errors.push(t("admin.field.title") + " — " + t("js.admin.required"));
  if (!data.get("teacher_name").trim()) errors.push(t("admin.classes.teacher") + " — " + t("js.admin.required"));
  if (!data.get("location").trim()) errors.push(t("admin.classes.location") + " — " + t("js.admin.required"));
  const meetings = getScheduleMeetings();
  if (!meetings.length) errors.push(t("admin.classes.schedule_required"));
  if (errors.length) {
    showFeedback(errors.join("<br>"), "error");
    return;
  }

  const body = {
    title: data.get("title").trim(),
    description: optional(data.get("description")),
    category: optional(data.get("category")),
    teacher_name: data.get("teacher_name").trim(),
    teacher_contact: optional(data.get("teacher_contact")),
    capacity: data.get("capacity") ? Number(data.get("capacity")) : null,
    location: optional(data.get("location")),
    age_min: data.get("age_min") ? Number(data.get("age_min")) : null,
    age_max: data.get("age_max") ? Number(data.get("age_max")) : null,
    status: data.get("status"),
    meetings,
  };
  if (isSuperadmin) {
    body.owner_id = data.get("owner_id") ? Number(data.get("owner_id")) : null;
  }
  // NOTE: code is intentionally NOT included — the backend auto-assigns it.

  setBusy(button, true, t("js.admin.saving"));
  showFeedback("");
  try {
    const saved = await request(id ? `/api/classes/${id}` : "/api/classes", {
      method: id ? "PATCH" : "POST",
      body,
    });
    selectedClassId = saved.id;
    classForm.hidden = true;
    await loadClasses();
    showFeedback(id ? t("js.admin.class_updated") : t("js.admin.class_created"));
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

// Re-check conflicts when location changes
document.querySelector("#admin-class-location")?.addEventListener("change", () => {
  const id = classForm.elements?.id?.value;
  checkScheduleConflicts(id ? Number(id) : null);
});

document.querySelector("#new-class").addEventListener("click", () => openClassForm());
document.querySelector("#cancel-class-edit").addEventListener("click", () => {
  classForm.hidden = true;
});

classList.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button) return;
  const id = Number(button.dataset.id);
  const course = classes.find((item) => item.id === id);
  if (button.dataset.action === "select") {
    selectedClassId = id;
    renderClasses();
    renderClassOptions();
    renderMeetings();
    showFeedback(tf("js.admin.class_selected", { title: course.title }));
  } else if (button.dataset.action === "edit" && isSuperadmin) {
    openClassForm(course);
  } else if (button.dataset.action === "archive" && isSuperadmin) {
    if (!(await showConfirm({
      title: t("js.admin.confirm_title_archive"),
      message: tf("js.admin.confirm_archive", { title: course.title }),
      confirmLabel: t("js.admin.archive"),
      cancelLabel: t("js.modal.cancel"),
      danger: true,
    }))) return;
    setBusy(button, true, t("js.admin.archiving"));
    try {
      await request(`/api/classes/${id}/archive`, { method: "POST" });
      await loadClasses();
      await loadMyClasses();
      showFeedback(t("js.admin.class_archived"));
    } catch (error) {
      showFeedback(error.message, "error");
    }
  } else if (button.dataset.action === "delete") {
    if (!(await showConfirm({
      title: t("js.admin.confirm_title_delete"),
      message: tf("js.admin.confirm_delete_class", { title: course.title }),
      confirmLabel: t("js.admin.delete_class"),
      cancelLabel: t("js.modal.cancel"),
      danger: true,
    }))) return;
    setBusy(button, true, t("js.admin.deleting"));
    try {
      await request(`/api/classes/${id}`, { method: "DELETE" });
      await loadClasses();
      await loadMyClasses();
      showFeedback(t("js.admin.class_deleted"));
    } catch (error) {
      showFeedback(error.message, "error");
    }
  }
});

classSelect.addEventListener("change", () => {
  selectedClassId = Number(classSelect.value) || null;
  renderClasses();
  renderMeetings();
  if (!document.querySelector('[data-panel="members"]').hidden) loadMemberships();
});

meetingForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const course = selectedClass();
  if (!course) return;
  const button = meetingForm.querySelector("button[type=submit]");
  const data = new FormData(meetingForm);
  const id = data.get("id");
  setBusy(button, true, t("js.admin.saving"));
  showFeedback("");
  try {
    await request(id ? `/api/classes/${course.id}/meetings/${id}` : `/api/classes/${course.id}/meetings`, {
      method: id ? "PATCH" : "POST",
      body: {
        weekday: Number(data.get("weekday")),
        start_time: data.get("start_time"),
        end_time: data.get("end_time"),
        room: optional(data.get("room")),
        note: optional(data.get("note")),
        audience: data.get("audience"),
      },
    });
    meetingForm.reset();
    meetingForm.elements.id.value = "";
    document.querySelector("#meeting-form-title").textContent = t("js.admin.add_meeting");
    await reloadClass(course.id);
    showFeedback(id ? t("js.admin.meeting_updated") : t("js.admin.meeting_added"));
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

meetingList.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-meeting-action]");
  if (!button) return;
  const course = selectedClass();
  const meeting = course?.meetings.find((item) => item.id === Number(button.dataset.id));
  if (!meeting) return;
  if (button.dataset.meetingAction === "edit") {
    meetingForm.elements.id.value = meeting.id;
    meetingForm.elements.weekday.value = meeting.weekday;
    meetingForm.elements.start_time.value = formatTime(meeting.start_time);
    meetingForm.elements.end_time.value = formatTime(meeting.end_time);
    meetingForm.elements.room.value = meeting.room ?? "";
    meetingForm.elements.note.value = meeting.note ?? "";
    meetingForm.elements.audience.value = meeting.audience;
    document.querySelector("#meeting-form-title").textContent = t("js.admin.edit_meeting");
    meetingForm.scrollIntoView({ behavior: "smooth", block: "start" });
  } else {
    const ok = await showConfirm({
      title: t("js.admin.confirm_title_delete"),
      message: t("js.admin.confirm_delete_meeting"),
      confirmLabel: t("js.admin.delete"),
      cancelLabel: t("js.modal.cancel"),
      danger: true,
    });
    if (ok) {
      setBusy(button, true, t("js.admin.deleting"));
      try {
        await request(`/api/classes/${course.id}/meetings/${meeting.id}`, { method: "DELETE" });
        await reloadClass(course.id);
        showFeedback(t("js.admin.meeting_deleted"));
      } catch (error) {
        showFeedback(error.message, "error");
      }
    }
  }
});

document.querySelector("#cancel-meeting-edit").addEventListener("click", () => {
  meetingForm.reset();
  meetingForm.elements.id.value = "";
  document.querySelector("#meeting-form-title").textContent = t("js.admin.add_meeting");
});

async function loadMemberships() {
  const course = selectedClass();
  const sequence = ++membershipSequence;
  if (!course) {
    membershipList.innerHTML = state(t("js.admin.select_class_for_members"), "empty");
    return;
  }
  membershipList.innerHTML = state(tf("js.admin.loading_members", { title: course.title }));
  try {
    const data = await request(`/api/classes/${course.id}/memberships`);
    if (sequence !== membershipSequence) return;
    membershipList.innerHTML = data.items.length ? data.items.map((membership) => `
      <article class="list-row" data-membership-row="${membership.user_id}">
        <div class="list-row-main">
          <div class="list-row-title">
            <h3>${escapeHtml(membership.user.full_name)}</h3>
            <span class="pill pill-${escapeHtml(membership.role)}">${escapeHtml(roleLabel(membership.role))}</span>
          </div>
          <p>${escapeHtml(membership.user.email)}</p>
          <p class="muted">${escapeHtml(tf("js.admin.joined", { date: formatDate(membership.created_at) }))}</p>
        </div>
        <div class="row-actions">
          <button class="btn btn-ghost btn-sm" type="button" data-membership-action="role" data-user-id="${membership.user_id}" data-role="${membership.role === "member" ? "visitor" : "member"}">
            ${escapeHtml(tf("js.admin.make_role", { role: roleLabel(membership.role === "member" ? "visitor" : "member") }))}
          </button>
          <button class="btn btn-danger btn-sm" type="button" data-membership-action="remove" data-user-id="${membership.user_id}">${escapeHtml(t("js.admin.remove"))}</button>
        </div>
      </article>`).join("") : state(t("js.admin.no_members_yet"), "empty");
  } catch (error) {
    membershipList.innerHTML = state(error.message, "error");
  }
}

membershipList.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-membership-action]");
  if (!button || !selectedClassId) return;
  const userId = Number(button.dataset.userId);
  const removing = button.dataset.membershipAction === "remove";
  if (removing && !(await showConfirm({
    title: t("js.admin.confirm_title_delete"),
    message: t("js.admin.confirm_remove_member"),
    confirmLabel: t("js.admin.remove"),
    cancelLabel: t("js.modal.cancel"),
    danger: true,
  }))) return;
  setBusy(button, true, removing ? t("js.admin.removing") : t("js.admin.saving"));
  try {
    await request(`/api/classes/${selectedClassId}/memberships/${userId}`, {
      method: removing ? "DELETE" : "PATCH",
      body: removing ? undefined : { role: button.dataset.role },
    });
    await loadMemberships();
    showFeedback(removing ? t("js.admin.membership_removed") : t("js.admin.membership_updated"));
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

async function loadNews() {
  newsList.innerHTML = state(t("js.admin.loading_news"));
  try {
    const data = await request("/api/news?limit=100");
    newsItems = localizeList(data.items);
    renderNews();
  } catch (error) {
    newsList.innerHTML = state(error.message, "error");
  }
}

const newsImageInput = newsForm.elements.image_url;
const newsImagePreview = document.querySelector("#news-image-preview");
const newsImageFile = document.querySelector("#news-image-file");
const newsImageUploadBtn = document.querySelector("#news-image-upload");
const newsImageStatus = document.querySelector("#news-image-status");

function updateImagePreview() {
  const url = newsImageInput.value.trim();
  newsImagePreview.innerHTML = url
    ? `<img src="${escapeHtml(url)}" alt="${escapeHtml(t("js.admin.preview"))}" loading="lazy" decoding="async" onerror="this.parentElement.innerHTML=''" width="160" height="100">`
    : "";
}
newsImageInput.addEventListener("input", updateImagePreview);

newsImageUploadBtn.addEventListener("click", () => newsImageFile.click());
newsImageFile.addEventListener("change", async () => {
  const file = newsImageFile.files?.[0];
  if (!file) return;
  setBusy(newsImageUploadBtn, true, t("js.admin.uploading"));
  newsImageStatus.textContent = tf("js.admin.uploading_file", { name: file.name });
  try {
    const result = await upload("/api/uploads", file);
    newsImageInput.value = result.image_url;
    updateImagePreview();
    newsImageStatus.textContent = tf("js.admin.uploaded_file", { name: file.name });
  } catch (error) {
    newsImageStatus.textContent = error.message;
  } finally {
    setBusy(newsImageUploadBtn, false);
    newsImageFile.value = "";
  }
});

newsForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const data = new FormData(newsForm);
  const id = data.get("id");
  if (data.get("audience") === "members" && !data.get("class_id")) {
    showFeedback(t("js.admin.choose_related_class"), "error");
    return;
  }
  const button = newsForm.querySelector("button[type=submit]");
  setBusy(button, true, t("js.admin.saving"));
  showFeedback("");
  try {
    await request(id ? `/api/news/${id}` : "/api/news", {
      method: id ? "PATCH" : "POST",
      body: {
        title: data.get("title").trim(),
        body: data.get("body").trim(),
        excerpt: optional(data.get("excerpt")),
        image_url: optional(data.get("image_url")),
        class_id: data.get("class_id") ? Number(data.get("class_id")) : null,
        audience: data.get("audience"),
      },
    });
    newsForm.reset();
    newsForm.elements.id.value = "";
    document.querySelector("#news-form-title").textContent = t("js.admin.create_news");
    updateImagePreview();
    await loadNews();
    showFeedback(id ? t("js.admin.news_updated") : t("js.admin.news_published"));
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

function resetNewsForm() {
  newsForm.reset();
  newsForm.elements.id.value = "";
  document.querySelector("#news-form-title").textContent = t("js.admin.create_news");
  updateImagePreview();
}

document.querySelector("#new-news").addEventListener("click", resetNewsForm);
document.querySelector("#cancel-news-edit").addEventListener("click", resetNewsForm);

newsList.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-news-action]");
  if (!button) return;
  const id = Number(button.dataset.id);
  const post = newsItems.find((item) => item.id === id);
  if (button.dataset.newsAction === "edit") {
    newsForm.elements.id.value = post.id;
    newsForm.elements.title.value = post.title;
    newsForm.elements.body.value = post.body;
    newsForm.elements.excerpt.value = post.excerpt ?? "";
    newsForm.elements.image_url.value = post.image_url ?? "";
    newsForm.elements.class_id.value = post.class_id ?? "";
    newsForm.elements.audience.value = post.audience;
    document.querySelector("#news-form-title").textContent = t("js.admin.edit_news");
    updateImagePreview();
    newsForm.scrollIntoView({ behavior: "smooth", block: "start" });
  } else {
    const ok = await showConfirm({
      title: t("js.admin.confirm_title_delete"),
      message: tf("js.admin.confirm_delete_news", { title: post.title }),
      confirmLabel: t("js.admin.delete"),
      cancelLabel: t("js.modal.cancel"),
      danger: true,
    });
    if (ok) {
      setBusy(button, true, t("js.admin.deleting"));
      try {
        await request(`/api/news/${id}`, { method: "DELETE" });
        await loadNews();
        showFeedback(t("js.admin.news_deleted"));
      } catch (error) {
        showFeedback(error.message, "error");
      }
    }
  }
});

async function loadStudents(button = null) {
  const q = document.querySelector("#student-query").value.trim();
  studentList.innerHTML = state(t("js.admin.loading_students"));
  if (button) setBusy(button, true, t("js.admin.searching"));
  try {
    const data = await request(`/api/students${query({ q, limit: 100 })}`);
    studentList.innerHTML = data.items.length ? data.items.map((student) => `
      <article class="list-row">
        <div class="list-row-main">
          <div class="list-row-title">
            <h3>${escapeHtml(student.full_name)}</h3>
            <span class="pill pill-${escapeHtml(student.status)}">${escapeHtml(student.status)}</span>
          </div>
          <p>${escapeHtml(student.email)}</p>
          <p class="muted">${escapeHtml(tf("js.admin.user_id", { id: student.id }))}${student.profile?.student_number ? ` · ${escapeHtml(student.profile.student_number)}` : ""}${student.profile?.faculty ? ` · ${escapeHtml(student.profile.faculty)}` : ""}${student.profile?.study_year ? ` · ${escapeHtml(tf("js.admin.year", { year: student.profile.study_year }))}` : ""}</p>
        </div>
        ${isSuperadmin ? `<button class="btn btn-ghost btn-sm" type="button" data-action="reset-password" data-id="${student.id}">${escapeHtml(t("js.admin.reset_password"))}</button>` : ""}
      </article>`).join("") : state(t("js.admin.no_students"), "empty");
  } catch (error) {
    studentList.innerHTML = state(error.message, "error");
  } finally {
    if (button) setBusy(button, false);
  }
}

document.querySelector("#student-search").addEventListener("submit", (event) => {
  event.preventDefault();
  loadStudents(event.submitter);
});

studentList.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-action='reset-password']");
  if (!button) return;
  if (!window.confirm(t("js.admin.reset_password_confirm"))) return;
  setBusy(button, true, t("js.admin.saving"));
  try {
    const data = await request(`/api/students/${button.dataset.id}/reset-password`, { method: "POST" });
    window.alert(tf("js.admin.reset_password_done", { password: data.password }));
  } catch (error) {
    window.alert(error.message);
  } finally {
    setBusy(button, false);
  }
});

async function loadApplications() {
  if (!isSuperadmin) return;
  applicationList.innerHTML = state(t("js.admin.loading_applications"));
  try {
    const status = document.querySelector("#application-status-filter").value;
    const data = await request(`/api/admin-applications${query({ status })}`);
    applicationList.innerHTML = data.items.length ? data.items.map((item) => `
      <article class="list-row" data-application-row="${item.id}">
        <div class="list-row-main">
          <div class="list-row-title">
            <h3>${escapeHtml(item.applicant.full_name)} · ${escapeHtml(item.requested_position)}</h3>
            <span class="pill pill-${escapeHtml(item.status)}">${escapeHtml(item.status)}</span>
          </div>
          <p>${escapeHtml(item.applicant.email)}${item.department ? ` · ${escapeHtml(item.department)}` : ""}</p>
          <p class="pre-line">${escapeHtml(item.motivation)}</p>
          <p class="muted">${escapeHtml(tf("js.admin.submitted", { date: formatDate(item.created_at) }))}</p>
          ${item.decision_note ? `<p><strong>${escapeHtml(t("js.admin.decision_note"))}</strong> ${escapeHtml(item.decision_note)}</p>` : ""}
          ${item.status === "pending" ? `
            <div class="decision-controls">
              <label>${escapeHtml(t("js.admin.decision_note"))} <span class="optional">${escapeHtml(t("js.admin.optional"))}</span>
                <input data-decision-note maxlength="500" placeholder="${escapeHtml(t("js.admin.decision_note_placeholder"))}">
              </label>
              <div class="row-actions">
                <button class="btn btn-primary btn-sm" type="button" data-application-action="approve" data-id="${item.id}">${escapeHtml(t("js.admin.approve"))}</button>
                <button class="btn btn-danger btn-sm" type="button" data-application-action="reject" data-id="${item.id}">${escapeHtml(t("js.admin.reject"))}</button>
              </div>
            </div>` : ""}
        </div>
      </article>`).join("") : state(t("js.admin.no_applications"), "empty");
  } catch (error) {
    applicationList.innerHTML = state(error.message, "error");
  }
}

document.querySelector("#application-status-filter").addEventListener("change", loadApplications);

applicationList.addEventListener("click", async (event) => {
  const button = event.target.closest("button[data-application-action]");
  if (!button || !isSuperadmin) return;
  const action = button.dataset.applicationAction;
  const row = button.closest("[data-application-row]");
  const note = row.querySelector("[data-decision-note]")?.value.trim() || null;
  setBusy(button, true, t("js.admin.saving"));
  try {
    await request(`/api/admin-applications/${button.dataset.id}/${action}`, {
      method: "POST",
      body: { note },
    });
    await Promise.all([loadApplications(), loadAdmins(), loadStudents()]);
    showFeedback(t(action === "approve" ? "js.admin.application_approved" : "js.admin.application_rejected"));
  } catch (error) {
    showFeedback(error.message, "error");
  }
});

async function loadAdmins() {
  if (!isSuperadmin) return;
  adminDirectory.innerHTML = state(t("js.admin.loading_admins"));
  try {
    const data = await request("/api/admins?limit=100");
    adminDirectory.innerHTML = data.items.length ? data.items.map((admin) => `
      <article class="list-row">
        <div class="list-row-main">
          <div class="list-row-title">
            <h3>${escapeHtml(admin.full_name)}</h3>
            <span class="pill">${escapeHtml(admin.role)}</span>
          </div>
          <p>${escapeHtml(admin.email)}</p>
          <p class="muted">${escapeHtml(admin.profile?.position || t("js.admin.administrator"))}${admin.profile?.department ? ` · ${escapeHtml(admin.profile.department)}` : ""}</p>
        </div>
      </article>`).join("") : state(t("js.admin.no_admins"), "empty");
  } catch (error) {
    adminDirectory.innerHTML = state(error.message, "error");
  }
}

document.querySelector("#grant-admin-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!isSuperadmin) return;
  const form = event.currentTarget;
  const data = new FormData(form);
  const button = form.querySelector("button[type=submit]");
  setBusy(button, true, t("js.admin.granting"));
  try {
    await request("/api/admins/grant", {
      method: "POST",
      body: {
        user_id: Number(data.get("user_id")),
        position: data.get("position").trim(),
        department: optional(data.get("department")),
      },
    });
    form.reset();
    await Promise.all([loadAdmins(), loadStudents()]);
    showFeedback(t("js.admin.admin_granted"));
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

document.querySelectorAll("[data-tab]").forEach((button) => {
  button.addEventListener("click", () => showTab(button.dataset.tab));
});

async function initialise() {
  let session;
  try {
    session = await getMe();
  } catch (error) {
    access.innerHTML = state(error.message, "error");
    return;
  }
  currentUser = session?.user ?? null;
  if (!currentUser) {
    access.innerHTML = `
      <section class="empty-panel">
        <h2>${escapeHtml(t("js.admin.signin_title"))}</h2>
        <p>${escapeHtml(t("js.admin.signin_body"))}</p>
        <a class="btn btn-primary" href="/register?next=%2Fadmin#login">${escapeHtml(t("js.admin.sign_in"))}</a>
      </section>`;
    return;
  }
  if (currentUser.role !== "admin" && currentUser.role !== "superadmin") {
    access.innerHTML = `
      <section class="empty-panel">
        <h2>${escapeHtml(t("js.admin.admin_required_title"))}</h2>
        <p>${escapeHtml(t("js.admin.admin_required_body"))}</p>
        <a class="btn btn-primary" href="/register#account">${escapeHtml(t("js.admin.open_account"))}</a>
      </section>`;
    return;
  }

  isSuperadmin = currentUser.role === "superadmin";
  access.innerHTML = "";
  workspace.hidden = false;
  document.querySelector("#admin-identity").textContent = `${currentUser.full_name} · ${currentUser.role}`;
  document.querySelectorAll(".tabs [data-superadmin], #new-class").forEach((element) => {
    element.hidden = !isSuperadmin;
  });
  document.querySelector("#class-create-note").hidden = isSuperadmin;

  // Schedule builder + new class form infrastructure
  initScheduleBuilder();
  renderScheduleTimeInputs([]);
  fillLocationSuggestions();
  document.querySelector("#refresh-my-classes")?.addEventListener("click", loadMyClasses);

  // Read ?tab=news from URL (used by the "Publish news" header button)
  const requestedTab = new URLSearchParams(window.location.search).get("tab");
  const validTabs = ["classes", "my-classes", "meetings", "members", "news", "analytics", "students", "applications", "admins"];
  showTab(validTabs.includes(requestedTab) ? requestedTab : "classes");

  await Promise.all([
    loadClasses(),
    loadNews(),
    loadStudents(),
    loadApplications(),
    loadAdmins(),
  ]);
}

const analyticsForm = document.querySelector("#analytics-form");
analyticsForm?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.querySelector("#goatcounter-code");
  const button = analyticsForm.querySelector("button[type=submit]");
  setBusy(button, true, t("js.admin.saving"));
  try {
    const saved = await request("/api/admin/settings", {
      method: "PUT",
      body: { goatcounter_code: input.value.trim() },
    });
    showFeedback(saved.goatcounter_code
      ? t("js.admin.analytics_saved")
      : t("js.admin.analytics_cleared"));
    window.location.reload();
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

initialise();
