"""v22x37z (proposta B, so preparada): o checker do DRY aceita o dispatch do
FALLBACK_FORCADO cego (sem par aprovado, EURUSD no ultimo candle, sem votos
proprios) SOMENTE com as tres provas juntas; qualquer falta segue falhando."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_ensaio1_checker import (_fixture_subida, CYCLE_ID, PIN)  # noqa
from scripts.check_ensaio1_live_demo import verifica_post  # noqa

OUTRO = 'R_100:999999:1000899'   # votos de OUTRO cycle_id (como o AUDCAD)


def _dry(tmp_path, **kw):
    return _fixture_subida(tmp_path, dry=True, n_ordens=0,
                           intent_state='resolved_no_buy', espelho=False,
                           votes_cycle_id=kw.pop('votes_cycle_id', OUTRO),
                           **kw)


def _cego(work, *, origem='sem_par_aprovado_ultimo_candle',
          quorum_forcado='sim', votes_vazio=True, fallback_cycle=CYCLE_ID,
          com_linha_fallback=True):
    p = work / 'cycle-log.jsonl'
    linhas = [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()]
    sinal = linhas[0]
    if quorum_forcado is not None:
        sinal['quorum_forcado'] = quorum_forcado
    sinal['votes'] = {} if votes_vazio else {'x': 1}
    sinal['quorum'] = 0
    if com_linha_fallback:
        linhas.insert(0, dict(approved=True, gate_reason='FALLBACK_FORCADO',
                              fallback_origem=origem, cycle_id=fallback_cycle,
                              symbol='R_100', direction='CALL'))
    p.write_text('\n'.join(json.dumps(l) for l in linhas) + '\n',
                 encoding='utf-8')


def test_ramo_cego_com_as_tres_provas_dry_ok(tmp_path):
    work, db, out = _dry(tmp_path)
    _cego(work)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'dry_ok' and motivos == []


def test_sem_nenhuma_prova_segue_cycle_id_sem_votos(tmp_path):
    work, db, out = _dry(tmp_path)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'cycle_id_sem_votos' in motivos


def test_falta_fallback_origem_reprova(tmp_path):
    work, db, out = _dry(tmp_path)
    _cego(work, origem='voto_borda')
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'cycle_id_sem_votos' in motivos


def test_falta_linha_do_fallback_reprova(tmp_path):
    work, db, out = _dry(tmp_path)
    _cego(work, com_linha_fallback=False)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'cycle_id_sem_votos' in motivos


def test_fallback_de_outro_cycle_id_reprova(tmp_path):
    work, db, out = _dry(tmp_path)
    _cego(work, fallback_cycle=OUTRO)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'cycle_id_sem_votos' in motivos


def test_falta_quorum_forcado_reprova(tmp_path):
    work, db, out = _dry(tmp_path)
    _cego(work, quorum_forcado=None)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'cycle_id_sem_votos' in motivos


def test_quorum_forcado_com_votes_nao_vazio_reprova(tmp_path):
    work, db, out = _dry(tmp_path)
    _cego(work, votes_vazio=False)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'cycle_id_sem_votos' in motivos


def test_com_votos_do_mesmo_cycle_id_nao_pula_a_verificacao(tmp_path):
    # Marcas de fallback cego + votos DO PROPRIO cycle_id: o atalho nao se
    # aplica e a verificacao estrita roda (papel faltando reprova).
    work, db, out = _dry(tmp_path, votes_cycle_id=CYCLE_ID,
                         papeis=['analyst_technical'])
    _cego(work)
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed' and 'papeis_faltando' in motivos


def test_votes_ilegivel_nao_aceita_o_ramo_cego(tmp_path):
    work, db, out = _dry(tmp_path)
    _cego(work)
    for f in work.glob('votes-*.jsonl'):
        f.write_text('{nao e json\n', encoding='utf-8')
    status, motivos = verifica_post(work, db, out, pin=PIN, dry=True)
    assert status == 'failed'


def test_fora_do_dry_o_atalho_nao_existe(tmp_path):
    # Ensaio com ordem (nao dry): mesmo com as tres provas, exige votos.
    work, db, out = _fixture_subida(tmp_path, votes_cycle_id=OUTRO)
    _cego(work)
    status, motivos = verifica_post(work, db, out, pin=PIN)
    assert status == 'failed' and 'cycle_id_sem_votos' in motivos
