(() => {
  const reconnectTimeoutMs = 120_000;
  const retryIntervalMs = 1_000;
  let active = false;

  function showReconnectTimeout(banner) {
    const title = banner.querySelector(".govuk-notification-banner__title");
    const message = banner.querySelector(".govuk-notification-banner__content .govuk-body");
    if (title) title.textContent = "The dashboard is taking longer than expected to restart";
    if (message) {
      message.textContent = "If this page does not reload, close and reopen Validation Service.";
    }
  }

  async function waitForUpdatedDashboard(banner, version, startedAt) {
    if (!banner.isConnected) {
      active = false;
      return;
    }

    if (Date.now() - startedAt >= reconnectTimeoutMs) {
      showReconnectTimeout(banner);
      active = false;
      return;
    }

    try {
      const probe = new URL("/_desktop-update/status", window.location.origin);
      probe.searchParams.set("update_probe", String(Date.now()));
      const response = await fetch(probe, { cache: "no-store", credentials: "same-origin" });
      if (!response.ok) throw new Error("Dashboard is restarting");
      const dashboard = await response.json();
      // The old process reports restarted=false. The replacement (including a
      // restored previous build) reports restarted=true, so the tab reloads
      // only after the update handoff has completed.
      if (dashboard.restarted === true) {
        window.location.replace(window.location.href);
        return;
      }
    } catch (_) {
      // The old server is expected to be unavailable briefly during replacement.
    }

    window.setTimeout(() => waitForUpdatedDashboard(banner, version, startedAt), retryIntervalMs);
  }

  function startReconnectWhenNeeded() {
    if (active) return;
    const banner = document.querySelector(
      '#desktop-update-banner[data-update-status="restarting"]',
    );
    const version = banner?.dataset.updateVersion;
    if (!banner || !version) return;

    active = true;
    waitForUpdatedDashboard(banner, version, Date.now());
  }

  function initialise() {
    startReconnectWhenNeeded();
    new MutationObserver(startReconnectWhenNeeded).observe(document.body, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["data-update-status", "data-update-version"],
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initialise, { once: true });
  } else {
    initialise();
  }
})();
