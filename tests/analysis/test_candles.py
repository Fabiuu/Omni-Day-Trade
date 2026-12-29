"""Testes do download/armazenamento de candles (item 4).

O WebSocket e mockado: o connect falso devolve candles enlatados, sem
rede. Nada aqui toca na Deriv de verdade.
"""
import asyncio
import datetime
import json
import random

import pytest
from websockets.exceptions import InvalidStatus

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
    pag = _pagina(BASE, 5)  # a primeira pagina ja cobre `dias`
    conectar = _conectar([pag])
    asyncio.run(dl.baixa_par('frxEURUSD', tmp_path,
                             dias=1, count=10, conectar=conectar,
                             agora=BASE + 86400))
    req = conectar.estado['ws'].enviados[0]
    assert req == {'ticks_history': 'frxEURUSD', 'adjust_start_time': 1,
                   'count': 10, 'end': 'latest', 'granularity': 900,
                   'style': 'candles'}
    assert conectar.estado['urls'] == [dl.WS_URL]
    assert dl.WS_URL == 'wss://api.derivws.com/trading/v1/options/ws/public'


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


def _epoch(ano, mes, dia, hora, minuto=0):
    t = datetime.datetime(ano, mes, dia, hora, minuto,
                          tzinfo=datetime.timezone.utc)
    return int(t.timestamp())


def _vela(epoch, preco=1.0850):
    return [epoch, preco, preco + 0.0002, preco - 0.0002, preco + 0.0001]


def _linhas_com_buraco(ultimo, proximo, antes=3, depois=3):
    ant = [_vela(ultimo - i * 900) for i in range(antes - 1, -1, -1)]
    dep = [_vela(proximo + i * 900) for i in range(depois)]
    return ant + dep


def test_primeiro_candle_desalinhado_e_descartado(tmp_path):
    pag = _pagina(BASE + 900, 5)
    pag.insert(0, {'epoch': BASE + 20, 'open': 1.0, 'high': 1.0002,
                   'low': 0.9998, 'close': 1.0001})
    conectar = _conectar([pag])
    rows = asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1,
                                    count=10, conectar=conectar,
                                    agora=BASE + 86400 + 900))
    assert [r[0] for r in rows] == [BASE + 900 + i * 900 for i in range(4)]
    assert all(r[0] % 900 == 0 for r in rows)


def test_paginacao_quando_o_servidor_devolve_menos_que_count(tmp_path):
    p1 = _pagina(BASE + 8 * 900, 4)
    p2 = _pagina(BASE + 4 * 900, 4)
    p3 = _pagina(BASE, 4)
    conectar = _conectar([p1, p2, p3])
    rows = asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=2,
                                    count=10, conectar=conectar,
                                    agora=BASE + 2 * 86400))
    enviados = conectar.estado['ws'].enviados
    assert len(enviados) == 3
    assert [e['count'] for e in enviados] == [10, 10, 10]
    assert enviados[1]['end'] == BASE + 7 * 900
    assert enviados[2]['end'] == BASE + 3 * 900
    assert len(rows) == 11
    assert rows[0][0] == BASE
    assert rows[-1][0] == BASE + 10 * 900
    assert all(b[0] - a[0] == 900 for a, b in zip(rows, rows[1:]))


def test_pagina_sem_avanco_e_erro(tmp_path):
    p1 = _pagina(BASE + 10 * 900, 10)
    conectar = _conectar([p1, list(p1)])
    with pytest.raises(ValueError, match='paginacao_sem_avanco'):
        asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1, count=10,
                                 conectar=conectar,
                                 agora=BASE + 100 * 900))
    assert not (tmp_path / 'frxEURUSD.json').exists()


