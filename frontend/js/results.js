// Results page logic — charts, gauge, typewriter, export
import { renderNav } from "./nav.js";
import { askReviewQuestion, getReview, listReviewsApi } from "./api.js";
import { saveToHistory, saveFullReviewToStorage, getFullReviewFromStorage, getHistory } from "./storage.js";
import { READINESS_PROFILES, evaluateReadiness } from "./readiness.js";
import { renderRadarChart, renderDonutChart, renderBarChart, renderScoreGauge } from "./charts.js";
import { initScrollAnimations, animateCounter } from "./scroll-animations.js";
import {
  formatDate,
  severityClass,
  scoreColor,
  categoryLabel,
  categoryColor,
  escapeHtml,
  truncate,
  renderMarkdownHtml,
} from "./utils.js";

let fullReviewData = null;

function getLoadingEl() { return document.getElementById("page-loading"); }
function getErrorEl() { return document.getElementById("page-error"); }
function getContentEl() { return document.getElementById("results-content"); }
function getErrorMsgEl() { return document.getElementById("error-msg"); }

function initResultsPage() {
  renderNav("results");

  const params = new URLSearchParams(window.location.search);
  const reviewId = params.get("id");

  if (!reviewId) {
    showError("No review ID provided. Go to the review page to start a new analysis.");
  } else {
    loadReview(reviewId);
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initResultsPage);
} else {
  initResultsPage();
}

async function loadReview(id) {
  // 1. Instant render from local cache if available (0ms latency)
  const cached = getFullReviewFromStorage(id);
  if (cached) {
    fullReviewData = cached;
    renderResults(cached);
  }

  // 2. Fetch fresh review from API in background
  try {
    const data = await getReview(id);
    fullReviewData = data;
    saveToHistory(data);
    saveFullReviewToStorage(data);
    renderResults(data);
  } catch (err) {
    if (!cached) {
      showError(
        err.message || "Failed to load review. Please make sure the backend server is running on http://127.0.0.1:8000."
      );
    }
  }
}

function showError(msg) {
  const loadingEl = getLoadingEl();
  if (loadingEl) loadingEl.classList.add("hidden");

  const errorEl = getErrorEl();
  if (errorEl) errorEl.classList.remove("hidden");

  const errorMsgEl = getErrorMsgEl();
  if (errorMsgEl) errorMsgEl.textContent = msg;
}

function renderResults(data) {
  const loadingEl = getLoadingEl();
  if (loadingEl) loadingEl.classList.add("hidden");

  const contentEl = getContentEl();
  if (contentEl) contentEl.classList.remove("hidden");
  if (!data) return;

  const renderSteps = [
    { name: "Header", fn: () => renderHeader(data) },
    { name: "VerilyRiskOverview", fn: () => renderVerilyRiskOverview(data) },
    { name: "Readiness", fn: () => renderReadinessMatcher(data) },
    { name: "AuditDelta", fn: () => renderAuditDelta(data) },
    { name: "Scorecard", fn: () => renderScorecard(data.scorecard) },
    { name: "Metrics", fn: () => renderMetrics(data.metrics) },
    { name: "SeverityChart", fn: () => renderSeverityChart(data.metrics?.severity_counts) },
    { name: "CategoryChart", fn: () => renderCategoryChart(data.metrics?.category_counts) },
    { name: "Metadata", fn: () => renderMetadata(data.repository_metadata) },
    { name: "AiReview", fn: () => renderAiReview(data.ai_review) },
    { name: "GenAiPanel", fn: () => renderGenAiPanel(data) },
    { name: "AnalyzedFiles", fn: () => renderAnalyzedFiles(data.analyzed_files) },
    { name: "Findings", fn: () => renderFindings(data.findings) },
    { name: "Fixes", fn: () => renderFixes(data.fix_suggestions) },
    { name: "RawOutput", fn: () => renderRawOutput(data.issues) },
    { name: "Export", fn: () => setupExport() },
  ];

  for (const step of renderSteps) {
    try {
      step.fn();
    } catch (e) {
      console.warn(`Error rendering ${step.name}:`, e);
    }
  }

  // Initialize scroll animations after content is rendered
  requestAnimationFrame(() => {
    try {
      initScrollAnimations();
    } catch (e) {
      console.debug("Scroll animation init skipped:", e);
    }
  });
}

