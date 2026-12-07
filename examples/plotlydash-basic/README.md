# Basic Plotly Dash Example

This small demo shows how to embed a Plotly Express scatter plot inside a Dash layout that mirrors the GOV.UK frontend docs template on a gov.uk domain.

It loads the `govuk-frontend` bundle from `examples/plotlydash-basic/assets`: CSS files live under `assets/stylesheets/`, JavaScript lives under `assets/javascripts/`, and the `assets/` directory itself provides the manifest, fonts and images. Flask routes expose `/stylesheets/...` and `/javascripts/...` so the indexed HTML uses the same paths as the Design System example, and the inline script adds `govuk-template__body`/`js-enabled` before calling `GOVUKFrontend.initAll()`. The layout now mirrors the vanilla GOV.UK template you quoted, with just a hero banner and copy rendered inside those template wrappers so every style comes from the GOV.UK bundle.

## Assets

To refresh the assets, copy the content of `node_modules/govuk-frontend/dist/govuk/` (or download the release archive) into `examples/plotlydash-basic/assets/`, keeping `govuk-frontend-5.14.0.min.css`, `govuk-frontend-5.14.0.min.js`, `fonts/`, `images/`, and `manifest.json` in place so Dash serves them directly. `govuk-init.js` already handles the `body` classes and `initAll` call once the bundle loads.

## Requirements

- Python 3.10+
- Install dependencies with `pip install -r requirements.txt`

## Running the app

```
python examples/plotlydash-basic/app.py
```

Then open http://127.0.0.1:8050 in a browser.
