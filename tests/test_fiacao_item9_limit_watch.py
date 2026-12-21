"""Item 9 (limit_watch): limites de perda pelo painel. Unitarios de
_aplica_limites_pendentes com RiskManager real, overlay do boot (o limite
ativo do arquivo vence o env), continuidade na recriacao do risco (REAL ->
DEMO), AST do ponto de chamada e ponta a ponta no RUNNER real (opcao B)."""
import ast
import dataclasses
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from engine.risk.forex_stake_cfg import cfg_do_env
from engine.risk.manager import RiskLimits, RiskManager
from scripts import aceite_1_live_demo as motor
from tests.test_aceite1_fixes_driver import _BatchFeed, _run_opcao_b

DIA = 'limite_perda_diaria_usd'
SES = 'limite_perda_sessao_usd'
ENV_DIA = 'ODT_FOREX_LIMITE_PERDA_DIARIA_USD'
ENV_SES = 'ODT_FOREX_LIMITE_PERDA_SESSAO_USD'
REF = 'dot-f6019648308bded3e7d4e371ab251c4d'
SIMBOLOS = ('frxEURUSD', 'frxGBPUSD', 'frxUSDJPY')
PARES = {s: '%s:forex:%s' % (REF, s) for s in SIMBOLOS}
E = 1000800
HOJE = 1000650
FONTE = Path(motor.__file__)


def _risk(env=None):
    return RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
                       forex_cfg=cfg_do_env(env or {}))


def _grava(work, **cfg):
    Path(work).mkdir(parents=True, exist_ok=True)
    (Path(work) / 'odt-config.json').write_text(json.dumps(cfg))


def _le(work):
    return json.loads((Path(work) / 'odt-config.json').read_text())


def _boot(work):
    # o mesmo que o runner faz nos 2 sitios: cfg do env + overlay do arquivo
    return motor._forex_cfg_com_ativos(motor._forex_cfg_boot(), work)


def _aplica(work, risk, real=False):
    alertas = []
    res = motor._aplica_limites_pendentes(
        work, risk, real_conta=real, alerta=lambda wr, c: alertas.append(c))
    return res, alertas


def test_aplica_diario_promove_e_preserva_outras_chaves(tmp_path):
    risk = _risk()
    _grava(tmp_path, stake_usd='2', origem='painel', **{DIA + '_pendente': '5'})
    res, alertas = _aplica(tmp_path, risk)
    assert res == [(DIA, 'aplicado')]
    assert risk.forex_cfg.limite_perda_diaria_usd == Decimal('5')
    assert risk.forex_cfg.limite_perda_sessao_usd is None
    assert _le(tmp_path) == {'stake_usd': '2', 'origem': 'painel', DIA: '5'}
    assert len(alertas) == 1


def test_aplica_sessao_promove(tmp_path):
    risk = _risk()
    _grava(tmp_path, **{SES + '_pendente': '3.5'})
    res, _ = _aplica(tmp_path, risk)
    assert res == [(SES, 'aplicado')]
    assert risk.forex_cfg.limite_perda_sessao_usd == Decimal('3.5')
    assert _le(tmp_path) == {SES: '3.5'}


def test_vazio_limpa_o_limite_e_remove_a_chave(tmp_path):
    risk = _risk({ENV_DIA: '5'})
    _grava(tmp_path, stake_usd='2', **{DIA: '5', DIA + '_pendente': ''})
    res, _ = _aplica(tmp_path, risk)
    assert res == [(DIA, 'limpo')]
    assert risk.forex_cfg.limite_perda_diaria_usd is None
    assert _le(tmp_path) == {'stake_usd': '2'}


