"""v22x37zy: botao Rodar backtest (comando assinado, job, payout, bloco)."""
import json
import random
import subprocess
from pathlib import Path

from engine.application import forex_demo_relay as relay
from engine.backtest import job, payout_map


def _velas(sym, n=400, seed=1):
    random.seed(seed)
    p, out = 1.1, []
    for i in range(n):
        o = p
        p = o + random.uniform(-.0015, .0015)
        out.append([1_800_000_000 + i * 900, o, max(o, p) + .0003,
                    min(o, p) - .0003, p])
    return out


def test_payout_map_seletor_registrado_e_padrao(tmp_path):
    (tmp_path / 'cycle-log.jsonl').write_text('\n'.join([
        json.dumps({'candidatos_payouts': 'frxEURUSD=1.71,frxGBPUSD=1.8,frxAU'}),
        json.dumps({'candidatos_payouts': 'frxEURUSD=1.75,frxUSDJPY=None'}),
        'lixo nao json']) + '\n')
    ops = [{'symbol': 'frxAUDCAD', 'result': 'win', 'profit': 0.8},
           {'symbol': 'frxAUDCAD', 'result': 'loss', 'profit': -1.0},
           {'symbol': 'frxNZDJPY', 'result': 'win', 'profit': 0.8}]
    mapa, fontes, padrao = payout_map.monta(
        tmp_path, ['frxEURUSD', 'frxGBPUSD', 'frxAUDCAD', 'frxNZDJPY',
                   'frxUSDJPY', 'frxAUDUSD'], ops)
    assert mapa['frxEURUSD'] == 1.75 and fontes['frxEURUSD'] == 'seletor'
    assert mapa['frxGBPUSD'] == 1.8
    assert mapa['frxAUDCAD'] == 1.8 and fontes['frxAUDCAD'] == 'registrado'
    # so vitoria, None e truncado: ultimo recurso 1.75 avisado (regua 03/12)
    assert padrao == ['frxAUDUSD', 'frxNZDJPY', 'frxUSDJPY']
    assert mapa['frxUSDJPY'] == payout_map.PAYOUT_PADRAO


def test_job_ok_grava_estado_resultado_e_so_em_backtest(tmp_path):
    def coleta(symbols, pasta, agora):
        pasta.mkdir(parents=True, exist_ok=True)
        for s in symbols[:3]:
            (pasta / ('%s.json' % s)).write_text(json.dumps(_velas(s)))
        return list(symbols[3:5])
    antes = set(p.name for p in tmp_path.iterdir())
    e = job.executa(tmp_path, grafico=False, coleta=coleta)
    assert e['estado'] == 'ok' and e['feito'] == e['total']
    r = e['resultado']
    assert r['total']['n'] > 100 and r['grafico'] is False
    assert len(r['payout_padrao']) == 3  # sem seletor nem registro
    assert r['coleta_falhou'] == ['frxAUDNZD', 'frxAUDUSD']
    assert set(p.name for p in tmp_path.iterdir()) - antes == {'backtest'}
    assert not (tmp_path / 'agents-memory').exists()
    assert job.le_estado(tmp_path)['estado'] == 'ok'


def test_job_erro_vira_estado_erro(tmp_path):
    def coleta(*a):
        raise RuntimeError('x')
    e = job.executa(tmp_path, coleta=coleta)
    assert e['estado'] == 'erro' and e['erro'] == 'RuntimeError'
    e2 = job.executa(tmp_path, coleta=lambda s, p, a: list(s))
    assert e2['estado'] == 'erro' and e2['erro'] == 'RuntimeError'


def test_comando_assinado_backtest_e_execucao(tmp_path, monkeypatch):
    seg = 's3gr3d0'
    pay = {'grafico': '0'}
    sig = relay.assinar_comando(seg, 1000, 'n1', 'backtest', pay)
    row = dict(ts=1000, nonce='n1', kind='backtest', payload=pay, sig=sig)
    assert relay.verificar_comando(seg, row, agora=lambda: 1000)
    assert not relay.verificar_comando(
        seg, dict(row, payload={'grafico': '1'}), agora=lambda: 1000)
    chamadas = []
    monkeypatch.setattr(subprocess, 'Popen',
                        lambda cmd, **kw: chamadas.append(cmd))
    assert relay.executar_comando(tmp_path, 'backtest', pay) == \
        'backtest_iniciado'
    assert chamadas and '--grafico' not in chamadas[0]
    assert relay.executar_comando(tmp_path, 'backtest', pay) == \
        'backtest_ja_rodando'
    assert relay.executar_comando(
        tmp_path, 'backtest', {'grafico': 'sim'}) == \
        'backtest_recusado_formato'
    st = relay.montar_status(tmp_path, utc=lambda: 1000)
    assert st['backtest']['estado'] == 'rodando'


def test_com_grafico_passa_flag_e_estado_travado(tmp_path, monkeypatch):
    chamadas = []
    monkeypatch.setattr(subprocess, 'Popen',
                        lambda cmd, **kw: chamadas.append(cmd))
    assert relay.executar_comando(tmp_path, 'backtest',
                                  {'grafico': '1'}) == 'backtest_iniciado'
    assert '--grafico' in chamadas[0]
    e = job.le_estado(tmp_path)
    e['atualizado'] = 1
    job.grava_estado(tmp_path, e)
    assert not job.rodando(tmp_path)
    assert relay._backtest_bloco(tmp_path)['estado'] == 'erro'


def test_web_route_e_painel_tem_o_botao_sem_grafico_por_padrao():
    raiz = Path(__file__).resolve().parent.parent / 'web'
    rota = (raiz / 'app/api/forex/relay/command/route.ts').read_text(
        encoding='utf-8')
    pn = (raiz / 'app/config/config-extras.tsx').read_text(encoding='utf-8')  # reapontado p/ engrenagem, lote aprovado 04/12
    assert "'backtest'" in rota
    assert 'Rodar backtest' in pn
    assert 'useState(false);\n  const [btBusy' in pn  # grafico off
