import ast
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


def _env_mockado(monkeypatch, modo):
    # 'baseline': sem o perfil demo96. 'real_mockado': a flag do perfil e
    # passada, mas a confirmacao de conta DEMO esta ausente (como em REAL),
    # entao a guarda fail-closed ignora a flag. Sem token real, sem rede,
    # 'demo96': a mesma flag com a conta DEMO confirmada pela sessao do
    # fixture (a guarda deixa o perfil demo96 valer).
    # sem ordem: a sessao e a do fixture golden.
    if modo not in ('real_mockado', 'demo96'):
        return
    original_run = runner.run

    async def run_com_perfil(**kw):
        kw['argv'] = list(kw['argv']) + ['--perfil-demo-96']
        return await original_run(**kw)

    monkeypatch.setattr(runner, 'run', run_com_perfil)
    if modo == 'real_mockado':
        monkeypatch.setattr(runner, '_perfil_demo96_ativo',
                            lambda args, conta_confirmada=None: False)


@pytest.mark.parametrize('modo', ['baseline', 'real_mockado'])
@pytest.mark.asyncio
async def test_timer_e8_cancelando_pula_cada_borda_uma_vez_fora_do_demo96(
        tmp_path, monkeypatch, capsys, modo):
    # Livelock (#194): fora do demo96 (caminho do REAL) a borda cancelada
    # pelo timer E-8 voltava ao loop. Agora cada borda cancelada vira
    # processada UMA vez, com o motivo e8_sem_sinal, e o runner avanca.
    _env_mockado(monkeypatch, modo)
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    monkeypatch.setattr(runner, '_teto_fallback_s', lambda *a, **k: 10 ** 9)
    with pytest.raises(AssertionError, match="'status': 'no_signal_documented'"):
        await golden._dirige_borda_fixture(tmp_path, monkeypatch, capsys)
    linhas = _linhas_cycle_log(tmp_path)
    bordas = [r['entry_s'] for r in linhas
              if r.get('gate_reason') == 'e8_sem_sinal']
    assert len(bordas) >= 2, bordas
    assert bordas == sorted(set(bordas)), bordas
    assert len(linhas) < 100, len(linhas)


@pytest.mark.parametrize('resta,comprando,universo25,pronto,passou,esperado', [
    (0.0, False, True, False, False, 'espera'),
    (0.25, False, True, False, False, 'espera'),
    (0.0, False, True, True, True, 'espera'),
    (-0.25, False, True, False, False, 'cancela'),
    (-0.25, True, True, False, False, 'reavalia'),
    (-0.25, False, False, False, False, 'reavalia'),
    (-0.25, False, True, True, False, 'reavalia'),
    (-0.25, False, True, True, True, 'aborta_sem_compra'),
])
def test_e8_veredito_fronteira_estrita_e_dispatch_pronto(
        resta, comprando, universo25, pronto, passou, esperado):
    assert runner._e8_veredito(
        resta, comprando=comprando, universo25=universo25,
        despacho_pronto=pronto, passou_limite=passou) == esperado


@pytest.mark.asyncio
async def test_dispatch_pronto_no_e8_exato_compra(
        tmp_path, monkeypatch, capsys):
    # A selecao do fixture fica pronta exatamente no E-8: o dispatch pronto
    # compra (o fixture afirma orders_sent == 1 e status settled).
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    out = await golden._dirige_borda_fixture(tmp_path, monkeypatch, capsys)
    assert out['orders_sent'] == 1, out
    linhas = _linhas_cycle_log(tmp_path)
    assert not [r for r in linhas if r.get('gate_reason') in (
        'e8_sem_sinal', 'e8_despacho_sem_compra')], linhas


@pytest.mark.parametrize('modo', ['baseline', 'real_mockado', 'demo96'])
@pytest.mark.asyncio
async def test_dispatch_pronto_sem_compra_ate_o_limite_aborta_e_loga(
        tmp_path, monkeypatch, capsys, modo):
    # Rede de seguranca: com o limite de janela da borda ja vencido para o
    # dispatch pronto, o timer aborta SEM comprar e loga o motivo.
    _env_mockado(monkeypatch, modo)
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    monkeypatch.setattr(runner, 'JANELA_BORDA_TOLERANCIA_S', -9)
    original_sleep = asyncio.sleep

    async def sleep_sem_espera(atraso, *args, **kwargs):
        # o timer E-8 confere a cada volta do loop, sem espera real
        return await original_sleep(0)

    monkeypatch.setattr(asyncio, 'sleep', sleep_sem_espera)
    with pytest.raises(AssertionError, match="'status': 'no_signal_documented'"):
        await golden._dirige_borda_fixture(tmp_path, monkeypatch, capsys)
    linhas = _linhas_cycle_log(tmp_path)
    motivos = [r for r in linhas
               if r.get('gate_reason') == 'e8_despacho_sem_compra']
    assert motivos, linhas
    assert not [r for r in linhas if r.get('result') == 'win'], linhas