@pytest.mark.parametrize('ruim', ['abc', '0', '0.00', '-1', '1e3', ' 5', '1.234'])
def test_formato_invalido_recusa_so_tira_o_pendente(tmp_path, ruim):
    risk = _risk()
    antes = risk.forex_cfg
    _grava(tmp_path, stake_usd='2', **{DIA + '_pendente': ruim})
    res, alertas = _aplica(tmp_path, risk)
    assert res == [(DIA, 'recusado_formato')]
    assert risk.forex_cfg is antes
    assert _le(tmp_path) == {'stake_usd': '2'}
    assert len(alertas) == 1


def test_exclusividade_com_limite_vivo_do_env_recusa(tmp_path):
    risk = _risk({ENV_SES: '3'})
    antes = risk.forex_cfg
    _grava(tmp_path, **{DIA + '_pendente': '5'})
    res, _ = _aplica(tmp_path, risk)
    assert res == [(DIA, 'recusado_exclusividade')]
    assert risk.forex_cfg is antes
    assert _le(tmp_path) == {}


def test_limpeza_vai_antes_e_libera_a_exclusividade(tmp_path):
    risk = _risk({ENV_SES: '3'})
    _grava(tmp_path, **{SES: '3', SES + '_pendente': '', DIA + '_pendente': '5'})
    res, _ = _aplica(tmp_path, risk)
    assert res == [(SES, 'limpo'), (DIA, 'aplicado')]
    assert risk.forex_cfg.limite_perda_sessao_usd is None
    assert risk.forex_cfg.limite_perda_diaria_usd == Decimal('5')
    assert _le(tmp_path) == {DIA: '5'}


@pytest.mark.parametrize('origem', [None, 'agente', 'Humano', ''])
def test_real_sem_origem_humano_recusa(tmp_path, origem):
    risk = _risk()
    antes = risk.forex_cfg
    cfg = {DIA + '_pendente': '5'}
    if origem is not None:
        cfg['origem'] = origem
    _grava(tmp_path, **cfg)
    res, _ = _aplica(tmp_path, risk, real=True)
    assert res == [(DIA, 'recusado_real_sem_humano')]
    assert risk.forex_cfg is antes
    assert DIA + '_pendente' not in _le(tmp_path) and DIA not in _le(tmp_path)


def test_real_com_origem_humano_aplica(tmp_path):
    risk = _risk()
    _grava(tmp_path, origem='humano', **{DIA + '_pendente': '5'})
    res, _ = _aplica(tmp_path, risk, real=True)
    assert res == [(DIA, 'aplicado')]
    assert risk.forex_cfg.limite_perda_diaria_usd == Decimal('5')


def test_troca_objeto_novo_e_o_antigo_fica_intacto(tmp_path):
    risk = _risk({'ODT_FOREX_STAKE_USD': '2'})
    antes = risk.forex_cfg
    _grava(tmp_path, **{DIA + '_pendente': '1'})
    _aplica(tmp_path, risk)
    assert risk.forex_cfg is not antes
    assert antes.limite_perda_diaria_usd is None and antes.avisos == ()
    assert risk.forex_cfg.stake_usd == Decimal('2')
    assert risk.forex_cfg.avisos == ('limite de perda menor que 1 entrada',)
    with pytest.raises(dataclasses.FrozenInstanceError):
        risk.forex_cfg.limite_perda_diaria_usd = Decimal('9')


def test_boot_arquivo_ativo_vence_o_env(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_DIA, '3')
    _grava(tmp_path, **{DIA: '7'})
    cfg = _boot(tmp_path)
    assert cfg.limite_perda_diaria_usd == Decimal('7')


def test_boot_sem_chave_ativa_vale_o_env_e_sem_work_root_nada_muda(
        tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_DIA, '3')
    _grava(tmp_path, stake_usd='2', **{DIA + '_pendente': '9'})
    assert _boot(tmp_path).limite_perda_diaria_usd == Decimal('3')
    assert motor._forex_cfg_com_ativos(
        motor._forex_cfg_boot(), None).limite_perda_diaria_usd == Decimal('3')


