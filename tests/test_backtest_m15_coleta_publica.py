"""Testes do --coleta-publica do backtest M15 (fix do HTTP 520).

O WebSocket e mockado (connect falso, sem rede): a coleta reusa
analysis/candles.py - endpoint PUBLICO do motor, paginacao pra tras,
validacao estrita e descarte do ultimo candle incompleto. Falha de
coleta = marcador {"status":"sem_sinal",...} no stdout + rc 3
(distinto de crash; NUNCA 0: verde com falha seria silencioso)."""
import json

import pytest
from websockets.datastructures import Headers
from websockets.exceptions import InvalidStatus
from websockets.http11 import Response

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
        'mensagem': 'sem rota', 'motivo': 'OSError', 'status': 'sem_sinal'}
    assert list(tmp_path.iterdir()) == []  # nada parcial gravado


def test_erro_da_corretora_tambem_sem_sinal(tmp_path, capsys, monkeypatch):
    async def quebra(symbols, destino):
        raise ValueError('erro_deriv: mercado fechado')
    monkeypatch.setattr(bt15, '_coleta', quebra)
    rc = bt15.main(['--candles-dir', str(tmp_path),
                    '--coleta-publica', 'frxEURUSD', '--json'])
    assert rc == 3
    assert json.loads(capsys.readouterr().out) == {
        'mensagem': 'erro_deriv: mercado fechado',
        'motivo': 'ValueError', 'status': 'sem_sinal'}


def test_marcador_sanitiza_loginid_e_credencial(tmp_path, capsys,
                                                monkeypatch):
    # loginid DOT+8 e credencial em URL nunca vazam no artefato publico;
    # o padrao DOT+8 e montado em partes p/ nao tripular a guarda de PII.
    loginid = 'DOT' + '12345678'
    async def quebra(symbols, destino):
        raise ValueError(f"erro_deriv: conta {loginid} em "
                         "https://usuario:segredo@example.com/x")
    monkeypatch.setattr(bt15, '_coleta', quebra)
    rc = bt15.main(['--candles-dir', str(tmp_path),
                    '--coleta-publica', 'frxEURUSD', '--json'])
    assert rc == 3
    marcador = json.loads(capsys.readouterr().out)
    assert marcador['motivo'] == 'ValueError'
    assert marcador['status'] == 'sem_sinal'
    assert loginid not in marcador['mensagem']
    assert 'segredo' not in marcador['mensagem']
    assert '[loginid]' in marcador['mensagem']
    assert '://[credencial]@' in marcador['mensagem']


def test_marcador_trunca_mensagem_e_so_primeira_linha(tmp_path, capsys,
                                                      monkeypatch):
    async def quebra(symbols, destino):
        raise ValueError('x' * 500 + '\nsegunda linha com detalhe')
    monkeypatch.setattr(bt15, '_coleta', quebra)
    rc = bt15.main(['--candles-dir', str(tmp_path),
                    '--coleta-publica', 'frxEURUSD', '--json'])
    assert rc == 3
    marcador = json.loads(capsys.readouterr().out)
    assert marcador['mensagem'] == 'x' * bt15.MENSAGEM_MAX
    assert 'segunda linha' not in marcador['mensagem']


def test_sem_coleta_caminho_local_inalterado(tmp_path, capsys):
    _velas = [[r['epoch'], r['open'], r['high'], r['low'], r['close']]
              for r in _pagina(BASE, 300)]
    dl.salva_candles(str(tmp_path), 'frxEURUSD', _velas[:-1])
    rc = bt15.main(['--candles-dir', str(tmp_path), '--json'])
    assert rc == 0
    assert type(json.loads(capsys.readouterr().out)) is dict


# --- rate_limited: marcador do HTTP 429 final estruturado (spec 13/12) ---
# O retry/backoff/Retry-After em si e da #380 (coberto em
# tests/analysis/test_candles.py, regressao sem edicao); aqui so a
# classificacao do erro FINAL no CLI e a observacao da espera simulada,
# sem rede e sem espera real.

