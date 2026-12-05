import { escapeHtml, localizeList, request, state, t, timeAgo } from "./api.js";

const mount = document.querySelector("#home-news");
const PLACEHOLDER_URL = "/static/images/news-placeholder.svg";

function clubNewsCard(post) {
  // Club news → click goes to club page (/classes/{id})
  const imageHtml = post.image_url
    ? `<img src="${escapeHtml(post.image_url)}" alt="" loading="lazy" decoding="async"
         onerror="this.onerror=null;this.src='${PLACEHOLDER_URL}'">`
    : `<img src="${PLACEHOLDER_URL}" alt="" loading="lazy" decoding="async">`;
  return `
    <a class="news-card news-card-club" href="/classes/${post.class_id}" tabindex="0"
       aria-label="${escapeHtml(post.title)}">
      <div class="news-card-cover">${imageHtml}</div>
      <div class="news-card-body">
        ${post.pinned ? `<span class="news-pinned">${t("js.news.pinned")}</span>` : ""}
        <h3>${escapeHtml(post.title)}</h3>
      </div>
    </a>`;
}

function siteNewsCard(post) {
  // Admin/site news → click goes to /news/{id} detail page
  const imageHtml = post.image_url
    ? `<img src="${escapeHtml(post.image_url)}" alt="" loading="lazy" decoding="async"
         onerror="this.onerror=null;this.src='${PLACEHOLDER_URL}'">`
    : `<img src="${PLACEHOLDER_URL}" alt="" loading="lazy" decoding="async">`;
  return `
    <a class="news-card news-card-site" href="/news/${post.id}" tabindex="0"
       aria-label="${escapeHtml(post.title)}">
      <div class="news-card-cover">${imageHtml}</div>
      <div class="news-card-body">
        ${post.pinned ? `<span class="news-pinned">${t("js.news.pinned")}</span>` : ""}
        <h3>${escapeHtml(post.title)}</h3>
      </div>
    </a>`;
}

function renderPost(post) {
  if (post.class_id) return clubNewsCard(post);
  return siteNewsCard(post);
}

async function loadNews() {
  mount.innerHTML = state(t("js.news.loading"));
  try {
    const data = await request("/api/news?limit=6");
    // Enforce at least 3 items on the home page. The API already sorts
    // pinned first by virtue of the `ORDER BY pinned DESC, published_at DESC`
    // clause in the backend. We simply ask for a larger window.
    localizeList(data.items);
    const visible = data.items.slice(0, Math.max(3, data.items.length));
    mount.innerHTML = visible.length
      ? visible.map(renderPost).join("")
      : state(t("js.news.empty"), "empty");
  } catch (error) {
    mount.innerHTML = `${state(error.message, "error")}
      <button class="btn btn-ghost btn-sm state-retry" type="button">${escapeHtml(t("common.try_again"))}</button>`;
    mount.querySelector("button").addEventListener("click", loadNews, { once: true });
  }
}

loadNews();
