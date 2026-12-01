# Public catalog process B: offline implementation, no public smoke

Manual finite process owner and closed child transport. Implemented for reviewed
offline/fake/local-loopback tests only. Every external public request remains a
separate approval. One approved manual invocation (2026-11-12) never reached the
network: the operator used the system python (websockets 15.0.1) instead of the
checkout virtualenv (17.4) and the child's environment gate refused it.
Readiness BLOCKED, not a24/7 engine, Windows acceptance or personal-PC test.

## Command and effect boundary

Future explicit command, not an automatically run smoke:

    python scripts/forex_public_catalog_once.py --root /existing-parent/new-leaf --fetch-public-catalog-once

Invoke with the checkout virtualenv interpreter (websockets 17.4), never the
system python: the child pins websockets 17.4 with WEBSOCKETS_MAX_FRAGMENTS=64
(provided by the parent's curated child environment) and refuses anything else
at its pre-network environment gate. On failure the child publishes
child-error.json (exception class and stage only, never the message) and the
parent surfaces it in parent-diag.json; the CLI error strings are unchanged.

Only that exact grammar, --help alone inert. Import creates no process/root or
network. No endpoint/token/proxy/header/input/client/duration/resume/force knobs.
Root new/exclusive0700POSIX, existing nonsymlink parents checked by lstat before
resolution, absolute canonical native path. Existing leaf, dot/dotdot, doubled/
trailing separators, volume/checkout roots refused. No delete/prune/cleanup or
resume. Parent/child preserve partial files. These checks are not universal
TOCTOU/mount/reparse-point/hardlink protection. Parent directories unchanged.

Endpoint fixed wss://api.derivws.com/trading/v1/options/ws/public, single
application request {"active_symbols":"full","req_id":1}. No authentication,
OTP/authorize/accounts/proposal/buy/sell/balance/ticks/history/subscriptions.
No credentials/.env/config/DB/memory read. Public documentation is not proof of
an acquired catalog or accountNO_BUY. A/parser/sessão V1 remain unchanged.

## Process ownership

Parent uses absolute current sys.executable and checkout child path, shellFalse,
close_fdsTrue, stdin/stdout/stderrDEVNULL. Child -I -B, cwd private newroot, imports
only stdlib+websockets17.4. Env allowlist: fragment64; Windows SystemRoot and TEMP/
TMP set to private root. Proxy/SSLKEYLOG/PYTHON/config/secret environment excluded.
TLS default trust+hostname/certificate verification, not certificate pinning.

POSIX separate session; Windows new processgroup where supported, unvalidated on
Windows. Parent scalar-only first-signal handlers installed after root/session,
before Popen; owner forwards STOP from25ms wait. Repeated signals don't abort
drain or spawn again. Handlers restored after drain/write. Signals before install/
after restore outside coverage. No external PID/group killed.

Popen/start/alocation/OS/FS operations have NO hard deadline. Popen failure without
handle is START_UNCONFIRMED, no retry and retained owner. It doesn't prove no
child was ever created. This is an explicit unresolved state, not safe success.

## IPC files, not Pipe framing

Only parent-session.json(512B), child-ready.part/json(512B), parent-go.part/json
(512B), parent-stop.json(256B), catalog-response.part/bin(262144B), child-result.part/
json(1024B), acquisition-summary.json(8192B). No per-tick log. Each created O_EXCL
0600POSIX, .part closed before rename to absent final destination. Rename isn't
fsync/power-loss durability. Root partials cannot be reused.

Readers reject symlink/nonregular/FIFO/socket/device/directory/hardlink count!=1,
cap before read, O_NOFOLLOW/O_NONBLOCK when available, fstat inode/size regular
match and read(cap+1). No universal defense against a hostile same-user host or
filesystem freeze; POSIX checks don't validate Windows ACLs/reparsepoints.
Controls use fixed shapes/types/IDs, bounded bytes/depth4, duplicate-key and
NaN/Infinity rejection. No pickle/Pipe/Queue/streaming partial-frame reads.

Parent never reads result/payload until poll+wait confirm child exit/reap and
known returncode. A result file while a child remains alive cannot produce
success. Errors/deadlines/signals never accept a late completed file.

## READY, clock comparison and deadline

Child verifies websocket version/config import and publishes READY before DNS/
socket. READY means awaiting GO, not source/clock proof by itself. Parent records
monotonic before launch and at READY observation and requires child_us inside
that interval before publishing GO. Child validates ready<=GOstart<=ownnow<deadline.
This is an observed same-host clock comparison, not cryptographic/host antitamper,
and not Windows acceptance. Caller/fake clock facts can lie; don't claim otherwise.

Startup3s after Popen returns. Child no GO after3s exits without socket. Parent GO
contains absolute start/deadline10s; slow child cannot restart10s. Monotonic integer
us, no UTC conversion for deadlines. Bool/subclass/negative/backward clocks fail.
Native startup/drain/reap clocks do not depend on injected work clock.

10s includes DNS/TLS/connect/send/recv/close. Open<=5s, close<=1s, enclosing absolute
remaining budget bounds awaits; control frames don't renew it. Parent also has a
native fixed backstop when worker clock is broken. Child STOP check25ms cancels
fetch; blocked DNS/asyncio executor shutdown can still prevent child exit.

STOP/timeout/error: request STOP, native drain1s, terminate/wait1s, kill/wait1s.
Windows kill aliases terminate. Sending a signal isn't reap or acknowledgment.
Force never returns success even if response exists. Still alive => retained
owner+handle, CLEANUP_UNCONFIRMED, no second child. Module registry and CLI owner
registry preserve reference across exceptions/CLI rc3, with retrycleanup method.
No daemon hiding. If cleanup later succeeds, handle can be reaped; no new run.

Parentdeath, OS-blocked reaping, Windows behavior remain open gaps. Auto-budget
isn't a parent-crash guarantee. No JobObject/prctl service. Test harnesses own and
reap only their children. This finite test isn't permission for unattended24/7.

## Transport version and controls

Installed17.4 metadata/source inspected, existing requirements unchanged. Use
asyncio API rather than sync's daemon receive thread. proxyNone, compressionNone,
ping_intervalNone/ping_timeoutNone, no headers/origin/subprotocol/useragent;
max_size262144, max_queue(2,1), write_limit4096, default verified TLS. Private
NoRedirectConnect.process_redirect returns a fixed error, never redirect URL,
including same-origin. One await connect, never auto-reconnect iterator.

max_queue is FLOW CONTROL, not a proven hard RAM/frame cap. Fragment64 limits
fragments PER MESSAGE, not total/control frames. ping_intervalNone disables client
keepalive, NOT automatic PONG. A single application send does NOT mean no control
writes. Local-loopback control flood tests observe automatic PONG while no app
response arrives, and the absolute deadline still ends the attempt. Separate
owner timeout tests prove a live/hung child cannot renew parent budget.

WEBSOCKETS_MAX_FRAGMENTS64 set before child import. Actual loopback canary:
64 frames accepted,65 refused. send(iterable) adds a final empty continuation,
so test iterable count is63/64 respectively. Don't increase production limit to
make a mistaken frame-count test pass. Incoming default recv distinguishes text
str from binary bytes; binary rejected without decodeTrue conversion. Only one
application message accepted, then close/wait_closed observed. Error/oversize/
unexpected payload doesn't get skipped until a desired response appears.

Child uses silent logger+DEVNULL; errors fixed, no headers/payload/traceback output.
asyncio cancellation cannot kill a DNS thread, so parent process isolation matters.
Close timeout aborts local transport; without BOTH close frames the run now fails (see close-handshake section below), never proves remote cancellation.

## Final validation and provenance

After reap/exit0, validate result IDs/closed flag/caps/hash/timestamps, bounded
payload and parserA. Initial checked timestamp may feed A, but final native work
clock is sampled AFTER parserA and recheck. Require GOstart<=received<=finalchecked
<=deadline. Parser/decode/recheck consuming remaining budget => LATE_RESPONSE.
Pending signal beats success before summary; a signal during disk publication
suppresses stdout/rc0, though a historical summary file may already be present.
No claim that writing a file is atomic with arrival of a process signal.

A inner result remains OFFLINE_TEST_BYTES. Outer acquisition record is distinct:
real closed/reaped fixed socket path could label PUBLIC_SOCKET_RECEIPT, but no
such run has occurred here. Private fake-command composition always emits
TEST_TRANSPORT_ONLY/public_socket_observedFalse. No external CLI override. Host/
caller tampering is not prevented by library provenance fields.

Summary has counts/hash/IDs/epoch/checked clocks/processclose/reap flags, no full
symbol list. Original payload retained as private historical bytes, never restored
as current input. Future owner must keep newest A evaluation for high-water chain;
this one-shot owner isn't persistent/global antireplay. UTC/disk never renew TTL.

ExposureUNKNOWN, price/votes/settlementUNAVAILABLE, WAITING_FOR_VERIFIED_INPUT,
sourceTTL/account/900s/providerNO_BUY/execution/purchase/live/Windows/calibratedFalse.
No intent/FINAL/rollover/EMPTY-account/globalSTOP/readiness implied.

## Exit/error behavior

Input rc2 CATALOG_PROCESS_INPUT_REJECTED. Fixed rc3 PROCESS_FAILED, START_UNCONFIRMED,
CLEANUP_UNCONFIRMED, LATE_RESPONSE or allowlisted CatalogReceiptError. SIGINT130/
SIGTERM143 only after confirmed cleanup, no success stdout. Normal success0:
exclusive0600 summary, typed reread, one JSON stdout/stderr empty. Internal output/
warnings captured. Error preserves partials and never echoes paths/argv/exception.

## Evidence boundary and references

Tests are fake-process and local-loopback only. TLS kwargs/cert verification are
checked in fakes; plain loopback disables TLS only in its private harness. That
isn't external TLS/broker handshake validation. Normal/-O smoke stays offline.
Public first smoke, Windows/personalPC/parentdeath remain separately unapproved.

https://developers.deriv.com/docs/options/ws-public/
https://developers.deriv.com/docs/workflows/
https://websockets.readthedocs.io/en/latest/project/changelog.html
https://websockets.readthedocs.io/en/17.3/reference/asyncio/client.html (doc17.3;
API compared to installed17.4 source, not claimed identical by assumption)
https://websockets.readthedocs.io/en/17.1/topics/proxies.html
https://docs.python.org/3/library/subprocess.html

