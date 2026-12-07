"""Testes do download/armazenamento de candles (item 4).

O WebSocket e mockado: o connect falso devolve candles enlatados, sem
rede. Nada aqui toca na Deriv de verdade.
"""
import asyncio
import json

import pytest

from analysis import candles as dl
from engine.backtest.job import PARES_25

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
    """WebSocket falso: devolve paginas enlatadas, uma por recv()."""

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
    """connect falso: cada connect() entrega as paginas restantes."""
    estado = {'ws': FakeWS(paginas), 'urls': []}

    def conectar(url, **kw):
        estado['urls'].append(url)
        return estado['ws']

    conectar.estado = estado
    return conectar


def _rows(n=300, ini=BASE):
    out, p = [], 1.0850
    for i in range(n):
        o = p
        c = o + 0.0004
        out.append([ini + i * 900, o, max(o, c) + 0.0001,
                    min(o, c) - 0.0001, c])
        p = c
    return out


def test_pares_25_do_motor():
    assert len(PARES_25) == 25
    assert 'frxEURUSD' in PARES_25
    assert dl.PARES_25 is PARES_25  # mesma lista canonica, sem copia


def test_request_no_formato_do_motor(tmp_path):
    pag = _pagina(BASE, 5)  # menos que count: para na primeira pagina
    conectar = _conectar([pag])
    asyncio.run(dl.baixa_par('frxEURUSD', tmp_path,
                             dias=1, count=10, conectar=conectar,
                             agora=BASE + 10 * 900))
    req = conectar.estado['ws'].enviados[0]
    assert req == {'ticks_history': 'frxEURUSD', 'adjust_start_time': 1,
                   'count': 10, 'end': 'latest', 'granularity': 900,
                   'style': 'candles'}
    assert conectar.estado['urls'] == [dl.WS_URL]
    assert '34YSM5ltRRCowl5WA0J7w' in dl.WS_URL


def test_paginacao_pra_tras_sem_buraco_nem_sobreposicao(tmp_path):
    # 2 paginas de 10: a mais recente termina em BASE+19*900 (o ultimo
    # candle e descartado por incompleto) e a anterior cobre o resto.
    recente = _pagina(BASE + 10 * 900, 10)
    antiga = _pagina(BASE, 10)
    conectar = _conectar([recente, antiga])
    rows = asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1,
                                    count=10, conectar=conectar,
                                    agora=BASE + 100 * 900))
    assert len(rows) == 19  # 10 + 10 - 1 descartado
    assert rows[0][0] == BASE
    assert rows[-1][0] == BASE + 18 * 900
    assert all(b[0] - a[0] == 900 for a, b in zip(rows, rows[1:]))
    # segunda pagina pediu end = mais antigo da primeira - 900
    assert conectar.estado['ws'].enviados[1]['end'] == BASE + 10 * 900 - 900
    # arquivo gravado no formato do cache do motor
    gravado = json.loads((tmp_path / 'frxEURUSD.json').read_text())
    assert gravado == rows
    assert not (tmp_path / 'frxEURUSD.json.tmp').exists()


def test_resposta_com_erro_nao_grava_arquivo(tmp_path):
    class FakeErro(FakeWS):
        async def recv(self):
            return json.dumps({'error': {'code': 'MarketIsClosed',
                                         'message': 'fechado'}})

    def conectar(url, **kw):
        return FakeErro([])

    with pytest.raises(ValueError, match='erro_deriv'):
        asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1, count=10,
                                 conectar=conectar, agora=BASE + 10 * 900))
    assert not (tmp_path / 'frxEURUSD.json').exists()


def test_resposta_sem_velas_nao_grava_arquivo(tmp_path):
    conectar = _conectar([[]])
    with pytest.raises(ValueError, match='sem_velas'):
        asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1, count=10,
                                 conectar=conectar, agora=BASE + 10 * 900))
    assert not (tmp_path / 'frxEURUSD.json').exists()


def test_par_desconhecido_e_erro(tmp_path):
    with pytest.raises(ValueError, match='par_desconhecido'):
        asyncio.run(dl.baixa_par('frxXXXYYY', tmp_path, dias=1, count=10,
                                 conectar=_conectar([]),
                                 agora=BASE + 10 * 900))


def test_armazenamento_round_trip(tmp_path):
    rows = _rows(50)
    arq = dl.salva_candles(tmp_path, 'frxEURUSD', rows)
    assert arq == tmp_path / 'frxEURUSD.json'
    assert dl.carrega_candles(tmp_path, 'frxEURUSD') == rows
    assert dl.carrega_todos(tmp_path) == {'frxEURUSD': rows}


def test_validacao_rejeita_arquivo_invalido(tmp_path):
    base = _rows(10)
    casos = {
        'desordenado': list(reversed(base)),
        'duplicado': base + [base[-1]],
        'buraco': base[:5] + base[6:],
        'epoch_nao_multiplo': [[r[0] + 1 if i == 0 else r[0], *r[1:]]
                               for i, r in enumerate(base)],
        'high_menor_que_fecho': [[r[0], r[1], r[4] - 0.001, r[3], r[4]]
                                 for r in base],
        'nao_lista': {'epoch': BASE},
    }
    for nome, rows in casos.items():
        (tmp_path / 'frxEURUSD.json').write_text(json.dumps(rows))
        with pytest.raises(ValueError, match='candles_invalidos'):
            dl.carrega_candles(tmp_path, 'frxEURUSD')
        with pytest.raises(ValueError):
            dl.salva_candles(tmp_path, 'frxEURUSD', rows)


def test_arquivo_ausente_e_erro(tmp_path):
    with pytest.raises(ValueError, match='candles_invalidos'):
        dl.carrega_candles(tmp_path, 'frxEURUSD')
    with pytest.raises(ValueError, match='candles_invalidos'):
        dl.carrega_todos(tmp_path, ['frxEURUSD'])
