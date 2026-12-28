"""Relay da bandeja sobe com log de erros ligado.

Sem ODT_ERROS_LOG=1 no processo do relay, relay_falhou e no-op:
falha de publicacao pro painel online nao aparece em errors.jsonl
e o grafico stale fica sem causa registrada.
"""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
TRAY = (RAIZ / "ops" / "painel" / "omni-tray.ps1").read_text(
    encoding="utf-8")


def test_relay_da_bandeja_liga_erros_log():
    bloco = TRAY[TRAY.index("function Start-OmniRelay"):]
    bloco = bloco[:bloco.index("\n}")]
    assert "$env:ODT_RELAY_ENABLED='1'" in bloco
    assert "$env:ODT_ERROS_LOG='1'" in bloco
