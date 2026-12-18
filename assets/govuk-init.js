window.govukChoiceComponents = window.govukChoiceComponents || {};
window.govukChoiceComponents.syncChoiceInputs = function (stateId, selectedValues) {
  const choices = Array.from(document.querySelectorAll("[data-govuk-choice-state-id]"))
    .find((element) => element.dataset.govukChoiceStateId === stateId);
  if (!choices) return;

  const selected = new Set(
    Array.isArray(selectedValues)
      ? selectedValues.map(String)
      : selectedValues == null ? [] : [String(selectedValues)],
  );
  choices.querySelectorAll(".govuk-checkboxes__input, .govuk-radios__input")
    .forEach((input) => { input.checked = selected.has(input.value); });
};

function initialiseChoiceInputs(root) {
  const selector = "[data-govuk-choice-state-id][data-govuk-choice-selected-values]";
  const groups = new Set([
    ...(root instanceof Element && root.matches(selector) ? [root] : []),
    ...(root instanceof Element ? [root.closest(selector)].filter(Boolean) : []),
    ...root.querySelectorAll(selector),
  ]);
  groups.forEach((group) => {
    try {
      const selectedValues = JSON.parse(group.dataset.govukChoiceSelectedValues);
      window.govukChoiceComponents.syncChoiceInputs(
        group.dataset.govukChoiceStateId,
        selectedValues,
      );
    } catch (_) {
      // Invalid server-rendered selection metadata leaves native controls unchecked.
    }
  });
}