def test_buraco_de_fim_de_semana_real_de_51h_aceito(tmp_path):
    ultimo = _epoch(2026, 11, 20, 20, 45)  # sexta 20:45 UTC
    proximo = _epoch(2026, 11, 23, 0, 0)  # segunda 00:00 UTC
    assert proximo - ultimo == 184500
    rows = _linhas_com_buraco(ultimo, proximo)
    assert dl.valida_candles(rows) == rows
    assert dl.resumo_candles(rows) == {
        'n': 6, 'primeiro': rows[0][0], 'ultimo': rows[-1][0],
        'fins_de_semana': 1, 'outros_buracos': 0}
    dl.salva_candles(tmp_path, 'frxEURUSD', rows)
    assert dl.carrega_candles(tmp_path, 'frxEURUSD') == rows


def test_buraco_de_fim_de_semana_no_horario_de_verao_aceito():
    ultimo = _epoch(2026, 7, 17, 19, 45)  # sexta 19:45 UTC, abre 20:00
    proximo = _epoch(2026, 7, 19, 20, 0)  # domingo 20:00 UTC
    rows = _linhas_com_buraco(ultimo, proximo)
    assert dl.valida_candles(rows) == rows
    assert dl.resumo_candles(rows)['fins_de_semana'] == 1


def test_buraco_natal_aceito_sem_inventar_vela(tmp_path):
    # Natal na sexta: fechamento antecipado quinta 22:00 GMT, reabre
    # segunda 00:00 GMT; 295 velas ausentes, nenhuma inventada.
    ultimo = _epoch(2026, 12, 24, 22, 0)  # quinta 22:00 UTC
    proximo = _epoch(2026, 12, 28, 0, 0)  # segunda 00:00 UTC
    assert (proximo - (ultimo + 900)) // 900 == 295
    rows = _linhas_com_buraco(ultimo, proximo)
    assert dl.valida_candles(rows) == rows
    assert dl.resumo_candles(rows) == {
        'n': 6, 'primeiro': rows[0][0], 'ultimo': rows[-1][0],
        'fins_de_semana': 1, 'outros_buracos': 0}
    dl.salva_candles(tmp_path, 'frxEURUSD', rows)
    assert dl.carrega_candles(tmp_path, 'frxEURUSD') == rows


def test_buraco_ano_novo_aceito_sem_inventar_vela():
    # Ano Novo na sexta: fechamento antecipado quinta 22:00 GMT,
    # reabre segunda 00:00 GMT, mesmo formato do Natal.
    ultimo = _epoch(2026, 12, 31, 22, 0)  # quinta 22:00 UTC
    proximo = _epoch(2027, 1, 4, 0, 0)  # segunda 00:00 UTC
    assert (proximo - (ultimo + 900)) // 900 == 295
    rows = _linhas_com_buraco(ultimo, proximo)
    assert dl.valida_candles(rows) == rows
    assert dl.resumo_candles(rows)['fins_de_semana'] == 1


@pytest.mark.parametrize('ultimo, proximo', [
    # Natal na quinta: vespera quarta 22:00, reabre sexta 00:00
    # (Boxing Day o forex abre, nao entra no calendario)
    (_epoch(2025, 12, 24, 22, 0), _epoch(2025, 12, 26, 0, 0)),
    # Ano Novo na quinta: vespera quarta 22:00, reabre sexta 00:00
    (_epoch(2025, 12, 31, 22, 0), _epoch(2026, 1, 2, 0, 0)),
    # Natal na segunda: emenda no fim de semana, reabre terca 00:00
    (_epoch(2028, 12, 22, 20, 45), _epoch(2028, 12, 26, 0, 0)),
    # Ano Novo na segunda: emenda no fim de semana, reabre terca 00:00
    (_epoch(2028, 12, 29, 20, 45), _epoch(2029, 1, 2, 0, 0)),
    # Natal no sabado: fechamento antecipado sexta 22:00, reabre
    # segunda 00:00
    (_epoch(2027, 12, 24, 22, 0), _epoch(2027, 12, 27, 0, 0)),
    # Ano Novo no sabado: fechamento antecipado sexta 22:00, reabre
    # segunda 00:00
    (_epoch(2027, 12, 31, 22, 0), _epoch(2028, 1, 3, 0, 0)),
])
def test_buraco_feriado_outros_dias_da_semana_aceito(ultimo, proximo):
    rows = _linhas_com_buraco(ultimo, proximo)
    assert dl.valida_candles(rows) == rows