function renderVerilyRiskOverview(data) {
  const el = document.getElementById("verily-risk-overview");
  if (!el || !data) return;
  const sc = data.scorecard || {};
  const m = data.metrics || {};
  const total = Math.round(Number(sc.weighted_total ?? 0));
  const tier = String(m.predicted_quality_label || sc.overall_label || "moderate").toLowerCase();
  const sev = m.severity_counts || {};
  const critHigh = Number(sev.critical || 0) + Number(sev.high || 0);
  const medium = Number(sev.medium || 0);
  const low = Number(sev.low || 0);

  let cardCls = "";
  let statusText = "Medium Risk · Needs Review";
  let dotColor = "#f59e0b";
  if (tier === "good" || tier === "excellent" || total >= 75) {
    cardCls = "risk-good";
    statusText = tier === "excellent" ? "Excellent · Production Ready" : "Good · Healthy Codebase";
    dotColor = "#10b981";
  } else if (tier === "poor" || total < 45) {
    cardCls = "risk-high";
    statusText = "High Risk · Immediate Triage";
    dotColor = "#ef4444";
  }

  const filesCount = Number(m.total_files_analyzed || (data.analyzed_files || []).length || 0);
  const conf = m.model_confidence != null ? ` · ${Math.round(Number(m.model_confidence) * 100)}% ML confidence` : "";

  el.innerHTML = `
    <div class="verily-risk-card ${cardCls}">
      <div class="verily-risk-top">
        <span class="verily-risk-pill">
          <span style="width:8px;height:8px;border-radius:9999px;background:${dotColor};display:inline-block;"></span>
          ${escapeHtml(statusText)}
        </span>
        <span style="font-family:var(--font-mono);font-size:0.7rem;letter-spacing:0.08em;color:var(--color-text-muted);">OVERALL AUDIT SCORE</span>
      </div>
      <div class="verily-risk-score">${total} <span>/ 100</span></div>
      <p style="margin:8px 0 0;font-size:0.86rem;color:var(--color-text-secondary);line-height:1.55;">
        Analyzed <strong>${filesCount}</strong> files with AST security rules &amp; 91.84%-accurate Stacking ML classifier (${escapeHtml(tier.toUpperCase())}${escapeHtml(conf)}).
      </p>
      <div class="verily-risk-counts">
        <span>● ${critHigh} Critical / High</span>
        <span>● ${medium} Worth Reviewing</span>
        <span>● ${low} Low / Info</span>
      </div>
    </div>
  `;
}

// ---- 1. Header ----
function renderHeader(data) {
  const name = data.repository_metadata?.name || "Unknown Repository";
  const repoNameEl = document.getElementById("repo-name");
  if (repoNameEl) repoNameEl.textContent = name;
  document.title = `${name} — Review Results`;

  const urlLink = document.getElementById("repo-url-link");
  if (urlLink) {
    urlLink.textContent = data.repo_url || "—";
    urlLink.href = data.repo_url || "#";
  }

  const reviewIdEl = document.getElementById("review-id");
  if (reviewIdEl) reviewIdEl.textContent = data.review_id || "—";

  const reviewDateEl = document.getElementById("review-date");
  if (reviewDateEl) reviewDateEl.textContent = formatDate(data.created_at);
}

// ---- 2. Scorecard + Radar Chart + Gauge ----
function renderScorecard(scorecard) {
  const section = document.getElementById("scorecard-section");
  if (!scorecard || !scorecard.categories) {
    section.classList.add("hidden");
    return;
  }

  const grid = document.getElementById("scorecard-grid");
  grid.innerHTML = "";

  for (const [key, cat] of Object.entries(scorecard.categories)) {
    const scoreVal = typeof cat === "object" && cat !== null ? (cat.score ?? 0) : (typeof cat === "number" ? cat : 0);
    const weightVal = typeof cat === "object" && cat !== null ? (cat.weight ?? 0) : 0;
    const color = categoryColor(key);
    const card = document.createElement("div");
    card.className = "score-card";
    card.innerHTML = `
      <div class="score-card-label">${categoryLabel(key)}</div>
      <div class="score-card-value" style="color: ${scoreColor(scoreVal)};">${scoreVal}</div>
      <div class="score-card-weight">Weight: ${weightVal}%</div>
      <div class="score-card-bar">
        <div class="score-card-bar-fill" style="width: ${scoreVal}%; background: ${color};"></div>
      </div>
    `;
    grid.appendChild(card);
  }

  // Render radar chart
  renderRadarChart("radar-chart", scorecard.categories);

  // Render score gauge
  const total = scorecard.weighted_total ?? 0;
  renderScoreGauge("score-gauge", total);
}

// ---- 3. Metrics ----
function renderMetrics(metrics) {
  const grid = document.getElementById("metrics-grid");
  if (!metrics) return;

  const items = [
    { label: "Quality Score", value: metrics.quality_score ?? "—", icon: "⭐" },
    { label: "Files Analyzed", value: metrics.total_files_analyzed ?? "—", icon: "📁" },
    { label: "Total Findings", value: metrics.total_findings ?? "—", icon: "🔍" },
    { label: "Issue Density", value: metrics.issue_density_per_file ?? "—", icon: "📊" },
    { label: "Files with Issues", value: metrics.files_with_issues ?? "—", icon: "⚠️" },
    { label: "Files with Errors", value: metrics.files_with_errors ?? "—", icon: "❌" },
  ];

  grid.innerHTML = items
    .map(
      (item) => `
    <div class="metric-card">
      <div class="metric-label">${item.label}</div>
      <div class="metric-value">${item.value}</div>
    </div>
  `
    )
    .join("");
}

