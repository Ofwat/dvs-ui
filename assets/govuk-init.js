function initialiseGovukFrontend() {
  document.body.classList.add("govuk-template__body", "js-enabled", "govuk-frontend-supported");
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
          const describedBy = [wrapper.dataset.hintId, wrapper.dataset.errorId]
            .filter((id) => id && document.getElementById(id));
          if (describedBy.length) fileInput.setAttribute("aria-describedby", describedBy.join(" "));
          if (wrapper.dataset.errorId) {
            fileInput.setAttribute("aria-invalid", "true");
            fileInput.classList.add("govuk-file-upload--error");
          }
        });
      }

      function initialiseAddedNode(node) {
        window.requestAnimationFrame(() => {
          const moduleElements = [
            ...(node.matches?.("[data-module]") ? [node] : []),
            ...node.querySelectorAll("[data-module]"),
          ];
          const uploadWrapper = node.closest?.('.govuk-file-upload-wrapper[data-module="govuk-file-upload"]');
          if (uploadWrapper) moduleElements.push(uploadWrapper);

          moduleElements.forEach((moduleElement) => {
            if (initialisedModules.has(moduleElement)) return;
            prepareFileUploads(moduleElement);

            const moduleName = moduleElement.dataset?.module;
            const Module = moduleConstructors[moduleName];
            if (!Module) return;
            try {
              const instance = new Module(moduleElement);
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
      observer.observe(document.body, { childList: true, subtree: true });
    })
    .catch((error) => console.error("GOV.UK Frontend could not be initialised", error));
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initialiseGovukFrontend, { once: true });
} else {
  initialiseGovukFrontend();
}
