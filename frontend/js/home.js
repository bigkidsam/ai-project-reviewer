// Home page logic
import { renderNav } from "./nav.js";
import { healthCheck, listReviewsApi } from "./api.js";
import { getHistory } from "./storage.js";
import { escapeHtml, scoreColor, formatDate } from "./utils.js";
import { initScrollAnimations, animateCounter } from "./scroll-animations.js";

renderNav("home");

// Health check
const healthEl = document.getElementById("health-status");

healthCheck()
  .then(() => {
    healthEl.className = "status-strip alert-success";
    healthEl.innerHTML = '<span class="status-dot status-dot-ok"></span> Backend is running and healthy.';
  })
  .catch(() => {
    healthEl.className = "status-strip alert-error";
    healthEl.innerHTML =
      '<span class="status-dot status-dot-error"></span> Backend is not reachable. Make sure the backend server is running on <code>http://127.0.0.1:8000</code>.';
  });

// History count, stats, and recent audits (backend-backed with local fallback)
async function loadHomeSummary() {
  let items = [];
  let totalCount = 0;

  try {
    const res = await listReviewsApi({ limit: 5, sortBy: "date_desc" });
    if (res && Array.isArray(res.items)) {
      totalCount = res.total ?? res.items.length;
      items = res.items.map((item) => ({
        review_id: item.review_id,
        repo_name: item.repository_metadata?.name || item.repo_name || "Repository",
        weighted_total: item.scorecard?.weighted_total ?? item.weighted_total ?? item.metrics?.quality_score ?? item.quality_score,
        total_findings: item.metrics?.total_findings ?? item.total_findings ?? 0,
        created_at: item.created_at,
      }));
    }
  } catch {
    const local = getHistory();
    totalCount = local.length;
    items = local.slice(0, 5);
  }

  document.getElementById("history-count").textContent = totalCount;
  const reviewsEl = document.getElementById("stat-reviews");
  const avgEl = document.getElementById("stat-avg-score");
  animateCounter(reviewsEl, totalCount, 600);

  const scores = items.map((h) => h.weighted_total).filter((s) => s != null && !isNaN(s));
  if (scores.length > 0) {
    const avg = scores.reduce((a, b) => a + b, 0) / scores.length;
    animateCounter(avgEl, avg, 800, "", 1);
  }

  const recentEl = document.getElementById("recent-reviews-list");
  if (recentEl) {
    if (items.length === 0) {
      recentEl.innerHTML = '<div class="form-hint">No reviews yet. Run your first repository audit to see it here.</div>';
    } else {
      recentEl.innerHTML = items.slice(0, 4).map((item) => {
        const s = item.weighted_total != null ? Number(item.weighted_total).toFixed(1) : "—";
        const c = item.weighted_total != null ? scoreColor(Number(item.weighted_total)) : "var(--color-text-muted)";
        return `
          <a class="recent-row" href="/results.html?id=${encodeURIComponent(item.review_id)}">
            <div>
              <div style="font-weight: 600; font-size: var(--font-size-sm);">${escapeHtml(item.repo_name)}</div>
              <div class="form-hint">${item.total_findings} findings · ${formatDate(item.created_at)}</div>
            </div>
            <span class="badge" style="border: 1px solid ${c}; color: ${c};">${s}</span>
          </a>
        `;
      }).join("");
    }
  }
}

loadHomeSummary();

// Quick load
document.getElementById("quick-load-btn").addEventListener("click", () => {
  const id = document.getElementById("quick-review-id").value.trim();
  if (id) {
    window.location.href = `/results.html?id=${encodeURIComponent(id)}`;
  }
});

document.getElementById("quick-review-id").addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    document.getElementById("quick-load-btn").click();
  }
});

// Init scroll reveal
initScrollAnimations();

// Hero quick repo launcher
const heroInput = document.getElementById("hero-repo-input");
const heroBtn = document.getElementById("hero-launch-btn");
if (heroInput && heroBtn) {
  const launchRepo = () => {
    const repo = heroInput.value.trim();
    window.location.href = repo
      ? `/review.html?repo=${encodeURIComponent(repo)}`
      : "/review.html";
  };
  heroBtn.addEventListener("click", launchRepo);
  heroInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      launchRepo();
    }
  });
}

document.querySelectorAll(".sample-chip[data-repo]").forEach((chip) => {
  chip.addEventListener("click", () => {
    const repo = chip.getAttribute("data-repo");
    if (repo) {
      window.location.href = `/review.html?repo=${encodeURIComponent(repo)}`;
    }
  });
});

// Subtle mouse-tracking spotlight on bento/cards
document.querySelectorAll(".card, .bento-card, .action-card").forEach((el) => {
  el.addEventListener("mousemove", (e) => {
    const rect = el.getBoundingClientRect();
    el.style.setProperty("--mouse-x", `${e.clientX - rect.left}px`);
    el.style.setProperty("--mouse-y", `${e.clientY - rect.top}px`);
  });
});

// Live workbench pipeline stage cycle
const stageEl = document.getElementById("workbench-stage");
if (stageEl) {
  const stages = [
    "01 / AST PARSE",
    "02 / BANDIT + SEMGREP",
    "03 / ML QUALITY TIER",
    "04 / GROUNDED SYNTHESIS",
  ];
  let idx = 0;
  setInterval(() => {
    idx = (idx + 1) % stages.length;
    stageEl.textContent = stages[idx];
  }, 2400);
}