// ---- 4. Severity Donut Chart ----
function renderSeverityChart(counts) {
  if (!counts) return;
  renderDonutChart("severity-chart", counts);
}

// ---- 5. Category Bar Chart ----
function renderCategoryChart(counts) {
  if (!counts) return;
  renderBarChart("category-chart", counts);
}

// ---- 6. Repository Metadata ----
function renderMetadata(meta) {
  const grid = document.getElementById("metadata-grid");
  if (!meta) return;

  const boolItems = [
    { label: "README", value: meta.has_readme },
    { label: "Documentation", value: meta.has_docs },
    { label: "pyproject.toml", value: meta.has_pyproject },
    { label: "requirements.txt", value: meta.has_requirements },
    { label: "Tests", value: meta.has_tests },
    { label: "Backend Code", value: meta.has_backend },
    { label: "Frontend Code", value: meta.has_frontend },
    { label: "ML Code", value: meta.has_ml_code },
    { label: "AI Code", value: meta.has_ai_code },
    { label: "Novel Structure", value: meta.has_novel_structure },
  ];

  const numItems = [
    { label: "Python Files", value: meta.python_file_count },
    { label: "Frontend Files", value: meta.frontend_file_count },
    { label: "Test Files", value: meta.test_file_count },
    { label: "README Length", value: meta.readme_length != null ? `${meta.readme_length} chars` : null },
  ];

  let html = "";

  for (const item of boolItems) {
    const icon = item.value ? "✅" : "❌";
    html += `
      <div class="info-item">
        <span class="info-item-icon">${icon}</span>
        <span class="info-item-label">${item.label}</span>
      </div>
    `;
  }

  for (const item of numItems) {
    if (item.value == null) continue;
    html += `
      <div class="info-item">
        <span class="info-item-label">${item.label}</span>
        <span class="info-item-value">${item.value}</span>
      </div>
    `;
  }

  grid.innerHTML = html;
}

// ---- Workbench Tabs ----
let tabsInitialized = false;
function setupWorkbenchTabs() {
  if (tabsInitialized) return;
  tabsInitialized = true;
  const tabs = document.querySelectorAll(".workbench-tab");
  const panels = document.querySelectorAll(".workbench-panel");
  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.panel;
      tabs.forEach((t) => {
        t.classList.remove("active");
        t.setAttribute("aria-selected", "false");
      });
      panels.forEach((p) => p.classList.remove("active"));
      tab.classList.add("active");
      tab.setAttribute("aria-selected", "true");
      document.getElementById(`panel-${target}`)?.classList.add("active");
    });
  });
}

// ---- 7. AI Review (Immediate, Scannable + Copy) ----
function renderAiReview(text) {
  const el = document.getElementById("ai-review-text");
  const content = text || "No AI review summary available.";
  el.textContent = content;

  const copyBtn = document.getElementById("copy-summary-btn");
  if (copyBtn && !copyBtn.dataset.bound) {
    copyBtn.dataset.bound = "1";
    copyBtn.addEventListener("click", () => {
      navigator.clipboard.writeText(el.textContent || "").then(() => {
        copyBtn.textContent = "Copied";
        setTimeout(() => { copyBtn.textContent = "Copy Summary"; }, 1800);
      });
    });
  }
}

