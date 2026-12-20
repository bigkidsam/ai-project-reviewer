// Dedicated Critique AI chat page
import { renderNav } from "./nav.js";
import { listReviewsApi, postDirectChat, askReviewQuestion, postReview } from "./api.js";
import { getHistory, saveToHistory, saveFullReviewToStorage } from "./storage.js";
import { escapeHtml } from "./utils.js";

renderNav("critique-ai");

const contextSelect = document.getElementById("chat-repo-context");
const modeTitle = document.getElementById("chat-mode-title");
const engineBadge = document.getElementById("chat-engine-badge");
const threadEl = document.getElementById("dedicated-chat-thread");
const chatForm = document.getElementById("dedicated-chat-form");
const chatInput = document.getElementById("dedicated-chat-input");
const sendBtn = document.getElementById("dedicated-chat-send");
const clearBtn = document.getElementById("chat-clear-btn");

let messages = [];

function formatChatHtml(text) {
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

function renderMessages(pending = false) {
  if (!threadEl) return;
  if (messages.length === 0 && !pending) {
    const selectedLabel = contextSelect?.selectedOptions?.[0]?.textContent || "General Engineering AI";
    threadEl.innerHTML = `
      <div class="chat-msg chat-msg-ai">
        Connected to <strong>${escapeHtml(selectedLabel)}</strong>. Ask any question below!
      </div>
    `;
    return;
  }
  const bubbles = messages
    .map(
      (msg) =>
        `<div class="chat-msg ${msg.role === "user" ? "chat-msg-user" : "chat-msg-ai"}">${
          msg.role === "assistant" ? formatChatHtml(msg.content) : escapeHtml(msg.content)
        }</div>`
    )
    .join("");
  threadEl.innerHTML = bubbles + (pending ? `<div class="chat-msg chat-msg-ai">Thinking…</div>` : "");
  threadEl.scrollTop = threadEl.scrollHeight;
}

async function loadRepoContexts() {
  if (!contextSelect) return;
  let items = [];
  try {
    const res = await listReviewsApi({ limit: 15, sortBy: "date_desc" });
    if (res && Array.isArray(res.items)) items = res.items;
  } catch (err) {
    console.debug("Falling back to local history for chat context:", err);
    items = getHistory() || [];
  }

  for (const item of items) {
    const id = item.review_id;
    const name = item.repository_metadata?.name || item.repo_name || item.repo_url || id;
    if (!id) continue;
    const opt = document.createElement("option");
    opt.value = id;
    opt.textContent = `Repo: ${String(name).replace(/^https?:\/\/github\.com\//, "")}`;
    contextSelect.appendChild(opt);
  }
}

contextSelect?.addEventListener("change", () => {
  const id = contextSelect.value;
  const label = contextSelect.selectedOptions?.[0]?.textContent || "General Engineering Assistant";
  if (modeTitle) modeTitle.textContent = id ? `Grounded Q&A — ${label}` : "General Engineering Assistant";
  if (engineBadge) engineBadge.textContent = id ? "Groq 120B · Grounded RAG" : "Groq 120B · Ready";
  messages = [];
  renderMessages(false);
});

clearBtn?.addEventListener("click", () => {
  messages = [];
  renderMessages(false);
});

async function sendQuestion(question) {
  if (!question) return;
  messages.push({ role: "user", content: question });
  renderMessages(true);
  if (sendBtn) sendBtn.disabled = true;

  try {
    const urlMatch = question.match(/https?:\/\/(?:www\.)?(?:github\.com|gitlab\.com|bitbucket\.org|codeberg\.org)\/[^\s]+/i);
    if (urlMatch) {
      const repoUrl = urlMatch[0].replace(/[),.;]+$/, "");
      const auditRes = await postReview(repoUrl, 25);
      saveToHistory(auditRes);
      saveFullReviewToStorage(auditRes);
      if (contextSelect && auditRes.review_id) {
        const opt = document.createElement("option");
        opt.value = auditRes.review_id;
        const name = auditRes.repository_metadata?.name || repoUrl;
        opt.textContent = `Repo: ${String(name).replace(/^https?:\/\/github\.com\//, "")}`;
        contextSelect.appendChild(opt);
        contextSelect.value = auditRes.review_id;
        if (modeTitle) modeTitle.textContent = `Grounded Q&A — ${opt.textContent}`;
        if (engineBadge) engineBadge.textContent = "Groq 120B · Grounded RAG";
      }
      const total = Math.round(Number(auditRes.scorecard?.weighted_total ?? 0));
      const tier = String(auditRes.metrics?.predicted_quality_label || "moderate").toUpperCase();
      const reply = `Audit Complete — Score: ${total}/100 (ML Tier: ${tier})\n\n${auditRes.ai_review || ""}`;
      messages.push({ role: "assistant", content: reply });
    } else {
      const reviewId = contextSelect?.value || "";
      const compactHistory = messages.slice(-6).map((m) => ({
        role: m.role,
        content: String(m.content || "").slice(0, 1500),
      }));
      const res = reviewId
        ? await askReviewQuestion(reviewId, question, compactHistory)
        : await postDirectChat(question, compactHistory);
      messages.push({ role: "assistant", content: res.answer || "No answer returned." });
      if (engineBadge && res.engine) engineBadge.textContent = res.engine;
    }
  } catch (err) {
    messages.push({ role: "assistant", content: `Error: ${err.message}` });
  } finally {
    if (sendBtn) sendBtn.disabled = false;
    renderMessages(false);
    chatInput?.focus();
  }
}

chatForm?.addEventListener("submit", (e) => {
  e.preventDefault();
  const q = chatInput.value.trim();
  if (!q) return;
  chatInput.value = "";
  sendQuestion(q);
});

document.querySelectorAll("#chat-preset-chips .preset-chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    const q = chip.getAttribute("data-q");
    if (q) sendQuestion(q);
  });
});

loadRepoContexts();
chatInput?.focus();
