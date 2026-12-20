// Shared navigation — Verily-style Left Sidebar Workspace with Recent Audits
import { initTheme, toggleTheme, getTheme } from "./theme.js";
import { escapeHtml } from "./utils.js";
import { getHistory } from "./storage.js";

// Initialize theme immediately
initTheme();

/**
 * Render the navigation bar into the page.
 * @param {string} activePage - one of: "home", "review", "results", "history", "about"
 */
export function renderNav(activePage) {
  const nav = document.getElementById("main-nav");
  if (!nav) return;

  const links = [
    {
      id: "home",
      label: "Workspace",
      href: "/index.html",
      icon: `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 9l9-7 9 7v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><polyline points="9 22 9 12 15 12 15 22"/></svg>`,
    },
    {
      id: "critique-ai",
      label: "Critique AI",
      href: "/chat.html",
      icon: `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><line x1="12" y1="2" x2="12" y2="22"/><line x1="2" y1="12" x2="22" y2="12"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/><line x1="19.07" y1="4.93" x2="4.93" y2="19.07"/></svg>`,
    },
    {
      id: "review",
      label: "New Audit",
      href: "/review.html",
      icon: `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/></svg>`,
    },
    {
      id: "history",
      label: "Audit History",
      href: "/history.html",
      icon: `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>`,
    },
    {
      id: "about",
      label: "Architecture",
      href: "/about.html",
      icon: `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>`,
    },
  ];

  const linkHtml = links
    .map(
      (l) =>
        `<li><a href="${l.href}" class="${l.id === activePage ? "active" : ""}">${l.icon}<span>${l.label}</span></a></li>`
    )
    .join("");

  const recentItems = (getHistory() || []).slice(0, 5);
  const recentHtml = recentItems.length
    ? recentItems
        .map((item) => {
          const name = item.repo_name || item.repo_url || "Repository Audit";
          const shortName = String(name).replace(/^https?:\/\/github\.com\//, "").slice(0, 26);
          return `<li><a href="/results.html?id=${encodeURIComponent(item.review_id)}" class="sidebar-recent-link" title="${escapeHtml(name)}"><span class="sidebar-dot"></span><span>${escapeHtml(shortName)}</span></a></li>`;
        })
        .join("")
    : `<li class="sidebar-empty">No recent audits yet</li>`;

  const userName = localStorage.getItem("user_name");
  const userIcon = `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>`;
  const authActionHtml = userName
    ? `<div class="user-nav-badge">
        <span class="user-avatar">${userIcon}</span>
        <span class="user-name">${escapeHtml(userName)}</span>
        <button class="btn btn-ghost btn-xs" id="logout-btn" title="Sign out" style="padding: 2px 6px; font-size: 0.75rem;">Logout</button>
       </div>`
    : `<a href="/login.html" class="btn btn-secondary btn-sm" style="padding: 6px 14px; font-size: 0.8125rem;">Sign In</a>`;

  const sunSvg = `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="16.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>`;
  const moonSvg = `<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>`;
  const themeIcon = getTheme() === "dark" ? sunSvg : moonSvg;

  const starburstSvg = `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="12" y1="2" x2="12" y2="22"/><line x1="2" y1="12" x2="22" y2="12"/><line x1="4.93" y1="4.93" x2="19.07" y2="19.07"/><line x1="19.07" y1="4.93" x2="4.93" y2="19.07"/></svg>`;

  nav.innerHTML = `
    <div class="nav-inner">
      <div class="sidebar-top-row">
        <a href="/index.html" class="nav-brand">
          <span class="nav-brand-icon" aria-hidden="true">${starburstSvg}</span>
          <span>Critique</span>
        </a>
        <button class="nav-mobile-toggle" id="nav-mobile-btn" title="Menu" aria-label="Menu">☰</button>
      </div>

      <div class="sidebar-workspace-pill">
        <span class="workspace-avatar">C</span>
        <span class="workspace-name">Engineering Space</span>
        <span class="workspace-tag">91.8% ML</span>
      </div>

      <ul class="nav-center" id="nav-links">
        ${linkHtml}
      </ul>

      <div class="sidebar-section">
        <div class="sidebar-section-label">RECENT AUDITS</div>
        <ul class="sidebar-recent-list">
          ${recentHtml}
        </ul>
      </div>

      <div class="nav-actions">
        ${authActionHtml}
        <button class="theme-toggle" id="theme-toggle-btn" title="Toggle theme" aria-label="Toggle theme">
          <span id="theme-toggle-icon">${themeIcon}</span>
        </button>
      </div>
    </div>
  `;

  // Logout listener
  const logoutBtn = document.getElementById("logout-btn");
  if (logoutBtn) {
    logoutBtn.addEventListener("click", () => {
      localStorage.removeItem("access_token");
      localStorage.removeItem("user_name");
      localStorage.removeItem("user_email");
      window.location.reload();
    });
  }


  // Theme toggle
  document.getElementById("theme-toggle-btn").addEventListener("click", () => {
    toggleTheme();
  });

  // Mobile menu toggle
  document.getElementById("nav-mobile-btn").addEventListener("click", () => {
    document.getElementById("nav-links").classList.toggle("mobile-open");
  });

  // Close mobile menu on link click
  document.querySelectorAll("#nav-links a").forEach((link) => {
    link.addEventListener("click", () => {
      document.getElementById("nav-links").classList.remove("mobile-open");
    });
  });

  // Navbar scroll effect
  let ticking = false;
  window.addEventListener("scroll", () => {
    if (!ticking) {
      requestAnimationFrame(() => {
        if (window.scrollY > 10) {
          nav.classList.add("scrolled");
        } else {
          nav.classList.remove("scrolled");
        }
        ticking = false;
      });
      ticking = true;
    }
  });
}