@pytest.mark.parametrize('ultimo, proximo', [
    # comeca antes do fechamento antecipado do Natal (queda na vespera)
    (_epoch(2026, 12, 24, 21, 45), _epoch(2026, 12, 28, 0, 0)),
    # reabre depois das 00:00 pos-Natal (queda apos a reabertura)
    (_epoch(2026, 12, 24, 22, 0), _epoch(2026, 12, 28, 0, 15)),
    # reabre no sabado, no meio do fechamento de Natal
    (_epoch(2026, 12, 24, 22, 0), _epoch(2026, 12, 26, 0, 0)),
    # comeca antes do fechamento antecipado do Ano Novo
    (_epoch(2026, 12, 31, 20, 45), _epoch(2027, 1, 4, 0, 0)),
    # reabre depois das 00:00 pos-Ano-Novo
    (_epoch(2026, 12, 31, 22, 0), _epoch(2027, 1, 4, 1, 0)),
    # Sexta Santa o forex abre: buraco no formato de feriado e queda
    (_epoch(2026, 4, 2, 22, 0), _epoch(2026, 4, 6, 0, 0)),
    # dia comum entre Natal e Ano Novo sumindo inteiro e queda
    (_epoch(2026, 12, 28, 22, 0), _epoch(2026, 12, 30, 0, 0)),
])
def test_buraco_feriado_com_desvio_e_recusado(ultimo, proximo):
    rows = _linhas_com_buraco(ultimo, proximo)
    with pytest.raises(ValueError, match='buraco_fora_de_fim_de_semana'):
        dl.valida_candles(rows)


def test_coleta_com_buraco_natal_grava_sem_inventar_vela(tmp_path):
    ultimo = _epoch(2026, 12, 24, 22, 0)
    proximo = _epoch(2026, 12, 28, 0, 0)
    linhas = _linhas_com_buraco(ultimo, proximo, antes=3, depois=4)
    page = [{'epoch': r[0], 'open': r[1], 'high': r[2], 'low': r[3],
             'close': r[4]} for r in linhas]
    rows = asyncio.run(dl.baixa_par(
        'frxEURUSD', tmp_path, dias=1, count=10,
        conectar=_conectar([page]), agora=proximo + 86400))
    # ultimo candle da pagina descartado (incompleto); o buraco de
    # Natal fica como esta, sem nenhuma vela inventada no meio
    assert [r[0] for r in rows] == [r[0] for r in linhas[:-1]]
    assert dl.carrega_candles(tmp_path, 'frxEURUSD') == rows


@pytest.mark.parametrize('ultimo, proximo', [
    # terca -> quinta, 51 h mas no meio da semana
    (_epoch(2026, 11, 17, 12, 0),
     _epoch(2026, 11, 17, 12, 0) + 900 + 51 * 3600),
    # vespera de Natal com formato errado: comeca antes do fechamento
    # antecipado e "reabre" no proprio feriado
    (_epoch(2026, 12, 24, 20, 45), _epoch(2026, 12, 25, 22, 0)),
    # comeca sexta 21:00 mas termina domingo 19:45 (antes de 20:00)
    (_epoch(2026, 11, 20, 20, 45), _epoch(2026, 11, 22, 19, 45)),
    # comeca sexta 21:00 e termina na terca (75 h)
    (_epoch(2026, 11, 20, 20, 45), _epoch(2026, 11, 24, 0, 0)),
    # comeca sexta 19:00 (antes de 20:00), 51 h
    (_epoch(2026, 11, 20, 18, 45), _epoch(2026, 11, 22, 22, 0)),
    # comeca sexta 20:00 e termina segunda 01:00 (53 h, acima de 52 h)
    (_epoch(2026, 11, 20, 19, 45), _epoch(2026, 11, 23, 1, 0)),
    # queda curta no meio do dia: 2 h
    (_epoch(2026, 11, 18, 12, 0), _epoch(2026, 11, 18, 14, 0)),
])
def test_buraco_fora_de_fim_de_semana_e_recusado(ultimo, proximo):
    rows = _linhas_com_buraco(ultimo, proximo)
    with pytest.raises(ValueError, match='buraco_fora_de_fim_de_semana'):
        dl.valida_candles(rows)
    with pytest.raises(ValueError, match='buraco_fora_de_fim_de_semana'):
        dl.resumo_candles(rows)


