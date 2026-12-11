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
    };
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
})();
