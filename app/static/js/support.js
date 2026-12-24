import { ApiError, escapeHtml, request, t } from "./api.js";

const MAX_HISTORY = 6;
const history = [];

function linkify(text) {
  let html = escapeHtml(text);
  html = html.replace(
    /\b(https?:\/\/[^\s<]+)/g,
    '<a href="$1" target="_blank" rel="noopener noreferrer">$1</a>',
  );
  html = html.replace(
    /(^|[\s(])(\/(?:classes|news)\/\d+)/g,
    '$1<a href="$2">$2</a>',
  );
  return html.replace(/\n/g, "<br>");
}

function errorText(error) {
  if (error instanceof ApiError && error.status === 429) {
    return t("js.support.rate_limited");
  }
  if (error instanceof ApiError && (error.status === 502 || error.status === 503)) {
    return t("js.support.unavailable");
  }
  return t("js.support.error");
}

function buildWidget() {
  const root = document.createElement("section");
  root.className = "support-widget";
  root.setAttribute("data-support-widget", "");
  root.innerHTML = `
    <button class="support-toggle" type="button" aria-expanded="false"
            aria-controls="support-panel" aria-label="${escapeHtml(t("js.support.open"))}">
      <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" focusable="false">
        <path d="M4 3h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 4v-4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"
              fill="none" stroke="currentColor" stroke-width="1.8"
              stroke-linejoin="round"/>
      </svg>
    </button>
    <div class="support-panel" id="support-panel" hidden>
      <header class="support-head">
        <div>
          <strong>${escapeHtml(t("js.support.title"))}</strong>
          <p class="muted">${escapeHtml(t("js.support.subtitle"))}</p>
        </div>
        <button class="support-close" type="button"
                aria-label="${escapeHtml(t("js.support.close"))}">&times;</button>
      </header>
      <div class="support-log" role="log" aria-live="polite"></div>
      <form class="support-form">
        <label class="sr-only" for="support-input">${escapeHtml(t("js.support.placeholder"))}</label>
        <textarea id="support-input" class="support-input" rows="1" maxlength="1000"
                  placeholder="${escapeHtml(t("js.support.placeholder"))}"></textarea>
        <button class="btn btn-primary btn-sm" type="submit">
          ${escapeHtml(t("js.support.send"))}
        </button>
      </form>
      <p class="support-hint muted">${escapeHtml(t("js.support.hint"))}</p>
    </div>`;
  document.body.appendChild(root);
  return root;
}

const root = buildWidget();
const toggle = root.querySelector(".support-toggle");
const panel = root.querySelector(".support-panel");
const closeButton = root.querySelector(".support-close");
const log = root.querySelector(".support-log");
const form = root.querySelector(".support-form");
const input = root.querySelector("#support-input");
const submitButton = form.querySelector("button[type='submit']");
let greeted = false;
let pending = false;

function appendMessage(kind, text) {
  const bubble = document.createElement("div");
  bubble.className = `support-msg is-${kind}`;
  bubble.textContent = text;
  log.appendChild(bubble);
  log.scrollTop = log.scrollHeight;
  return bubble;
}

function openPanel() {
  panel.hidden = false;
  toggle.setAttribute("aria-expanded", "true");
  toggle.setAttribute("aria-label", t("js.support.close"));
  if (!greeted) {
    appendMessage("bot", t("js.support.intro"));
    greeted = true;
  }
  input.focus();
}

function closePanel() {
  panel.hidden = true;
  toggle.setAttribute("aria-expanded", "false");
  toggle.setAttribute("aria-label", t("js.support.open"));
  toggle.focus();
}

toggle.addEventListener("click", () => {
  if (panel.hidden) openPanel();
  else closePanel();
});

closeButton.addEventListener("click", closePanel);

document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !panel.hidden) closePanel();
});

async function ask(text) {
  const bubble = appendMessage("bot", t("js.support.thinking"));
  bubble.classList.add("is-pending");
  submitButton.disabled = true;
  const prior = history.slice(-MAX_HISTORY);
  try {
    const data = await request("/api/support/chat", {
      method: "POST",
      body: {
        message: text,
        history: prior,
        locale: (document.documentElement.lang || "en").slice(0, 2),
      },
    });
    bubble.classList.remove("is-pending");
    bubble.innerHTML = linkify(data.reply);
    history.push({ role: "user", content: text });
    history.push({ role: "assistant", content: data.reply });
  } catch (error) {
    bubble.classList.remove("is-pending");
    bubble.classList.add("is-error");
    bubble.textContent = errorText(error);
  } finally {
    submitButton.disabled = false;
    log.scrollTop = log.scrollHeight;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (pending) return;
  const text = input.value.trim();
  if (!text) return;
  appendMessage("user", text);
  input.value = "";
  input.style.height = "auto";
  pending = true;
  ask(text).finally(() => {
    pending = false;
  });
});

input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

input.addEventListener("input", () => {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
});
