# Private backend readiness

The dashboard is not a deployed service. Starting the engine is NOT required
for API preparation. Use `python -m engine.api.private_server` for a separately
started, loopback-only dashboard. Default 127.0.0.1:8001; remote bind is refused
until HTTPS/private networking is verified. This command was not started.

`OMNIDAYT_API_TOKEN`, if set, requires Bearer authentication even locally;
minimum 32 characters at startup. Keep it in a secret store/environment, not
source control, command history, logs, URL queries or chat. Forwarded headers
are not trusted. Without a token, only actual loopback clients are allowed.
Directly exposing `engine.api.main:app` bypasses the wrapper and is NOT an
approved deployment route. Deployment/service supervision/TLS remain pending.

`/curve` does not invent an 80 percent payout. Existing orders do not preserve
confirmed realized contract profit, so each point has result=null and an
explicit missing-evidence reason. UI consumers must show unavailable rather
than converting this to zero or measured return. Full historical P&L requires
confirmed broker contract fields and reconciliation, not a guessed payout.

SQLite backup uses the SQLite online-backup API for a consistent snapshot,
including committed WAL frames. Binary and SQL exports are produced from that
snapshot. Retention accepts 1..100. Tests restore a live WAL backup and verify
integrity plus the row committed after WAL activation. This is local recovery,
not encrypted off-host backup; hosting persistence, off-host destination,
restore runbook/operational scheduling and user-visible final installation
remain pending. Do not call the ecosystem fully deployed.