def test_boot_conflito_arquivo_x_env_de_outro_tipo_ignora_arquivo_e_alerta(
        tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_SES, '3')
    monkeypatch.delenv(ENV_DIA, raising=False)
    _grava(tmp_path, **{DIA: '7'})
    cfg = _boot(tmp_path)
    assert cfg.limite_perda_diaria_usd is None
    assert cfg.limite_perda_sessao_usd == Decimal('3')
    linhas = [json.loads(x) for x in (tmp_path / 'invalid-responses.jsonl')
              .read_text().splitlines()]
    assert [x['role'] for x in linhas] == ['limit_watch']
    assert DIA in linhas[0]['body']


def test_real_para_demo_a_recriacao_do_risco_mantem_o_limite(
        tmp_path, monkeypatch):
    """O runner recria o RiskManager na volta REAL -> DEMO com
    _forex_cfg_boot(work_root=...): o limite promovido na sessao REAL
    (origem humano) continua valendo na DEMO."""
    monkeypatch.delenv(ENV_DIA, raising=False)
    monkeypatch.delenv(ENV_SES, raising=False)
    _grava(tmp_path, stake_usd='1', origem='humano',
           **{DIA + '_pendente': '5'})
    risk_real = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
                            forex_cfg=_boot(tmp_path))
    res, _ = _aplica(tmp_path, risk_real, real=True)
    assert res == [(DIA, 'aplicado')]
    assert risk_real.forex_cfg.limite_perda_diaria_usd == Decimal('5')
    risk_demo = RiskManager(RiskLimits(), allow_fixture_no_intent_conn=True,
                            forex_cfg=_boot(tmp_path))
    assert risk_demo.forex_cfg.limite_perda_diaria_usd == Decimal('5')
    assert risk_demo.forex_cfg.stake_usd == Decimal('1')
    res2, _ = _aplica(tmp_path, risk_demo)
    assert res2 == []
    assert risk_demo.forex_cfg.limite_perda_diaria_usd == Decimal('5')


def _fonte_ast():
    return ast.parse(FONTE.read_text(encoding='utf-8'))


def test_ast_overlay_logo_apos_cada_construcao_do_risco_nos_dois_sitios():
    """_forex_cfg_boot() segue SEM argumentos (literal antigo) e o overlay do
    arquivo vem na instrucao SEGUINTE, nos 2 sitios (boot e REAL -> DEMO)."""
    arvore = _fonte_ast()
    chamadas = [n for n in ast.walk(arvore) if isinstance(n, ast.Call)
                and getattr(n.func, 'id', None) == '_forex_cfg_boot']
    assert len(chamadas) == 2
    assert all(not c.args and not c.keywords for c in chamadas)
    esperado = 'risk.forex_cfg = _forex_cfg_com_ativos(risk.forex_cfg, work_root)'
    achados = 0
    for no in ast.walk(arvore):
        corpo = getattr(no, 'body', None)
        if not isinstance(corpo, list):
            continue
        for i, st in enumerate(corpo):
            if (isinstance(st, ast.Assign) and isinstance(st.value, ast.Call)
                    and getattr(st.value.func, 'id', None) == 'RiskManager'
                    and any(getattr(t, 'id', None) == 'risk'
                            for t in st.targets)):
                achados += 1
                assert ast.unparse(corpo[i + 1]) == esperado
    assert achados == 2


def _atribuicao(nome):
    achados = [n for n in ast.walk(_fonte_ast()) if isinstance(n, ast.Assign)
               and any(getattr(t, 'id', None) == nome for t in n.targets)]
    assert len(achados) == 1
    return achados[0].value


def test_ast_limit_task_nasce_com_a_mesma_condicao_do_stake_task():
    stake, limit = _atribuicao('stake_task'), _atribuicao('limit_task')
    assert isinstance(limit, ast.IfExp)
    assert ast.dump(limit.test) == ast.dump(stake.test)
    assert ast.unparse(limit.orelse) == 'asyncio.ensure_future(limit_watch())'
    assert 'limit_task.cancel()' in ast.unparse(_fonte_ast())


