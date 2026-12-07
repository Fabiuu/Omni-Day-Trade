import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scripts.aceite_1_live_demo as runner
import test_golden_borda_off_byte_a_byte as golden


def _linhas_cycle_log(raiz):
    texto = (raiz / 'work' / 'cycle-log.jsonl').read_text(encoding='utf-8')
    return [json.loads(linha) for linha in texto.splitlines()
            if linha.strip().startswith('{')]


@pytest.mark.asyncio
async def test_timer_e8_cancelando_pula_cada_borda_uma_vez_fora_do_demo96(
        tmp_path, monkeypatch, capsys):
    # Livelock (#194): fora do demo96 (caminho do REAL) a borda cancelada
    # pelo timer E-8 voltava ao loop. Agora cada borda cancelada vira
    # processada UMA vez, com o motivo e8_sem_sinal, e o runner avanca.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    monkeypatch.setattr(runner, '_teto_fallback_s', lambda *a, **k: 10 ** 9)
    with pytest.raises(AssertionError):
        await golden._dirige_borda_fixture(tmp_path, monkeypatch, capsys)
    linhas = _linhas_cycle_log(tmp_path)
    bordas = [r['entry_s'] for r in linhas
              if r.get('gate_reason') == 'e8_sem_sinal']
    assert len(bordas) >= 2, bordas
    assert bordas == sorted(set(bordas)), bordas
    assert len(linhas) < 100, len(linhas)


@pytest.mark.asyncio
async def test_timer_e8_nao_usa_asyncio_sleep_real(
        tmp_path, monkeypatch, capsys):
    # O timer dorme e decide pelo MESMO relogio injetado (sleep do
    # runner): nenhuma espera real positiva na borda do fixture.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    reais = []
    original = asyncio.sleep

    async def espia(atraso, *args, **kwargs):
        if atraso:
            reais.append(atraso)
        return await original(atraso, *args, **kwargs)

    monkeypatch.setattr(asyncio, 'sleep', espia)
    await golden._dirige_borda_fixture(tmp_path, monkeypatch, capsys)
    assert reais == [], reais
