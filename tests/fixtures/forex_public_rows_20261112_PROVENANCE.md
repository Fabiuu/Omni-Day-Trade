# Provenance: forex_public_rows_20261112.json

Derived 2026-11-12 10:49 -03 from the receipt payload of ONE authorized manual
public read (single invocation, no auth, no retry; endpoint
wss://api.derivws.com/trading/v1/options/ws/public, request
{"active_symbols":"full","req_id":1}, request_sha256
02d19d91cbaa07f3b394d2472b6e18f1859d57497880aca052a129b72ae29ed9).

Source receipt: payload_sha256
a6b6a755361fb86c1f15af2bbd0d299d3c40685479b5aacbf4db899049c19213
(95 active_symbols: 25 forex kept, 70 non-forex filtered). Derivation: rows with
market=="forex", projected to the 10 contract fields, sorted by
underlying_symbol. Fixture SHA256
f7fcaf881db175ddf446ce99a9537b41d33ef72e3b845915b49a8451cf5ecbb4.

The raw payload is NOT committed. This note documents origin only; it is not
authorization for anything. purchase_gate and every readiness flag stay False.
