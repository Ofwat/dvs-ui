# dvs-ui

Copyright © 2026 Ofwat. The Validation Service software is licensed under the GNU General Public License v3.0 only (`GPL-3.0-only`). See [LICENSE](LICENSE).

## Examples

- `examples/plotlydash-basic` – lightweight Dash app displaying an Iris scatter plot. See the example README for dependencies and usage notes.

## Running the Plotly Dash example

1. Install the pinned dependencies:

   ```
   pip install -r requirements.txt
   ```

2. Start the app:

   ```
   python examples/plotlydash-basic/app.py
   ```

3. Open http://127.0.0.1:8050 in your browser to view the scatter plot.

The GOV.UK bundle lives in `examples/plotlydash-basic/assets`, so Dash now serves the CSS/JS/font/assets locally instead of pulling from a CDN. CSS files sit in `assets/stylesheets/`, JavaScript files live in `assets/javascripts/`, and the fonts/images/manifest live directly at `assets/`. Flask routes expose `/stylesheets/...` and `/javascripts/...` for the template, while the inline initialization script adds the GOV.UK body classes and calls `GOVUKFrontend.initAll()` so GOV.UK components behave like the docs site. The layout now matches the “precompiled files” HTML you shared by keeping only the GOV.UK template wrappers and hero content; every visual token comes from the GOV.UK assets.

## User sign-in

User identity is isolated by the browser's signed Flask session. The app uses Microsoft Entra authorization-code flow and requests the delegated Microsoft Graph `User.Read` permission to read the signed-in user's display name, email and company name. Add `User.Read` as a delegated Microsoft Graph permission to the Entra app registration. Access tokens are used only for the Graph profile request and are not stored in the app session. Sessions expire one hour after sign-in and use HTTP-only cookies, with secure cookies enabled outside local development.

For local development, copy `.env.example` to `.env`, set a random `DASH_SECRET_KEY`, and leave `APP_ENV=local`. The sign-in screen offers Microsoft sign-in and a separate **Continue with local account** option, enabled by default only in local mode. Local Microsoft sign-in redirects in the current browser using the existing Microsoft public client and requests only basic OIDC sign-in claims (email, name, tenant and user ID). It does not call Graph, request Graph consent or use a client secret. The default callback is `http://localhost:8050`, matching the public-client loopback pattern; optional tenant and client ID values can select a different registration. The local identity token does not include company name. This flow is for one developer's integration testing and is not recommended for routine development; use the local account for ordinary work. Signing out clears the Validation Service session but leaves the Microsoft Entra browser session active. In Azure App Service, configure `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, and `ENTRA_CLIENT_SECRET`, and register the callback URL shown in `.env` in the Entra app registration.

Install dependencies with `pip install -r requirements.txt`, then run `python app.py` and open `http://127.0.0.1:8050`. The home page's **Start now** link opens the sign-in choice before the public submission flow.

The footer version is resolved from the nearest Git release tag. When building an image without Git metadata, set `APP_VERSION` to the release tag so the deployed footer identifies the release.

The **Basic validation** route is a local developer utility. It is available only when `APP_ENV=local` and requires a signed-in local or Microsoft account. It is not exposed as a hosted product page; use the authenticated managed submission flow for hosted workbook validation.

For Azure Web Apps, set `APP_ENV=production`, `DASH_SECRET_KEY`, and the Entra settings as application configuration or Key Vault references. The app requires a shared signing key and Entra configuration outside local development. Do not deploy `.env` or the local authentication bypass setting.

## Desktop packages

The desktop release packages run the dashboard on loopback and open it in the default browser. See [docs/windows-desktop-release.md](docs/windows-desktop-release.md) for the Windows package and [docs/desktop-release-pipeline.md](docs/desktop-release-pipeline.md) for the cross-platform tagged release workflow and signing setup.