function initialiseGovukFrontend() {
  document.body.classList.add("govuk-template__body", "js-enabled", "govuk-frontend-supported");
  if (!document.documentElement.dataset.govukChoiceStateInitialised) {
    document.documentElement.dataset.govukChoiceStateInitialised = "true";
    document.addEventListener("change", (event) => {
      const input = event.target;
      if (!(input instanceof HTMLInputElement) || !input.matches(
        ".govuk-checkboxes__input, .govuk-radios__input",
      )) return;

      const choices = input.closest("[data-govuk-choice-state-id][data-govuk-choice-type]");
      const storeId = choices?.dataset.govukChoiceStateId;
      if (!storeId || !window.dash_clientside?.set_props) return;

      const choiceType = choices.dataset.govukChoiceType;
      const checkedInputs = Array.from(choices.querySelectorAll(
        ".govuk-checkboxes__input:checked, .govuk-radios__input:checked",
      ));
      const value = choiceType === "checkbox"
        ? checkedInputs.map((checkedInput) => checkedInput.value)
        : (checkedInputs[0]?.value ?? null);
      window.dash_clientside.set_props(storeId, { data: value });
    });
  }
  import("/assets/javascripts/govuk-frontend-6.5.1.min.mjs")
    .then((frontend) => {
      const moduleConstructors = {
        "govuk-accordion": frontend.Accordion,
        "govuk-button": frontend.Button,
        "govuk-character-count": frontend.CharacterCount,
        "govuk-checkboxes": frontend.Checkboxes,
        "govuk-error-summary": frontend.ErrorSummary,
        "govuk-exit-this-page": frontend.ExitThisPage,
        "govuk-file-upload": frontend.FileUpload,
        "govuk-notification-banner": frontend.NotificationBanner,
        "govuk-password-input": frontend.PasswordInput,
        "govuk-radios": frontend.Radios,
        "govuk-service-navigation": frontend.ServiceNavigation,
        "govuk-skip-link": frontend.SkipLink,
        "govuk-tabs": frontend.Tabs,
      };
      const initialisedModules = new WeakSet();
      const moduleInstances = new WeakMap();
      const focusedErrorSummaryContents = new WeakMap();

      function getErrorSummarySignature(summary) {
        return Array.from(summary.querySelectorAll(".govuk-error-summary__list a[href]"))
          .map((link) => `${link.getAttribute("href")}\u0000${link.textContent}`)
          .join("\u0001");
      }

      function focusErrorSummary(summary) {
        const signature = getErrorSummarySignature(summary);
        if (!signature || focusedErrorSummaryContents.get(summary) === signature) return;
        focusedErrorSummaryContents.set(summary, signature);

        window.requestAnimationFrame(() => {
          if (!summary.isConnected || getErrorSummarySignature(summary) !== signature) return;

          const firstErrorLink = summary.querySelector(".govuk-error-summary__list a[href]");
          const focusTarget = firstErrorLink || summary;
          if (document.activeElement === focusTarget) return;

          if (focusTarget === summary && !summary.hasAttribute("tabindex")) {
            summary.setAttribute("tabindex", "-1");
            summary.addEventListener(
              "blur",
              () => summary.removeAttribute("tabindex"),
              { once: true },
            );
          }
          focusTarget.focus();
        });
      }

      function focusErrorSummariesWithin(root) {
        const summaries = new Set([
          ...(root.matches?.(".govuk-error-summary") ? [root] : []),
          ...root.querySelectorAll(".govuk-error-summary"),
        ]);
        const containingSummary = root.closest?.(".govuk-error-summary");
        if (containingSummary) summaries.add(containingSummary);
        summaries.forEach(focusErrorSummary);
      }

      function acceptedFileTypes(accept) {
        return (accept || "")
          .split(",")
          .map((item) => item.trim().toLowerCase())
          .filter(Boolean);
      }

      function fileMatchesAcceptedTypes(file, accept) {
        const acceptedTypes = acceptedFileTypes(accept);
        if (!acceptedTypes.length) return true;

        const filename = file.name.toLowerCase();
        const mimeType = (file.type || "").toLowerCase();
        return acceptedTypes.some((type) => {
          if (type.startsWith(".")) return filename.endsWith(type);
          if (type.endsWith("/*")) return mimeType.startsWith(`${type.slice(0, -1)}`);
          return type === mimeType;
        });
      }

      function fileTypeErrorMessage(wrapper, fileInput) {
        const label = wrapper.closest(".govuk-form-group")?.querySelector("label")?.textContent.trim();
        const labelText = label || "The selected file";
        const extensions = acceptedFileTypes(fileInput.accept).filter((type) => type.startsWith("."));
        if (extensions.length === 1) {
          return `The ${labelText} must have a ${extensions[0]} extension.`;
        }
        if (extensions.length > 1) {
          return `The ${labelText} must have one of these extensions: ${extensions.join(", ")}.`;
        }
        return `The ${labelText} must be a file of an accepted type.`;
      }

      function refreshFileUploadDescription(wrapper, fileInput, hasError = null) {
        const hintId = wrapper.dataset.hintId;
        const errorId = wrapper.dataset.errorId;
        const errorElement = errorId && document.getElementById(errorId);
        const errorIsVisible = hasError ?? Boolean(errorElement && !errorElement.hidden);
        const describedBy = [hintId, errorElement && errorIsVisible ? errorId : null]
          .filter((id) => id && document.getElementById(id));
        if (describedBy.length) {
          fileInput.setAttribute("aria-describedby", describedBy.join(" "));
        } else {
          fileInput.removeAttribute("aria-describedby");
        }
        if (errorElement && errorIsVisible) {
          fileInput.setAttribute("aria-invalid", "true");
          fileInput.classList.add("govuk-file-upload--error");
          wrapper.closest(".govuk-form-group")?.classList.add("govuk-form-group--error");
        } else {
          fileInput.removeAttribute("aria-invalid");
          fileInput.classList.remove("govuk-file-upload--error");
          wrapper.closest(".govuk-form-group")?.classList.remove("govuk-form-group--error");
        }
      }

      function updateFileUploadError(wrapper, fileInput, file) {
        const errorId = wrapper.dataset.errorId;
        const errorElement = errorId && document.getElementById(errorId);
        if (!errorElement) return;

        const invalidFile = file && !fileMatchesAcceptedTypes(file, fileInput.accept);
        if (invalidFile) {
          errorElement.dataset.uploadErrorSource = "extension";
        } else if (!file || fileMatchesAcceptedTypes(file, fileInput.accept)) {
          delete errorElement.dataset.uploadErrorSource;
        }
        const errorMessage = invalidFile ? fileTypeErrorMessage(wrapper, fileInput) : null;
        if (window.dash_clientside?.set_props) {
          window.dash_clientside.set_props(errorId, {
            children: errorMessage
              ? [
                {
                  namespace: "dash_html_components",
                  type: "Span",
                  props: { children: "Error: ", className: "govuk-visually-hidden" },
                },
                errorMessage,
              ]
              : [],
            hidden: !errorMessage,
          });
        }
        refreshFileUploadDescription(wrapper, fileInput, Boolean(errorMessage));

        const storeId = wrapper.dataset.uploadErrorStoreId;
        if (storeId && window.dash_clientside?.set_props) {
          window.dash_clientside.set_props(storeId, {
            data: invalidFile ? { filename: file.name } : null,
          });
        }
      }

      function initialiseFileTypeValidation(wrapper, fileInput) {
        if (fileInput.dataset.fileTypeValidationInitialised === "true") return;
        fileInput.dataset.fileTypeValidationInitialised = "true";
        fileInput.addEventListener("change", () => {
          updateFileUploadError(wrapper, fileInput, fileInput.files?.[0] || null);
        }, true);
        if (wrapper.dataset.fileTypeDropValidationInitialised !== "true") {
          wrapper.dataset.fileTypeDropValidationInitialised = "true";
          wrapper.addEventListener("drop", (event) => {
            const currentInput = wrapper.querySelector('input[type="file"]');
            const file = event.dataTransfer?.files?.[0];
            if (file && currentInput) updateFileUploadError(wrapper, currentInput, file);
          }, true);
        }
      }

      function resetFileUpload(wrapper) {
        if (!wrapper?.isConnected) return;
        const fileInput = wrapper.querySelector('input[type="file"]');
        if (!fileInput) return;
        fileInput.value = "";
        fileInput.dispatchEvent(new Event("change", { bubbles: true }));
      }

      function prepareFileUploads(root) {
        const wrappers = [
          ...(root instanceof Element && root.matches(".govuk-file-upload-wrapper[data-file-input-id]") ? [root] : []),
          ...root.querySelectorAll(".govuk-file-upload-wrapper[data-file-input-id]"),
        ];

        wrappers.forEach((wrapper) => {
          const fileInput = wrapper.querySelector('input[type="file"]');
          const label = wrapper.closest(".govuk-form-group")?.querySelector("label");
          if (!fileInput || !label) return;

          fileInput.id = wrapper.dataset.fileInputId;
          fileInput.classList.add("govuk-file-upload");
          fileInput.setAttribute("aria-labelledby", label.id);
          refreshFileUploadDescription(wrapper, fileInput);
          initialiseFileTypeValidation(wrapper, fileInput);
        });
      }

      function initialiseAddedNode(node) {
        window.requestAnimationFrame(() => {
          initialiseChoiceInputs(node);
          const moduleElements = [
            ...(node.matches?.("[data-module]") ? [node] : []),
            ...node.querySelectorAll("[data-module]"),
          ];
          const moduleAncestor = node.closest?.("[data-module]");
          if (moduleAncestor) moduleElements.push(moduleAncestor);
          const uploadWrapper = node.closest?.('.govuk-file-upload-wrapper[data-module="govuk-file-upload"]');
          if (uploadWrapper) moduleElements.push(uploadWrapper);

          moduleElements.forEach((moduleElement) => {
            if (initialisedModules.has(moduleElement)) return;
            prepareFileUploads(moduleElement);

            const moduleName = moduleElement.dataset?.module;
            const Module = moduleConstructors[moduleName];
            if (!Module) return;
            if (
              moduleName === "govuk-checkboxes" &&
              !moduleElement.querySelector('input[type="checkbox"]')
            ) return;
            if (
              moduleName === "govuk-radios" &&
              !moduleElement.querySelector('input[type="radio"]')
            ) return;
            try {
              const moduleOptions = moduleName === "govuk-notification-banner" &&
                moduleElement.dataset.disableAutoFocus === "true"
                ? { disableAutoFocus: true }
                : undefined;
              const instance = new Module(moduleElement, moduleOptions);
              moduleInstances.set(moduleElement, instance);
              initialisedModules.add(moduleElement);
            } catch (error) {
              // Dash may insert an upload wrapper before its file input.
              // A later mutation will retry once the input has rendered.
              if (moduleName !== "govuk-file-upload") {
                console.error(`GOV.UK Frontend could not initialise ${moduleName}`, error);
              }
            }
          });
        });
      }

      function reconcileFileUpload(wrapper) {
        if (!wrapper?.isConnected) return;

        prepareFileUploads(wrapper);
        const input = wrapper.querySelector('input[type="file"]');
        if (!input) return;

        const instance = moduleInstances.get(wrapper);
        if (instance?.$input === input) {
          if (instance.$button && !wrapper.contains(instance.$button)) {
            wrapper.insertAdjacentElement("afterbegin", instance.$button);
          }
          if (instance.$announcements && !instance.$announcements.isConnected) {
            wrapper.insertAdjacentElement("afterend", instance.$announcements);
          }
          return;
        }

        if (instance?.destroy) instance.destroy();
        initialisedModules.delete(wrapper);
        moduleInstances.delete(wrapper);
        wrapper.removeAttribute("data-govuk-file-upload-init");
        initialiseAddedNode(wrapper);
      }

      prepareFileUploads(document);
      initialiseAddedNode(document);
      const observer = new MutationObserver((records) => {
        const uploadsToReconcile = new Set();
        records.forEach((record) => {
          if (
            record.type === "attributes" &&
            record.attributeName === "data-reset-count" &&
            record.target instanceof Element
          ) {
            resetFileUpload(record.target);
            return;
          }
          if (record.target instanceof Element) focusErrorSummariesWithin(record.target);
          record.removedNodes.forEach((removedNode) => {
            if (!(removedNode instanceof Element)) return;
            const wrapper = record.target instanceof Element
              ? record.target.closest('.govuk-file-upload-wrapper[data-module="govuk-file-upload"]')
              : null;
            if (wrapper) uploadsToReconcile.add(wrapper);
          });
          record.addedNodes.forEach((node) => {
            if (!(node instanceof Element)) return;
            initialiseAddedNode(node);
            focusErrorSummariesWithin(node);
            const wrapper = node.closest?.('.govuk-file-upload-wrapper[data-module="govuk-file-upload"]');
            if (wrapper) uploadsToReconcile.add(wrapper);
            if (node.matches('.govuk-file-upload-wrapper[data-module="govuk-file-upload"]')) {
              uploadsToReconcile.add(node);
            }
          });
        });
        uploadsToReconcile.forEach((wrapper) => {
          window.requestAnimationFrame(() => reconcileFileUpload(wrapper));
        });
      });
      observer.observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ["data-reset-count"],
      });
    })
    .catch((error) => console.error("GOV.UK Frontend could not be initialised", error));
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initialiseGovukFrontend, { once: true });
} else {
  initialiseGovukFrontend();
}
