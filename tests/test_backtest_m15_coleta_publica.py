"""Testes do --coleta-publica do backtest M15 (fix do HTTP 520).

O WebSocket e mockado (connect falso, sem rede): a coleta reusa
analysis/candles.py - endpoint PUBLICO do motor, paginacao pra tras,
validacao estrita e descarte do ultimo candle incompleto. Falha de
coleta = marcador {"status":"sem_sinal",...} no stdout + rc 3
(distinto de crash; NUNCA 0: verde com falha seria silencioso)."""
import json

import pytest

from analysis import candles as dl
from scripts import backtest_m15 as bt15

BASE = 1767225600  # 2026-01-01 00:00 UTC, multiplo de 900


def _pagina(epoch_ini, n, preco=1.0850):
    """Candles enlatados ascendentes a partir de epoch_ini."""
    rows = []
    p = preco
    for i in range(n):
        o = p
        c = o + 0.0004
        rows.append({'epoch': epoch_ini + i * 900, 'open': o,
                     'high': max(o, c) + 0.0001, 'low': min(o, c) - 0.0001,
                     'close': c})
        p = c
    return rows


class FakeWS:
    """WebSocket falso: devolve as paginas enlatadas, uma por recv()."""

    def __init__(self, paginas):
        self.paginas = list(paginas)
        self.enviados = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def send(self, texto):
        self.enviados.append(json.loads(texto))

    async def recv(self):
        if not self.paginas:
            raise AssertionError('recv sem pagina enlatada')
        return json.dumps({'candles': self.paginas.pop(0)})


def _conectar(paginas):
    estado = {'ws': FakeWS(paginas), 'urls': []}

    def conectar(url, **kw):
        estado['urls'].append(url)
        return estado['ws']

    return conectar, estado


@pytest.mark.asyncio
async def test_coleta_reusa_o_publico_do_motor(tmp_path):
    conectar, estado = _conectar([_pagina(BASE, 300)])
    assert bt15.DIAS_COLETA == 75  # cobertura ~5000 velas (decisao)
    await bt15._coleta(['frxEURUSD'], str(tmp_path), conectar=conectar)
    assert estado['urls'] == [dl.WS_URL]
    rows = dl.carrega_candles(str(tmp_path), 'frxEURUSD')
    assert len(rows) == 299  # ultimo candle (incompleto) descartado
    assert rows[0][0] == BASE
    enviado = estado['ws'].enviados[0]
    assert enviado['ticks_history'] == 'frxEURUSD'
    assert enviado['end'] == 'latest'
    assert enviado['granularity'] == 900 and enviado['style'] == 'candles'


def test_falha_de_rede_grava_marcador_e_sai_3(tmp_path, capsys,
                                              monkeypatch):
    async def quebra(symbols, destino):
        raise OSError('sem rota')
    monkeypatch.setattr(bt15, '_coleta', quebra)
    rc = bt15.main(['--candles-dir', str(tmp_path),
                    '--coleta-publica', 'frxEURUSD', '--json'])
    assert rc == bt15.SEM_SINAL_RC == 3
    assert json.loads(capsys.readouterr().out) == {
        'motivo': 'OSError', 'status': 'sem_sinal'}
    assert list(tmp_path.iterdir()) == []  # nada parcial gravado


def test_erro_da_corretora_tambem_sem_sinal(tmp_path, capsys, monkeypatch):
    async def quebra(symbols, destino):
        raise ValueError('erro_deriv: mercado fechado')
    monkeypatch.setattr(bt15, '_coleta', quebra)
    rc = bt15.main(['--candles-dir', str(tmp_path),
                    '--coleta-publica', 'frxEURUSD', '--json'])
    assert rc == 3
    assert json.loads(capsys.readouterr().out) == {
        'motivo': 'ValueError', 'status': 'sem_sinal'}


def test_sem_coleta_caminho_local_inalterado(tmp_path, capsys):
    _velas = [[r['epoch'], r['open'], r['high'], r['low'], r['close']]
              for r in _pagina(BASE, 300)]
    dl.salva_candles(str(tmp_path), 'frxEURUSD', _velas[:-1])
    rc = bt15.main(['--candles-dir', str(tmp_path), '--json'])
    assert rc == 0
    assert type(json.loads(capsys.readouterr().out)) is dict
