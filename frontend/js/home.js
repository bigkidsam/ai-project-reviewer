// Home page logic — inline inspection & direct model Q&A (no jarring redirect)
import { renderNav } from "./nav.js";
import { healthCheck, listReviewsApi, postReview, uploadReview, askReviewQuestion, postDirectChat } from "./api.js";
import { getHistory, saveToHistory, saveFullReviewToStorage } from "./storage.js";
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

// Inline Home Inspection + Model Reply (Zero Redirect)
const heroInput = document.getElementById("hero-repo-input");
const heroBtn = document.getElementById("hero-launch-btn");
const heroUploadBtn = document.getElementById("hero-upload-btn");
const heroFileInput = document.getElementById("hero-file-input");
const heroMaxFilesEl = document.getElementById("hero-max-files");
const workspaceEl = document.getElementById("home-audit-workspace");

function formatInlineReplyHtml(text) {
  const parts = String(text || "").split(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g);
  let html = "";
  for (let i = 0; i < parts.length; i += 3) {
    const prose = parts[i] || "";
    if (prose) html += `<span>${escapeHtml(prose)}</span>`;
    if (i + 2 < parts.length) {
      const code = parts[i + 2] || "";
      html += `<pre style="margin:8px 0;padding:10px 12px;border-radius:8px;overflow-x:auto;"><code>${escapeHtml(code)}</code></pre>`;
    }
  }
  return html || escapeHtml(text || "");
}

let activeReviewData = null;
let inlineChatMessages = [];

function renderProcessingStepper(targetLabel, activeStep = 0) {
  if (!workspaceEl) return;
  const steps = [
    "Cloning & indexing repository",
    "Running AST security & static analyzers",
    "Scoring with 91.84% ML Classifier",
    "Preparing grounded AI recommendations",
  ];
  workspaceEl.classList.remove("hidden");
  workspaceEl.innerHTML = `
    <div class="card">
      <div class="card-header">
        <h2>Inspecting ${escapeHtml(targetLabel)}</h2>
        <span class="badge badge-tool">Live Pipeline</span>
      </div>
      <div class="card-body">
        <div class="verily-stepper">
          ${steps
            .map((label, idx) => {
              const state = idx < activeStep ? "done" : idx === activeStep ? "active" : "pending";
              const icon = state === "done" ? "✓" : state === "active" ? "●" : "○";
              return `<div class="verily-step ${state}"><span class="verily-step-icon">${icon}</span><span>${label}</span></div>`;
            })
            .join("")}
        </div>
      </div>
    </div>
  `;
}

