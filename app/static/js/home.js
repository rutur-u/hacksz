import { escapeHtml, request, state, t } from "./api.js";

const mount = document.querySelector("#home-news");
const dateLocale = document.documentElement.lang || "en";

function newsArticle(post) {
  const date = new Date(post.published_at);
  const validDate = !Number.isNaN(date.getTime());
  const day = validDate ? new Intl.DateTimeFormat(dateLocale, { day: "2-digit" }).format(date) : "—";
  const month = validDate ? new Intl.DateTimeFormat(dateLocale, { month: "short" }).format(date) : t("js.news.club");
  const tag = post.audience === "members"
    ? t("js.news.members")
    : post.class_id ? t("js.news.club") : t("js.news.campus");
  const imageHtml = post.image_url
    ? `<img class="news-image" src="${escapeHtml(post.image_url)}" alt="" loading="lazy" decoding="async">`
    : "";
  const bodySnippet = post.excerpt
    ? escapeHtml(post.excerpt)
    : escapeHtml(post.body.length > 200 ? post.body.slice(0, 200) + "…" : post.body);
  return `
    <article class="news-item">
      ${imageHtml}
      <div class="news-date" aria-hidden="true">
        <span class="news-day">${day}</span>
        <span class="news-month">${month}</span>
      </div>
      <div class="news-body">
        <span class="pill">${tag}</span>
        <h3>${escapeHtml(post.title)}</h3>
        <p>${bodySnippet}</p>
      </div>
    </article>`;
}

async function loadNews() {
  mount.innerHTML = state(t("js.news.loading"));
  try {
    const data = await request("/api/news?limit=6");
    mount.innerHTML = data.items.length
      ? data.items.map(newsArticle).join("")
      : state(t("js.news.empty"), "empty");
  } catch (error) {
    mount.innerHTML = `${state(error.message, "error")}
      <button class="btn btn-ghost btn-sm state-retry" type="button">${escapeHtml(t("common.try_again"))}</button>`;
    mount.querySelector("button").addEventListener("click", loadNews, { once: true });
  }
}

loadNews();
