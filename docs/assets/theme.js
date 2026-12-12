(function () {
  "use strict";

  const STORAGE_KEY = "ai-digest-theme";
  const root = document.documentElement;

  function getPreferredTheme() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved === "dark" || saved === "light") return saved;
    } catch (_) {
      // ignore storage errors
    }
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    const isDark = theme === "dark";
    const themeToggle = document.getElementById("theme-toggle");
    const themeStatusText = document.getElementById("theme-status-text");
    if (themeToggle) {
      themeToggle.checked = isDark;
    }
    if (themeStatusText) {
      themeStatusText.textContent = isDark ? "ダークモード" : "ライトモード";
    }
  }

  applyTheme(getPreferredTheme());

  document.addEventListener("DOMContentLoaded", function () {
    applyTheme(getPreferredTheme());

    const themeToggle = document.getElementById("theme-toggle");
    if (themeToggle) {
      themeToggle.addEventListener("change", function () {
        const next = themeToggle.checked ? "dark" : "light";
        try {
          localStorage.setItem(STORAGE_KEY, next);
        } catch (_) {
          // ignore storage errors
        }
        applyTheme(next);
      });
    }

    const settingsWrap = document.getElementById("settings-wrap");
    const settingsBtn = document.getElementById("settings-btn");
    const settingsMenu = document.getElementById("settings-menu");

    if (settingsWrap && settingsBtn && settingsMenu) {
      function setMenuOpen(isOpen) {
        settingsMenu.classList.toggle("open", isOpen);
        settingsBtn.setAttribute("aria-expanded", String(isOpen));
      }

      settingsBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        setMenuOpen(!settingsMenu.classList.contains("open"));
      });

      document.addEventListener("click", function (e) {
        if (!settingsWrap.contains(e.target)) {
          setMenuOpen(false);
        }
      });

      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape") {
          setMenuOpen(false);
        }
      });
    }
  });
})();