function renderInlineAuditResult(data) {
  if (!workspaceEl || !data) return;
  activeReviewData = data;
  inlineChatMessages = [];

  const sc = data.scorecard || {};
  const m = data.metrics || {};
  const total = Math.round(Number(sc.weighted_total ?? 0));
  const tier = String(m.predicted_quality_label || sc.overall_label || "moderate").toLowerCase();
  const sev = m.severity_counts || {};
  const critHigh = Number(sev.critical || 0) + Number(sev.high || 0);
  const medium = Number(sev.medium || 0);
  const low = Number(sev.low || 0);
  const repoName = data.repository_metadata?.name || data.repo_url || "Repository";
  const aiText = data.ai_review || "Analysis complete.";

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

  const categories = sc.categories || {};
  const categoryPillsHtml = Object.entries(categories)
    .map(([key, val]) => {
      const scoreVal = typeof val === "object" && val !== null ? val.score : val;
      const num = scoreVal != null ? Math.round(Number(scoreVal)) : "—";
      const label = key.replace(/_/g, " ");
      return `<span class="req-chip" style="text-transform:capitalize;">${escapeHtml(label)}: <strong>${num}</strong></span>`;
    })
    .join("");

  const fixes = (data.fix_suggestions || []).slice(0, 6);
  const autofixCardsHtml = fixes.length
    ? fixes
        .map((fx, idx) => {
          const file = escapeHtml(String(fx.file || "repository").replace(/^.*[\\/]temp_repos[\\/][^\\/]+[\\/]/, ""));
          const line = fx.line ? ` · Line ${escapeHtml(String(fx.line))}` : "";
          const symbol = escapeHtml(fx.symbol || "auto-fix");
          const problem = escapeHtml(fx.problem || "Issue detected.");
          const explanation = escapeHtml(fx.explanation || "Apply the suggested fix below.");
          const code = String(fx.suggested_code || "");
          return `
            <div class="verily-finding-card">
              <div>
                <span class="verily-sev-pill">
                  <span style="width:7px;height:7px;border-radius:9999px;background:#394eeb;display:inline-block;"></span>
                  ${escapeHtml(String(fx.confidence || "auto").toUpperCase())} FIX
                </span>
              </div>
              <div>
                <div class="verily-finding-title">${symbol}</div>
                <div class="verily-finding-loc">@ ${file}${line}</div>
                <div class="verily-why-box">
                  <div class="verily-box-label">ISSUE</div>
                  <div>${problem}</div>
                </div>
                <div class="verily-action-box">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                    <div class="verily-box-label">AUTO-FIX</div>
                    ${code ? `<button type="button" class="btn btn-ghost btn-xs inline-copy-fix" data-idx="${idx}" style="padding:2px 8px;font-size:0.7rem;">Copy Fix</button>` : ""}
                  </div>
                  <div style="margin-bottom:${code ? "8px" : "0"};">${explanation}</div>
                  ${code ? `<pre style="margin:0;padding:10px 12px;border-radius:8px;background:#151412;color:#f7f6f2;font-family:var(--font-mono);font-size:0.78rem;overflow-x:auto;"><code>${escapeHtml(code)}</code></pre>` : ""}
                </div>
              </div>
            </div>
          `;
        })
        .join("")
    : `<div class="form-hint">No automated code patches needed for the scanned files.</div>`;

  const deltaPts = Math.min(28, critHigh * 4 + medium * 2 + (fixes.length > 0 ? 6 : 0));
  const projectedScore = Math.min(98, total + deltaPts);
  const benefitsList = [
    critHigh > 0
      ? `Eliminates ${critHigh} critical/high security & stability risks before production deployment.`
      : "Maintains strong security hygiene with zero critical/high vulnerabilities.",
    Number(categories.testing?.score ?? categories.testing ?? 0) < 70
      ? "Adding unit tests boosts reliability and prevents regressions on future edits."
      : "Solid test foundation supports safe refactoring and CI/CD automation.",
    "Increases engineering & recruiter readiness score for technical interviews and portfolio reviews.",
  ];

  workspaceEl.classList.remove("hidden");
  workspaceEl.innerHTML = `
    <div class="verily-risk-card ${cardCls}">
      <div class="verily-risk-top">
        <span class="verily-risk-pill">
          <span style="width:8px;height:8px;border-radius:9999px;background:${dotColor};display:inline-block;"></span>
          ${escapeHtml(repoName)} · ${escapeHtml(statusText)}
        </span>
        <a href="/results.html?id=${encodeURIComponent(data.review_id)}" class="btn btn-secondary btn-sm">Open Full Workbench →</a>
      </div>
      <div style="display:flex;align-items:baseline;gap:16px;flex-wrap:wrap;">
        <div class="verily-risk-score">${total} <span>/ 100</span></div>
        ${deltaPts > 0 ? `<span class="delta-pill delta-pill-up">Projected after fixes: ${projectedScore}/100 (+${deltaPts} pts)</span>` : ""}
      </div>
      <div class="verily-risk-counts">
        <span>● ${critHigh} Critical / High</span>
        <span>● ${medium} Worth Reviewing</span>
        <span>● ${low} Low / Info</span>
        <span>● ML Tier: ${escapeHtml(tier.toUpperCase())}</span>
      </div>
      ${categoryPillsHtml ? `<div class="req-chips" style="margin-top:14px;">${categoryPillsHtml}</div>` : ""}
      <div class="verily-why-box" style="margin-top:14px;">
        <div class="verily-box-label">WHY FIXING THESE MATTERS (BENEFITS)</div>
        <ul style="margin:4px 0 0 18px;padding:0;">
          ${benefitsList.map((b) => `<li style="margin-bottom:3px;">${escapeHtml(b)}</li>`).join("")}
        </ul>
      </div>
    </div>

    <div class="card" style="margin-bottom: 20px;">
      <div class="card-header">
        <h2>Auto-Fix Suggestions</h2>
        <span class="badge badge-tool">${fixes.length} Ready</span>
      </div>
      <div class="card-body">
        <div class="verily-findings-stack" style="margin-bottom: 0;">${autofixCardsHtml}</div>
      </div>
    </div>

    <div class="card" style="margin-bottom: 20px;">
      <div class="card-header">
        <h2>Ask Critique AI About ${escapeHtml(repoName)}</h2>
        <span class="badge badge-tool" id="inline-qa-engine">${escapeHtml(m.ai_engine || "Groq 120B · Grounded")}</span>
      </div>
      <div class="card-body">
        <div class="verily-inline-reply">${escapeHtml(aiText)}</div>
        <div class="preset-chips" style="margin-top: 14px; margin-bottom: 14px;">
          <button type="button" class="preset-chip inline-qa-chip" data-q="Find all security vulnerabilities, unprotected endpoints, or risky patterns with exact file paths and line numbers.">Security &amp; Bugs</button>
          <button type="button" class="preset-chip inline-qa-chip" data-q="Show me the exact current code and replacement code for the highest-severity issue.">Exact Code Fix</button>
          <button type="button" class="preset-chip inline-qa-chip" data-q="What unit tests should I write first for this project?">Testing Plan</button>
        </div>
        <div id="inline-qa-thread" class="chat-thread hidden"></div>
        <form id="inline-qa-form" class="form-row" style="gap: 8px;">
          <input type="text" id="inline-qa-input" class="form-input" style="flex: 1;" placeholder="Ask a follow-up question about this repository…" required />
          <button type="submit" class="btn btn-primary" id="inline-qa-btn">Send ↑</button>
        </form>
      </div>
    </div>
  `;

  document.querySelectorAll(".inline-copy-fix").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.getAttribute("data-idx"));
      const code = fixes[idx]?.suggested_code || "";
      if (code && navigator.clipboard) {
        navigator.clipboard.writeText(code);
        btn.textContent = "Copied!";
        setTimeout(() => (btn.textContent = "Copy Fix"), 1500);
      }
    });
  });

  const threadEl = document.getElementById("inline-qa-thread");
  const qaForm = document.getElementById("inline-qa-form");
  const qaInput = document.getElementById("inline-qa-input");
  const qaBtn = document.getElementById("inline-qa-btn");

  const sendInlineQuestion = async (question) => {
    if (!question || !activeReviewData?.review_id) return;
    inlineChatMessages.push({ role: "user", content: question });
    threadEl.classList.remove("hidden");
    threadEl.innerHTML = inlineChatMessages
      .map((msg) => `<div class="chat-msg ${msg.role === "user" ? "chat-msg-user" : "chat-msg-ai"}">${msg.role === "assistant" ? formatInlineReplyHtml(msg.content) : escapeHtml(msg.content)}</div>`)
      .join("") + `<div class="chat-msg chat-msg-ai">Thinking…</div>`;
    threadEl.scrollTop = threadEl.scrollHeight;
    if (qaBtn) qaBtn.disabled = true;

    try {
      const res = await askReviewQuestion(activeReviewData.review_id, question, inlineChatMessages.slice(-6));
      inlineChatMessages.push({ role: "assistant", content: res.answer || "No answer returned." });
      const engineEl = document.getElementById("inline-qa-engine");
      if (engineEl && res.engine) engineEl.textContent = res.engine;
    } catch (err) {
      inlineChatMessages.push({ role: "assistant", content: `Error: ${err.message}` });
    } finally {
      if (qaBtn) qaBtn.disabled = false;
      threadEl.innerHTML = inlineChatMessages
        .map((msg) => `<div class="chat-msg ${msg.role === "user" ? "chat-msg-user" : "chat-msg-ai"}">${msg.role === "assistant" ? formatInlineReplyHtml(msg.content) : escapeHtml(msg.content)}</div>`)
        .join("");
      threadEl.scrollTop = threadEl.scrollHeight;
    }
  };

  qaForm?.addEventListener("submit", (e) => {
    e.preventDefault();
    const q = qaInput.value.trim();
    if (!q) return;
    qaInput.value = "";
    sendInlineQuestion(q);
  });

  document.querySelectorAll(".inline-qa-chip").forEach((chip) => {
    chip.addEventListener("click", () => sendInlineQuestion(chip.getAttribute("data-q")));
  });
}