// ---- 7b. Generative AI & Local ML Panel ----
function renderGenAiPanel(data) {
  const m = data.metrics || {};
  const labelEl = document.getElementById("ml-pred-label");
  const confEl = document.getElementById("ml-pred-confidence");
  const probsEl = document.getElementById("ml-prob-bars");
  const engineBadge = document.getElementById("genai-engine-badge");
  const ctxEl = document.getElementById("genai-context-summary");
  const mirrorEl = document.getElementById("genai-review-mirror");
  const copyBtn = document.getElementById("copy-genai-btn");

  const pred = m.predicted_quality_label || "—";
  if (labelEl) labelEl.textContent = pred;
  if (confEl) {
    confEl.textContent = m.model_confidence != null
      ? `Confidence: ${(Number(m.model_confidence) * 100).toFixed(1)}%`
      : "Confidence: —";
  }
  if (engineBadge) {
    engineBadge.textContent = m.ai_engine || "Local Hybrid Synthesizer";
  }
  if (mirrorEl) {
    mirrorEl.textContent = data.ai_review || "No AI review summary available.";
  }
  if (copyBtn && !copyBtn.dataset.bound) {
    copyBtn.dataset.bound = "1";
    copyBtn.addEventListener("click", () => {
      navigator.clipboard.writeText(mirrorEl?.textContent || "").then(() => {
        copyBtn.textContent = "Copied";
        setTimeout(() => { copyBtn.textContent = "Copy Review"; }, 1800);
      });
    });
  }

  if (probsEl && m.model_probabilities && Object.keys(m.model_probabilities).length > 0) {
    const order = ["excellent", "good", "moderate", "poor"];
    const keys = order.filter((k) => k in m.model_probabilities);
    const rest = Object.keys(m.model_probabilities).filter((k) => !order.includes(k));
    probsEl.innerHTML = [...keys, ...rest].map((cls) => {
      const pct = (Number(m.model_probabilities[cls]) * 100).toFixed(1);
      return `
        <div>
          <div style="display: flex; justify-content: space-between; font-size: var(--font-size-xs); margin-bottom: 3px;">
            <span style="text-transform: capitalize; font-weight: 600;">${escapeHtml(cls)}</span>
            <span>${pct}%</span>
          </div>
          <div style="height: 6px; border-radius: 999px; background: var(--color-surface-hover); overflow: hidden;">
            <div style="height: 100%; width: ${pct}%; background: var(--color-primary);"></div>
          </div>
        </div>
      `;
    }).join("");
  }

  if (ctxEl) {
    const sev = m.severity_counts || {};
    ctxEl.innerHTML = [
      { label: "Grounded Findings", value: m.total_findings ?? 0 },
      { label: "Critical / High", value: `${sev.critical ?? 0} / ${sev.high ?? 0}` },
      { label: "Files Inspected", value: m.total_files_analyzed ?? 0 },
      { label: "Fix Suggestions", value: (data.fix_suggestions || []).length },
    ].map((item) => `
      <div class="info-item">
        <span class="info-item-label">${item.label}</span>
        <span class="info-item-value">${item.value}</span>
      </div>
    `).join("");
  }

  setupQaAssistant(data.review_id);
}

let qaMessages = [];

function formatAiMessageHtml(text) {
  const parts = String(text || "").split(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g);
  let html = "";
  for (let i = 0; i < parts.length; i += 3) {
    const prose = parts[i] || "";
    if (prose) html += `<span>${escapeHtml(prose)}</span>`;
    if (i + 2 < parts.length) {
      const code = parts[i + 2] || "";
      html += `
        <div style="position: relative; margin: 8px 0;">
          <pre class="code-block" style="margin: 0; padding: 10px; font-size: 0.72rem; overflow-x: auto;"><code>${escapeHtml(code)}</code></pre>
          <button type="button" class="copy-btn chat-copy-code" data-code="${escapeHtml(code)}" style="position: absolute; top: 6px; right: 6px;">Copy</button>
        </div>
      `;
    }
  }
  return html;
}

function renderQaThread() {
  const thread = document.getElementById("qa-chat-thread");
  if (!thread) return;
  if (qaMessages.length === 0) {
    thread.classList.add("hidden");
    thread.innerHTML = "";
    return;
  }
  thread.classList.remove("hidden");
  thread.innerHTML = qaMessages.map((msg) => {
    if (msg.role === "user") {
      return `<div class="chat-msg chat-msg-user">${escapeHtml(msg.content)}</div>`;
    }
    const meta = msg.meta ? `<div class="chat-msg-meta">${escapeHtml(msg.meta)}</div>` : "";
    return `<div class="chat-msg chat-msg-ai">${renderMarkdownHtml(msg.content)}${meta}</div>`;
  }).join("");

  thread.querySelectorAll(".chat-copy-code").forEach((btn) => {
    btn.addEventListener("click", () => {
      navigator.clipboard.writeText(btn.dataset.code || "").then(() => {
        btn.textContent = "Copied";
        setTimeout(() => { btn.textContent = "Copy"; }, 1200);
      });
    });
  });
  thread.scrollTop = thread.scrollHeight;
}

function setupQaAssistant(reviewId) {
  const form = document.getElementById("qa-form");
  const input = document.getElementById("qa-input");
  const submitBtn = document.getElementById("qa-submit-btn");
  const clearBtn = document.getElementById("qa-clear-btn");
  const badge = document.getElementById("qa-engine-badge");
  if (!form || !input || form.dataset.bound) return;
  form.dataset.bound = "1";

  async function runQuery(question) {
    const q = (question || "").trim();
    if (!q || !reviewId) return;
    qaMessages.push({ role: "user", content: q });
    input.value = "";
    renderQaThread();

    if (submitBtn) { submitBtn.disabled = true; submitBtn.textContent = "Thinking…"; }
    try {
      const historyToSend = qaMessages.map(({ role, content }) => ({ role, content }));
      const res = await askReviewQuestion(reviewId, q, historyToSend);
      if (badge && res.engine) badge.textContent = res.engine;
      const notes = (res.verification_notes || []).join(" · ");
      const meta = [res.engine, res.verified === false ? "Check references" : "Grounded", notes].filter(Boolean).join(" · ");
      qaMessages.push({ role: "assistant", content: res.answer || "No response generated.", meta });
    } catch (err) {
      qaMessages.push({ role: "assistant", content: `Error: ${err.message || "Failed to generate answer."}` });
    } finally {
      renderQaThread();
      if (submitBtn) { submitBtn.disabled = false; submitBtn.textContent = "Send"; }
    }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    runQuery(input.value);
  });

  if (clearBtn) {
    clearBtn.addEventListener("click", () => {
      qaMessages = [];
      renderQaThread();
    });
  }

  document.querySelectorAll("#qa-prompt-chips .preset-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      runQuery(chip.dataset.prompt || "");
    });
  });
}

