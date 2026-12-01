# Tutorial 4 — First run

With Omni installed and the DEMO token configured, the first run is just open and watch.

## 1. Start

- Click the **Start Omni** shortcut (or let Windows start it automatically at logon).
- A **tray icon** appears: the engine is running in the background.

## 2. Open the panel

- Click the tray icon → **Open panel**.
- The panel opens at `http://127.0.0.1:3100`, read-only.

## 3. What you should see

- **Feed connected**: EURUSD ticks arriving from Deriv in real time.
- **Live debate**: the 11 agents voting (CALL/PUT/ABST) with conviction on every tick.
- **Shadow state**: the parallel simulator is already recording what the engine *would* do — without a single order.

> The **shadow is on by default for every change**: any new rule runs in parallel, invisibly, building statistics before touching any money — even DEMO fake money. DEMO money only comes into play after ≥100 comparison trades and a +2pp edge, and always by your manual decision.

## 4. If something goes wrong

- The engine has a **fail-closed gate**: without evidence of an accepted dry run from the same commit, or without the right DEMO account pin, it **won't start**.
- To stop everything: tray icon → **STOP EVERYTHING**.

Next: [Tutorial 5 — The panel](05-panel.md).
