import {
  escapeHtml,
  formatDate,
  getMe,
  refreshMe,
  request,
  setBusy,
  state,
  t,
} from "./api.js";

const forms = document.querySelector("#auth-forms");
const account = document.querySelector("#account");
const accountDetails = document.querySelector("#account-details");
const accountCta = document.querySelector("#account-cta");
const applicationPanel = document.querySelector("#admin-application");
const applicationStatus = document.querySelector("#application-status");
const feedback = document.querySelector("#auth-feedback");
const loginForm = document.querySelector("#login-form");
const registerForm = document.querySelector("#register-form");
const applicationForm = document.querySelector("#application-form");

function optional(value) {
  return value.trim() || null;
}

function showFeedback(message, kind = "success") {
  feedback.innerHTML = message ? state(message, kind) : "";
}

function detailRow(label, value) {
  return `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value || t("auth.not_provided"))}</dd></div>`;
}

function renderAccount(session) {
  const { user } = session;
  const profile = session.student_profile;
  const admin = session.admin_profile;
  const rows = [
    detailRow(t("auth.name"), user.full_name),
    detailRow(t("auth.email"), user.email),
    detailRow(t("auth.role"), t(`role.${user.role}`)),
    detailRow(t("auth.account_status"), t(`user_status.${user.status}`)),
    detailRow(t("auth.member_since"), formatDate(user.created_at)),
  ];
  if (profile) {
    rows.push(
      detailRow(t("auth.student_number"), profile.student_number),
      detailRow(t("auth.faculty"), profile.faculty),
      detailRow(t("auth.study_year"), profile.study_year),
      detailRow(t("auth.phone"), profile.phone),
    );
  }
  if (admin) {
    rows.push(
      detailRow(t("auth.position"), admin.position),
      detailRow(t("auth.department"), admin.department),
    );
  }
  accountDetails.innerHTML = `<dl class="profile-grid">${rows.join("")}</dl>`;
}

function renderSession(session) {
  const user = session?.user ?? null;
  forms.hidden = Boolean(user);
  account.hidden = !user;
  applicationPanel.hidden = user?.role !== "student";
  accountCta.hidden = user?.role !== "student";
  if (user) {
    renderAccount(session);
    if (user.role === "student") {
      applicationForm.hidden = false;
      applicationStatus.hidden = true;
      checkApplication();
    }
  } else {
    applicationStatus.hidden = true;
  }
}

async function checkApplication() {
  try {
    const data = await request("/api/admin-applications/me");
    const hasApplication = data.items.length > 0;
    applicationForm.hidden = hasApplication;
    applicationStatus.hidden = !hasApplication;
    accountCta.hidden = hasApplication;
  } catch (error) {
    showFeedback(error.message, "error");
  }
}

async function signOut(button) {
  setBusy(button, true, t("header.signing_out"));
  try {
    await request("/api/auth/logout", { method: "POST" });
    await refreshMe();
    showFeedback(t("auth.signed_out"));
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
}

loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = loginForm.querySelector("button[type=submit]");
  const data = new FormData(loginForm);
  setBusy(button, true, t("auth.signing_in"));
  showFeedback("");
  try {
    await request("/api/auth/login", {
      method: "POST",
      body: { email: data.get("email"), password: data.get("password") },
    });
    await refreshMe();
    showFeedback(t("auth.welcome_back"));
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

registerForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = registerForm.querySelector("button[type=submit]");
  const data = new FormData(registerForm);
  const email = data.get("email").trim();
  setBusy(button, true, t("auth.creating"));
  showFeedback("");
  try {
    await request("/api/auth/register", {
      method: "POST",
      body: {
        email,
        password: data.get("password"),
        full_name: data.get("full_name").trim(),
        student_number: optional(data.get("student_number")),
        faculty: optional(data.get("faculty")),
        study_year: data.get("study_year") ? Number(data.get("study_year")) : null,
        phone: optional(data.get("phone")),
      },
    });
    registerForm.reset();
    document.querySelector("#login-email").value = email;
    showFeedback(t("auth.account_ready"));
    window.location.hash = "login";
    document.querySelector("#login-password").focus();
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

applicationForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = applicationForm.querySelector("button[type=submit]");
  const data = new FormData(applicationForm);
  setBusy(button, true, t("application.submitting"));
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
    applicationForm.hidden = true;
    applicationStatus.hidden = false;
    accountCta.hidden = true;
    showFeedback(t("application.submitted"));
  } catch (error) {
    showFeedback(error.message, "error");
  } finally {
    setBusy(button, false);
  }
});

document.querySelector("#account-logout").addEventListener("click", (event) => {
  signOut(event.currentTarget);
});

window.addEventListener("auth:changed", (event) => renderSession(event.detail));
getMe().then(renderSession).catch((error) => {
  forms.hidden = false;
  showFeedback(error.message, "error");
});
