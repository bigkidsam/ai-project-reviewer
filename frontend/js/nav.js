// Shared navigation bar — glass navbar with theme toggle and mobile menu
import { initTheme, toggleTheme, getTheme } from "./theme.js";
import { escapeHtml } from "./utils.js";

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
    { id: "home", label: "Home", href: "/index.html" },
    { id: "review", label: "New Review", href: "/review.html" },
    { id: "history", label: "History", href: "/history.html" },
    { id: "about", label: "About", href: "/about.html" },
  ];

  const linkHtml = links
    .map(
      (l) =>
        `<li><a href="${l.href}" class="${l.id === activePage ? "active" : ""}">${l.label}</a></li>`
    )
    .join("");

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

  nav.innerHTML = `
    <div class="nav-inner">
      <a href="/index.html" class="nav-brand">
        <span class="nav-brand-icon" aria-hidden="true">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>
        </span>
        <span>Project Reviewer</span>
      </a>
      <ul class="nav-center" id="nav-links">
        ${linkHtml}
      </ul>
      <div class="nav-actions">
        ${authActionHtml}
        <button class="theme-toggle" id="theme-toggle-btn" title="Toggle theme" aria-label="Toggle theme">
          <span id="theme-toggle-icon">${themeIcon}</span>
        </button>
        <button class="nav-mobile-toggle" id="nav-mobile-btn" title="Menu" aria-label="Menu">☰</button>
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
