"""Universo forex real derivado do recibo público autorizado de 12/11 10:48.

25 pares forex da Deriv, derivados do recibo público (payload sha256
a6b6a755361fb86c1f15af2bbd0d299d3c40685479b5aacbf4db899049c19213) — fixture
tests/fixtures/forex_public_rows_20261112.json, SEM nova chamada ao endpoint.
Fonte canônica para o caçador (varredura shadow-only dos 25 pares reais).
"""
FOREX_UNIVERSE_20261112 = frozenset({
    "frxAUDCAD", "frxAUDCHF", "frxAUDJPY", "frxAUDNZD", "frxAUDUSD",
    "frxEURAUD", "frxEURCAD", "frxEURCHF", "frxEURGBP", "frxEURJPY",
    "frxEURNZD", "frxEURUSD", "frxGBPAUD", "frxGBPCAD", "frxGBPCHF",
    "frxGBPJPY", "frxGBPNZD", "frxGBPUSD", "frxNZDJPY", "frxNZDUSD",
    "frxUSDCAD", "frxUSDCHF", "frxUSDJPY", "frxUSDMXN", "frxUSDPLN",
})
FOREX_UNIVERSE_20261112_RECEIPT_SHA256 = "a6b6a755361fb86c1f15af2bbd0d299d3c40685479b5aacbf4db899049c19213"
