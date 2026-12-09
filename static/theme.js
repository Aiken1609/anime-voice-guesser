/* Colour mode: "color" (the anime palette) or "dark".
   Until the visitor presses the toggle, the mode follows the system setting
   (prefers-color-scheme) and changes with it; after that, their choice is saved.
   Loaded in <head> without defer so the mode is set before first paint. */
(function () {
  const KEY = "avg-mode";
  const root = document.documentElement;
  const systemDark = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
  let saved = null;
  try { saved = localStorage.getItem(KEY); } catch (e) {}
  if (saved !== "dark" && saved !== "color") saved = null;
  let mode = saved || (systemDark && systemDark.matches ? "dark" : "color");
  root.dataset.mode = mode;

  function label() {
    const key = mode === "dark" ? "themeToLight" : "themeToDark";
    const fallback = mode === "dark" ? "Switch to colour mode" : "Switch to dark mode";
    const text = typeof I18N !== "undefined" ? I18N.t(key) : fallback;
    return text === key ? fallback : text;
  }

  function sync() {
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) => {
      btn.setAttribute("aria-pressed", String(mode === "dark"));
      btn.setAttribute("aria-label", label());
      btn.title = label();
    });
  }

  function apply(next) {
    mode = next;
    root.dataset.mode = mode;
    sync();
  }

  function set(next) {
    saved = next;
    try { localStorage.setItem(KEY, next); } catch (e) {}
    apply(next);
  }

  // Follow the system while the visitor has not picked a mode themselves
  if (systemDark && systemDark.addEventListener) {
    systemDark.addEventListener("change", (e) => { if (!saved) apply(e.matches ? "dark" : "color"); });
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-theme-toggle]").forEach((btn) =>
      btn.addEventListener("click", () => set(mode === "dark" ? "color" : "dark")));
    sync();
    if (typeof I18N !== "undefined") I18N.onChange(sync);

    // Navbar account menu (<details>): close on outside click and on Escape
    document.addEventListener("click", (e) => {
      document.querySelectorAll(".account-menu[open]").forEach((m) => { if (!m.contains(e.target)) m.open = false; });
    });
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      document.querySelectorAll(".account-menu[open]").forEach((m) => { m.open = false; m.querySelector("summary").focus(); });
    });
  });
})();
