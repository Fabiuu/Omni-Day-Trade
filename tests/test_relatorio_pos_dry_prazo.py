"""relatorio_pos_dry: duracao do ciclo contra o prazo (constantes do e2843b59)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import relatorio_pos_dry as rp  # noqa: E402

A = 1_000_000
CID = 'frxAUDCAD:%d:%d' % (A, A + 120)


def _rec(coleta, ini, cid=CID, **t):
    d = {'run_id': 'r', 'cycle_id': cid, 'candle_ancora_utc': ini,
         'timing_etapas_s': dict(coleta_s=coleta, **t)}
    return d


def test_prazo_llm_e_min_de_entry_menos_12_e_anchor_mais_119():
    assert rp.prazo_llm_abs(A, A + 120) == A + 108          # E-12
    assert rp.prazo_llm_abs(A, A + 300) == A + 119          # teto 2 rolls


def test_coleta_contra_prazo_e_pct():
    d = rp.analisa_duracao([_rec(30.0, A + 40.0)])
    (dur, prazo), = d['coleta']
    assert dur == 30.0 and abs(prazo - 68.0) < 1e-9


def test_dedupe_por_ciclo_e_coleta_zero_fica_fora():
    linhas = [_rec(30.0, A + 40.0), _rec(30.0, A + 40.0),
              _rec(0.0, A + 40.0, cid='frxAUDCAD:%d:%d' % (A + 60, A + 180))]
    assert len(rp.analisa_duracao(linhas)['coleta']) == 1


def test_ciclo_total_usa_ts_epoch_como_fim():
    l = _rec(30.0, A + 40.0, ciclo_total_s=50.0)
    l['ts_epoch'] = A + 90
    (dur, prazo), = rp.analisa_duracao([l])['total']
    assert dur == 50.0 and abs(prazo - 68.0) < 1e-9   # (A+108)-(A+90-50)


def test_alerta_acima_de_80_por_cento_e_sem_alerta_abaixo():
    # prazo 68 s: coleta 60 s = 88% => alerta; 30 s = 44% => sem alerta
    alto = rp.analisa([_rec(60.0, A + 40.0)])
    txt = rp.renderiza(alto, ['x'], 0)
    assert 'ALERTA: p95 acima de 80%' in txt and 'ODT_TIMEOUT_AGENTE' in txt
    baixo = rp.renderiza(rp.analisa([_rec(30.0, A + 40.0)]), ['x'], 0)
    assert 'Sem alerta' in baixo and 'ALERTA' not in baixo


def test_sem_dados_e_nd_e_sem_alerta_inventado():
    txt = rp.renderiza(rp.analisa([{'run_id': 'r'}]), ['x'], 0)
    assert 'n/d' in txt and 'ALERTA' not in txt
    # cycle_id mal formado nao quebra nem vira amostra
    assert rp.analisa_duracao([_rec(30.0, 1.0, cid='abc')])['coleta'] == []


def test_rodape_cita_arquivo_e_linha_das_constantes():
    txt = rp.renderiza(rp.analisa([_rec(30.0, A + 40.0)]), ['x'], 0)
    for ref in (':2286-2300', ':2265', ':2134', ':157', ':158', ':11992-11995',
                'aceite_1_live_demo.py', 'e2843b59'):
        assert ref in txt
    assert '\u2014' not in txt


def test_constantes_batem_com_o_runner_atual_do_repo():
    """Guarda de deriva: os valores copiados do e2843b59 existem no runner."""
    src = (ROOT / 'scripts' / 'aceite_1_live_demo.py').read_text(
        encoding='utf-8')
    assert 'TOLERA_1_CANDLE_PRAZO_LLM_S = %d' % rp.PRAZO_LLM_TOLERA_S in src
    assert 'CANDLE_PERIODO_S = %d' % rp.CANDLE_PERIODO_S in src
    assert 'CANDLE_ROLL_MARGEM_S = %.1f' % rp.CANDLE_ROLL_MARGEM_S in src