def test_coleta_registra_lacunas_recusadas_sem_gravar(tmp_path, caplog):
    inicio = _epoch(2026, 11, 18, 12, 0)
    page = [_pagina(inicio + passo * 900, 1)[0] for passo in (0, 2, 5, 6)]
    with pytest.raises(ValueError, match='^buraco_fora_de_fim_de_semana$'):
        asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1, count=10,
                                 conectar=_conectar([page]), agora=inicio + 86400))
    gaps = [r.getMessage() for r in caplog.records
            if r.getMessage().startswith('buraco_fora_de_fim_de_semana ')]
    assert gaps == [
        f'buraco_fora_de_fim_de_semana par=frxEURUSD epoch_inicio={inicio + 900} '
        f'epoch_fim_exclusivo={inicio + 1800} tamanho_s=900 velas_esperadas=1 velas_recebidas=0',
        f'buraco_fora_de_fim_de_semana par=frxEURUSD epoch_inicio={inicio + 2700} '
        f'epoch_fim_exclusivo={inicio + 4500} tamanho_s=1800 velas_esperadas=2 velas_recebidas=0',
    ]
    assert caplog.records[-1].getMessage() == (
        'resumo_lacunas_candles par=frxEURUSD total_lacunas_recusadas=2')
    assert list(tmp_path.iterdir()) == []


def _resposta_429():
    """InvalidStatus com HTTP 429 (o mesmo do nightly 09/12)."""
    from websockets.datastructures import Headers
    from websockets.http11 import Response
    return InvalidStatus(Response(429, 'Too Many Requests', Headers()))


class FakeWSFalhaEnter(FakeWS):
    """FakeWS que falha N vezes no __aenter__ (handshake rejeitado)."""

    def __init__(self, paginas, falhas):
        super().__init__(paginas)
        self.falhas = list(falhas)
        self.enters = 0

    async def __aenter__(self):
        self.enters += 1
        if self.falhas:
            raise self.falhas.pop(0)
        return self


def _conectar_ws(ws):
    """connect falso que sempre devolve o mesmo FakeWS."""
    estado = {'urls': []}

    def conectar(url, **kw):
        estado['urls'].append(url)
        return ws

    conectar.estado = estado
    return conectar


def test_retry_por_pagina_e_decisao():
    # 5 tentativas por pagina, backoff exponencial com jitter (decisao:
    # janela de 429), base 20s, teto 300s, pausa de 2s entre pares.
    assert dl.TENTATIVAS_PAGINA == 5
    assert dl.ESPERA_BASE_S == 20.0
    assert dl.ESPERA_MAX_S == 300.0
    assert dl.ESPACO_ENTRE_PARES_S == 2.0


def _dormir_fake(registro):
    """Sleep falso que registra as esperas sem dormir de verdade."""

    async def dormir(segundos):
        registro.append(segundos)

    return dormir


def test_retry_429_na_pagina_e_sucesso(tmp_path, monkeypatch):
    # 429 no handshake da 1a tentativa; retry conecta e baixa (o caso do
    # nightly 09/12: a primeira conexao foi rejeitada com HTTP 429).
    # Jitter fixo em 1.0: a espera antes do retry 1 e a base (20s).
    monkeypatch.setattr(random, 'uniform', lambda a, b: 1.0)
    esperas = []
    ws = FakeWSFalhaEnter([_pagina(BASE, 5)], [_resposta_429()])
    conectar = _conectar_ws(ws)
    rows = asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1,
                                    count=10, conectar=conectar,
                                    agora=BASE + 86400,
                                    dormir=_dormir_fake(esperas)))
    assert len(rows) == 4  # 5 - 1 descartado (incompleto)
    assert ws.enters == 2
    assert len(conectar.estado['urls']) == 2
    assert esperas == [20.0]
    assert (tmp_path / 'frxEURUSD.json').exists()


