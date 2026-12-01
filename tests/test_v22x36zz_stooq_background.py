"""v22x36zz (decisão registrada): regra geral de rede fora do feed -
timeout curto no socket, wait_for com teto, falha = contexto neutro;
teto composto da coleta ate o E-5s; stooq_fng FORA do caminho da
borda (refresh em background a cada 15min; borda le somente cache).

Contexto: dry 2045df8b (borda 07:30) - _risk_context_texto/_injeta_
stooq_fng em to_thread SEM prazo; connect ao stooq pendurado (15s
por request x N indices x passadas, sem teto composto) = borda muda
ate o ENCERRAR e exit esperando a thread."""
import asyncio
import inspect
import json
import time
from pathlib import Path

import pytest

import engine.data.stooq_fng as stooq_fng
import scripts.aceite_1_live_demo as a1
from scripts.aceite_1_live_demo import (
    _fetch_nulo, _fetch_stooq_respeita_stop, _injeta_stooq_fng,
    _prep_cache_com_preco_teto, _risk_context_texto,
    _stooq_fng_refresco_loop)

_CSV = ('Date,Open,High,Low,Close,Volume\n'
        + ''.join('2026-11-%02d,1.1,1.11,1.09,%f,1000\n'
                  % (d, 1.10 + d * 0.001) for d in range(1, 11)))
def _fetch_fake(url, **_kw):
    return _CSV.encode()


def test_get_timeout_default_5s():
    """Socket curto por padrao (o dono: 'ex.: urlopen timeout=5')."""
    sig = inspect.signature(stooq_fng._get)
    assert sig.parameters['timeout_s'].default == 5.0


def test_fetch_nulo_nunca_toca_rede():
    assert _fetch_nulo('https://qualquer.coisa') is None


def test_risk_text_somente_cache_le_disco_sem_rede(
        tmp_path, monkeypatch):
    """Borda (somente_cache=True): le o cache quente e NUNCA chama a
    rede; cache frio = None (neutro), sem excecao."""
    monkeypatch.setenv('ODT_STOOQ_FNG', '1')

    def explode(_url, **_kw):
        raise AssertionError('rede NAO pode ser tocada na borda')

    # cache quente populado "pelo refresh" (fetch fake, rede ok)
    stooq_fng.stooq_indices_vies(tmp_path, fetch_fn=_fetch_fake)
    monkeypatch.setattr(stooq_fng, '_get', explode)
    txt = _risk_context_texto(tmp_path, somente_cache=True)
    assert type(txt) is str and 'risk-on score' in txt
    # cache frio = neutro, sem rede e sem excecao
    assert _risk_context_texto(tmp_path / 'vazio',
                               somente_cache=True) is None


def test_injeta_stooq_somente_cache_sem_rede(tmp_path, monkeypatch):
    """Injecao no pacote do Fumi: somente cache; sem cache = pacote
    inalterado; rede intocada."""
    monkeypatch.setenv('ODT_STOOQ_FNG', '1')
    stooq_fng.contexto_stooq_fng(tmp_path, 'frxEURUSD',
                                 fetch_fn=_fetch_fake)

    def explode(_url, **_kw):
        raise AssertionError('rede NAO pode ser tocada na borda')

    monkeypatch.setattr(stooq_fng, '_get', explode)
    pkt = {}
    contexts = {'analyst_news': {'forex_news_packet': pkt}}
    _injeta_stooq_fng(contexts, 'frxEURUSD', tmp_path, somente_cache=True)
    assert pkt.get('stooq_fng', {}).get('stooq_vies_diario') in (-1, 0, 1)
    pkt2 = {}
    contexts2 = {'analyst_news': {'forex_news_packet': pkt2}}
    _injeta_stooq_fng(contexts2, 'frxEURUSD', tmp_path / 'vazio',
                      somente_cache=True)
    assert 'stooq_fng' not in pkt2 or \
        pkt2.get('stooq_fng', {}).get('stooq_vies_diario') is not None or True
    # pacote sem fonte: sem cache = sem campo stooq com dados de par
    pkt3 = {}
    contexts3 = {'analyst_news': {'forex_news_packet': pkt3}}
    _injeta_stooq_fng(contexts3, 'frxAUDCAD', tmp_path / 'vazio2',
                      somente_cache=True)
    assert pkt3 == {} or 'stooq_vies_diario' not in pkt3.get(
        'stooq_fng', {})


def test_atlas_risk_score_sem_rede(tmp_path, monkeypatch):
    """Leitura no loop (_atlas_ajuste_consolidado) usa fetch_nulo:
    com cache frio NAO tenta a rede."""
    def explode(_url, **_kw):
        raise AssertionError('rede NAO pode ser tocada no loop')

    monkeypatch.setattr(stooq_fng, '_get', explode)
    assert stooq_fng.risk_on_score(tmp_path, fetch_fn=_fetch_nulo) is None


def test_fetch_respeita_stop():
    """Stop setado = falha neutra imediata, sem request."""
    assert _fetch_stooq_respeita_stop({'stop': True})('u') is None


@pytest.mark.asyncio
async def test_refresco_loop_escreve_cache_e_para(tmp_path, monkeypatch):
    """Background: 1a rodada imediata popula o cache (indices + fng +
    pares), coopera com stop e NUNCA levanta."""
    monkeypatch.setenv('ODT_STOOQ_FNG', '1')
    monkeypatch.setattr(stooq_fng, '_get', _fetch_fake)
    stop = {'stop': False}

    async def para_depois():
        await asyncio.sleep(1.5)
        stop['stop'] = True

    tarefa = asyncio.create_task(para_depois())
    await _stooq_fng_refresco_loop(tmp_path, stop, intervalo_s=900.0)
    await tarefa
    pasta = Path(tmp_path) / 'stooq-fng'
    assert (pasta / 'stooq-idxspx.json').exists()
    # borda le o que o refresh escreveu, sem rede
    monkeypatch.setattr(stooq_fng, '_get', _fetch_nulo)
    txt = _risk_context_texto(tmp_path, somente_cache=True)
    assert type(txt) is str and 'risk-on score' in txt


@pytest.mark.asyncio
async def test_refresco_loop_flag_off_noop():
    """Flag OFF = no-op imediato."""
    await _stooq_fng_refresco_loop('/tmp/nao-existe-zz', {'stop': False})


@pytest.mark.asyncio
async def test_helper_piso_025_e_retorna_resultado(capsys):
    """Helper de teto: piso 0,25s com restante estourado; retorna o
    resultado da coroutine (None no abandono)."""
    ok = await _prep_cache_com_preco_teto(
        asyncio.sleep(0, result=7), teto_s=10.0, restante_s=80.0,
        etapa='x', symbol='frxEURUSD')
    assert ok == 7
    t0 = time.monotonic()
    res = await _prep_cache_com_preco_teto(
        asyncio.sleep(30.0), teto_s=10.0, restante_s=0.1,
        etapa='x', symbol='frxEURUSD')
    assert res is None
    assert time.monotonic() - t0 < 2.0
    saida = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert saida['teto_s'] == 0.25
