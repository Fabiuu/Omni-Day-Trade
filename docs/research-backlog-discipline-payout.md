# Research backlog: discipline and payout math

Parent routing note 2026-11-07 19:31, from a @jfaustop video sent by owner.
Source video has not been inspected by this task. Keep as research backlog only,
not a validated method, performance claim or instruction to trade.

Deferred requirements to define and test:
- Maximum N operations per day, with N explicitly configured rather than guessed.
- Daily loss cap and daily target stop, each with explicit units/reset timezone.
- Fractional sizing with explicit capital base, fraction and hard exposure caps.

For a binary contract with full stake loss and net profit payout p on a win,
expected profit per stake is q*p-(1-q). Break-even win rate is q=1/(1+p).
At net payout90%, q=1/1.9=52.6315789474%. This assumes no extra fee, refund,
partial loss or payout change; use the actual contract terms, not a fixed90%.
A gross-return multiplier must first be converted to net profit payout.

hypothesis. It cannot justify a binary strategy paying90%. With identical stake
and no fees, 45% at90% payout has expectancy0.45*0.9-0.55=-0.145 per stake.
Neither arithmetic nor discipline proves predictive skill or future profits.

Do not implement now. Preserve demo-only/no-orders/calibrated=False limits.
