"""decisão registrada: e2e offline da ligacao ao runner (opt-in
ODT_RECONCILIA_UNKNOWN=1, fora do perfil). unknown + fixture sem contrato =
resolved_no_buy; com contrato na janela = manual_review; desligado = nada
lido; sem unknown = nenhuma leitura; uma passada so, sem loop."""
import json

import pytest

import scripts.aceite_1_live_demo as runner
from engine.application.forex_demo_dispatch_ledger import persist_demo_unknown
from test_forex_decision_evidence import NOW
from test_forex_demo_dispatch_ledger import reserved
from test_forex_session_net_risk import risk

OBS = NOW + 1000000


class SessaoFixture:
    """So as duas leituras read-only; qualquer outro metodo = falha."""

    def __init__(self, contratos=(), linhas=()):
        self.contratos = list(contratos)
        self.linhas = list(linhas)
        self.chamadas = []
        self._rid = 100

    async def _portfolio_message(self):
        self.chamadas.append('portfolio')
        self._rid += 1
        return json.dumps(dict(
            req_id=self._rid, msg_type='portfolio',
            echo_req=dict(portfolio=1, req_id=self._rid),
            portfolio=dict(contracts=self.contratos))), self._rid

    async def _profit_table_message(self, date_from=None):
        self.chamadas.append('profit_table')
        self._rid += 1
        return json.dumps(dict(
            req_id=self._rid, msg_type='profit_table',
            echo_req=dict(profit_table=1, date_from=date_from, limit=500,
                          offset=0, sort='DESC', req_id=self._rid),
            profit_table=dict(transactions=self.linhas,
                              count=len(self.linhas)))), self._rid


async def _roda(con, ref, sessao, env):
    return await runner._reconcilia_unknowns_startup(
        conn=con, session=sessao, ref=ref, now_ms=lambda: OBS,
        env=env)


async def _unknown(tmp_path):
    con, ctx, binding, ref = await reserved(tmp_path)
    persist_demo_unknown(con, binding=binding, context=ctx, risk=risk(),
                         now_ms=NOW)
    return con, ref


def _estado(con):
    return con.execute('SELECT state FROM order_intents').fetchone()[0]


@pytest.mark.asyncio
async def test_sem_contrato_resolve_e_grava_evidencia(tmp_path):
    con, ref = await _unknown(tmp_path)
    s = SessaoFixture()
    out = await _roda(con, ref, s, {'ODT_RECONCILIA_UNKNOWN': '1'})
    assert out[0]['result'] == 'resolved_no_buy'
    assert _estado(con) == 'resolved_no_buy'
    assert con.execute('SELECT count(*) FROM unknown_resolution_evidence'
                       ).fetchone()[0] == 1
    assert s.chamadas == ['portfolio', 'profit_table']  # 1 de cada, so leitura
    # segunda passada: nada mais em unknown, nenhuma leitura nova
    out2 = await _roda(con, ref, s, {'ODT_RECONCILIA_UNKNOWN': '1'})
    assert out2 == [] and s.chamadas == ['portfolio', 'profit_table']
    con.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('campo', ['purchase_time', 'date_start'])
async def test_contrato_na_janela_em_purchase_time_ou_date_start(
        tmp_path, campo):
    con, ref = await _unknown(tmp_path)
    s = SessaoFixture(contratos=[{'contract_id': 9,
                                  campo: NOW // 1000 + 3}])
    out = await _roda(con, ref, s, {'ODT_RECONCILIA_UNKNOWN': '1'})
    assert out[0]['result'] == 'manual_review'
    assert _estado(con) == 'unknown'
    con.close()


@pytest.mark.asyncio
async def test_contrato_so_na_profit_table_tambem_e_manual_review(tmp_path):
    con, ref = await _unknown(tmp_path)
    s = SessaoFixture(linhas=[{'contract_id': 9,
                               'purchase_time': NOW // 1000}])
    out = await _roda(con, ref, s, {'ODT_RECONCILIA_UNKNOWN': '1'})
    assert out[0]['result'] == 'manual_review' and _estado(con) == 'unknown'
    con.close()


@pytest.mark.asyncio
async def test_desligado_nao_le_nem_grava(tmp_path):
    con, ref = await _unknown(tmp_path)
    s = SessaoFixture()
    assert await _roda(con, ref, s, {}) == []
    assert s.chamadas == [] and _estado(con) == 'unknown'
    con.close()


@pytest.mark.asyncio
async def test_sem_unknown_nao_le_nada(tmp_path):
    con, ctx, binding, ref = await reserved(tmp_path)  # ainda 'intent'
    s = SessaoFixture()
    assert await _roda(con, ref, s, {'ODT_RECONCILIA_UNKNOWN': '1'}) == []
    assert s.chamadas == []
    con.close()


@pytest.mark.asyncio
async def test_falha_de_leitura_vira_manual_review_sem_levantar(tmp_path):
    con, ref = await _unknown(tmp_path)

    class Quebrada(SessaoFixture):
        async def _portfolio_message(self):
            raise RuntimeError('sem rede')
    out = await _roda(con, ref, Quebrada(), {'ODT_RECONCILIA_UNKNOWN': '1'})
    assert out[0]['result'] == 'manual_review' and _estado(con) == 'unknown'
    con.close()


def test_runner_chama_uma_vez_no_startup_e_nao_esta_no_perfil():
    import pathlib
    raiz = pathlib.Path(runner.__file__).resolve().parents[1]
    src = (raiz / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert src.count('tarefas=_tarefas_unknown') == 1  # 1 chamada no startup
    launcher = (raiz / 'scripts' / 'launcher_demo_continuo.py').read_text(
        encoding='utf-8')
    assert 'ODT_RECONCILIA_UNKNOWN' not in launcher
