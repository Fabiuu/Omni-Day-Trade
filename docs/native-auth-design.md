# Google Drive and Deriv native authentication design

Owner update2026-11-07 19:00 Sao Paulo, relayed by main: prepare Google account
and Deriv connection in the software; constant configured connection to backup
folder. This is DESIGN ONLY. Do not perform real authentication until the flow
is selected. Deriv demo only, no orders, no real-money fallback.

## Google

Use dono@exemplo.com for the specified private encrypted-backup folder.
Separate product OAuth grant from the assistant's own connected Google account.
The desktop app is a public client; an embedded client secret is not confidential.
System browser + PKCE + desktop-supported loopback callback, state verification,
short-lived listener, never embedded password form. Request minimal Drive scope
preferably drive.file, then explicit folder grant/Picker. Existing folder was
created by another client, so verify actual authorization rather than assuming
its known ID grants access. No broad full-Drive scope silently.

Persist refresh credentials in Windows Credential Manager/DPAPI or selected
vault, never plaintext config. Revoke/disconnect controls stop further uploads,
clear local tokens and leave existing backups unless separately requested.
A configured connection is not a guarantee of permanent token validity: expose
reauth-required, revoked, offline, quota-full and last-verified-backup states.
Google consent screen test/publishing settings may limit refresh-token lifetime;
resolve actual OAuth app registration and verification before promising constant
connection. Backup encryption recovery key is separate from OAuth credentials.
See drive-backup-design.md for encryption, minimal datasets, upload and recovery.

## Deriv demo

Do not treat Deriv's old and new authentication examples as interchangeable.
Current workflow docs describe PAT apps for native/CLI and OAuth apps with
client_id/client_secret plus an HTTPS redirect URI. Another authentication page
shows an older app_id redirect with session tokens in query parameters. A native
binary cannot keep a client_secret confidential; do not invent a secure desktop
PKCE flow if Deriv has not documented it for the selected API/app generation.

Recommended initial candidate: PAT type application for this personal native
research/demo tool, subject to selecting the exact API generation/App ID and
scope requirements first. User supplies PAT via secure vault flow or native
protected input, never chat. Do not generate/request token until that flow is
approved. Keep PAT in Windows protected credential store; separate demo account
identity in non-secret config. Least necessary read/account access only; never
request trade/account-management/payment rights merely because example docs do.
If intended market/account reads require broader rights, surface that gap first.
Public market data does not require silently escalating to account authorization.

For current Options API, PAT/JWT Bearer + Deriv-App-ID obtains short-lived OTP
WebSocket URL through the account OTP endpoint. The account ID determines demo
versus real. Validate account metadata/demo classification AND exact allowed
host/path for demo before connecting; a demo-looking prefix alone is insufficient.
Refuse every real endpoint/account. Token, Authorization headers, OTP URLs and
legacy callback query tokens are secrets: redact before logging/exception/report,
never copy sample console.log patterns that print authenticated URLs.

The selected client must be generation-specific: classic WebSocket authorize
and new REST+OTP contracts need separate adapters/tests, not a mixed endpoint
string. Existing prepared collectors/tests do not establish live account access.
No authenticated balance, history or contract calls have been made for this design.

## Connection behavior

Local credential provider supplies secrets only in memory to the exact adapter.
No secrets in SQLite history/evidence, prompt inputs, model cloud payloads, crash
reports, backup archives or Git. Tokens never travel through the generic cloud
model bridge. Stop on invalid/revoked token and show reauth-needed; bounded
reconnect/backoff for transient network loss, no infinite login/verification loop.
On manual app exit, close WebSockets/refresh jobs and release local locks. No
Windows autostart or company-network/system changes. Transport authentication
is not authority to send an order: order methods remain disabled independently.

## Decisions still needed

1. Google OAuth app/client registration owner, consent test/production setting,
   selected minimal scopes and Picker folder grant. One user consent flow later.
2. Backup recovery-secret custody plus cadence/retention/storage/queue ceiling.
3. Deriv exact app/API generation and demo account identity, least scopes, PAT
   versus a documented secure native OAuth route. Then secure token collection.
4. Actual Windows credential-store/loopback/revocation/crash behavior tests on an
   authorized machine. No authentication/install/run is authorized by this doc.

## Official sources read2026-11-07

Google desktop public clients and PKCE:
https://developers.google.com/identity/protocols/oauth2/native-app
Drive scopes:
https://developers.google.com/workspace/drive/api/guides/api-specific-auth
Desktop/mobile Picker:
https://developers.google.com/workspace/drive/picker/guides/desktop-mobile-picker
Drive resumable uploads:
https://developers.google.com/workspace/drive/api/guides/manage-uploads
Deriv current workflows/PAT/native versus OAuth:
https://developers.deriv.com/docs/workflows
Deriv other authentication page (different redirect/session-token contract):
https://developers.deriv.com/docs/authentication
Demo WebSocket and OTP:
https://developers.deriv.com/docs/options/ws-demo/
https://developers.deriv.com/docs/options/get-otp/