def test_ast_limit_watch_dorme_20s_e_chama_o_aplicador():
    fn = [n for n in ast.walk(_fonte_ast())
          if isinstance(n, ast.AsyncFunctionDef) and n.name == 'limit_watch']
    assert len(fn) == 1
    src = ast.unparse(fn[0])
    assert 'await asyncio.sleep(20)' in src
    assert '_aplica_limites_pendentes(' in src
    assert 'real_conta = True' in src


def _semeia(tmp_path, perdas):
    conn = sqlite3.connect(str(tmp_path / 'a.sqlite'), isolation_level=None)
    conn.executescript(motor.SCHEMA_SQL.read_text(encoding='utf-8'))
    motor.install_intent_schema(conn)
    motor.load_or_create_risk_context(
        conn, pair_scopes=PARES, now_ms=1000600000)
    for i, perda in enumerate(perdas):
        conn.execute(
            "INSERT INTO order_intents(idempotency_key, scope, decision_id,"
            " proposal_id, ask_price, created_ms, state, settle_profit,"
            " settle_epoch, settle_digest, settle_status)"
            " VALUES (?, ?, ?, ?, 1, ?, 'settled', ?, ?, 'digest', 'lost')",
            ('perda:%d' % i, PARES['frxGBPUSD'], 100 + i, 'fixture:%d' % i,
             HOJE * 1000, str(perda), HOJE))
    conn.close()


async def _ciclo(tmp_path, monkeypatch, capsys, *, pendente, perdas):
    monkeypatch.delenv(ENV_DIA, raising=False)
    monkeypatch.delenv(ENV_SES, raising=False)
    _semeia(tmp_path, perdas)
    if pendente is not None:
        _grava(tmp_path / 'work', **{DIA + '_pendente': pendente})
    feeds = {s: _BatchFeed([E - 120], last_rx=E - 33) for s in motor.PAIRS}
    return await _run_opcao_b(
        tmp_path, monkeypatch, capsys, feeds=feeds, clock_start=E - 30,
        rx_schedule=(E - 33, E - 3, E + 2, E + 32))


def _recusas_limite(tmp_path):
    caminho = tmp_path / 'work' / 'cycle-log.jsonl'
    linhas = [json.loads(x) for x in caminho.read_text(
        encoding='utf-8').splitlines() if x.strip()]
    return [d for d in linhas if d.get('gate_reason') == 'reservation_refused'
            and 'forex_daily' in d.get('gate_erro_tb_full', '')]


@pytest.mark.asyncio
async def test_runner_pendente_do_painel_vira_limite_e_recusa_a_compra(
        tmp_path, monkeypatch, capsys):
    """Pendente gravado ANTES do boot: o limit_watch do runner real aplica na
    primeira volta e o ciclo seguinte recusa com forex_daily_* (sem no-op)."""
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys, pendente='1', perdas=[-1])
    assert code == 8 and buy_at == [] and out['orders_sent'] == 0, out
    recusas = _recusas_limite(tmp_path)
    assert len(recusas) == 3  # 3 candidatos ao gate, limite recusa todos
    for r in recusas:
        ultima = r['gate_erro_tb_full'].strip().splitlines()[-1]
        assert ultima == 'ValueError: forex_daily_net_loss_limit'
    cfg = _le(tmp_path / 'work')
    assert cfg.get(DIA) == '1' and DIA + '_pendente' not in cfg


@pytest.mark.asyncio
async def test_runner_sem_pendente_compra_normalmente(
        tmp_path, monkeypatch, capsys):
    code, buy_at, out = await _ciclo(
        tmp_path, monkeypatch, capsys, pendente=None, perdas=[-1])
    assert _recusas_limite(tmp_path) == []
    assert len(buy_at) >= 1 and out['orders_sent'] >= 1, out
