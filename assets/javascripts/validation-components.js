(() => {
  function matchingElements(root, selector) {
    const matches = root instanceof Element && root.matches(selector) ? [root] : [];
    return [...matches, ...root.querySelectorAll(selector)];
  }

  function enhanceFormGroups(root) {
    matchingElements(root, "[data-govuk-control]").forEach((group) => {
      const control = group.querySelector("input, textarea, select");
      if (!control) return;

      const describedBy = [
        group.dataset.hintId,
        group.dataset.errorId,
      ].filter((value) => value && document.getElementById(value));

      if (describedBy.length) {
        control.setAttribute("aria-describedby", describedBy.join(" "));
      }
      if (group.dataset.errorId) {
        control.setAttribute("aria-invalid", "true");
      }
    });

    matchingElements(root, ".app-govuk-upload__control").forEach((upload) => {
      const fileInput = upload.querySelector('input[type="file"]');
      const uploadGroup = upload.closest(".app-govuk-upload");
      const formGroup = upload.closest(".govuk-form-group");
      const label = formGroup?.querySelector("label");
      if (!fileInput || !uploadGroup || !label) return;

      fileInput.id = uploadGroup.dataset.fileInputId;
      fileInput.classList.add("govuk-file-upload");
      fileInput.setAttribute("aria-labelledby", label.id);
      const describedBy = [uploadGroup.dataset.hintId, uploadGroup.dataset.errorId]
        .filter((id) => id && document.getElementById(id));
      if (describedBy.length) fileInput.setAttribute("aria-describedby", describedBy.join(" "));
      if (uploadGroup.dataset.errorId) {
        fileInput.setAttribute("aria-invalid", "true");
        fileInput.classList.add("govuk-file-upload--error");
      }
    });

  }

  function initialise() {
    enhanceFormGroups(document);
    updatePageTitle();
    document.addEventListener("change", (event) => {
      const storeId = event.target?.dataset?.previewStoreId;
      if (storeId && window.dash_clientside?.set_props) {
        window.dash_clientside.set_props(storeId, { data: event.target.value });
      }
    });

    const observer = new MutationObserver((records) => {
      records.forEach((record) => {
        record.addedNodes.forEach((node) => {
          if (node.nodeType === Node.ELEMENT_NODE) enhanceFormGroups(node);
        });
        updatePageTitle();
      });
    });
    observer.observe(document.body, { childList: true, subtree: true });
  }

  function updatePageTitle() {
    const heading = document.querySelector("#main-content h1");
    if (heading) {
      const errorPrefix = document.querySelector("#main-content .govuk-error-summary") ? "Error: " : "";
      document.title = `${errorPrefix}${heading.textContent.trim()} – Validation Service – GOV.UK`;
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initialise, { once: true });
  } else {
    initialise();
  }
})();