def test_retry_429_esgotado_aborta(tmp_path, monkeypatch):
    # 429 em todas as tentativas: fail-closed, sem arquivo, e o numero
    # de tentativas e exatamente TENTATIVAS_PAGINA (5). Quatro esperas
    # (20/40/80/160s, jitter 1.0); nenhuma espera apos a ultima.
    monkeypatch.setattr(random, 'uniform', lambda a, b: 1.0)
    esperas = []
    ws = FakeWSFalhaEnter([], [_resposta_429()] * dl.TENTATIVAS_PAGINA)
    conectar = _conectar_ws(ws)
    with pytest.raises(InvalidStatus):
        asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1, count=10,
                                 conectar=conectar,
                                 agora=BASE + 86400,
                                 dormir=_dormir_fake(esperas)))
    assert ws.enters == dl.TENTATIVAS_PAGINA
    assert len(conectar.estado['urls']) == dl.TENTATIVAS_PAGINA
    assert esperas == [20.0, 40.0, 80.0, 160.0]
    assert not (tmp_path / 'frxEURUSD.json').exists()


def test_erro_de_dados_nao_e_retentado(tmp_path):
    # Erro da corretora (ValueError) nao e transitorio: uma so tentativa,
    # sem retry, sem arquivo (fail-closed de dados intacto).
    class FakeErro(FakeWS):
        async def recv(self):
            return json.dumps({'error': {'code': 'MarketIsClosed',
                                         'message': 'fechado'}})

    ws = FakeErro([])
    conectar = _conectar_ws(ws)
    with pytest.raises(ValueError, match='erro_deriv'):
        asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1, count=10,
                                 conectar=conectar,
                                 agora=BASE + 10 * 900))
    assert len(conectar.estado['urls']) == 1
    assert not (tmp_path / 'frxEURUSD.json').exists()


def test_retry_oserror_de_rede_e_sucesso(tmp_path, monkeypatch):
    # OSError na conexao tambem e transitorio e vale retry.
    monkeypatch.setattr(random, 'uniform', lambda a, b: 1.0)
    esperas = []
    ws = FakeWSFalhaEnter([_pagina(BASE, 5)], [OSError('sem rota')])
    conectar = _conectar_ws(ws)
    rows = asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1,
                                    count=10, conectar=conectar,
                                    agora=BASE + 86400,
                                    dormir=_dormir_fake(esperas)))
    assert len(rows) == 4
    assert ws.enters == 2
    assert esperas == [20.0]
    assert (tmp_path / 'frxEURUSD.json').exists()


def _resposta_429_retry_after(segundos):
    """InvalidStatus 429 com header Retry-After em segundos."""
    from websockets.datastructures import Headers
    from websockets.http11 import Response
    return InvalidStatus(Response(
        429, 'Too Many Requests',
        Headers([('Retry-After', str(segundos))])))


def test_retry_after_segundos():
    assert dl._retry_after_segundos(_resposta_429_retry_after(120)) == 120.0
    assert dl._retry_after_segundos(_resposta_429_retry_after(0)) == 0.0
    assert dl._retry_after_segundos(_resposta_429()) is None
    assert dl._retry_after_segundos(OSError('sem rota')) is None
    assert dl._retry_after_segundos(_resposta_429_retry_after('abc')) is None
    assert dl._retry_after_segundos(_resposta_429_retry_after(-5)) is None


