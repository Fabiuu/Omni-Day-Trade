"""Issue #274: cruzamento read-only divergencia do trial x producao.

O controlador do ensaio chama scripts/cruza_divergencia_producao.py no
desfecho manual_review_reconnect_diverged: contratos abertos no broker
100% casados com a omni.db da producao => rc 0 'esperado_sem_fix'
(relanca o trial na hora); qualquer um sem casamento => rc 3
'halt_real'. Falhas de sonda/banco = fail-closed. Sem segredo em log.
"""
import json
import sqlite3
from pathlib import Path

import scripts.cruza_divergencia_producao as cruza

PS1 = (Path(__file__).resolve().parents[1]
       / 'ops' / 'host' / 'controlador-ensaio1-live-demo.ps1')


def _env(tmp_path, **kw):
    env = {'ODT_CRUZA_SERVICE': 'svc', 'ODT_CRUZA_USERNAME': 'usr',
           'ODT_CRUZA_PIN': 'p', 'ODT_CRUZA_DB_PRODUCAO': str(tmp_path / 'p.db')}
    env.update(kw)
    return env


def _db(tmp_path, ids=(23269839619,)):
    p = tmp_path / 'p.db'
    conn = sqlite3.connect(p)
    conn.execute("CREATE TABLE order_intents (idempotency_key TEXT,"
                 " scope TEXT, created_ms INTEGER, state TEXT,"
                 " contract_id INTEGER, settle_status TEXT)")
    for i, cid in enumerate(ids):
        conn.execute("INSERT INTO order_intents VALUES (?,?,?,?,?,?)",
                     ('k%d' % i, 'sc', 1, 'settled', cid, 'won'))
    conn.commit()
    conn.close()
    return p


def _snapshot(tmp_path, ids):
    p = tmp_path / 'snap.json'
    p.write_text(json.dumps(
        {'contracts': [{'contract_id': i} for i in ids]}),
        encoding='utf-8')
    return str(p)


class _SessaoFake:
    """DemoReadOnlySession fake: portfolio fixo, sem rede."""
    ultimo_token_provider = None

    def __init__(self, *, token_provider, account_pin,
                 expected_environment):
        _SessaoFake.ultimo_token_provider = token_provider
        assert expected_environment == 'demo'

    async def connect_and_verify(self):
        return None

    async def _portfolio_message(self):
        return json.dumps({'portfolio': {'contracts': [
            {'contract_id': c} for c in _SessaoFake.contratos]}}), 1

    async def close(self):
        return None


def _keyring_ok(service, username):
    assert service == 'svc' and username == 'usr'
    return 'SECRETO-NAO-LOGAR'


def test_casado_total_rc0_esperado_sem_fix(tmp_path):
    _db(tmp_path, ids=(111, 222))
    _SessaoFake.contratos = [111, 222]
    linhas = []
    rc = cruza.main(_env(tmp_path), session_cls=_SessaoFake,
                    keyring_get=_keyring_ok, out=linhas.append)
    assert rc == 0
    r = json.loads(linhas[-1])
    assert r['resultado'] == 'esperado_sem_fix'
    assert r['detalhe'] == 'casado_total' and r['portfolio_n'] == 2
    assert r['casados'] == 2
    assert 'SECRETO-NAO-LOGAR' not in linhas[-1]


def test_contrato_sem_casamento_rc3_halt_real(tmp_path):
    _db(tmp_path, ids=(111,))
    _SessaoFake.contratos = [111, 999]
    linhas = []
    rc = cruza.main(_env(tmp_path), session_cls=_SessaoFake,
                    keyring_get=_keyring_ok, out=linhas.append)
    assert rc == 3
    r = json.loads(linhas[-1])
    assert r['resultado'] == 'halt_real'
    assert r['detalhe'] == 'contrato_sem_casamento'
    assert r['desconhecidos'] == [999]


def test_portfolio_vazio_rc0_detalhe_proprio(tmp_path):
    _db(tmp_path, ids=(111,))
    _SessaoFake.contratos = []
    linhas = []
    rc = cruza.main(_env(tmp_path), session_cls=_SessaoFake,
                    keyring_get=_keyring_ok, out=linhas.append)
    assert rc == 0
    r = json.loads(linhas[-1])
    assert r['resultado'] == 'esperado_sem_fix'
    assert r['detalhe'] == 'portfolio_vazio' and r['portfolio_n'] == 0


def test_sonda_falhou_rc1_fail_closed(tmp_path):
    _db(tmp_path)

    class _SessaoRuim(_SessaoFake):
        async def connect_and_verify(self):
            raise TimeoutError('sem rede')

    linhas = []
    rc = cruza.main(_env(tmp_path), session_cls=_SessaoRuim,
                    keyring_get=_keyring_ok, out=linhas.append)
    assert rc == 1
    r = json.loads(linhas[-1])
    assert r['resultado'] == 'halt_real' and r['detalhe'] == 'sonda_falhou'