@pytest.mark.asyncio
async def test_timer_e8_usa_a_espera_injetada(tmp_path, monkeypatch, capsys):
    # A espera do timer E-8 e injetavel (`sleep_e8`, real por padrao): a
    # decisao continua no relogio injetado, mas a espera entre checagens
    # passa pela funcao injetada em vez do asyncio.sleep real.
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    original_run = runner.run
    original_sleep = asyncio.sleep
    esperas = []

    async def sleep_e8_espiao(atraso):
        esperas.append(atraso)
        return await original_sleep(atraso)

    async def run_com_espera(**kw):
        kw['sleep_e8'] = sleep_e8_espiao
        return await original_run(**kw)

    monkeypatch.setattr(runner, 'run', run_com_espera)
    out = await golden._dirige_borda_fixture(tmp_path, monkeypatch, capsys)
    assert out['orders_sent'] == 1, out
    assert esperas, esperas
    assert all(0 < d <= 1.0 for d in esperas), esperas


def test_timer_e8_nao_chama_asyncio_sleep_direto():
    arvore = ast.parse(Path(runner.__file__).read_text(encoding='utf-8'))
    run = next(n for n in arvore.body
               if isinstance(n, ast.AsyncFunctionDef) and n.name == 'run')
    timer = next(n for n in ast.walk(run)
                 if isinstance(n, ast.AsyncFunctionDef)
                 and n.name == '_timer_e8')
    chamadas = [n.func for n in ast.walk(timer) if isinstance(n, ast.Call)]
    diretas = [f for f in chamadas
               if isinstance(f, ast.Attribute) and f.attr == 'sleep'
               and isinstance(f.value, ast.Name) and f.value.id == 'asyncio']
    injetadas = [f for f in chamadas
                 if isinstance(f, ast.Name) and f.id == '_sleep_e8']
    assert diretas == []
    assert len(injetadas) == 2


def test_flag_despacho_volta_a_false_no_finally_do_pipeline():
    arvore = ast.parse(Path(runner.__file__).read_text(encoding='utf-8'))
    run = next(n for n in arvore.body
               if isinstance(n, ast.AsyncFunctionDef) and n.name == 'run')

    def cancela_timer(stmt):
        return (isinstance(stmt, ast.Expr)
                and isinstance(stmt.value, ast.Call)
                and isinstance(stmt.value.func, ast.Attribute)
                and stmt.value.func.attr == 'cancel'
                and isinstance(stmt.value.func.value, ast.Name)
                and stmt.value.func.value.id == '_timer_task')

    def zera_flag(stmt):
        return (isinstance(stmt, ast.Assign)
                and isinstance(stmt.value, ast.Constant)
                and stmt.value.value is False
                and any(isinstance(t, ast.Subscript)
                        and isinstance(t.value, ast.Name)
                        and t.value.id == '_despacho'
                        and getattr(t.slice, 'value', None) == 'pronto'
                        for t in stmt.targets))

    finais = [n.finalbody for n in ast.walk(run)
              if isinstance(n, ast.Try)
              and any(cancela_timer(s) for s in n.finalbody)]
    assert len(finais) == 1, finais
    assert any(zera_flag(s) for s in finais[0])


@pytest.mark.asyncio
async def test_real_mockado_aborta_sem_compra_nao_alcanca_o_fallback(
        tmp_path, monkeypatch, capsys):
    # REAL mockado: o fallback forcado e escolhido por candidato com voto da
    # borda; aqui o espiao registra toda escolha. Com o veredito
    # aborta_sem_compra a borda nao compra e o fallback nao e consultado.
    _env_mockado(monkeypatch, 'real_mockado')
    monkeypatch.setenv('ODT_MULTI_PAR', '0')
    monkeypatch.setenv('ODT_GOLDEN_REPLAY', '1')
    monkeypatch.setenv('SOURCE_DATE_EPOCH', '1700000000')
    monkeypatch.setattr(runner, 'JANELA_BORDA_TOLERANCIA_S', -9)
    original_sleep = asyncio.sleep
    escolhas = []
    original_escolhe = runner._escolhe_candidato_fallback

    async def sleep_sem_espera(atraso, *args, **kwargs):
        return await original_sleep(0)

    def escolhe_espiao(*args, **kwargs):
        escolhas.append(args)
        return original_escolhe(*args, **kwargs)

    monkeypatch.setattr(asyncio, 'sleep', sleep_sem_espera)
    monkeypatch.setattr(runner, '_escolhe_candidato_fallback', escolhe_espiao)
    with pytest.raises(AssertionError, match="'status': 'no_signal_documented'"):
        await golden._dirige_borda_fixture(tmp_path, monkeypatch, capsys)
    assert escolhas == [], escolhas
    linhas = _linhas_cycle_log(tmp_path)
    assert [r for r in linhas
            if r.get('gate_reason') == 'e8_despacho_sem_compra'], linhas
    assert not [r for r in linhas if r.get('result') == 'win'], linhas
