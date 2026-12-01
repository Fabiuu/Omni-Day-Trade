# Tutorial 1 — Download Omni Day Trade

> ⚠️ Personal, experimental project. Trading involves risk of loss. This is not investment advice.

You can use Omni Day Trade two ways: **Windows installer** (recommended, no Python or Node needed) or **source code** (for developers).

## Option A — Windows installer (coming soon)

> The first release with `OmniDayTrade-Setup-<version>.exe` and `SHA256SUMS.txt` is coming soon. The steps below describe how it will work once published.

**Planned:**

1. Open the repository's **Releases** page: `https://github.com/Fabiuu/Omni-Day-Trade/releases`
2. Download `OmniDayTrade-Setup-<version>.exe` from the latest release.
3. (Optional, recommended) Check integrity: in PowerShell, run
   `Get-FileHash .\OmniDayTrade-Setup-<version>.exe -Algorithm SHA256`
   and compare it with the contents of the `SHA256SUMS.txt` asset from the same release.
4. Continue to [Tutorial 2 — Install on Windows](02-install.md).

_Until the release ships, use Option B (source code) below._

## Option B — Source code (developer mode)

```bash
git clone https://github.com/Fabiuu/Omni-Day-Trade
cd Omni-Day-Trade
```

The repository is **forex-only**: Deriv's synthetic indices are refused by a guard test. The web panel (`web/` folder) requires Node 18+ only if you intend to work on it — the installer ships everything bundled.

Continue to [Tutorial 3 — Set up Deriv DEMO access](03-deriv-demo.md).