No build/install/deploy, main promotion, broker/account call or public smoke is
part of this offline lot. No new source runner/F16/legacy transport imported.

## Review clarification, docs-only after the validated code fold

The local loopback case named closehang exercises recv-timeout because it does
not send a catalog first. It does NOT prove a remote peer withholding the close
handshake after sending a catalog. Separate reviewer -O canaries checked stalled
close()/wait_closed() paths; neither is public TLS/remote end-to-end acceptance.
Owner registries retain handles ONLY while the parent process lives. Parent death,
OS filesystem/start/reap behavior and Windows remain unvalidated gaps. The first
manual public request remains NOT AUTHORIZED and has not been executed.

Full5333/rc0/logSHA256bc53b188cbc417927cbdc73143feaae41801c1663be8da8bf6550fced7d543dc
belongs to candidate dc767fd8f755b556a726e6f35f1a69e8f98030aa and exact fold
d1def088f9cce3ab75d91a974ae0f70835238643/tree1ea42989d0474d9ad3eac12733e2580182fbc5a3.
It is not a full test of the different tree created by this later docs-only note.

## Close-handshake confirmation after payload (offline fix, this lot)

Payload in hand is not a close proof. Before this lot the child returned success
when a peer sent one complete application message (transport payload, not a
parser-A catalog) and then withheld its close frame: the local
close_timeout aborted the transport silently and child-result.json claimed
closed_confirmed=True without any received close frame. The child now requires
BOTH close frames (close_sent and close_rcvd) after close()/wait_closed();
otherwise it fails, aborts the local transport and publishes nothing. A
raw-socket loopback harness (the websockets server library auto-answers close
frames and cannot hold one) proves: closeok success; closehold failure through
the close_timeout path inside the budget, not the outer deadline; closehold-echo
(echoed close frame, TCP held open) success, since the RFC close handshake
completed. These cases prove transport/close-handshake behavior after a complete
application message only, NOT parser-A catalog end-to-end. Unit fakes cover withheld peer close and missing local close send,
both failing with transport abort and no success. This is plain loopback, not
public TLS/remote end-to-end acceptance. Windows/personalPC/parentdeath remain
open gaps. The first manual public request remains NOT AUTHORIZED and has not
been executed.