async function runInlineAudit(target, isFile = false) {
  const label = isFile ? target.name : target;
  let step = 0;
  renderProcessingStepper(label, step);
  const timer = setInterval(() => {
    step = Math.min(step + 1, 3);
    renderProcessingStepper(label, step);
  }, 1600);

  const maxFiles = Number(heroMaxFilesEl?.value || 25);
  if (heroBtn) heroBtn.disabled = true;
  try {
    const data = isFile ? await uploadReview(target, maxFiles) : await postReview(target, maxFiles);
    clearInterval(timer);
    saveToHistory(data);
    saveFullReviewToStorage(data);
    renderNav("home");
    loadHomeSummary();
    renderInlineAuditResult(data);
    workspaceEl?.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (err) {
    clearInterval(timer);
    if (workspaceEl) {
      workspaceEl.classList.remove("hidden");
      workspaceEl.innerHTML = `<div class="alert alert-error"><strong>Inspection failed:</strong> ${escapeHtml(err.message)}</div>`;
    }
  } finally {
    if (heroBtn) heroBtn.disabled = false;
  }
}

let directChatHistory = [];

function openDirectChatPanel() {
  if (!workspaceEl) return;
  activeReviewData = null;
  workspaceEl.classList.remove("hidden");
  const bubbles = directChatHistory.length
    ? directChatHistory
        .map((msg) => `<div class="chat-msg ${msg.role === "user" ? "chat-msg-user" : "chat-msg-ai"}">${msg.role === "assistant" ? formatInlineReplyHtml(msg.content) : escapeHtml(msg.content)}</div>`)
        .join("")
    : `<div class="chat-msg chat-msg-ai">Hi! I am <strong>Critique AI (Groq 120B)</strong>. Ask me any coding, security, or architecture question below — or paste a GitHub URL / drop a file above for a full repo audit.</div>`;

  workspaceEl.innerHTML = `
    <div class="card" style="margin-bottom: 20px;">
      <div class="card-header">
        <h2>Critique GenAI</h2>
        <span class="badge badge-tool" id="direct-chat-engine">Groq 120B · Ready</span>
      </div>
      <div class="card-body">
        <div class="preset-chips" style="margin-top: 0; margin-bottom: 12px;">
          <button type="button" class="preset-chip direct-ai-chip" data-q="What are the top 5 security vulnerabilities to check in a Python FastAPI backend?">FastAPI Security Checklist</button>
          <button type="button" class="preset-chip direct-ai-chip" data-q="How do I prevent path traversal and SSRF vulnerabilities in Python?">Path Traversal &amp; SSRF Fix</button>
          <button type="button" class="preset-chip direct-ai-chip" data-q="Explain how Critique's 95.16% ML model and Groq 120B work together.">How Critique AI Works</button>
        </div>
        <div id="direct-chat-thread" class="chat-thread">${bubbles}</div>
        <form id="direct-chat-form" class="form-row" style="gap: 8px;">
          <input type="text" id="direct-chat-input" class="form-input" style="flex: 1;" placeholder="Ask Critique GenAI (Groq 120B) anything…" required />
          <button type="submit" class="btn btn-primary" id="direct-chat-send-btn">Send ↑</button>
        </form>
      </div>
    </div>
  `;

  document.querySelectorAll(".direct-ai-chip").forEach((chip) => {
    chip.addEventListener("click", () => runDirectHeroChat(chip.getAttribute("data-q")));
  });
  const dForm = document.getElementById("direct-chat-form");
  const dInput = document.getElementById("direct-chat-input");
  dForm?.addEventListener("submit", (e) => {
    e.preventDefault();
    const q = dInput.value.trim();
    if (!q) return;
    dInput.value = "";
    runDirectHeroChat(q);
  });
  dInput?.focus();
}

if (new URLSearchParams(window.location.search).get("ai") === "1") {
  openDirectChatPanel();
}

async function runDirectHeroChat(question) {
  if (!workspaceEl) return;
  directChatHistory.push({ role: "user", content: question });
  workspaceEl.classList.remove("hidden");

  const renderDirectThread = (pending = false) => {
    const bubbles = directChatHistory
      .map((msg) => `<div class="chat-msg ${msg.role === "user" ? "chat-msg-user" : "chat-msg-ai"}">${msg.role === "assistant" ? formatInlineReplyHtml(msg.content) : escapeHtml(msg.content)}</div>`)
      .join("");
    workspaceEl.innerHTML = `
      <div class="card" style="margin-bottom: 20px;">
        <div class="card-header">
          <h2>Critique GenAI</h2>
          <span class="badge badge-tool" id="direct-chat-engine">Groq 120B · Direct AI</span>
        </div>
        <div class="card-body">
          <div id="direct-chat-thread" class="chat-thread">${bubbles}${pending ? '<div class="chat-msg chat-msg-ai">Thinking…</div>' : ""}</div>
          <form id="direct-chat-form" class="form-row" style="gap: 8px;">
            <input type="text" id="direct-chat-input" class="form-input" style="flex: 1;" placeholder="Ask Critique GenAI (Groq 120B) anything…" required />
            <button type="submit" class="btn btn-primary" id="direct-chat-send-btn">Send ↑</button>
          </form>
        </div>
      </div>
    `;
    const th = document.getElementById("direct-chat-thread");
    if (th) th.scrollTop = th.scrollHeight;
    const dForm = document.getElementById("direct-chat-form");
    const dInput = document.getElementById("direct-chat-input");
    dForm?.addEventListener("submit", (e) => {
      e.preventDefault();
      const q = dInput.value.trim();
      if (!q) return;
      dInput.value = "";
      runDirectHeroChat(q);
    });
  };

  renderDirectThread(true);
  if (heroBtn) heroBtn.disabled = true;
  try {
    const res = await postDirectChat(question, directChatHistory.slice(-6));
    directChatHistory.push({ role: "assistant", content: res.answer || "No answer returned." });
    renderDirectThread(false);
    const eng = document.getElementById("direct-chat-engine");
    if (eng && res.engine) eng.textContent = res.engine;
  } catch (err) {
    directChatHistory.push({ role: "assistant", content: `Error: ${err.message}` });
    renderDirectThread(false);
  } finally {
    if (heroBtn) heroBtn.disabled = false;
  }
}

if (heroInput && heroBtn) {
  const launchRepo = () => {
    const text = heroInput.value.trim();
    if (!text) {
      heroInput.focus();
      return;
    }
    const isRepoUrl = /^https?:\/\/(www\.)?(github\.com|gitlab\.com|bitbucket\.org|codeberg\.org)\//i.test(text);
    if (isRepoUrl) {
      directChatHistory = [];
      runInlineAudit(text, false);
      return;
    }
    heroInput.value = "";
    if (activeReviewData?.review_id) {
      const qaInput = document.getElementById("inline-qa-input");
      const qaForm = document.getElementById("inline-qa-form");
      if (qaInput && qaForm) {
        qaInput.value = text;
        qaForm.dispatchEvent(new Event("submit", { cancelable: true }));
        return;
      }
    }
    runDirectHeroChat(text);
  };
  heroBtn.addEventListener("click", launchRepo);
  heroInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      launchRepo();
    }
  });
}

if (heroUploadBtn && heroFileInput) {
  heroUploadBtn.addEventListener("click", () => heroFileInput.click());
  heroFileInput.addEventListener("change", () => {
    const file = heroFileInput.files?.[0];
    if (file) runInlineAudit(file, true);
    heroFileInput.value = "";
  });
}

const dropZone = document.getElementById("hero-drop-zone");
if (dropZone) {
  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.style.borderColor = "var(--verily-cobalt)";
  });
  dropZone.addEventListener("dragleave", () => {
    dropZone.style.borderColor = "";
  });
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.style.borderColor = "";
    const file = e.dataTransfer?.files?.[0];
    if (file) runInlineAudit(file, true);
  });
}

document.querySelectorAll(".sample-chip[data-repo]").forEach((chip) => {
  chip.addEventListener("click", () => {
    const repo = chip.getAttribute("data-repo");
    if (repo && heroInput) {
      heroInput.value = repo;
      runInlineAudit(repo, false);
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
