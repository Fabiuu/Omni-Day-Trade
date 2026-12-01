# Local state and private encrypted Drive backup

Owner update2026-11-07 18:58 Sao Paulo: collection, documents, data, history,
spreadsheets and local learning state stay in the Windows software. Only heavy
backup destination, NOT the primary DB, a cloud collector, or model-job relay.

## Scope and state

Private folder created by main for the main Google account:
- Account: dono@exemplo.com
- Folder name: Omni DayT - Backups criptografados
- Folder ID: ID_DA_PASTA_DRIVE_PRIVADA
- Reported shared=false; actual uploader must revalidate account/folder ownership,
  trashed state and absence of external permissions before its first upload.
- No upload has been performed. OAuth, key custody and runtime remain unconfigured.

The request for a constant connection means durable configured integration with
visible status/retries while the app runs, not a continuous unencrypted mirror,
a Windows startup service, or silent background running after manual exit.
Cadence, retention and storage ceiling are unresolved, not a fixed approved poll.
A proposed initial design is changed-data snapshots after a debounce and a manual
backup action; exact schedule/limits must be settled before enabling uploads.

## Authentication and secrets

Use installed-desktop Google OAuth with system browser, PKCE and a loopback
callback when supported by the selected Google client; no embedded browser or
service-account private key. A developer OAuth client and Google app verification
may be required. Request least privilege, preferably drive.file for app-created
files with folder selected/granted via Google Picker. A folder created by another
client is not automatically accessible to drive.file: test actual access first.
Do not silently broaden to full Drive scope. Never copy the assistant's connected
Google refresh token or browser cookies into the software.

Keep refresh tokens and encryption material in Windows Credential Manager/DPAPI
or an explicitly selected secure vault, never plaintext config, chat, logs,
command-line arguments, source, crash dumps or backups. Current backup.py uses
OMNI_BACKUP_PASS environment variable; this is development preparation, not the
final Windows key-delivery interface. Replace with a narrow in-process secret
provider. Do not send environment/credentials to model clouds.

Key recovery must be explicit before first backup: a DPAPI-only key cannot recover
on a lost/reinstalled PC. Collect a user-chosen recovery secret through a secure
vault link, or offer a secure recoverable key route. Do not upload the decryption
key beside the blob or imply Drive-account access alone decrypts it. No secret
has been requested/generated here.

## Snapshot and upload flow

1. Local ledger marks dirty datasets; explicit dataset allowlist under trusted
   app data root, not extension-only selection. Exclude tokens, .env, cookies,
   credential stores and unrelated/company directories. File names alone are not
   proof that content lacks credentials. Select project DB/history/evidence and
   approved documents/spreadsheets only.
2. Snapshot SQLite with online backup API, not raw copying live DB/WAL. Stage
   bounded files in a private Windows temp area with tested ACL/reparse protection.
   Existing AES256-GCM/scrypt authenticated-manifest format is prepared, not a
   proven Windows implementation; add known-answer/round-trip and resource tests.
3. Encrypt locally before network upload. Use fresh cryptographic salt/nonce,
   authenticated manifest, bounded sizes. External name is an opaque backup ID;
   do not expose asset/account/file names. Keep local digest of ciphertext.
4. Persist durable upload queue with idempotency key. Use Google Drive resumable
   upload for bounded ciphertext only. Target exact private folder/account;
   no shares, public links or notifications. Retry transient errors with bounded
   backoff; stop on auth/quota/permission errors and show actionable status.
5. Reconcile an interrupted create by parent+opaque appProperties job ID and
   content size/hash before retrying, to avoid duplicate blobs. A new upload does
   not overwrite/delete the last confirmed good backup. Mark success only after
   upload/readback metadata match and ciphertext download+digest verification.
6. Local ledger records job ID, created time, ciphertext size/hash, source snapshot
   sequence, Drive file ID and verification state, never secrets/plaintext. UI
   distinguishes local snapshot created, queued, uploading, remotely verified,
   last successful backup age, expired auth, quota full and restore-tested.
7. Periodic restore test downloads/decrypts to a separate empty sandbox, validates
   authentication and SQLite integrity, never replaces live DB automatically.
   Show restore-tested separately from upload-verified. Actual Windows ACL and
   crash/resource behavior require acceptance before enabling this integration.

## Failure and retention

Offline mode keeps local state and a bounded pending queue. A blocked backup must
not block local research; stale backup is visible, not silently considered fresh.
Drive free storage is shared with other Google products; verify quota rather than
assuming room. No paid storage upgrade. Retention/deletion is opt-in policy still
pending, preserve at least one independently restore-tested backup; never delete
unrelated Drive items. No automatic restore or conflict merge into live state.

## Implementation boundary

This document is a design, not an uploader/always-on service. Existing B4 backup
cadence was exercised here. Final authorization/setup decisions: OAuth app/client
and selected scopes/folder grant, recovery secret custody, exact datasets,
frequency/queue/storage bounds and retention. Account/folder must be checked live
by whichever execution path implements upload. Heavy cloud model payloads must
not include this backup or its key.

Official auth/upload references and Deriv demo design are in native-auth-design.md.
No Google refresh token should be copied from another app's grant. OAuth desktop
client cannot protect a bundled secret; PKCE and explicit folder grant required.