// ---- 8. Analyzed Files ----
function renderAnalyzedFiles(files) {
  const container = document.getElementById("analyzed-files-list");
  const countEl = document.getElementById("files-count");
  const tabCountEl = document.getElementById("tab-files-count");
  const list = files || [];

  if (tabCountEl) tabCountEl.textContent = String(list.length);
  if (countEl) countEl.textContent = `${list.length} files`;

  if (list.length === 0) {
    container.innerHTML = '<div class="empty-state"><p>No files analyzed.</p></div>';
    return;
  }

  container.innerHTML = list
    .map((f) => `<div class="info-item" style="margin-bottom: 4px; font-family: var(--font-mono); font-size: var(--font-size-xs);">${escapeHtml(f)}</div>`)
    .join("");
}

// ---- 9. Findings Table (Search, Filter, Pagination, Copy Location) ----
let allFindings = [];
let findingsPage = 1;
const FINDINGS_PER_PAGE = 50;

function renderFindings(findings) {
  allFindings = findings || [];
  findingsPage = 1;
  setupWorkbenchTabs();

  const countEl = document.getElementById("findings-count");
  const tabCountEl = document.getElementById("tab-findings-count");
  if (countEl) countEl.textContent = `${allFindings.length} total`;
  if (tabCountEl) tabCountEl.textContent = String(allFindings.length);

  // Populate tool filter cleanly without duplicates on re-render
  const tools = [...new Set(allFindings.map((f) => f.tool).filter(Boolean))];
  const toolSelect = document.getElementById("filter-tool");
  if (toolSelect) {
    toolSelect.innerHTML = '<option value="">All Tools</option>';
    tools.forEach((tool) => {
      const opt = document.createElement("option");
      opt.value = tool;
      opt.textContent = tool;
      toolSelect.appendChild(opt);
    });
    if (!toolSelect.dataset.bound) {
      toolSelect.dataset.bound = "1";
      toolSelect.addEventListener("change", () => { findingsPage = 1; applyFindingFilters(); });
    }
  }

  const sevFilter = document.getElementById("filter-severity");
  if (sevFilter && !sevFilter.dataset.bound) {
    sevFilter.dataset.bound = "1";
    sevFilter.addEventListener("change", () => { findingsPage = 1; applyFindingFilters(); });
  }

  const searchInput = document.getElementById("filter-search");
  if (searchInput && !searchInput.dataset.bound) {
    searchInput.dataset.bound = "1";
    searchInput.addEventListener("input", () => { findingsPage = 1; applyFindingFilters(); });
  }

  const resetBtn = document.getElementById("clear-filters-btn");
  if (resetBtn && !resetBtn.dataset.bound) {
    resetBtn.dataset.bound = "1";
    resetBtn.addEventListener("click", () => {
      if (sevFilter) sevFilter.value = "";
      if (toolSelect) toolSelect.value = "";
      if (searchInput) searchInput.value = "";
      findingsPage = 1;
      applyFindingFilters();
    });
  }

  applyFindingFilters();
  renderVerilyFindingsCards(allFindings);
}

function renderVerilyFindingsCards(findings) {
  const container = document.getElementById("verily-findings-cards");
  if (!container) return;
  const sevRank = { critical: 0, high: 1, medium: 2, low: 3 };
  const top = [...(findings || [])]
    .sort((a, b) => (sevRank[(a.severity || "low").toLowerCase()] ?? 4) - (sevRank[(b.severity || "low").toLowerCase()] ?? 4))
    .slice(0, 5);

  if (top.length === 0) {
    container.innerHTML = "";
    return;
  }

  const dotColors = { critical: "#ef4444", high: "#f97316", medium: "#f59e0b", low: "#10b981" };
  const labelMap = { critical: "Critical Risk", high: "High Risk", medium: "Worth Reviewing", low: "Looks Good / Info" };

  container.innerHTML = top
    .map((f) => {
      const sev = String(f.severity || "low").toLowerCase();
      const dot = dotColors[sev] || "#8e8a83";
      const label = labelMap[sev] || sev;
      const title = escapeHtml(f.symbol || f.code || "Code Finding");
      const file = escapeHtml(String(f.file || "repository").replace(/^.*[\\/]temp_repos[\\/][^\\/]+[\\/]/, ""));
      const line = f.line ? ` · Line ${escapeHtml(String(f.line))}` : "";
      const msg = escapeHtml(f.message || "Issue detected by static analyzer.");
      const tool = escapeHtml(f.tool || "analyzer");
      return `
        <div class="verily-finding-card">
          <div>
            <span class="verily-sev-pill">
              <span style="width:7px;height:7px;border-radius:9999px;background:${dot};display:inline-block;"></span>
              ${label}
            </span>
          </div>
          <div>
            <div class="verily-finding-title">${title}</div>
            <div class="verily-finding-loc">@ ${file}${line} · ${tool}</div>
            <div class="verily-why-box">
              <div class="verily-box-label">WHY IT MATTERS</div>
              <div>${msg}</div>
            </div>
          </div>
        </div>
      `;
    })
    .join("");
}

