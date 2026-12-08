(() => {
  function matchingElements(root, selector) {
    const matches = new Set();
    if (root instanceof Element) {
      const closestMatch = root.closest(selector);
      if (closestMatch) matches.add(closestMatch);
      if (root.matches(selector)) matches.add(root);
    }
    root.querySelectorAll(selector).forEach((element) => matches.add(element));
    return [...matches];
  }

  function enhanceFormGroups(root) {
    matchingElements(root, "[data-govuk-control]").forEach((group) => {
      const control = group.querySelector("input, textarea, select");
      if (!control) return;

      const describedBy = [
        group.dataset.hintId,
        group.dataset.errorId,
      ].filter((value) => value && document.getElementById(value));

      const controlClasses = group.dataset.controlClass;
      if (controlClasses) {
        control.classList.add(...controlClasses.split(/\s+/).filter(Boolean));
      }

      if (control instanceof HTMLInputElement && control.classList.contains("dash-input-element")) {
        control.closest(".dash-input-container")?.classList.remove("dash-input-container", "dash-input");
        control.classList.remove("dash-input-element");
      }

      if (describedBy.length) {
        control.setAttribute("aria-describedby", describedBy.join(" "));
      }
      if (group.dataset.errorId) {
        control.setAttribute("aria-invalid", "true");
      }
    });

  }

  function initialiseChoiceGroups(root) {
    matchingElements(root, "[data-govuk-choice-state-id]").forEach((group) => {
      group.querySelectorAll("input[data-default-checked]").forEach((input) => {
        input.checked = input.dataset.defaultChecked === "true";
        delete input.dataset.defaultChecked;
      });
    });
  }

  function initialise() {
    enhanceFormGroups(document);
    initialiseChoiceGroups(document);
    updatePageTitle();
    document.addEventListener("change", (event) => {
      const optionInput = event.target;
      if (optionInput instanceof HTMLInputElement) {
        const choiceGroup = optionInput.closest("[data-govuk-choice-state-id]");
        const stateId = choiceGroup?.dataset.govukChoiceStateId;
        const choiceType = choiceGroup?.dataset.govukChoiceType;
        if (stateId && window.dash_clientside?.set_props) {
          const value = choiceType === "checkbox"
            ? [...choiceGroup.querySelectorAll('input[type="checkbox"]:checked')].map((input) => input.value)
            : optionInput.checked ? optionInput.value : null;
          window.dash_clientside.set_props(stateId, { value });
        }
      }

      const storeId = event.target?.dataset?.previewStoreId;
      if (storeId && window.dash_clientside?.set_props) {
        window.dash_clientside.set_props(storeId, { data: event.target.value });
      }
    });

    const observer = new MutationObserver((records) => {
      records.forEach((record) => {
        record.addedNodes.forEach((node) => {
          if (node.nodeType === Node.ELEMENT_NODE) {
            enhanceFormGroups(node);
            initialiseChoiceGroups(node);
          }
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
