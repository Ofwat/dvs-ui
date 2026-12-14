(() => {
  const reconnectTimeoutMs = 120_000;
  const retryIntervalMs = 1_000;
  let active = false;
  let observedRestartInterruption = false;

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
      const probe = new URL("/_dash-layout", window.location.origin);
      probe.searchParams.set("update_probe", String(Date.now()));
      const response = await fetch(probe, { cache: "no-store", credentials: "same-origin" });
      if (!response.ok) throw new Error("Dashboard is restarting");
      const layout = await response.text();
      // Reload when either the requested version or the restored previous
      // version is serving the dashboard. A failed update must not leave the
      // user's tab polling forever while the old application is available.
      const dashboardIsRunning = /Version: [^"<]+/.test(layout);
      if (
        layout.includes(`Version: ${version}`)
        || (observedRestartInterruption && dashboardIsRunning)
      ) {
        window.location.reload();
        return;
      }
    } catch (_) {
      // The old server is expected to be unavailable briefly during replacement.
      observedRestartInterruption = true;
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
