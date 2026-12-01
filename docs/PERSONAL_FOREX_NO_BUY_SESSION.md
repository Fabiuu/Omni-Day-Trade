# Local RAM-only session without verified inputs

Status: a finite cooperative worker owner, not a 24/7 engine, Windows application,
Deriv session, market analysis or 15+15 cycle. Release readiness stays BLOCKED.
It does not import engine/application/lifecycle/F16/storage, provider, executor,
LLM, fixtures, reducers or archives. No configuration, history, memory, input
market data, stdin or network is read. Normal imports still read Python source.

## Manual command

From the checkout with an existing Python installation:

    python scripts/personal_forex_no_buy_session.py --root /existing-parent/new-leaf

Exactly --root and its value are accepted. No abbreviations, extra arguments,
--root=value, duration/live/resume/force options or input files. --help alone is
inert. The destination must be a new absolute canonical native path. Existing
leaf (even empty/partial), missing parent, symlink parent/leaf, dot segments,
doubled/trailing separators, volume root and checkout root are refused. Parents
are checked with lstat before resolution. Exclusive mkdir uses 0700 on POSIX;
parents are not changed. No deletion, cleanup, pruning or resume. This is not
universal protection against TOCTOU, mounts or Windows reparse points.

## Ownership and time

Every run creates fresh local session_id and clock_epoch identifiers (32 lowercase
hex characters), not account authentication. Initial state is
INITIAL_UNKNOWN_STOPPED, exposure UNKNOWN. Previous summaries are never read.

A closed non-daemon worker enters WAITING_FOR_VERIFIED_INPUT and publishes ready
from its actual work body. It waits on stop_requested with Event.wait(0.05), with
no external work or busy loop. The owner observes ready before starting its fixed
2-second monotonic work window. Native startup timeout is separately 1 second;
native join timeout is separately 1 second. A deadline requests STOP, not success.
Only worker STOP acknowledgment, finished, completed join and not-alive together
permit STOPPED_OBSERVED. Finished alone is not acknowledgment. Fake elapsed times
of 900/1800 seconds cannot produce analysis_complete, FINAL, rollover or intents.
No inputs means source/votes/settlement UNAVAILABLE and exposure UNKNOWN.

Invalid work clocks (negative, backward, NaN/infinite, bool/string/subclass) fail
closed. Cleanup uses native bounded waits/join independently of that work clock.
Owner failure still requests STOP and joins in finally.

There is NO hard process-exit bound: Python cannot safely kill an arbitrary
thread. A non-cooperative non-daemon worker can prevent process exit even after
a join timeout returns an error. Production here has only the closed cooperative
worker, with no blocking client/callback. Any future blocking input requires a
separate process-owner contract. Never daemonize a live worker to hide it. Join
fault tests use controlled fakes, not real orphan threads. The external test
harness has a 60-second timeout, not an operational recovery promise.

This is not global single-instance or global exposure control. Separate roots
can run concurrently; STOP affects only this owner's worker. Root exclusivity is
filesystem destination protection, not an account lease.

## Controls and signals

stdin is ignored, including EOF, bytes and open pipes. STOP uses the deadline or
SIGINT/Ctrl-C/SIGTERM where supported. Handlers are installed only after validated
root and session creation, before starting the worker. Handlers record only the
first scalar signal, without Event.set, locks, joins, JSON or I/O. The owner
observes it in wait intervals up to 50 ms and forwards STOP. First owner reason
wins; an already captured SIGINT takes priority over deadline. Repeated signals
during drain/summary write do not restart the worker or abort drain. Handlers are
restored in finally after drain/write. Signals before installation, and after
restoration, are outside this protection.

A signal before ready is sticky. WAITING is reported only if the worker really
entered it. Startup failure never emits fabricated success/ready/worker_started.
Real POSIX signal tests use a separate harness to prove handlers plus ready before
sending. No production READY file. Windows signal support is not validated.
CANCEL and clock/worker injections exist only in the private test API, not CLI.

## Output and partial files

Normal deadline success: rc0. Observed and joined SIGINT/SIGTERM: rc130/143.
Success prints one JSON object and no stderr. Input/root rejection: rc2 with
SESSION_INPUT_REJECTED. Startup/clock/file failure: rc3 SESSION_FAILED. Missing
ack or still-alive worker: rc3 SESSION_STOP_UNCONFIRMED. No success JSON on failure,
tracebacks, paths, argv or exception text. Internal warnings/output are captured.

After confirmed join, only session-summary.json is created, O_EXCL and 0600 on
POSIX, at most 8192 UTF-8 bytes; exact types/values are reread before stdout.
Write/reread failure preserves partial artifacts. A later invocation refuses
that root. No fsync, power-loss durability or resumable state is promised.

The summary keeps provider_no_buy_verified, execution_allowed, purchase_gate,
live_ready, windows_validated and calibrated false. Market input states remain
UNAVAILABLE; exposure UNKNOWN; zero hypothetical intents. Local STOP observed is
not provider NO_BUY, verified empty account, market readiness or a settled result.
UTC is omitted; local monotonic epochs cannot be compared across restart.

## Evidence boundary

Tests cover ordinary and optimized subprocesses, stdin ignoring, socket blocking
before imports on the tested path, forbidden-module absence, inert import/help,
path grammar/exclusivity/permissions, fake clocks, startup/ack/join failures,
signal ordering/repetition, sentinels and partial-write/typed-reread failures.
AST checks are not a sandbox. Linux tests do not validate Windows ACLs, tray,
DLLs, antivirus, 24/7 operation, live data, providers, agents or purchases.

The future target remains a manual-start personal-PC engine, DEMO forex 900-second
contracts and the same Vercel panel in phone landscape. This lot does not wire
launcher/tray/API/panel, package, install, deploy or promote main.
