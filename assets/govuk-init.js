function initialiseGovukFrontend() {
  document.body.classList.add("govuk-template__body", "js-enabled", "govuk-frontend-supported");
  import("/assets/javascripts/govuk-frontend-6.5.1.min.mjs")
    .then(({ initAll }) => {
      initAll();
      const observer = new MutationObserver((records) => {
        records.forEach((record) => {
          record.addedNodes.forEach((node) => {
            if (node instanceof Element) initAll({ scope: node });
          });
        });
      });
      observer.observe(document.body, { childList: true, subtree: true });
    })
    .catch((error) => console.error("GOV.UK Frontend could not be initialised", error));
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initialiseGovukFrontend, { once: true });
} else {
  initialiseGovukFrontend();
}
