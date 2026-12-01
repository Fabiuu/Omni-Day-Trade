# T202 - Bounded staged cloud bootstrap (offline)

- Code-only reproducible notebook builder. No keys, user data or prior outputs.
- Outer Linux supervisor covers provisioning, pinned source fetch, worker and graph cleanup: 600 s total, shared start epoch, work stops at 540 s, remaining 60 s reserved for cleanup.
- Resource sampling: 3 GiB RSS / 4 GiB allocated storage, descendants tracked by PID/starttime, group killed. This is not hostile-process sandboxing and does not prove machine Stopped.
- Inner result uses a fresh private path, so an older notebook result cannot become evidence.
- Protected provider variables are passed only into the supervised bootstrap and scoped HTTP worker. The simulation child receives dummy local proxy auth, no provider key.
- Original OASIS schema preflight serializes bound SocialAction methods with no channel, before any external API call. Failure is a stop, not fallback.
- Compact report and action-memory adaptations remain explicit. No calibration, market export or orders.
- Four new offline tests passed. Codex read-only initial review reproduced the unused total deadline and drove the outer wrapper. Second review found no confirmed visible-code bug. Speculative key leak and unverified Stopped concerns were not treated as success evidence; external checks remain mandatory.
- No cloud execution is claimed by this commit. Current quota inspection is provided separately by main before the single permitted synthetic smoke.