function applyFindingFilters() {
  const sevFilter = document.getElementById("filter-severity")?.value || "";
  const toolFilter = document.getElementById("filter-tool")?.value || "";
  const query = (document.getElementById("filter-search")?.value || "").trim().toLowerCase();

  let filtered = allFindings;
  if (sevFilter) filtered = filtered.filter((f) => f.severity === sevFilter);
  if (toolFilter) filtered = filtered.filter((f) => f.tool === toolFilter);
  if (query) {
    filtered = filtered.filter((f) =>
      `${f.file || ""} ${f.code || ""} ${f.message || ""}`.toLowerCase().includes(query)
    );
  }

  const countEl = document.getElementById("findings-count");
  if (countEl) countEl.textContent = `${filtered.length} of ${allFindings.length}`;

  const tbody = document.getElementById("findings-tbody");
  const pagEl = document.getElementById("findings-pagination");
  if (!tbody) return;

  if (filtered.length === 0) {
    tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--color-text-muted);">No findings match the active filters.</td></tr>';
    if (pagEl) pagEl.innerHTML = "";
    return;
  }

  const totalPages = Math.max(1, Math.ceil(filtered.length / FINDINGS_PER_PAGE));
  if (findingsPage > totalPages) findingsPage = totalPages;
  const start = (findingsPage - 1) * FINDINGS_PER_PAGE;
  const pageItems = filtered.slice(start, start + FINDINGS_PER_PAGE);

  tbody.innerHTML = pageItems
    .map((f) => {
      const loc = `${f.file || "—"}:${f.line ?? ""}${f.column ? ":" + f.column : ""}`;
      return `
        <tr>
          <td><span class="badge ${severityClass(f.severity)}">${escapeHtml(f.severity || "low")}</span></td>
          <td><span class="badge badge-tool">${escapeHtml(f.tool || "—")}</span></td>
          <td style="font-family: var(--font-mono); font-size: var(--font-size-xs);">
            <button type="button" class="btn btn-ghost btn-xs copy-loc-btn" data-loc="${escapeHtml(loc)}" title="Copy location" style="padding: 2px 6px; font-family: var(--font-mono); font-size: 0.72rem; text-align: left;">${escapeHtml(loc)}</button>
          </td>
          <td><code style="font-family: var(--font-mono); font-size: var(--font-size-xs);">${escapeHtml(f.code || "—")}</code></td>
          <td>${escapeHtml(f.message || "—")}</td>
        </tr>
      `;
    })
    .join("");

  tbody.querySelectorAll(".copy-loc-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const loc = btn.dataset.loc || "";
      navigator.clipboard.writeText(loc).then(() => {
        const orig = btn.textContent;
        btn.textContent = "Copied!";
        setTimeout(() => { btn.textContent = orig; }, 1200);
      });
    });
  });

  if (pagEl) {
    if (totalPages <= 1) {
      pagEl.innerHTML = `<span>Showing ${filtered.length} finding${filtered.length === 1 ? "" : "s"}</span>`;
    } else {
      pagEl.innerHTML = `
        <span>Showing ${start + 1}–${Math.min(start + FINDINGS_PER_PAGE, filtered.length)} of ${filtered.length}</span>
        <div style="display: flex; gap: var(--space-2);">
          <button type="button" class="btn btn-ghost btn-xs" id="findings-prev-btn" ${findingsPage <= 1 ? "disabled" : ""}>Previous</button>
          <span>Page ${findingsPage} / ${totalPages}</span>
          <button type="button" class="btn btn-ghost btn-xs" id="findings-next-btn" ${findingsPage >= totalPages ? "disabled" : ""}>Next</button>
        </div>
      `;
      document.getElementById("findings-prev-btn")?.addEventListener("click", () => {
        if (findingsPage > 1) { findingsPage--; applyFindingFilters(); }
      });
      document.getElementById("findings-next-btn")?.addEventListener("click", () => {
        if (findingsPage < totalPages) { findingsPage++; applyFindingFilters(); }
      });
    }
  }
}

