# T221: outer metadata recovery after missing inner report

The generated outer notebook now chooses one exact fresh inner-work leaf under its own private temporary root. Inner setup creates that leaf exclusively and rejects reuse or symlink ancestry. The outer knows the worker audit location without globbing unrelated directories or accepting a worker-supplied path.

After the outer process supervisor confirms tracked cleanup, it reads the pre-worker manifest and recovers only the existing sanitized metadata projection from that exact leaf. If the inner result was never written, the final attached outer result can still retain compatible counts/checkpoints. If tracked stop is unconfirmed, no recovery is attempted. No provider call, cleanup mutation or replay is added by recovery.

Offline tests execute the actual generated outer code with a dummy supervisor and a real dummy worker ledger, deleting the worker result and omitting the inner report. They verify recovery of six dummy calls only after tracked stop, false machine verification, and an incomplete outer state. Separate tests prove inner root reuse is refused.

Codex also identified a manifest schema bug: JSON version=true equaled Python integer1. The strict reader now requires an actual integer version. This does not make local receipts cryptographically independent.

Limits remain: if the outer notebook process itself is killed or the filesystem is lost, no final attached artifact is guaranteed. Tracked descendant cleanup is sampled, not hostile-process isolation. Active-machine shutdown and durable external watchdog are still unverified. Original cloud ValueError and NVIDIA use are still unknown. No cloud/provider/secret action occurred, and this change does not authorize a new smoke.