def _invalid_status(status, retry_after=None):
    """InvalidStatus estruturado do websockets 17.4, como o handshake
    rejeitado real; Retry-After opcional no header da resposta."""
    cab = Headers() if retry_after is None else Headers(
        {'Retry-After': retry_after})
    return InvalidStatus(Response(status_code=status,
                                  reason_phrase='rejeitado',
                                  headers=cab, body=b''))


def _conectar_que_falha_uma_vez(falha, paginas):
    """connect falso: primeira chamada levanta `falha`, depois serve as
    paginas enlatadas (sem rede)."""
    estado = {'ws': FakeWS(paginas), 'chamadas': 0}

    def conectar(url, **kw):
        estado['chamadas'] += 1
        if estado['chamadas'] == 1:
            raise falha
        return estado['ws']

    return conectar, estado


def test_429_final_com_retry_after_marca_rate_limited(tmp_path, capsys,
                                                      monkeypatch):
    exc = _invalid_status(429, retry_after='7')

    async def quebra(symbols, destino):
        raise exc

    monkeypatch.setattr(bt15, '_coleta', quebra)
    rc = bt15.main(['--candles-dir', str(tmp_path),
                    '--coleta-publica', 'frxEURUSD', '--json'])
    assert rc == bt15.SEM_SINAL_RC == 3
    assert json.loads(capsys.readouterr().out) == {
        'mensagem': 'server rejected WebSocket connection: HTTP 429',
        'motivo': 'rate_limited', 'status': 'sem_sinal'}
    assert list(tmp_path.iterdir()) == []  # nada parcial gravado


def test_429_final_sem_retry_after_marca_rate_limited(tmp_path, capsys,
                                                      monkeypatch):
    async def quebra(symbols, destino):
        raise _invalid_status(429)

    monkeypatch.setattr(bt15, '_coleta', quebra)
    rc = bt15.main(['--candles-dir', str(tmp_path),
                    '--coleta-publica', 'frxEURUSD', '--json'])
    assert rc == 3
    assert json.loads(capsys.readouterr().out) == {
        'mensagem': 'server rejected WebSocket connection: HTTP 429',
        'motivo': 'rate_limited', 'status': 'sem_sinal'}


def test_429_final_mensagem_redigida_e_truncada(tmp_path, capsys,
                                                monkeypatch):
    """429 estruturado cujo texto carrega PII e detalhe longo (wrapper que
    enriquece a excecao): o marcador passa pela MESMA redacao/truncamento
    dos demais erros — 1a linha, [loginid]/[credencial], <= MENSAGEM_MAX.
    A classificacao rate_limited vem do status estruturado, nao do texto."""

    class InvalidStatusDetalhado(InvalidStatus):
        def __init__(self, texto):
            super().__init__(Response(status_code=429,
                                      reason_phrase='rejeitado',
                                      headers=Headers(), body=b''))
            self._texto = texto

        def __str__(self):
            return self._texto

    # loginid DOT+8 montado em partes p/ nao tripular a guarda de PII.
    loginid = 'DOT' + '12345678'
    texto = (f'falha no handshake da conta {loginid} em '
             'https://usuario:segredo@example.com/x ' + 'x' * 400
             + '\nsegunda linha com detalhe')

    async def quebra(symbols, destino):
        raise InvalidStatusDetalhado(texto)

    monkeypatch.setattr(bt15, '_coleta', quebra)
    rc = bt15.main(['--candles-dir', str(tmp_path),
                    '--coleta-publica', 'frxEURUSD', '--json'])
    assert rc == 3
    marcador = json.loads(capsys.readouterr().out)
    assert marcador['motivo'] == 'rate_limited'
    assert marcador['status'] == 'sem_sinal'
    mensagem = marcador['mensagem']
    assert len(mensagem) == bt15.MENSAGEM_MAX  # truncado de verdade
    assert 'segunda linha' not in mensagem     # so a 1a linha
    assert loginid not in mensagem             # loginid redigido
    assert 'segredo' not in mensagem           # credencial redigida
    assert '[loginid]' in mensagem
    assert '://[credencial]@' in mensagem


