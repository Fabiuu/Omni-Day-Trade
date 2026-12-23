# Bug 20: evidencia DRY reprocessada inteira a cada install.
# O payload sobrescrevia evidence/ e a copia arquivada nunca voltava:
# mesmo commit reinstalado rodava o ensaio completo de novo. Correcao:
# instalador nao sobrescreve evidence/ existente e o bootstrap
# restaura copia arquivada valida do mesmo commit/equivalente.
# Sem rede, sem segredo, sem ordem.
import hashlib
import json
import pathlib

from engine.ops import migracao_update as mig

RAIZ = pathlib.Path(__file__).resolve().parents[1]
COMMIT = '9' * 40
OUTRO = 'a' * 40


def _evidencia(ev_dir, commit=COMMIT, zip_bytes=b'zip-fixture'):
    ev_dir.mkdir(parents=True, exist_ok=True)
    (ev_dir / 'ensaio1-evidencia.zip').write_bytes(zip_bytes)
    man = {'schema': 'ensaio1-dry-evidence/v1', 'status': 'dry_ok',
           'checker_rc': 0, 'code_hash': commit, 'trial_id': 'trial-1',
           'symbol': 'frxEURUSD', 'zip_name': 'ensaio1-evidencia.zip',
           'zip_sha256': hashlib.sha256(zip_bytes).hexdigest()}
    (ev_dir / 'dry-evidence.json').write_text(json.dumps(man))
    return ev_dir / 'dry-evidence.json'


def _placeholder(ev_dir):
    ev_dir.mkdir(parents=True, exist_ok=True)
    (ev_dir / 'dry-evidence.json').write_text(json.dumps(
        {'code_hash': 'b' * 40, 'status': 'dry_ok'}))
    return ev_dir / 'dry-evidence.json'


def test_restaura_arquivada_do_mesmo_commit(tmp_path):
    work = tmp_path / 'work'
    _evidencia(work / 'arquivo-migracao' / 'evidencia-copia1')
    ev = _placeholder(tmp_path / 'evidence')
    assert mig.evidencia_precisa_migracao(ev, COMMIT)
    assert mig.restaurar_evidencia_arquivada(ev, work, COMMIT) is True
    assert mig.evidencia_precisa_migracao(ev, COMMIT) == []
    # idempotente: segunda chamada nao toca nem falha
    antes = ev.read_bytes()
    assert mig.restaurar_evidencia_arquivada(ev, work, COMMIT) is True
    assert ev.read_bytes() == antes
    # arquivo preservado (nada apagado)
    assert (work / 'arquivo-migracao' / 'evidencia-copia1'
            / 'dry-evidence.json').exists()


def test_restaura_equivalente_versionado(tmp_path):
    work = tmp_path / 'work'
    _evidencia(work / 'arquivo-migracao' / 'evidencia-abc123',
               commit=OUTRO)
    ev = _placeholder(tmp_path / 'evidence')
    assert mig.restaurar_evidencia_arquivada(
        ev, work, COMMIT, commit_equivalente=OUTRO) is True
    assert mig.evidencia_precisa_migracao(
        ev, COMMIT, commit_equivalente=OUTRO) == []


def test_nao_restaura_outro_commit_nem_adulterada(tmp_path):
    work = tmp_path / 'work'
    _evidencia(work / 'arquivo-migracao' / 'evidencia-abc123',
               commit=OUTRO)
    ev = _placeholder(tmp_path / 'evidence')
    antes = ev.read_bytes()
    assert mig.restaurar_evidencia_arquivada(ev, work, COMMIT) is False
    assert ev.read_bytes() == antes
    # zip adulterado na copia arquivada: fail-closed
    arq = work / 'arquivo-migracao' / 'evidencia-def456'
    _evidencia(arq, commit=COMMIT)
    (arq / 'ensaio1-evidencia.zip').write_bytes(b'adulterado')
    assert mig.restaurar_evidencia_arquivada(ev, work, COMMIT) is False
    assert ev.read_bytes() == antes


def test_sem_arquivo_nao_restaura(tmp_path):
    ev = _placeholder(tmp_path / 'evidence')
    assert mig.restaurar_evidencia_arquivada(
        ev, tmp_path / 'work', COMMIT) is False


def test_instalador_nao_sobrescreve_evidence():
    iss = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(
        encoding='utf-8')
    assert 'Excludes: "evidence\\*"' in iss
    assert 'Source: "payload\\evidence\\*"' in iss
    assert 'onlyifdoesntexist' in iss


def test_prechecagem_aceita_sem_sinal_com_votos(tmp_path):
    ev = _evidencia(tmp_path / 'evidence')
    man = json.loads(ev.read_text())
    man.update(status='dry_no_signal_ok', checker_rc=2,
               trial_status='no_signal_documented', votos_gravados=11)
    ev.write_text(json.dumps(man))
    assert mig.evidencia_precisa_migracao(ev, COMMIT) == []
    man['votos_gravados'] = 0
    ev.write_text(json.dumps(man))
    assert 'dry_ok_falso' in mig.evidencia_precisa_migracao(ev, COMMIT)
