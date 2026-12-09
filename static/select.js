/* Dropdowns in the site's style.
   Every <select class="guess-input"> stays a real <select> (forms, validation,
   labels and other scripts keep working); only its option list is replaced by a
   menu that looks like the language menu. The menu is rebuilt from the select's
   current options each time it opens, so options added later by JS show up.
   Touch screens keep the native picker, which fits phones better. */
(function () {
  const coarse = window.matchMedia("(pointer: coarse)");
  const canPopover = typeof HTMLElement !== "undefined" && "popover" in HTMLElement.prototype;
  let menu = null;     // the open menu element
  let owner = null;    // the <select> it belongs to

  function enhanced(el) {
    return el instanceof HTMLSelectElement && el.classList.contains("guess-input")
      && !el.multiple && el.size <= 1 && !el.disabled && !coarse.matches;
  }

  function options() {
    return Array.from(menu.querySelectorAll('[role="option"]:not([aria-disabled="true"])'));
  }

  function place() {
    if (!menu || !owner) return;
    const r = owner.getBoundingClientRect();
    const gap = 4;
    menu.style.minWidth = r.width + "px";
    menu.style.left = Math.max(8, Math.min(r.left, window.innerWidth - menu.offsetWidth - 8)) + "px";
    const below = window.innerHeight - r.bottom - gap - 8;
    const above = r.top - gap - 8;
    const height = menu.scrollHeight;
    if (height > below && above > below) {
      menu.style.maxHeight = Math.min(above, 320) + "px";
      menu.style.top = Math.max(8, r.top - gap - Math.min(height, above, 320)) + "px";
    } else {
      menu.style.maxHeight = Math.min(below, 320) + "px";
      menu.style.top = r.bottom + gap + "px";
    }
  }

  function close(refocus) {
    if (!menu) return;
    const sel = owner;
    if (canPopover && menu.matches(":popover-open")) menu.hidePopover();
    menu.remove();
    menu = owner = null;
    if (sel) {
      sel.setAttribute("aria-expanded", "false");
      if (refocus) sel.focus();
    }
  }

  function choose(sel, index) {
    if (sel.selectedIndex !== index) {
      sel.selectedIndex = index;
      sel.dispatchEvent(new Event("input", { bubbles: true }));
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    }
    close(true);
  }

  function open(sel) {
    close(false);
    owner = sel;
    menu = document.createElement("div");
    menu.className = "select-menu";
    menu.setAttribute("role", "listbox");
    const label = sel.labels && sel.labels[0] ? sel.labels[0].textContent.trim() : sel.getAttribute("aria-label");
    if (label) menu.setAttribute("aria-label", label);
    if (canPopover) menu.popover = "manual";

    Array.from(sel.options).forEach((opt, i) => {
      if (opt.hidden) return;
      const item = document.createElement("div");
      item.className = "select-option";
      item.setAttribute("role", "option");
      item.tabIndex = -1;
      item.textContent = opt.textContent;
      item.setAttribute("aria-selected", String(i === sel.selectedIndex));
      if (opt.disabled) item.setAttribute("aria-disabled", "true");
      else item.addEventListener("click", () => choose(sel, i));
      item.dataset.index = i;
      menu.appendChild(item);
    });

    // Inside a modal <dialog> the rest of the page is inert: keep the menu in it
    (sel.closest("dialog") || document.body).appendChild(menu);
    if (canPopover) menu.showPopover();
    sel.setAttribute("aria-expanded", "true");
    place();
    const current = menu.querySelector('[aria-selected="true"]:not([aria-disabled="true"])') || options()[0];
    if (current) { current.focus({ preventScroll: true }); current.scrollIntoView({ block: "nearest" }); }
  }

  function move(step) {
    const items = options();
    if (!items.length) return;
    let i = items.indexOf(document.activeElement);
    i = step === "first" ? 0 : step === "last" ? items.length - 1
      : Math.max(0, Math.min(items.length - 1, (i < 0 ? 0 : i + step)));
    items[i].focus();
    items[i].scrollIntoView({ block: "nearest" });
  }

  // Open instead of the native list
  document.addEventListener("mousedown", (e) => {
    if (e.button !== 0 || !enhanced(e.target)) return;
    e.preventDefault();
    e.target.focus();
    if (owner === e.target) close(false); else open(e.target);
  });

  document.addEventListener("keydown", (e) => {
    if (menu && menu.contains(e.target)) {
      const keys = { ArrowDown: 1, ArrowUp: -1, Home: "first", End: "last", PageDown: 5, PageUp: -5 };
      if (e.key in keys) { e.preventDefault(); move(keys[e.key]); }
      else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        if (e.target.getAttribute("aria-disabled") !== "true") choose(owner, Number(e.target.dataset.index));
      } else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
      else if (e.key === "Tab") { e.preventDefault(); close(true); }
      else if (e.key.length === 1) {   // type a letter: jump to the next option starting with it
        const items = options();
        const start = items.indexOf(document.activeElement) + 1;
        const ch = e.key.toLowerCase();
        const hit = items.slice(start).concat(items.slice(0, start))
          .find((it) => it.textContent.trim().toLowerCase().startsWith(ch));
        if (hit) { hit.focus(); hit.scrollIntoView({ block: "nearest" }); }
      }
      return;
    }
    if (!enhanced(e.target)) return;
    if (e.key === "Enter" || e.key === " " || e.key === "F4" || (e.altKey && (e.key === "ArrowDown" || e.key === "ArrowUp"))) {
      e.preventDefault();
      open(e.target);
    }
  }, true);

  document.addEventListener("pointerdown", (e) => {
    if (menu && !menu.contains(e.target) && e.target !== owner) close(false);
  });
  window.addEventListener("resize", () => close(false));
  document.addEventListener("scroll", (e) => {
    if (menu && !menu.contains(e.target)) place();
  }, true);
})();