def test_espera_retry_backoff_exponencial(monkeypatch):
    # Backoff dobra a cada tentativa, com teto; jitter fixo em 1.0.
    monkeypatch.setattr(random, 'uniform', lambda a, b: 1.0)
    assert dl._espera_retry(0) == 20.0
    assert dl._espera_retry(1) == 40.0
    assert dl._espera_retry(2) == 80.0
    assert dl._espera_retry(3) == 160.0
    assert dl._espera_retry(4) == 300.0  # teto (320 -> 300)
    assert dl._espera_retry(10) == 300.0


def test_espera_retry_jitter(monkeypatch):
    # Jitter multiplica a base por um fator em [0.5, 1.0].
    monkeypatch.setattr(random, 'uniform', lambda a, b: 0.5)
    assert dl._espera_retry(0) == 10.0
    assert dl._espera_retry(1) == 20.0
    monkeypatch.setattr(random, 'uniform', lambda a, b: 0.75)
    assert dl._espera_retry(0) == 15.0


def test_espera_retry_retry_after_e_piso(monkeypatch):
    # Retry-After valido e piso: a espera nunca e menor que ele, mesmo
    # com backoff pequeno; sem Retry-After, vale so o backoff.
    monkeypatch.setattr(random, 'uniform', lambda a, b: 1.0)
    assert dl._espera_retry(0, _resposta_429_retry_after(120)) == 120.0
    assert dl._espera_retry(3, _resposta_429_retry_after(60)) == 160.0
    assert dl._espera_retry(0, _resposta_429()) == 20.0
    assert dl._espera_retry(0, OSError('x')) == 20.0


def test_retry_429_respeita_retry_after(tmp_path, monkeypatch):
    # 429 com Retry-After: 120: a espera e 120s (piso), nao o backoff
    # de 20s; depois conecta e baixa.
    monkeypatch.setattr(random, 'uniform', lambda a, b: 1.0)
    esperas = []
    ws = FakeWSFalhaEnter([_pagina(BASE, 5)],
                          [_resposta_429_retry_after(120)])
    conectar = _conectar_ws(ws)
    rows = asyncio.run(dl.baixa_par('frxEURUSD', tmp_path, dias=1,
                                    count=10, conectar=conectar,
                                    agora=BASE + 86400,
                                    dormir=_dormir_fake(esperas)))
    assert len(rows) == 4
    assert ws.enters == 2
    assert esperas == [120.0]
    assert (tmp_path / 'frxEURUSD.json').exists()


def test_espacamento_entre_pares(tmp_path, monkeypatch):
    # baixa_pares pausa ESPACO_ENTRE_PARES_S entre pares (nao antes do
    # primeiro nem depois do ultimo).
    baixados = []
    esperas = []

    async def baixa_par_fake(symbol, diretorio, **kw):
        baixados.append(symbol)
        return [[BASE, 1.0, 1.0, 1.0, 1.0]]

    monkeypatch.setattr(dl, 'baixa_par', baixa_par_fake)
    out = asyncio.run(dl.baixa_pares(
        ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY'], tmp_path,
        dormir=_dormir_fake(esperas)))
    assert baixados == ['frxEURUSD', 'frxGBPUSD', 'frxUSDJPY']
    assert esperas == [dl.ESPACO_ENTRE_PARES_S, dl.ESPACO_ENTRE_PARES_S]
    assert out == {'frxEURUSD': 1, 'frxGBPUSD': 1, 'frxUSDJPY': 1}


def test_espacamento_um_par_so_nao_pausa(tmp_path, monkeypatch):
    # Um par so: nenhuma pausa (o espacamento e entre pares).
    esperas = []

    async def baixa_par_fake(symbol, diretorio, **kw):
        return [[BASE, 1.0, 1.0, 1.0, 1.0]]

    monkeypatch.setattr(dl, 'baixa_par', baixa_par_fake)
    out = asyncio.run(dl.baixa_pares(['frxEURUSD'], tmp_path,
                                     dormir=_dormir_fake(esperas)))
    assert esperas == []
    assert out == {'frxEURUSD': 1}
