# Tutorial 2 — Install on Windows

> **Coming soon:** the Windows installer release is not published yet. This guide applies once the first release ships.

The installer uses Inno Setup and installs everything to `Documents\OmniDayTrade` — **no administrator rights**, current user only.

## Step by step

1. Run `OmniDayTrade-Setup-<version>.exe`.
2. The wizard shows the destination: `Documents\OmniDayTrade`. Accept it.
3. The wizard offers **"Start Omni with Windows"** (checked by default). It registers the app for your user only (HKCU), without touching the system. Uncheck it if you prefer to start manually.
4. Finish the installation.

## What ends up on your PC

- **DEMO engine** + relay + local panel, all started hidden at logon.
- **System tray icon** with the actions: **Open panel**, **STOP EVERYTHING**, **Resume**, **Quit**.
- **"Start Omni" shortcut** on the desktop/Start menu.

## Opening the panel

The local panel opens at `http://127.0.0.1:3100` — **read-only** and **only on your machine** (127.0.0.1). Nothing is exposed to the network.

## Updates

Omni Day Trade has its own updater: it looks for new releases on GitHub, **verifies the SHA256 before installing** and applies the update in place (the installer AppId is fixed on purpose, so the update always lands on top of the existing installation).

Next: [Tutorial 3 — Set up Deriv DEMO access](03-deriv-demo.md).