// ---- 10. Fix Suggestions ----
let allFixes = [];

function renderFixes(fixes) {
  allFixes = fixes || [];
  const tabCountEl = document.getElementById("tab-fixes-count");
  if (tabCountEl) tabCountEl.textContent = String(allFixes.length);

  const tierSelect = document.getElementById("filter-fix-tier");
  if (tierSelect && !tierSelect.dataset.bound) {
    tierSelect.dataset.bound = "1";
    tierSelect.addEventListener("change", applyFixFilter);
  }
  applyFixFilter();
}

function applyFixFilter() {
  const tbody = document.getElementById("fixes-tbody");
  const countEl = document.getElementById("fixes-count");
  const tier = document.getElementById("filter-fix-tier")?.value || "";
  const filtered = tier ? allFixes.filter((s) => s.tier === tier) : allFixes;

  if (countEl) countEl.textContent = `${filtered.length} of ${allFixes.length} suggestions`;

  if (filtered.length === 0) {
    tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; color: var(--color-text-muted);">No fix suggestions match this filter.</td></tr>';
    return;
  }

  tbody.innerHTML = filtered
    .map((s) => {
      const origIdx = allFixes.indexOf(s);
      const tierClass = s.tier === "rule_based" ? "badge-rule_based" : "badge-model_guided";
      const tierLabel = s.tier === "rule_based" ? "Rule-Based" : "Model-Guided";
      const suggestion = s.suggested_code
        ? `<div style="position: relative;">
            <code class="code-block" style="display: block; margin-top: 4px; padding: 8px; max-height: 100px; font-size: 0.7rem;">${escapeHtml(s.suggested_code)}</code>
            <button class="copy-btn" onclick="copyCode(this, '${origIdx}')" style="position: absolute; top: 8px; right: 8px;">Copy</button>
           </div>`
        : "";
      const explanation = s.explanation
        ? `<div style="margin-top: 4px; color: var(--color-text-secondary); font-size: var(--font-size-xs);">${escapeHtml(s.explanation)}</div>`
        : "";

      return `
        <tr>
          <td><span class="badge ${tierClass}">${tierLabel}</span></td>
          <td>${escapeHtml(s.confidence || "—")}</td>
          <td style="font-family: var(--font-mono); font-size: var(--font-size-xs);">${escapeHtml(s.file || "—")}:${s.line ?? ""}</td>
          <td>${escapeHtml(s.problem || "—")}</td>
          <td>${suggestion}${explanation}</td>
        </tr>
      `;
    })
    .join("");
}

// ---- 11. Raw Output ----
function renderRawOutput(issues) {
  document.getElementById("raw-output").textContent = issues || "No raw output available.";
  const toggle = document.getElementById("raw-output-toggle");
  if (toggle && !toggle.dataset.bound) {
    toggle.dataset.bound = "1";
    toggle.addEventListener("click", () => {
      document.getElementById("raw-output-collapsible").classList.toggle("open");
    });
  }
}

