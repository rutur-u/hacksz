import {
  escapeHtml,
  formatDate,
  formatTime,
  getMe,
  refreshMe,
  request,
  setBusy,
  showConfirm,
  state,
  t,
  tf,
} from "./api.js";

const forms = document.querySelector("#auth-forms");
const account = document.querySelector("#account");
const accountDetails = document.querySelector("#account-details");
const myEvents = document.querySelector("#my-events");
const applicationPanel = document.querySelector("#admin-application");
const applicationHistory = document.querySelector("#application-history");
const feedback = document.querySelector("#auth-feedback");
const loginForm = document.querySelector("#login-form");
const registerForm = document.querySelector("#register-form");
const applicationForm = document.querySelector("#application-form");
const applicationNotice = document.querySelector("#application-notice");
const adminCta = document.querySelector("#admin-cta");

// ---------------------------------------------------------------------------
// Password show/hide toggle (every field with [data-password-toggle])
// ---------------------------------------------------------------------------

function initPasswordToggles() {
  document.querySelectorAll("[data-password-toggle]").forEach((btn) => {
    if (btn.dataset.initialized) return;
    btn.dataset.initialized = "1";
    btn.addEventListener("click", () => togglePassword(btn));
    btn.addEventListener("keydown", (e) => {
      if (e.key === " " || e.key === "Enter") {
        e.preventDefault();
        togglePassword(btn);
      }
    });
  });
}

function togglePassword(btn) {
  const field = btn.closest(".field-password");
  const input = field.querySelector('input[type="password"], input[type="text"]');
  if (!input) return;
  const isVisible = input.type === "text";
  input.type = isVisible ? "password" : "text";
  btn.setAttribute("aria-pressed", String(!isVisible));
  btn.setAttribute("aria-label", isVisible ? t("auth.show_password") : t("auth.hide_password"));
}

// ---------------------------------------------------------------------------
// Inline validation helpers
// ---------------------------------------------------------------------------

function showFieldError(input, message) {
  const field = input.closest(".field");
  field.classList.add("has-error");
  let helper = field.querySelector(".field-error");
  if (!helper) {
    helper = document.createElement("span");
    helper.className = "field-error";
    field.appendChild(helper);
  }
  helper.textContent = message;
  input.focus();
}

function clearFieldErrors(form) {
  form.querySelectorAll(".field.has-error").forEach((field) => {
    field.classList.remove("has-error");
    field.querySelectorAll(".field-error").forEach((el) => el.remove());
  });
}

function validateField(input) {
  // Defer to native HTML5 validation + required + minlength
  if (!input.checkValidity()) {
    showFieldError(input, input.validationMessage);
    return false;
  }
  return true;
}

// ---------------------------------------------------------------------------
// Feedback + account rendering
// ---------------------------------------------------------------------------

function optional(value) {
  return value.trim() || null;
}

function showFeedback(message, kind = "success") {
  feedback.innerHTML = message ? state(message, kind) : "";
}

function detailRow(label, value) {
  return `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value || t("js.auth.not_provided"))}</dd></div>`;
}

function renderAccount(session) {
  const { user } = session;
  const profile = session.student_profile;
  const admin = session.admin_profile;
  const rows = [
    detailRow(t("js.auth.name"), user.full_name),
    detailRow(t("js.auth.email"), user.email),
    ...(user.username ? [detailRow(t("auth.username"), user.username)] : []),
    detailRow(t("js.auth.role"), user.role),
    detailRow(t("js.auth.account_status"), user.status),
    detailRow(t("js.auth.member_since"), formatDate(user.created_at)),
  ];
  if (profile) {
    rows.push(
      detailRow(t("js.auth.student_number"), profile.student_number),
      detailRow(t("js.auth.faculty"), profile.faculty),
      detailRow(t("js.auth.study_year"), profile.study_year),
      detailRow(t("js.auth.phone"), profile.phone),
    );
  }
  if (admin) {
    rows.push(
      detailRow(t("js.auth.position"), admin.position),
      detailRow(t("js.auth.department"), admin.department),
    );
  }
  accountDetails.innerHTML = `<dl class="profile-grid">${rows.join("")}</dl>`;
}

