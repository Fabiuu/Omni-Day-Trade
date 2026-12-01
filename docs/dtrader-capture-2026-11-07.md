# Actual supplied DTrader CSV audit

Received November 7, 2026, 18:19 Sao Paulo. Original preserved privately in
project logs, not committed or edited. SHA256:
305c02cdbbb327b0a18691a1973f31fe7d3d8000975591e404afd8790adc6501

4529bytes; exact header Date,Time,Open,High,Low,Close;100rows,80distinct
local timestamps. 79unique minute bars14:41..15:59;21rows at16:00 show
mutating high/close. All prices finite positive and OHLC geometry valid.
Conservative normalization excludes ALL21last-time rows, not “keep last”
as if a final closed candle had been observed. No synthetic gap filling.

Missing from file: symbol/asset, display timezone and explicit bar-open vs
bar-close timestamp semantics. They must come from the user's source evidence
or actual chart configuration before converting to UTC or assigning a market.
No price-range guessing, no default BRT/UTC, no R_100 assumption.

The Date+Time adapter audits without those fields, then normalizes only when
all are explicitly provided. Even confirmed market/timezone means source is a
user-supplied unverified capture, not broker-confirmed contract outcome. The
not a fresh current snapshot, not model accuracy/calibration. No inference
was run and no fixture substituted for the actual missing fields.

## Resolved by read-only chart observation, 18:39 Sao Paulo

The project operator's read-only PC check identified R_100 (Volatility100Index),
1minute, rise_fall context. CSV clock is fixed GMT-3: CSV15:43 matched the
chart18:43GMT. Timestamp is bar OPEN, observed on the forming candle. This
is observed chart/config evidence, NOT an exporter specification or broker-
confirmed executed-contract evidence. The original file contains no such fields.

Normalization completed using explicit R_100/synthetic_index/60s and fixed
Etc/GMT+3 offset. Exactly79closed bars, no gaps: first bar open
2026-11-07T17:41:00Z, last bar open18:59:00Z, last close boundary19:00:00Z.
All21records16:00local excluded. Original/source SHA remains unchanged.
Normalized JSON and separate SQLite with candles+import provenance preserved
privately under project logs, not replacing the raw export or live engine DB.
Source_verified=false and calibrated=false remain. No inference was run.

This closes the missing CSV/identity/time-normalization gate. It does not close
long-history coverage, fresh current model input, continuous collection or DEMO
contract settlement. At normalization the last close was about2h40old: never
