# Official policy calendars

Pure date normalization, no network loop or precise blackout activation.
Each row preserves source URL, attribution, timezone, fetch timestamp, day
precision, no consensus/forecast, no exact release timestamp. Does not affect
synthetic-index decisions or order execution. Freshness of a calendar is
separate from freshness of market prices/news. No API key is required.

Fed: https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
BCB: https://www.bcb.gov.br/api/exportarics/sitebcb/agendaics?lista=Reuni%C3%B5es+do+Copom
ECB: https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html

Validated 2026-11-07 against current source content. Upcoming Fed and Copom
meeting days: December 8-9, 2026; ECB decision day December 17, 2026.
Copom ICS sometimes encodes midnight or historical 08:00 timestamps; they
are meeting markers, NOT confirmed rate-release times. ECB selects only
monetary policy meetings followed by a press conference. Fed parser covers
same-month two-day meetings in annual sections; historical cross-month and
emergency meetings are not represented, so this is not a complete archive.

Codespace direct first reads reached all sources, but parser versions initially
failed Fed historical cross-month/Copom historical non-midnight rows. Corrections
were validated against independently fetched source text. A subsequent Fed
request returned 403; no retry after denial, no recurring fetch enabled.
ECB raw direct HTML parsing succeeded. Preserve attribution. BCB specific ICS
reuse license was not established beyond official public provision: private
research only, no distribution or model training grant claimed.

Prepared parser is not a live service. Refresh weekly/monthly only after
operational review and use source dates as tentative. Global releases, consensus
and verified intraday publication times remain outside this module. FRED API
is retained offline because its terms restrict gambling-related applications;
FMP Basic does not include Economic Data Releases Calendar. No keys requested.

Offline normalization command:
`python scripts/normalize_rate_calendar.py --source fed --input saved.html
--fetched-ts ACTUAL_SOURCE_FETCH_EPOCH --output normalized.json`
The caller must preserve the actual source-fetch time, not normalization time.
A usable saved-source pipeline is prepared, not automatically scheduled.