function localDateString() {
  const now = new Date();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${now.getFullYear()}-${month}-${day}`;
}

async function loadMyEvents() {
  myEvents.innerHTML = state(t("js.my.checking"));
  try {
    const data = await request("/api/me/events");
    if (!data.items.length) {
      myEvents.innerHTML = `<p class="muted">${escapeHtml(t("auth.my_events_empty"))}</p>`;
      return;
    }
    const today = localDateString();
    myEvents.innerHTML = `<div class="admin-list">${data.items.map((event) => {
      const past = event.date < today;
      return `
        <article class="list-row">
          <div class="list-row-main">
            <div class="list-row-title">
              <h3><a href="/classes/${event.class_id}">${escapeHtml(event.class_title)}</a></h3>
              <span class="pill${past ? "" : " pill-published"}">${escapeHtml(t(past ? "auth.my_events_past" : "auth.my_events_upcoming"))}</span>
            </div>
            <p class="muted">${escapeHtml(event.date ? formatDate(`${event.date}T12:00:00`) : t(`weekday.${event.weekday}`))} · ${escapeHtml(formatTime(event.start_time))}–${escapeHtml(formatTime(event.end_time))}${event.room ? ` · ${escapeHtml(event.room)}` : ""}</p>
            ${event.note ? `<p class="muted">${escapeHtml(event.note)}</p>` : ""}
          </div>
        </article>`;
    }).join("")}</div>`;
  } catch (error) {
    myEvents.innerHTML = state(error.message, "error");
  }
}

function renderSession(session) {
  const user = session?.user ?? null;
  forms.hidden = Boolean(user);
  account.hidden = !user;
  applicationPanel.hidden = user?.role !== "student";
  adminCta.hidden = user?.role !== "student";
  if (user) {
    renderAccount(session);
    loadMyEvents();
    if (user.role === "student") loadApplicationState();
  } else {
    myEvents.innerHTML = "";
    applicationHistory.innerHTML = "";
    applicationNotice.hidden = true;
  }
}

// ---------------------------------------------------------------------------
// Applications
// ---------------------------------------------------------------------------

async function loadApplicationState() {
  applicationHistory.hidden = true;
  applicationHistory.innerHTML = "";
  applicationForm.hidden = false;
  applicationNotice.hidden = true;
  try {
    const data = await request("/api/admin-applications/me");
    if (data.total > 0) {
      applicationForm.hidden = true;
      applicationNotice.hidden = false;
      applicationNotice.textContent = t("js.auth.application_locked");
    }
  } catch (error) {
    applicationNotice.hidden = false;
    applicationNotice.textContent = error.message;
  }
}

async function signOut(button) {
  const ok = await showConfirm({
    title: t("js.modal.sign_out"),
    message: t("js.auth.confirm_logout"),
    confirmLabel: t("js.auth.yes"),
    cancelLabel: t("js.modal.cancel"),
  });
  if (!ok) return;
  setBusy(button, true, t("js.auth.signing_out"));
  try {
    await request("/api/auth/logout", { method: "POST" });
    await refreshMe();
    showFeedback(t("js.auth.signed_out"));
    window.location.href = "/register";
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
}

// ---------------------------------------------------------------------------
// Login — identifier (email OR username) + password
// ---------------------------------------------------------------------------

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearFieldErrors(loginForm);

  const identifier = loginForm.querySelector("#login-identifier");
  const password = loginForm.querySelector("#login-password");

  if (!validateField(identifier) || !validateField(password)) return;

  const button = loginForm.querySelector("button[type=submit]");
  setBusy(button, true, t("js.auth.signing_in"));
  showFeedback("");
  try {
    await request("/api/auth/login", {
      method: "POST",
      body: { identifier: identifier.value.trim(), password: password.value },
    });
    await refreshMe();
    showFeedback(t("js.auth.welcome"));
    const next = new URLSearchParams(window.location.search).get("next");
    if (next?.startsWith("/") && !next.startsWith("//")) {
      window.location.assign(next);
    } else {
      account.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

// ---------------------------------------------------------------------------
// Register — password match validation + username optional
// ---------------------------------------------------------------------------

registerForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearFieldErrors(registerForm);

  const username = registerForm.querySelector("#register-username");
  const email = registerForm.querySelector("#register-email");
  const password = registerForm.querySelector("#register-password");
  const confirm = registerForm.querySelector("#register-confirm");

  let ok = true;
  if (username.value.trim() && !username.checkValidity()) {
    showFieldError(username, username.validationMessage);
    ok = false;
  }
  if (!validateField(email)) ok = false;
  if (!validateField(password)) ok = false;

  if (password.value !== confirm.value) {
    showFieldError(confirm, t("auth.passwords_mismatch"));
    ok = false;
  } else {
    validateField(confirm);
  }

  if (!ok) return;

  const button = registerForm.querySelector("button[type=submit]");
  const data = new FormData(registerForm);
  const emailValue = data.get("email").trim();
  setBusy(button, true, t("js.auth.creating"));
  showFeedback("");
  try {
    await request("/api/auth/register", {
      method: "POST",
      body: {
        username: optional(data.get("username")),
        email: emailValue,
        password: data.get("password"),
        full_name: data.get("full_name").trim(),
        student_number: optional(data.get("student_number")),
        faculty: optional(data.get("faculty")),
        study_year: data.get("study_year") ? Number(data.get("study_year")) : null,
        phone: optional(data.get("phone")),
      },
    });
    registerForm.reset();
    document.querySelector("#login-identifier").value = emailValue;
    showFeedback(t("js.auth.ready"));
    window.location.hash = "login";
    document.querySelector("#login-password").focus();
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

// ---------------------------------------------------------------------------
// Applications form
// ---------------------------------------------------------------------------

applicationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = applicationForm.querySelector("button[type=submit]");
  const data = new FormData(applicationForm);
  setBusy(button, true, t("js.auth.submitting"));
  showFeedback("");
  try {
    await request("/api/admin-applications", {
      method: "POST",
      body: {
        requested_position: data.get("requested_position").trim(),
        department: optional(data.get("department")),
        motivation: data.get("motivation").trim(),
      },
    });
    applicationForm.reset();
    showFeedback(t("js.auth.app_submitted"));
    await loadApplicationState();
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

document.querySelector("#account-logout").addEventListener("click", (event) => {
  signOut(event.currentTarget);
});

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------

initPasswordToggles();

window.addEventListener("auth:changed", (event) => renderSession(event.detail));
getMe().then(renderSession).catch((error) => {
  forms.hidden = false;
  showFeedback(error.message, "error");
});
