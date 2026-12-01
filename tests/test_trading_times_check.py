"""trading_times 1/h (pacote 4): veredito assimetrico, gate exato, flag OFF, janela intocada."""
import asyncio
import calendar
import json
import os

import pytest

from engine.data import saude_fontes as sf
from engine.data import trading_times_check as tt
from engine.data.forex_pair_ranking import janela_bloqueada

import time

# 2026-11-25 quarta 12:00 GMT (tabela: aberto) / 2026-11-28 sabado 12:00 GMT (tabela: fechado)
QUA = calendar.timegm((2026, 11, 25, 12, 0, 0))
SAB = calendar.timegm((2026, 11, 28, 12, 0, 0))


def _agenda(dia, aberto):
    iv = ((0, 86400),) if aberto else ()
    return {'frxEURUSD': (dia, iv), 'frxGBPUSD': (dia, iv)}


def _resp(dia, aberto):
    op = ['00:00:00'] if aberto else ['--']
    cl = ['23:59:59'] if aberto else ['--']
    sym = lambda n: {'underlying_symbol': n, 'times': {'open': op, 'close': cl}}
    return {'msg_type': 'trading_times', 'req_id': 1, 'echo_req': {'trading_times': dia, 'req_id': 1},
            'trading_times': {'markets': [{'submarkets': [{'symbols': [sym('frxEURUSD'), sym('frxGBPUSD')]}]}]}}


class FakeWS:
    def __init__(self, resp):
        self.resp = resp
        self.enviados = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def send(self, m):
        self.enviados.append(json.loads(m))

    async def recv(self):
        return json.dumps(self.resp)


@pytest.fixture(autouse=True)
def _limpa():
    sf._MARCAS.clear()
    sf._ULT_DESCARGA.clear()
    yield
    sf._MARCAS.clear()


def test_veredito_tres_casos():
    d = '2026-11-25'
    assert tt.veredito(_agenda(d, False), QUA) == 'tt_fechado'    # tt fechado, tabela aberta
    assert tt.veredito(_agenda(d, True), QUA) == 'igual'
    assert tt.veredito(_agenda(d, True), SAB) == 'tt_aberto'      # tt aberto, tabela fechada
    assert tt.veredito(_agenda(d, False), SAB) == 'igual'
    assert tt.veredito({}, QUA) is None


def test_passo_tt_fechado_vs_tabela_aberta_painel_trata_como_fechado(tmp_path):
    ws = FakeWS(_resp('2026-11-25', False))
    assert asyncio.run(tt.passo(tmp_path, QUA, abre_ws=lambda: ws)) == 'tt_fechado'
    assert ws.enviados == [{'trading_times': '2026-11-25', 'req_id': 1}]
    assert janela_bloqueada(QUA, tm_gmt=time.gmtime(QUA)) is False       # tabela segue aberta
    assert sf.mercado_aberto_agora(QUA, work_root=tmp_path) is False     # /saude trata fechado
    assert sf.mercado_aberto_agora(QUA) is True                          # sem work_root: legado
    p = sf.painel_saude(tmp_path, agora=QUA, mercado_aberto=sf.mercado_aberto_agora(QUA, work_root=tmp_path))
    assert p['fontes']['trading_times']['estado'] == 'OK'
    # veredito velho (> 1,5 h) deixa de valer
    assert sf.mercado_aberto_agora(QUA + 6000, work_root=tmp_path) is True


def test_passo_tt_aberto_vs_tabela_fechada_so_alerta(tmp_path):
    ws = FakeWS(_resp('2026-11-28', True))
    assert asyncio.run(tt.passo(tmp_path, SAB, abre_ws=lambda: ws)) == 'tt_aberto'
    assert sf.mercado_aberto_agora(SAB, work_root=tmp_path) is False     # NAO abre janela
    p = sf.painel_saude(tmp_path, agora=SAB, mercado_aberto=False)
    assert p['fontes']['trading_times']['estado'] in ('ATENCAO', 'FALHA')
    assert p['fontes']['trading_times']['erro'] == tt.ERRO_TT_ABERTO


def test_igual_registra_ok_sem_mudar_nada(tmp_path):
    ws = FakeWS(_resp('2026-11-25', True))
    assert asyncio.run(tt.passo(tmp_path, QUA, abre_ws=lambda: ws)) == 'igual'
    assert sf.mercado_aberto_agora(QUA, work_root=tmp_path) is True


def test_erro_conta_fallback_com_classe_e_nao_levanta(tmp_path):
    class Quebra:
        async def __aenter__(self):
            raise ConnectionError('SEGREDO-url')

        async def __aexit__(self, *a):
            return False
    assert asyncio.run(tt.passo(tmp_path, QUA, abre_ws=lambda: Quebra())) == 'erro'
    fb = sf.fallbacks(tmp_path)
    assert fb['trading_times']['classe'] == 'ConnectionError'
    assert 'SEGREDO' not in json.dumps(fb)
    assert sf._le(tmp_path)['trading_times']['erro'] == 'ConnectionError'


def test_gate_exato_1h_desde_o_ultimo_ok_e_espera_apos_erro(tmp_path):
    assert tt.deve_rodar(tmp_path, QUA) is True                 # sem registro
    sf.registra(tmp_path, 'trading_times', True, agora=QUA)
    assert tt.deve_rodar(tmp_path, QUA + 3599) is False
    assert tt.deve_rodar(tmp_path, QUA + 3600) is True
    sf.registra(tmp_path, 'trading_times', False, 'X', agora=QUA + 3600)
    assert tt.deve_rodar(tmp_path, QUA + 3600 + 599) is False
    assert tt.deve_rodar(tmp_path, QUA + 3600 + 600) is True


def test_agenda_malformada_vira_erro(tmp_path):
    ws = FakeWS({'msg_type': 'trading_times', 'req_id': 9})
    assert asyncio.run(tt.passo(tmp_path, QUA, abre_ws=lambda: ws)) == 'erro'


def test_servico_flag_off_zero_chamada_e_flag_on_respeita_gate(tmp_path, monkeypatch):
    import scripts.news_runtime_service as svc

    class Log:
        def info(self, *a):
            pass
    chamadas = []

    async def falso(work_root, agora, abre_ws=None):
        chamadas.append(agora)
        return 'igual'
    monkeypatch.setattr(tt, 'passo', falso)
    monkeypatch.delenv('ODT_TRADING_TIMES_CHECK', raising=False)
    est = {}
    assert asyncio.run(svc._trading_times_passo(tmp_path, Log(), lambda: QUA, est)) == 'desligado'
    assert chamadas == []
    monkeypatch.setenv('ODT_TRADING_TIMES_CHECK', '1')
    assert asyncio.run(svc._trading_times_passo(tmp_path, Log(), lambda: QUA, est)) == 'igual'
    assert asyncio.run(svc._trading_times_passo(tmp_path, Log(), lambda: QUA + 5, est)) == 'aguarda'
    assert len(chamadas) == 1


def test_nao_importa_coletor_pinado():
    src = open(tt.__file__, encoding='utf-8').read()
    assert 'coleta_publica' not in src