def test_db_ilegivel_rc3_fail_closed(tmp_path):
    _SessaoFake.contratos = []
    linhas = []
    rc = cruza.main(_env(tmp_path, ODT_CRUZA_DB_PRODUCAO=str(
        tmp_path / 'nao-existe.db')), session_cls=_SessaoFake,
        keyring_get=_keyring_ok, out=linhas.append)
    assert rc == 3
    assert json.loads(linhas[-1])['detalhe'] == 'db_producao_ilegivel'


def test_entrada_invalida_rc2(tmp_path):
    linhas = []
    rc = cruza.main({'ODT_CRUZA_DB_PRODUCAO': ''}, out=linhas.append)
    assert rc == 2
    assert json.loads(linhas[-1])['detalhe'] == 'entrada_invalida'


def test_snapshot_offline_pula_rede(tmp_path):
    _db(tmp_path, ids=(111,))
    snap = _snapshot(tmp_path, [111])
    linhas = []
    rc = cruza.main(_env(tmp_path, ODT_CRUZA_PORTFOLIO_JSON=snap),
                    out=linhas.append)  # sem session_cls/keyring: prova
    assert rc == 0                                # de que nao tocou rede
    assert json.loads(linhas[-1])['detalhe'] == 'casado_total'


def test_portfolio_malformado_rc1_fail_closed(tmp_path):
    _db(tmp_path)

    class _SessaoEstranha(_SessaoFake):
        async def _portfolio_message(self):
            return json.dumps({'portfolio': {'contracts': [{'x': 1}]}}), 1

    linhas = []
    rc = cruza.main(_env(tmp_path), session_cls=_SessaoEstranha,
                    keyring_get=_keyring_ok, out=linhas.append)
    assert rc == 1
    assert json.loads(linhas[-1])['resultado'] == 'halt_real'


# --- Pinos estaticos do controlador (PS1) ---------------------------------

def test_ps1_param_producao_db_default_desligado():
    t = PS1.read_text(encoding='utf-8')
    assert "[string]$ProducaoDbPath=''" in t
    assert '[int]$MaxMinutesEstendido=105' in t


def test_ps1_end_hook_cruza_antes_do_halt():
    t = PS1.read_text(encoding='utf-8')
    i = t.index("$status -eq 'manual_review_reconnect_diverged' -and "
                "$ProducaoDbPath -ne ''")
    j = t.index('$script:Diag.manual_review=$true')
    assert i < j  # cruzamento SEMPRE antes do HALT real
    assert "$env:ODT_CRUZA_DB_PRODUCAO=$ProducaoDbPath" in t
    assert "'CRUZA_ESPERADO_SEM_FIX.json'" in t
    assert "action='cruza_divergencia'" in t
    # marcador so com rc 0 + resultado esperado_sem_fix
    k = t.index("$cruzaRc -eq 0 -and $null -ne $cruza -and "
                "$cruza.resultado -eq 'esperado_sem_fix'")
    assert i < k < j


def test_ps1_gate_exige_marcador_da_tentativa_que_morreu():
    t = PS1.read_text(encoding='utf-8')
    assert "action='gate_cruza_liberou'" in t
    assert '[int]$mj.attempt -eq $anterior' in t
    # o throw legado de status_anterior segue presente (demais desfechos)
    assert "throw ('GATE_RELAUNCH:status_anterior='+$status)" in t
    # audit-empty e --pre continuam DEPOIS do desbloqueio (fail-closed)
    i = t.index("action='gate_cruza_liberou'")
    j = t.index("--audit-empty --db-path $trialDb")
    k = t.index('--pre --service $env:ODT_CFG_SERVICE')
    assert i < j < k


def test_ps1_extensao_105_so_com_slot_perdido():
    t = PS1.read_text(encoding='utf-8')
    i = t.index('$cfg.MaxMinutes=$MaxMinutesEstendido')
    assert '[math]::Floor([double](Get-Date -UFormat %s)/900) -gt ' \
           '$script:SlotDaTentativa' in t
    assert "action='janela_estendida_105'" in t
    # slot da tentativa registrado no Running-Hook
    r = t.index('function Running-Hook($Ctx){')
    s = t.index('$script:SlotDaTentativa=')
    assert r < s < i
    # extensao acontece no fim da tentativa, DEPOIS do marcador gravado
    m = t.index("Set-Content -Encoding UTF8 (Join-Path (Join-Path $Ctx.TrialDir 'work') 'CRUZA_ESPERADO_SEM_FIX.json')")
    assert m < i
    # nunca encolhe a janela: so estende se for MAIOR
    assert '$cfg.MaxMinutes -lt $MaxMinutesEstendido' in t


def test_ps1_cruza_path_no_padrao_do_checker():
    t = PS1.read_text(encoding='utf-8')
    assert ("$script:CruzaPath=Join-Path $RepoDir "
            "'scripts\\cruza_divergencia_producao.py'") in t
