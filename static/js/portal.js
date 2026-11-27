(() => {
  const shell = document.querySelector("[data-app-shell]");
  if (shell) {
    const toggle = shell.querySelector("[data-nav-toggle]");
    const navigation = shell.querySelector("#portal-navigation");
    const main = shell.querySelector(".main-area");
    const scrim = shell.querySelector("[data-nav-close]");
    const closeButton = navigation.querySelector("[data-nav-dismiss]");
    const mobile = window.matchMedia("(max-width: 920px)");

    function updateMenu(open, returnFocus = false) {
      const showing = mobile.matches && open;
      shell.toggleAttribute("data-menu-open", showing);
      navigation.inert = mobile.matches && !showing;
      main.inert = showing;
      toggle.setAttribute("aria-expanded", String(showing));
      toggle.setAttribute("aria-label", showing ? "Close navigation" : "Open navigation");
      if (showing) {
        window.requestAnimationFrame(() => {
          if (shell.hasAttribute("data-menu-open")) closeButton.focus();
        });
      } else if (returnFocus && mobile.matches) {
        toggle.focus();
      }
    }

    const collapseButton = shell.querySelector("[data-nav-collapse]");
    const desktop = window.matchMedia("(min-width: 921px)");
    function setCollapsed(collapsed, persist) {
      shell.setAttribute("data-sidebar", collapsed ? "collapsed" : "expanded");
      if (collapseButton) {
        collapseButton.setAttribute("aria-pressed", String(collapsed));
        collapseButton.setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
      }
      if (persist) {
        try { localStorage.setItem("bizsuite.sidebar", collapsed ? "collapsed" : "expanded"); } catch (error) { /* storage unavailable */ }
      }
    }
    let storedState = "";
    try { storedState = localStorage.getItem("bizsuite.sidebar") || ""; } catch (error) { storedState = ""; }
    setCollapsed(storedState === "collapsed", false);
    if (collapseButton) {
      collapseButton.addEventListener("click", () => setCollapsed(shell.getAttribute("data-sidebar") !== "collapsed", true));
    }
    void desktop;

    shell.setAttribute("data-menu-ready", "");
    updateMenu(false);
    mobile.addEventListener("change", () => updateMenu(false));
    toggle.addEventListener("click", () => updateMenu(toggle.getAttribute("aria-expanded") !== "true", true));
    closeButton.addEventListener("click", () => updateMenu(false, true));
    scrim.addEventListener("click", () => updateMenu(false, true));
    document.addEventListener("keydown", (event) => {
      if (!shell.hasAttribute("data-menu-open")) return;
      if (event.key === "Escape") {
        event.preventDefault();
        updateMenu(false, true);
      } else if (event.key === "Tab") {
        const controls = navigation.querySelectorAll("a[href], button:not(:disabled)");
        const first = controls[0];
        const last = controls[controls.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first.focus();
        }
      }
    });
  }

  const dialog = document.getElementById("portal-confirm");
  const submitStatus = document.getElementById("portal-submit-status");
  const confirmed = new WeakSet();
  let pending = null;

  if (dialog) {
    dialog.addEventListener("close", () => {
      const action = pending;
      pending = null;
      if (!action || !action.form.isConnected) return;
      if (dialog.returnValue !== "confirm") {
        (action.submitter || action.focus)?.focus();
        return;
      }
      confirmed.add(action.form);
      try {
        action.form.requestSubmit(action.submitter || undefined);
      } finally {
        confirmed.delete(action.form);
      }
    });
  }

  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement) || event.defaultPrevented) return;
    if (form.dataset.submitBusy) {
      event.preventDefault();
      return;
    }
    const message = form.dataset.confirm;
    if (message && !confirmed.has(form)) {
      if (typeof dialog?.showModal === "function") {
        event.preventDefault();
        if (dialog.open) return;
        pending = { form, submitter: event.submitter, focus: document.activeElement };
        dialog.returnValue = "cancel";
        dialog.querySelector("#confirm-body").textContent = message;
        dialog.querySelector("[data-confirm-submit]").textContent = form.dataset.confirmLabel || "Confirm";
        dialog.showModal();
        return;
      }
      if (!window.confirm(message)) {
        event.preventDefault();
        return;
      }
    }
    if (!form.hasAttribute("data-progress")) return;
    form.dataset.submitBusy = "true";
    form.setAttribute("aria-busy", "true");
    if (submitStatus) submitStatus.textContent = "Submitting. Please wait.";
    const button = event.submitter;
    if (button) {
      button.setAttribute("aria-disabled", "true");
      button.setAttribute("data-submitting", "");
    }
  });

  (document.querySelector(".ui-error-summary") || document.querySelector(".ui-field-invalid [aria-invalid=true]"))?.focus();

  window.addEventListener("pageshow", () => {
    if (submitStatus) submitStatus.textContent = "";
    document.querySelectorAll("form[data-submit-busy]").forEach((form) => {
      delete form.dataset.submitBusy;
      form.removeAttribute("aria-busy");
      form.querySelectorAll("[data-submitting]").forEach((button) => {
        button.removeAttribute("data-submitting");
        button.removeAttribute("aria-disabled");
      });
    });
  });
})();
