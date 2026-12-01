# Explicit history normalization, not acquired history

Update 2026-11-08 (front C inventory): the sentence below is SUPERSEDED. The
actual DTrader CSV was received and audited on 2026-11-07 (T151/T152 in
docs de operação; gate closed in docs/dtrader-capture-2026-11-07.md): 79 closed
1-minute bars, R_100, GMT-3, bar-open semantics. Still pending: hash/recovery of
the raw file into a verifiable location (today it exists only on the host
PC under dados-deriv-site/ and as the 2026-11-07 canal-privado attachment).
No guessed columns, timezone, source
verification or fabricated long history. Existing portable collector import
remains supported. New normalize_history_csv supports explicit field mapping
for one market/timeframe per CSV, up to100krows/32MiB, without touching a live DB.

Schema JSON example (mapping must come from the actual file, not this example):
```
{"symbol":"R_100","asset_class":"synthetic_index","granularity_s":60,
 "columns":{"timestamp":"time","open":"o","high":"h","low":"l","close":"c"},
 "timestamp_format":"epoch_s","timezone":null,"delimiter":",","decimal_mark":".",
 "timestamp_semantics":"bar_open"}
```
EURUSD forex. This is not evidence those histories exist or are licensed.
Timestamp formats epoch_s/epoch_ms/iso8601; naive ISO needs explicit IANA zone.
Ambiguous/nonexistent DST timestamps require explicit offset. No subsecond
rounding, no automatic timestamp-unit guessing, no guessed bar-close semantics.

Example:
`python scripts/normalize_history_csv.py --input actual.csv --schema mapping.json
--as-of 2026-11-07T21:00:00Z --source-ref local:user-capture.csv --output history.json`

Keep as-of honest and timezone-aware. Future/unordered/duplicate bars, invalid
OHLC, nonfinite/nonpositive prices fail closed. Exclude current open bar; gaps
are reported, never filled. Output records source hash/mapping/clocks, not a
claim of authenticity. It is always unverified capture/OHLC proxy, never a
confirmed DEMO outcome or calibrated agent training set. Source text never
becomes commands. No remote source or provider is contacted by this CLI.

Remaining gates: user-supplied real file and interpretation, source/market
verification, sufficient contiguous history, actual model consumer, incremental
activate their currently disabled trading startup. DTrader may not export OHLC
in this shape; wait for its actual file rather than promising compatibility.
