# Tutorial 7 — Uninstall

Uninstalling Omni Day Trade removes the app from your PC. Your local data (logs, shadow history) stays in `Documents\OmniDayTrade` until you delete the folder.

## From Windows

1. **Settings → Apps → Installed apps**.
2. Find **Omni Day Trade**.
3. **Uninstall**.

## What happens

- The uninstaller **stops the engine, the relay and the panel**.
- Removes the "Start with Windows" entry (HKCU, your user only).
- Removes the app files.
- The `Documents\OmniDayTrade` folder (config and data) is **not deleted** — remove it manually if you want a full cleanup.

## Reinstalling

Just download again from [Releases](https://github.com/Fabiuu/Omni-Day-Trade/releases) and run the setup — the fixed AppId installs on top of the previous installation.

---

**Risk notice**: personal, experimental project. Trading involves risk of loss. This is not investment advice.