def test_erros_nao_429_mantem_motivo_anterior(tmp_path, capsys,
                                              monkeypatch):
    casos = [(_invalid_status(500), 'InvalidStatus',
              'server rejected WebSocket connection: HTTP 500'),
             (TimeoutError('estourou'), 'TimeoutError', 'estourou'),
             (OSError('sem rota'), 'OSError', 'sem rota')]
    for exc, motivo, mensagem in casos:
        async def quebra(symbols, destino, exc=exc):
            raise exc

        monkeypatch.setattr(bt15, '_coleta', quebra)
        rc = bt15.main(['--candles-dir', str(tmp_path),
                        '--coleta-publica', 'frxEURUSD', '--json'])
        assert rc == 3
        assert json.loads(capsys.readouterr().out) == {
            'mensagem': mensagem, 'motivo': motivo, 'status': 'sem_sinal'}


def test_429_seguido_de_200_no_retry_cli_sem_marcador(tmp_path, capsys,
                                                      monkeypatch):
    """429 na 1a tentativa e 200 na 2a: o CLI conclui a coleta e roda o
    backtest — rc 0 e NENHUM marcador sem_sinal/rate_limited na saida.
    Caminho real de coleta (dl.baixa_pares, retry da #380) com conector e
    relogio simulados, sem rede e sem espera real."""
    conectar, estado = _conectar_que_falha_uma_vez(
        _invalid_status(429), [_pagina(BASE, 300)])
    dormidas = []

    async def dormir(segundos):
        dormidas.append(segundos)

    async def coleta(symbols, destino):
        await dl.baixa_pares([s for s in symbols if s], destino,
                             dias=bt15.DIAS_COLETA, conectar=conectar,
                             dormir=dormir)

    monkeypatch.setattr(bt15, '_coleta', coleta)
    monkeypatch.setattr(dl.random, 'uniform', lambda a, b: 1.0)
    rc = bt15.main(['--candles-dir', str(tmp_path),
                    '--coleta-publica', 'frxEURUSD', '--json'])
    assert rc == 0
    saida = capsys.readouterr().out
    assert 'sem_sinal' not in saida and 'rate_limited' not in saida
    assert type(json.loads(saida)) is dict  # relatorio do backtest
    assert estado['chamadas'] == 2          # 429 e depois 200
    assert dormidas == [dl.ESPERA_BASE_S]   # uma espera, simulada


@pytest.mark.asyncio
@pytest.mark.parametrize('retry_after, espera_esperada', [
    (None, dl.ESPERA_BASE_S),   # header ausente: fallback
    ('abc', dl.ESPERA_BASE_S),  # texto invalido: fallback
    ('-5', dl.ESPERA_BASE_S),   # negativo: fallback
    ('NaN', dl.ESPERA_BASE_S),  # NaN: fallback
    ('inf', dl.ESPERA_BASE_S),  # infinito: fallback
    ('Wed, 01 Jul 2026 00:00:00 GMT', dl.ESPERA_BASE_S),  # HTTP-date fora
    ('0', dl.ESPERA_BASE_S),    # valido abaixo do backoff: piso
    ('0.5', dl.ESPERA_BASE_S),  # piso idem
    ('7', dl.ESPERA_BASE_S),    # piso idem
    ('3600', 3600.0),           # finito grande vira o piso (sem teto novo)
])
async def test_429_espera_respeita_fallback_e_piso(tmp_path, monkeypatch,
                                                  retry_after,
                                                  espera_esperada):
    """Espera do retry MEDIDA com relogio simulado (jitter fixado em 1.0,
    entao o backoff da tentativa 0 e exatamente ESPERA_BASE_S): formatos
    fora do aceito caem no fallback existente da #380; valores validos
    sobem o piso. Sem rede, sem espera real, sem mudar retry/exit."""
    conectar, _estado = _conectar_que_falha_uma_vez(
        _invalid_status(429, retry_after), [_pagina(BASE, 300)])
    dormidas = []

    async def dormir(segundos):
        dormidas.append(segundos)

    monkeypatch.setattr(dl.random, 'uniform', lambda a, b: 1.0)
    out = await dl.baixa_pares(['frxEURUSD'], str(tmp_path),
                               dias=bt15.DIAS_COLETA, conectar=conectar,
                               dormir=dormir)
    assert out == {'frxEURUSD': 299}
    assert dormidas == [espera_esperada]


