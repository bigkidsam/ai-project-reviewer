// Utility functions — formatters, color mappers, helpers

/**
 * Format an ISO date string to a readable format.
 * @param {string} isoString
 * @returns {string}
 */
export function formatDate(isoString) {
  if (!isoString) return "—";
  const d = new Date(isoString);
  return d.toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * Get severity badge class.
 * @param {string} severity
 * @returns {string}
 */
export function severityClass(severity) {
  const s = (severity || "low").toLowerCase();
  return `badge-${s}`;
}

/**
 * Get a color for a score value (0-100).
 * @param {number} score
 * @returns {string} CSS color
 */
export function scoreColor(score) {
  if (score >= 80) return "#10b981";
  if (score >= 60) return "#f59e0b";
  if (score >= 40) return "#f97316";
  return "#ef4444";
}

/**
 * Map scorecard category key to display name.
 */
const CATEGORY_LABELS = {
  code_quality: "Code Quality",
  architecture: "Architecture",
  documentation: "Documentation",
  security: "Security",
  performance: "Performance",
  ui_ux: "UI / UX",
  innovation: "Innovation",
  testing: "Testing",
};

/**
 * Category colors for scorecard bars.
 */
const CATEGORY_COLORS = {
  code_quality: "#4361ee",
  architecture: "#7c3aed",
  documentation: "#0891b2",
  security: "#dc2626",
  performance: "#ea580c",
  ui_ux: "#d946ef",
  innovation: "#0d9488",
  testing: "#2563eb",
};

export function categoryLabel(key) {
  return CATEGORY_LABELS[key] || key;
}

export function categoryColor(key) {
  return CATEGORY_COLORS[key] || "#6b7280";
}

/**
 * Escape HTML to prevent XSS.
 * @param {string} str
 * @returns {string}
 */
export function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

/**
 * Truncate a string to maxLen with ellipsis.
 */
export function truncate(str, maxLen = 80) {
  if (!str || str.length <= maxLen) return str || "";
  return str.slice(0, maxLen) + "…";
}

/**
 * Safely get nested property.
 */
export function safeGet(obj, path, fallback = "—") {
  const keys = path.split(".");
  let val = obj;
  for (const key of keys) {
    val = val?.[key];
    if (val === undefined || val === null) return fallback;
  }
  return val;
}

function formatInlineMarkdown(escapedLine) {
  return escapedLine
    .replace(/&lt;br\s*\/?&gt;/gi, "<br>")
    .replace(/`([^`\n]+)`/g, '<code style="padding:1px 5px;border-radius:4px;background:rgba(148,163,184,0.16);font-size:0.9em;">$1</code>')
    .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, "$1<em>$2</em>");
}

function renderMarkdownBlock(prose) {
  const lines = String(prose || "").split(/\r?\n/);
  const out = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    if (/^---+$/.test(trimmed)) {
      out.push('<hr style="border:none;border-top:1px solid rgba(148,163,184,0.2);margin:10px 0;">');
      i += 1;
      continue;
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      const level = Math.min(headingMatch[1].length + 1, 5);
      out.push(`<h${level} style="margin:12px 0 6px;font-size:${level <= 3 ? "1.05em" : "0.98em"};font-weight:700;">${formatInlineMarkdown(escapeHtml(headingMatch[2]))}</h${level}>`);
      i += 1;
      continue;
    }

    if (
      trimmed.startsWith("|") &&
      i + 1 < lines.length &&
      /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1])
    ) {
      const parseRow = (rowStr) =>
        rowStr
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => formatInlineMarkdown(escapeHtml(c.trim())));
      const headers = parseRow(line);
      i += 2;
      const bodyRows = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        bodyRows.push(parseRow(lines[i]));
        i += 1;
      }
      const thead = `<thead><tr>${headers.map((h) => `<th style="text-align:left;padding:8px 10px;border-bottom:1px solid rgba(148,163,184,0.3);font-weight:600;">${h}</th>`).join("")}</tr></thead>`;
      const tbody = `<tbody>${bodyRows.map((r) => `<tr>${r.map((c) => `<td style="padding:8px 10px;border-bottom:1px solid rgba(148,163,184,0.14);vertical-align:top;">${c}</td>`).join("")}</tr>`).join("")}</tbody>`;
      out.push(`<div style="overflow-x:auto;margin:10px 0;"><table style="width:100%;border-collapse:collapse;font-size:0.9em;">${thead}${tbody}</table></div>`);
      continue;
    }

    if (trimmed.startsWith(">")) {
      const quoteLines = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(formatInlineMarkdown(escapeHtml(lines[i].trim().replace(/^>\s?/, ""))));
        i += 1;
      }
      out.push(`<blockquote style="margin:8px 0;padding:8px 12px;border-left:3px solid rgba(16,185,129,0.65);background:rgba(148,163,184,0.08);border-radius:0 6px 6px 0;">${quoteLines.join("<br>")}</blockquote>`);
      continue;
    }

    if (/^([-*•])\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^([-*•])\s+/.test(lines[i].trim())) {
        items.push(`<li>${formatInlineMarkdown(escapeHtml(lines[i].trim().replace(/^([-*•])\s+/, "")))}</li>`);
        i += 1;
      }
      out.push(`<ul style="margin:6px 0 10px;padding-left:20px;line-height:1.55;">${items.join("")}</ul>`);
      continue;
    }

    if (/^\d+\.\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(`<li>${formatInlineMarkdown(escapeHtml(lines[i].trim().replace(/^\d+\.\s+/, "")))}</li>`);
        i += 1;
      }
      out.push(`<ol style="margin:6px 0 10px;padding-left:20px;line-height:1.55;">${items.join("")}</ol>`);
      continue;
    }

    const paraLines = [];
    while (
      i < lines.length &&
      lines[i].trim() &&
      !/^(#{1,4}\s+|---+$|>|[-*•]\s+|\d+\.\s+|\|)/.test(lines[i].trim())
    ) {
      paraLines.push(formatInlineMarkdown(escapeHtml(lines[i])));
      i += 1;
    }
    out.push(`<p style="margin:6px 0;line-height:1.6;">${paraLines.join("<br>")}</p>`);
  }

  return out.join("");
}

/**
 * Render Markdown text safely into clean HTML (headings, tables, lists, code blocks, bold/italic).
 * @param {string} text
 * @returns {string}
 */
export function renderMarkdownHtml(text) {
  const parts = String(text || "").split(/```([a-zA-Z0-9_-]*)\r?\n([\s\S]*?)```/g);
  let html = "";
  for (let i = 0; i < parts.length; i += 3) {
    const prose = parts[i] || "";
    if (prose.trim()) html += renderMarkdownBlock(prose);
    if (i + 2 < parts.length) {
      const code = parts[i + 2] || "";
      html += `<pre style="margin:8px 0;padding:10px 12px;border-radius:8px;overflow-x:auto;background:rgba(15,23,42,0.75);border:1px solid rgba(148,163,184,0.2);"><code>${escapeHtml(code)}</code></pre>`;
    }
  }
  return html || escapeHtml(text || "");
}