// ---- 12. Export & Copy Actions ----
function setupExport() {
  const jsonBtn = document.getElementById("export-json-btn");
  if (jsonBtn && !jsonBtn.dataset.bound) {
    jsonBtn.dataset.bound = "1";
    jsonBtn.addEventListener("click", () => {
      if (!fullReviewData) return;
      const blob = new Blob([JSON.stringify(fullReviewData, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `review-${fullReviewData.review_id || "export"}.json`;
      a.click();
      URL.revokeObjectURL(url);
    });
  }

  const copyIdBtn = document.getElementById("copy-id-btn");
  if (copyIdBtn && !copyIdBtn.dataset.bound) {
    copyIdBtn.dataset.bound = "1";
    copyIdBtn.addEventListener("click", () => {
      if (!fullReviewData?.review_id) return;
      navigator.clipboard.writeText(fullReviewData.review_id).then(() => {
        copyIdBtn.textContent = "Copied";
        setTimeout(() => { copyIdBtn.textContent = "Copy ID"; }, 1500);
      });
    });
  }

  const mdBtn = document.getElementById("export-md-btn");
  if (mdBtn && !mdBtn.dataset.bound) {
    mdBtn.dataset.bound = "1";
    mdBtn.addEventListener("click", () => {
      if (!fullReviewData) return;
      const m = fullReviewData.metrics || {};
      const sc = fullReviewData.scorecard || {};
      const top = (fullReviewData.findings || []).slice(0, 10)
        .map((f) => `- **[${(f.severity || "low").toUpperCase()}]** \`${f.file || "?"}:${f.line ?? ""}\` (${f.code || f.tool || "rule"}): ${f.message || ""}`)
        .join("\n");
      const md = [
        `## AI Project Reviewer Report — ${fullReviewData.repository_metadata?.name || fullReviewData.repo_url}`,
        `- **Score:** ${sc.weighted_total ?? m.quality_score ?? "—"}/100 | **Findings:** ${m.total_findings ?? 0} | **Files:** ${m.total_files_analyzed ?? 0}`,
        `- **Review ID:** \`${fullReviewData.review_id}\``,
        "",
        "### Top Findings",
        top || "_No findings._",
        "",
        "### Executive Summary",
        fullReviewData.ai_review || "_No summary._",
      ].join("\n");
      navigator.clipboard.writeText(md).then(() => {
        mdBtn.textContent = "Copied Markdown";
        setTimeout(() => { mdBtn.textContent = "Copy Markdown"; }, 1800);
      });
    });
  }
}

// Global copy function for fix suggestions
window.copyCode = function (btn, idx) {
  const fixes = fullReviewData?.fix_suggestions;
  if (!fixes || !fixes[idx]) return;
  navigator.clipboard.writeText(fixes[idx].suggested_code || "").then(() => {
    btn.textContent = "Copied!";
    btn.classList.add("copied");
    setTimeout(() => {
      btn.textContent = "Copy";
      btn.classList.remove("copied");
    }, 2000);
  });
};


// ---- Engineering & Stack Readiness Matcher ----
function renderReadinessMatcher(data) {
  const selectEl = document.getElementById("readiness-profile-select");
  const inputEl = document.getElementById("readiness-custom-input");
  const fillEl = document.getElementById("readiness-bar-fill");
  const badgeEl = document.getElementById("readiness-percent-badge");
  const chipsEl = document.getElementById("readiness-chips");
  if (!selectEl || !inputEl || !fillEl || !badgeEl || !chipsEl) return;

  const update = () => {
    const reqs = inputEl.value.split(",").map((s) => s.trim()).filter(Boolean);
    const { percent, matched, missing } = evaluateReadiness(data, reqs);
    badgeEl.textContent = `${percent}% Match`;
    const color = percent >= 75 ? "#10b981" : percent >= 50 ? "#f59e0b" : "#ef4444";
    badgeEl.style.color = color;
    badgeEl.style.borderColor = color;
    fillEl.style.width = `${percent}%`;
    fillEl.style.background = color;

    chipsEl.innerHTML = [
      ...matched.map((r) => `<span class="req-chip req-chip-ok">✓ ${escapeHtml(r)}</span>`),
      ...missing.map((r) => `<span class="req-chip req-chip-miss">✗ ${escapeHtml(r)}</span>`),
    ].join("");
  };

  if (!selectEl.dataset.bound) {
    selectEl.dataset.bound = "1";
    const savedProfile = localStorage.getItem("critique_target_profile");
    if (savedProfile && READINESS_PROFILES[savedProfile]) {
      selectEl.value = savedProfile;
    }
    inputEl.value = (READINESS_PROFILES[selectEl.value] || READINESS_PROFILES.fullstack_ai).requirements.join(", ");

    selectEl.addEventListener("change", () => {
      const prof = READINESS_PROFILES[selectEl.value] || READINESS_PROFILES.fullstack_ai;
      localStorage.setItem("critique_target_profile", selectEl.value);
      inputEl.value = prof.requirements.join(", ");
      update();
    });
    inputEl.addEventListener("input", update);
  }
  update();
}

// ---- Previous Audit Score Delta (+Δ) ----
async function renderAuditDelta(data) {
  const deltaEl = document.getElementById("audit-delta-badge");
  if (!deltaEl || !data) return;

  const currentScore = Number(data.scorecard?.weighted_total ?? data.metrics?.quality_score);
  const currentRepo = String(data.repo_url || data.repository_metadata?.name || "").toLowerCase();
  let items = [];
  try {
    const res = await listReviewsApi({ limit: 25, sortBy: "date_desc" });
    if (res && Array.isArray(res.items)) items = res.items;
  } catch {
    items = getHistory();
  }

  const previous = items.find((item) => {
    if (!item || item.review_id === data.review_id) return false;
    const itemRepo = String(item.repo_url || item.repository_metadata?.name || item.repo_name || "").toLowerCase();
    return currentRepo && itemRepo === currentRepo;
  });

  if (!previous) {
    deltaEl.className = "delta-pill";
    deltaEl.textContent = "Baseline audit (first saved run)";
    return;
  }

  const prevScore = Number(previous.scorecard?.weighted_total ?? previous.weighted_total ?? previous.metrics?.quality_score ?? previous.quality_score);
  if (Number.isNaN(currentScore) || Number.isNaN(prevScore)) {
    deltaEl.textContent = "Previous audit found";
    return;
  }

  const diff = currentScore - prevScore;
  const sign = diff > 0 ? "+" : "";
  deltaEl.className = `delta-pill ${diff > 0 ? "delta-pill-up" : diff < 0 ? "delta-pill-down" : ""}`;
  deltaEl.textContent = `${sign}${diff.toFixed(1)} pts vs previous audit (${prevScore.toFixed(1)})`;
}
