# Tutorial 3 — Set up Deriv DEMO access

## 1. Create/sign in to a Deriv DEMO account

Deriv provides a free demo account with virtual funds. Create one at `deriv.com` (free, no real money involved).

## 2. Generate the API token

1. In `app.deriv.com`, go to **Settings → Security → API Token** (or `app.deriv.com/account/api-token`).
2. Create a token with the **Read** and **Trade** scopes. **Never** enable payment/transfer scopes.
3. Copy the token — it stays **only on your machine**, in the local configuration.

## 3. Configure Omni

In the app's `config.json` (at `Documents\OmniDayTrade\config.json`):

```json
{
  "DERIV_API_TOKEN": "your_DEMO_account_token",
  "DERIV_APP_ID": "1089"
}
```

- `DERIV_API_TOKEN`: the **DEMO account** token (Read + Trade).
- `DERIV_APP_ID`: `1089` (Deriv's own public app_id for testing).

> 🔒 The token **never** goes to the panel, the code or the cloud. The public panel in DEMO mode doesn't even display this field. The repository's guard tests scan the code to guarantee no token or secret ever appears in the bundle.

## 4. Validate

On startup, the engine checks the **DEMO account pin** before accepting any order: if the account isn't the expected demo, it **won't trade** (fail-closed).

Next: [Tutorial 4 — First run](04-first-run.md).
