(function () {
  "use strict";

  let pending = null;

  function restoreScroll() {
    if (!pending || Date.now() > pending.expiresAt) {
      pending = null;
      return;
    }

    const current = window.location.pathname + window.location.search + window.location.hash;
    if (current !== pending.destination) return;

    window.scrollTo(pending.x, pending.y);
  }

  function cancelPendingRestore() {
    pending = null;
  }

  document.addEventListener("click", function (event) {
    const link = event.target.closest("a.app-preserve-scroll-link");
    if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }

    const destination = new URL(link.href, window.location.href);
    pending = {
      x: window.scrollX,
      y: window.scrollY,
      destination: destination.pathname + destination.search + destination.hash,
      expiresAt: Date.now() + 2000,
    };

    // Dash may update the URL and replace the page content in separate steps.
    // Restore after the browser's anchor action and again as those updates settle.
    [0, 100, 250, 500, 1000, 1600].forEach(function (delay) {
      window.setTimeout(restoreScroll, delay);
    });
  }, true);

  const observer = new MutationObserver(function () {
    if (pending) restoreScroll();
  });

  observer.observe(document.body, { childList: true, subtree: true });
  window.addEventListener("hashchange", restoreScroll);
  window.addEventListener("popstate", restoreScroll);
  window.addEventListener("wheel", cancelPendingRestore, { passive: true });
  window.addEventListener("touchstart", cancelPendingRestore, { passive: true });
  window.addEventListener("pointerdown", cancelPendingRestore, true);
  window.addEventListener("keydown", cancelPendingRestore, true);
})();
