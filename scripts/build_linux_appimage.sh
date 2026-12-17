#!/usr/bin/env bash
set -euo pipefail

version="${1:?Pass the release tag or build version as the first argument.}"
repository_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repository_root"

mkdir -p .desktop-build
printf '%s' "$version" > .desktop-build/APP_VERSION.txt

python -m PyInstaller --noconfirm --clean desktop_launcher.spec
./dist/ValidationService --smoke-test

app_dir="$repository_root/build/appimage/AppDir"
tool_dir="$repository_root/build/appimage/tools"
mkdir -p "$app_dir/usr/bin" "$app_dir/usr/share/icons/hicolor/512x512/apps" "$tool_dir" dist
rm -rf "$app_dir"
mkdir -p "$app_dir/usr/bin" "$app_dir/usr/share/icons/hicolor/512x512/apps"
install -m 0755 dist/ValidationService "$app_dir/usr/bin/ValidationService"
install -m 0755 assets/linux/AppRun "$app_dir/AppRun"
install -m 0644 assets/linux/uk.gov.ofwat.ValidationService.desktop "$app_dir/uk.gov.ofwat.ValidationService.desktop"
install -m 0644 assets/rebrand/images/govuk-icon-512.png "$app_dir/.DirIcon"
install -m 0644 assets/rebrand/images/govuk-icon-512.png \
  "$app_dir/usr/share/icons/hicolor/512x512/apps/uk.gov.ofwat.ValidationService.png"

api_headers=(--header "Accept: application/vnd.github+json" --header "X-GitHub-Api-Version: 2022-11-28")
appimagetool_api="https://api.github.com/repos/AppImage/appimagetool/releases/tags/continuous"
runtime_api="https://api.github.com/repos/AppImage/type2-runtime/releases/tags/continuous"
appimagetool_asset="appimagetool-x86_64.AppImage"
runtime_asset="runtime-x86_64"

curl --fail --silent --show-error --location "${api_headers[@]}" "$appimagetool_api" -o "$tool_dir/appimagetool-release.json"
curl --fail --silent --show-error --location "${api_headers[@]}" "$runtime_api" -o "$tool_dir/runtime-release.json"
appimagetool_digest="$(jq -r --arg name "$appimagetool_asset" '.assets[] | select(.name == $name) | .digest' "$tool_dir/appimagetool-release.json")"
runtime_digest="$(jq -r --arg name "$runtime_asset" '.assets[] | select(.name == $name) | .digest' "$tool_dir/runtime-release.json")"
if [[ ! "$appimagetool_digest" =~ ^sha256:[0-9a-f]{64}$ || ! "$runtime_digest" =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "GitHub did not provide SHA-256 digests for the AppImage tooling assets." >&2
  exit 1
fi

appimagetool_path="$tool_dir/appimagetool-x86_64.AppImage"
runtime_path="$tool_dir/runtime-x86_64"
appimagetool_url="https://github.com/AppImage/appimagetool/releases/download/continuous/$appimagetool_asset"
runtime_url="https://github.com/AppImage/type2-runtime/releases/download/continuous/$runtime_asset"
curl --fail --silent --show-error --location "$appimagetool_url" -o "$appimagetool_path"
curl --fail --silent --show-error --location "$runtime_url" -o "$runtime_path"
printf '%s  %s\n' "${appimagetool_digest#sha256:}" "$appimagetool_path" | sha256sum --check --status
printf '%s  %s\n' "${runtime_digest#sha256:}" "$runtime_path" | sha256sum --check --status
chmod 0755 "$appimagetool_path" "$runtime_path"

ARCH=x86_64 APPIMAGETOOL_RUNTIME_FILE="$runtime_path" \
  APPIMAGE_EXTRACT_AND_RUN=1 "$appimagetool_path" --no-appstream "$app_dir" \
  "$repository_root/dist/ValidationService-linux-x64.AppImage"

APPIMAGE_EXTRACT_AND_RUN=1 "$repository_root/dist/ValidationService-linux-x64.AppImage" --smoke-test
echo "Linux x64 AppImage created and smoke-tested: dist/ValidationService-linux-x64.AppImage"