def test_par_com_lacuna_fica_incompleto_e_outro_roda(tmp_path, capsys,
                                                     monkeypatch):
    async def coleta(symbols, destino):
        dl.salva_candles(destino, 'frxEURUSD',
                         [[r['epoch'], r['open'], r['high'], r['low'],
                           r['close']] for r in _pagina(BASE, 300)][:-1])
        return ['frxEURUSD'], [{'motivo': 'buraco_fora_de_fim_de_semana',
                                'par': 'frxAUDCHF',
                                'status': 'incompleto'}]
    monkeypatch.setattr(bt15, '_coleta', coleta)
    rc = bt15.main(['--candles-dir', str(tmp_path), '--coleta-publica',
                    'frxEURUSD,frxAUDCHF', '--json'])
    assert rc == 0
    saida = json.loads(capsys.readouterr().out)
    assert saida['pares_rodados'] == 1
    assert saida['pares_incompletos'] == [{
        'motivo': 'buraco_fora_de_fim_de_semana', 'par': 'frxAUDCHF',
        'status': 'incompleto'}]
    assert not (tmp_path / 'frxAUDCHF.json').exists()


@pytest.mark.asyncio
async def test_coleta_isola_so_lacuna_e_falha_real_aborta(tmp_path,
                                                          monkeypatch):
    async def baixa(symbol, destino, **kw):
        if symbol == 'frxAUDCHF':
            raise ValueError('buraco_fora_de_fim_de_semana')
        if symbol == 'frxGBPUSD':
            raise OSError('sem rota')
        return []
    monkeypatch.setattr(dl, 'baixa_par', baixa)
    monkeypatch.setattr(dl, 'ESPACO_ENTRE_PARES_S', 0)
    coletados, incompletos = await bt15._coleta(
        ['frxEURUSD', 'frxAUDCHF'], str(tmp_path))
    assert coletados == ['frxEURUSD']
    assert incompletos[0]['par'] == 'frxAUDCHF'
    with pytest.raises(OSError, match='sem rota'):
        await bt15._coleta(['frxGBPUSD'], str(tmp_path))


@pytest.mark.asyncio
async def test_coleta_atravessa_natal_sem_incompleto_nem_vela_inventada(
        tmp_path, monkeypatch):
    # Buraco de Natal no formato do calendario (vespera 22:00 GMT ->
    # segunda 00:00 GMT) e esperado: o par coleta inteiro, nao entra
    # em pares_incompletos e nenhuma vela e inventada no buraco.
    import datetime
    ultimo = int(datetime.datetime(2026, 12, 24, 22, 0,
                                   tzinfo=datetime.timezone.utc).timestamp())
    proximo = int(datetime.datetime(2026, 12, 28, 0, 0,
                                    tzinfo=datetime.timezone.utc).timestamp())
    pagina = _pagina(ultimo - 299 * 900, 300) + _pagina(proximo, 10)
    conectar, _estado = _conectar([pagina])
    monkeypatch.setattr(bt15, 'DIAS_COLETA', 1)
    monkeypatch.setattr(dl, 'ESPACO_ENTRE_PARES_S', 0)
    coletados, incompletos = await bt15._coleta(
        ['frxEURUSD'], str(tmp_path), conectar=conectar)
    assert coletados == ['frxEURUSD']
    assert incompletos == []
    rows = dl.carrega_candles(str(tmp_path), 'frxEURUSD')
    assert [r[0] for r in rows] == [r['epoch'] for r in pagina[:-1]]
    assert ultimo in [r[0] for r in rows]
    assert proximo in [r[0] for r in rows]
