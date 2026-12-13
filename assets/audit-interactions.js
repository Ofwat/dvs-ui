(() => {
  "use strict";

  const endpoint = "/audit/interaction";

  function send(eventType, element, file) {
    if (!(element instanceof Element)) return;
    let targetId = typeof element.id === "string" ? element.id.slice(0, 128) : "";
    if (!targetId && element instanceof HTMLAnchorElement) {
      const destination = new URL(element.href, window.location.href);
      if (destination.origin === window.location.origin) targetId = `link:${destination.pathname}`.slice(0, 128);
    }
    const payload = {
      event_type: eventType,
      page_path: window.location.pathname,
      target_id: targetId,
      target_type: `${element.tagName.toLowerCase()}${element instanceof HTMLInputElement ? `:${element.type}` : ""}`,
      target_label: (element.getAttribute("aria-label") || element.innerText || element.title ||
        (element instanceof HTMLInputElement && ["button", "submit", "reset"].includes(element.type) ? element.value : "") || "").trim().slice(0, 160),
    };
    if (eventType === "control_change" && element instanceof HTMLInputElement && element.type === "text") {
      payload.input_value = element.value.slice(0, 500);
    } else if (eventType === "control_change" && element instanceof HTMLTextAreaElement) {
      payload.input_value = element.value.slice(0, 500);
    }
    if (eventType === "user_error_displayed") {
      payload.error_message = (element.innerText || element.textContent || "").trim().slice(0, 500);
    }
    if (file instanceof File) {
      payload.filename = file.name.slice(0, 255);
      payload.file_size_bytes = file.size;
    }
    fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      credentials: "same-origin",
      mode: "same-origin",
      keepalive: true,
    }).catch(() => {});
  }

  document.addEventListener("click", (event) => {
    const element = event.target instanceof Element
      ? event.target.closest("a, button, input, select, summary, [role='button']")
      : null;
    if (element) send("click", element);
  }, true);

  document.addEventListener("change", (event) => {
    const element = event.target;
    if (!(element instanceof HTMLInputElement || element instanceof HTMLSelectElement || element instanceof HTMLTextAreaElement)) return;
    const file = element instanceof HTMLInputElement && element.type === "file" ? element.files?.[0] : null;
    send("control_change", element, file);
  }, true);

  const reportedErrors = new WeakMap();
  function reportVisibleErrors() {
    document.querySelectorAll(".govuk-error-summary, .govuk-error-message").forEach((element) => {
      if (!(element instanceof HTMLElement) || element.getClientRects().length === 0) return;
      const message = (element.innerText || element.textContent || "").trim();
      if (!message || reportedErrors.get(element) === message) return;
      reportedErrors.set(element, message);
      send("user_error_displayed", element);
    });
  }
  new MutationObserver(reportVisibleErrors).observe(document.documentElement, {
    childList: true, subtree: true, characterData: true, attributes: true,
  });
  reportVisibleErrors();
})();
