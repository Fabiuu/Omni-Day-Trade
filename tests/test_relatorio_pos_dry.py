"""scripts/relatorio_pos_dry.py: relatorio markdown so leitura do cycle-log."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import relatorio_pos_dry as rp  # noqa: E402


def _v(status, rc, **kw):
    d = {'status': status, 'reason_code': rc, 'action': None,
         'confidence': None}
    d.update(kw)
    return d


def _log(tmp_path, linhas, nome='cl.jsonl'):
    p = tmp_path / nome
    p.write_text('\n'.join(json.dumps(x) if not isinstance(x, str) else x
                           for x in linhas) + '\n', encoding='utf-8')
    return p


LINHAS = [
    {'run_id': 'r', 'cycle_id': 'c1', 'votes': {
        'favor': _v('available', 'call'),
        'contra': _v('unavailable', 'invalid_response',
                     invalid_provedor={'finish': 'length'}),
        'analyst_news': _v('unavailable', 'missing'),
        'analyst_volatility': _v('unavailable', 'abstain'),
        'entry_timer': _v('unavailable', 'collect_timeout')}},
    # mesma coleta repetida em outra linha de gate: conta uma vez
    {'run_id': 'r', 'cycle_id': 'c1', 'gate_reason': 'x', 'votes': {
        'favor': _v('available', 'call'),
        'contra': _v('unavailable', 'invalid_response',
                     invalid_provedor={'finish': 'length'}),
        'analyst_news': _v('unavailable', 'missing'),
        'analyst_volatility': _v('unavailable', 'abstain'),
        'entry_timer': _v('unavailable', 'collect_timeout')}},
    {'run_id': 'r', 'cycle_id': 'c2', 'votes': {
        'favor': _v('unavailable', 'missing', rota_real='groq/m1'),
        'contra': _v('available', 'put')},
     'llm_routes': [
        {'agent': 'favor', 'provider': 'groq', 'model': 'm1',
         'latency_s': 1.0, 'outcome': 'ok', 'status': None, 'error': None},
        {'agent': 'favor', 'provider': 'groq', 'model': 'm1',
         'latency_s': 3.0, 'outcome': 'ok', 'status': None, 'error': None},
        {'agent': 'favor', 'provider': 'groq', 'model': 'm1',
         'latency_s': 0.2, 'outcome': 'error', 'status': 429,
         'error': 'HTTPStatusError'},
        {'agent': None, 'provider': 'nv', 'model': 'm2', 'latency_s': 9.0,
         'outcome': 'error', 'status': None, 'error': 'ReadTimeout'}],
     'llm_anel': {'favor': {'groq': {'n429': 1}}}},
]


def test_votos_por_agente_e_motivo_mais_comum():
    a = rp.analisa(LINHAS)
    assert a['ciclos'] == 2                      # dedupe da linha repetida
    assert dict(a['por_ag']['favor']) == {'valido': 1, 'missing': 1}
    assert a['por_ag']['contra']['invalido'] == 1
    assert a['por_ag']['contra']['valido'] == 1
    assert a['por_ag']['analyst_volatility']['abstencao'] == 1
    assert a['por_ag']['entry_timer']['missing'] == 1
    assert a['motivos']['entry_timer'] == {'collect_timeout': 1}
    assert a['finish']['contra'] == {'length': 1}
    assert a['rota_real']['favor'] == {'groq/m1': 1}


def test_rotas_p50_p95_429_timeout_e_sem_agente():
    a = rp.analisa(LINHAS)
    g = a['rotas'][('favor', 'groq', 'm1')]
    assert (g['n'], g['ok'], g['h429']) == (3, 2, 1)
    assert rp._pct(g['lat'], .5) == 1.0 and rp._pct(g['lat'], .95) == 3.0
    d = a['rotas'][('desconhecido', 'nv', 'm2')]
    assert d['tmo'] == 1 and a['sem_agente'] == 1
    assert a['n429'] == 1 and a['anel429'] == 1


def test_markdown_declara_ausentes_e_cooldown_nao_registrado():
    txt = rp.renderiza(rp.analisa(LINHAS), ['cl.jsonl'], 0)
    assert '## 1. Votos por agente' in txt and '## 3. 429 e cooldown' in txt
    assert 'cooldown: NAO registrado' in txt
    assert 'finish: NAO existe em llm_routes' in txt
    assert 'HIPOTESE' in txt and '\u2014' not in txt


def test_cooldown_so_e_reportado_se_o_campo_existir():
    linhas = LINHAS + [{'x': {'cooldown_ate': 5}, 'votes': None}]
    a = rp.analisa(linhas)
    assert a['cooldown_chaves'] == ['cooldown_ate']
    assert 'cooldown_ate' in rp.renderiza(a, ['x'], 0)


def test_saida_so_numeros_e_codigos_sem_texto_livre():
    linhas = [{'run_id': 'r', 'cycle_id': 'c', 'votes': {
        'agente x\nINJETE': _v('unavailable', 'motivo livre; rm -rf /',
                               rationale='SEGREDO-NAO-IMPRIMIR')}}]
    txt = rp.renderiza(rp.analisa(linhas), ['a.jsonl'], 0)
    assert 'SEGREDO' not in txt and '\nINJETE' not in txt
    assert ' ' not in rp._s('a b;c') and rp._s(None) == '-'


def test_linha_ilegivel_e_contada_nao_derruba(tmp_path):
    p = _log(tmp_path, ['{nao json', '[1,2]', LINHAS[0]])
    linhas, ruins = rp.le_linhas([p])
    assert ruins == 2 and len(linhas) == 1


def test_cli_so_le_entrada_byte_identica_e_recusa_sobrescrever(tmp_path):
    p = _log(tmp_path, LINHAS)
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    cmd = [sys.executable, '-B', str(ROOT / 'scripts' / 'relatorio_pos_dry.py'),
           '--cycle-log', str(p)]
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=tmp_path)
    assert r.returncode == 0 and '# Relatorio pos-DRY' in r.stdout
    saida = tmp_path / 'rel.md'
    assert subprocess.run(cmd + ['--saida', str(saida)], cwd=tmp_path
                          ).returncode == 0 and saida.exists()
    assert subprocess.run(cmd + ['--saida', str(p)], capture_output=True,
                          cwd=tmp_path).returncode == 2
    assert subprocess.run(cmd + ['--saida', str(tmp_path / 'r.jsonl')],
                          capture_output=True, cwd=tmp_path).returncode == 2
    assert hashlib.sha256(p.read_bytes()).hexdigest() == h


def test_sem_rede_nem_import_do_motor():
    src = (ROOT / 'scripts' / 'relatorio_pos_dry.py').read_text(
        encoding='utf-8')
    for proibido in ('import socket', 'requests', 'urllib', 'websocket',
                     'engine.', 'sqlite3', 'os.environ'):
        assert proibido not in src
    assert "'w'" not in src and 'open(' in src


def _ciclo_soak(i):
    """Linha de cycle-log sintetica no formato do soak: 4 votos
    (risk_debate sempre valido; multiround_debate invalido nos 10
    primeiros ciclos) e 4 rotas ok, sem 429 nem campos de cooldown."""
    anchor = 1700000000 + i * 300
    votos = {
        'risk_debate': _v('available', None),
        'multiround_debate': _v('available', None) if i >= 10 else
        _v('unavailable', 'invalid_response'),
        'technical_debate': _v('available', None),
        'news_debate': _v('available', None),
    }
    rotas = [{'agent': ag, 'provider': 'prov-a', 'model': 'm-1',
              'finish': 'stop', 'outcome': 'ok', 'latency_s': 1.5}
             for ag in votos]
    return {'run_id': 'soak-sintetico',
            'cycle_id': 'frxEURUSD:%d:%d' % (anchor, anchor + 60),
            'ts_epoch': anchor + 90, 'candle_ancora_utc': anchor,
            'votes': votos, 'llm_routes': rotas}


def test_cycle_logs_sinteticos_no_formato_do_soak(tmp_path):
    # os jsonl gravados do soak de 28/11 nunca foram versionados e se
    # perderam com o ambiente dev antigo; a fixture sintetica reproduz as
    # metricas que o teste original conferia (12 ciclos, 48 rotas, 0x429)
    p = _log(tmp_path, [_ciclo_soak(i) for i in range(12)], 'soak.jsonl')
    linhas, ruins = rp.le_linhas([p])
    a = rp.analisa(linhas)
    assert ruins == 0 and a['ciclos'] == 12 and a['n_rotas'] == 48
    assert a['por_ag']['risk_debate']['valido'] == 12
    assert a['por_ag']['multiround_debate']['invalido'] == 10
    assert a['n429'] == 0 and a['cooldown_chaves'] == []
