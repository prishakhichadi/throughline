# Installing and signing builds

Builds aren't code-signed yet, so your system warns you the first time.

## macOS (14.4 or later, Apple silicon)

1. Open the `.dmg` and drag **Throughline** onto **Applications**.
2. Open Throughline. When macOS says it can't check the app, choose **Done**.
3. In **System Settings → Privacy & Security**, choose **Open Anyway**.

Allow the microphone when asked, and allow control of PowerPoint or Keynote so
the overlay follows your slides. Global hotkeys also need **Accessibility**.
macOS may ask again after each update.

## Windows (10 or 11, 64-bit)

1. Run `Throughline-Windows-Setup.exe`. If SmartScreen appears, choose
   **More info → Run anyway**. No administrator rights are needed.
2. If it can't hear you, turn on **Settings → Privacy & security → Microphone →
   Let desktop apps access your microphone**.

Uninstalling removes the downloaded models but keeps your settings and reports.

## Releasing

Pushing a `v*` tag builds every platform and attaches the installers to a draft
release, which you then publish. The version is set in `pyproject.toml` and
`packaging/throughline.spec`.

To sign:

- **macOS:** `codesign --deep --force --options runtime --entitlements packaging/entitlements.plist --sign "Developer ID Application: NAME (TEAMID)" dist/Throughline.app`,
  run `scripts/build_dmg.sh`, then `xcrun notarytool submit` and `xcrun stapler staple` the DMG.
- **Windows:** `signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256` on
  `Throughline.exe` before building the installer, then on the installer.
