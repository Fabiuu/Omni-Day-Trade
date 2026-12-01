"""v22x37zz28t (decisão registrada): troca de par por payout so com voto
PROPRIO da borda no par final, mesma direcao. Sem isso entra no par
original marcado. Checker aceita N trocas com votos do par final."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import scripts.aceite_1_live_demo as m  # noqa
from test_ensaio1_checker import PIN  # noqa
from test_v22x37z_checker_ramo_cego import _dry, _cego  # noqa
from test_v22x37zu_par_trocado import (  # noqa
    ORIGEM, NOVO_CID, VOTOS_CID)
from scripts.check_ensaio1_live_demo import verifica_post  # noqa


def _cands(par_de, par_para):
    return [dict(symbol=par_de, feed_ok=True, payout=1.60),
            dict(symbol=par_para, feed_ok=True, payout=1.85)]


def _escolha(aprovados, par_de, par_para, direction='CALL'):
    cs = [c for c in _cands(par_de, par_para)
          if m._par_troca_tem_voto_proprio(
              aprovados, c['symbol'], direction)]
    return m._escolhe_par_troca(cs, par_de, 1.75, set())


def _regressao(par_de, par_para):
    # So o par original votou (caso do dry 1a6d): NAO troca.
    assert _escolha({par_de: dict(direction='CALL')},
                    par_de, par_para) is None
    # Par final com voto proprio, mesma direcao: troca.
    assert _escolha({par_de: dict(direction='CALL'),
                     par_para: dict(direction='CALL')},
                    par_de, par_para) == par_para
    # Direcao oposta: NAO troca.
    assert _escolha({par_para: dict(direction='PUT')},
                    par_de, par_para) is None
    # Entrada de fallback sem voto (ultimo candle): NAO conta.
    assert _escolha({par_para: dict(
        direction='CALL', desempate='ultimo_candle_fechado')},
        par_de, par_para) is None
    assert _escolha({}, par_de, par_para) is None
    assert _escolha(None, par_de, par_para) is None


def test_regressao_audcad_para_audchf():
    _regressao('frxAUDCAD', 'frxAUDCHF')


def test_regressao_gbpaud_para_audcad():
    _regressao('frxGBPAUD', 'frxAUDCAD')


def _caso(tmp_path, *, flag, n=2, com_coleta=True):
    work, db, out = _dry(tmp_path)
    _cego(work, fallback_cycle=NOVO_CID)
    p = work / 'cycle-log.jsonl'
    linhas = [json.loads(x) for x in p.read_text(
        encoding='utf-8').splitlines()]
    for l in linhas:
        if l.get('cycle_id') == linhas[-1].get('cycle_id') or True:
            if l.get('cycle_id', '').startswith('R_100:'):
                l['cycle_id'] = NOVO_CID
    if com_coleta:
        linhas.insert(0, dict(approved=False, gate_reason='collect_window',
                              symbol='R_100', cycle_id=VOTOS_CID))
    for _ in range(n):
        t = dict(approved=True, gate_reason='par_trocado',
                 par_trocado_de=ORIGEM, par_trocado_para='R_100',
                 symbol=ORIGEM, direction='CALL')
        if flag:
            t['par_trocado_votos_proprios'] = 'sim'
        linhas.insert(0, t)
    p.write_text('\n'.join(json.dumps(l) for l in linhas) + '\n',
                 encoding='utf-8')
    return verifica_post(work, db, out, pin=PIN, dry=True)


def test_checker_aceita_duas_trocas_com_votos_do_par_final(tmp_path):
    assert _caso(tmp_path, flag=True, n=2) == ('dry_ok', [])


def test_checker_reprova_trocas_sem_voto_proprio(tmp_path):
    s, mo = _caso(tmp_path, flag=False, n=2)
    assert s == 'failed' and 'cycle_id_invalido' in mo


def test_checker_reprova_troca_sem_votos_do_par_final(tmp_path):
    s, mo = _caso(tmp_path, flag=True, n=2, com_coleta=False)
    assert s == 'failed' and 'cycle_id_sem_votos' in mo
