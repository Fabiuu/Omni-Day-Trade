"""e2e do launcher continuo DEMO (v22x5/9d, Driver 04:37 + 04:56):
alinhamento M15 real (spawn dentro da janela pre-borda, borda terminal
nunca respawnada), allowlist de rc do watchdog (2/3/5/desconhecido/
intent incerto = HALT_SISTEMA; rc 4 = stop limpo; 1/6/>=128 relanca com
taxa), gate de evidencia + audit de intents A CADA EPISODIO, vinculo do
runner por git OU por MANIFEST.sha256 de archive, logs duraveis
redigidos por episodio, bootstrap CLI real (-I -B)."""
import hashlib
import json
import os
import pathlib
import subprocess
import sys

import pytest

from engine.ops.demo_guard import RealModeBlocked
from scripts.launcher_demo_continuo import (ConfigContinuo, argv_runner,
                                            loop_continuo,
                                            sentinela_presente,
                                            _confere_manifesto,
                                            _spawn_default)

PIN = 'VRTC123456'  # forma valida de loginid demo (NUNCA conta real)
COMMIT_RUNNER = 'a' * 40
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _cfg(tmp_path, **kw):
    base = dict(runner_root=str(tmp_path), runner_commit=COMMIT_RUNNER,
                work_root=str(tmp_path / 'work'),
                db_path=str(tmp_path / 'db.sqlite'),
                evidence_path=str(tmp_path / 'ev.json'), pin=PIN)
    base.update(kw)
    (tmp_path / 'work').mkdir(exist_ok=True)
    return ConfigContinuo(**base)


class SpawnFalso:
    """Runner simulado por borda: registra (borda, agora_do_spawn);
    devolve os rc programados em sequencia (default 0)."""

    def __init__(self, relogio, rcs=None):
        self.relogio = relogio
        self.rcs = list(rcs or [])
        self.chamadas = []

    def __call__(self, cfg, borda):
        self.chamadas.append((borda, self.relogio.t[0]))
        rc = self.rcs.pop(0) if self.rcs else 0
        return type('RC', (), {'returncode': rc})()


class Relogio:
    """Relogio mutavel: agora() le, dormir() avanca."""

    def __init__(self, t0):
        self.t = [t0]
        self.sleeps = []

    def agora(self):
        return self.t[0]

    def dormir(self, s):
        self.sleeps.append(s)
        self.t[0] += s


def _valida_ok(cfg):
    return 'dry_evidence_ok', []


def _loop(cfg, relogio, spawn, **kw):
    kw.setdefault('agora', relogio.agora)
    kw.setdefault('dormir', relogio.dormir)
    kw.setdefault('spawn', spawn)
    kw.setdefault('valida', _valida_ok)
    kw.setdefault('git_head', lambda _root: cfg.runner_commit)
    # Sem .git no tmp: o vinculo por manifesto e stubbado por padrao
    # (testado de verdade em test_vinculo_por_manifesto_*).
    kw.setdefault('manifesto', lambda _root, _commit: True)
    kw.setdefault('audit_limpo', lambda _db, **_k: True)

    class _StopSrvFalso:
        pid = 1

        def terminate(self):
            pass

    kw.setdefault('stop_server', lambda _cfg: (_StopSrvFalso(), None))
    kw.setdefault('status_final', lambda _cfg, run_id=None: 'settled')
    kw.setdefault('prova_terminal', lambda _db, **_k: True)
    # Flake #55: o escritor de state.json roda numa thread daemon com o
    # relogio REAL; o primeiro tick podia cair DEPOIS do evento final do
    # cenario e registrar 'alerta_queda' por cima, derrubando asserts de
    # ultimo evento (ex.: test_sem_minuto_viavel_nao_spawna). Nos testes
    # o escritor e injetado como no-op deterministico; a cobertura real
    # dele fica nos testes test_state_json_*.
    kw.setdefault('state_writer', lambda _cfg: {'stop': False})
    return loop_continuo(cfg, **kw)


def _para_apos(n, spawn, work, arquivo='STOP_DONO'):
    def sentinela(_w):
        if len(spawn.chamadas) >= n:
            (work / arquivo).touch()
        return sentinela_presente(str(work))
    return sentinela


def test_dois_episodios_alinhados_m15_e_stop(tmp_path):
    # 2 episodios seguidos (rc 0): bordas multiplas de 900, crescentes,
    # spawn DENTRO da janela pre-borda; STOP_DONO para; estado duravel.
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    d, det = _loop(cfg, rel, spawn,
                   sentinela=_para_apos(2, spawn, work))
    assert (d, det) == ('stop', 'STOP_DONO')
    bordas = [b for b, _ in spawn.chamadas]
    assert len(bordas) == 2 and bordas[1] == bordas[0] + 900
    assert all(b % 900 == 0 for b in bordas)
    for borda, t_spawn in spawn.chamadas:
        assert borda - 900 <= t_spawn < borda  # alinhamento M15 real
    estado = json.loads(
        (work / 'launcher-continuo-estado.json').read_text())
    assert estado['ultimo_terminal'] == bordas[-1]


def test_borda_terminal_nunca_respawnada_apos_reinicio(tmp_path):
    # Reinicio no meio: estado duravel diz que a borda B ja teve
    # episodio terminal -> o novo arranque NUNCA respawna B; mira B+900.
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    s1 = SpawnFalso(rel)
    _loop(cfg, rel, s1, sentinela=_para_apos(1, s1, work))
    (work / 'STOP_DONO').unlink()  # so o dono remove; cenario novo
    b1 = s1.chamadas[0][0]
    # Reinicio DENTRO da janela que precede b1+900: o runner ainda mira
    # b1+900 (b1 terminal NUNCA respawnada, janela seguinte preservada).
    rel.t[0] = b1 + 450.0
    s2 = SpawnFalso(rel)
    d, _ = _loop(cfg, rel, s2, sentinela=_para_apos(1, s2, work))
    assert d == 'stop'
    assert [b for b, _ in s2.chamadas] == [b1 + 900]


def test_gate_de_evidencia_a_cada_episodio(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    chamadas = []

    def valida_contada(c):
        chamadas.append(1)
        return _valida_ok(c)

    _loop(cfg, rel, spawn, valida=valida_contada,
          sentinela=_para_apos(2, spawn, work))
    assert len(chamadas) == 2  # 1 por episodio, nao 1 por arranque


def test_rc_denylist_gera_halt_sistema_sem_relancar(tmp_path):
    # rc 2/3/5/desconhecido (99) = seguranca: PARA com HALT_SISTEMA
    # gravado (motivo JSON) e NENHUM relancamento.
    for rc in (2, 3, 5, 99):
        sub = tmp_path / ('rc%d' % rc)
        sub.mkdir()
        cfg = _cfg(sub)
        work = sub / 'work'
        rel = Relogio(1_000_000.0)
        spawn = SpawnFalso(rel, rcs=[rc])
        d, motivo = _loop(cfg, rel, spawn)
        assert d == 'halt' and motivo == 'rc_manual_review', rc
        assert len(spawn.chamadas) == 1
        halt = json.loads((work / 'HALT_SISTEMA').read_text())
        assert halt['motivo'] == 'rc_manual_review'
        assert ('rc=%s' % rc) in halt['detalhe']



def _cycle_log_com_motivo(work):
    (work / 'cycle-log.jsonl').write_text(
        json.dumps({'traceback': 'StreamStopped: candle_gap frxEURUSD'})
        + '\n', encoding='utf-8')

def test_crash_recuperavel_relanca_mesma_borda_dentro_da_janela(tmp_path):
    # rc 1 dentro da janela: relanca a MESMA borda (o runner dedup a
    # ordem pelo ledger); rc 0 depois: episodio terminal, borda avanca.
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1, 0])
    d, _ = _loop(cfg, rel, spawn, sentinela=_para_apos(2, spawn, work))
    assert d == 'stop'
    bordas = [b for b, _ in spawn.chamadas]
    assert bordas[0] == bordas[1]  # mesma borda, sem duplicar ordem


def test_taxa_de_quedas_esgotada_gera_halt(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    _cycle_log_com_motivo(work)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1] * 6)
    d, motivo = _loop(cfg, rel, spawn)
    assert (d, motivo) == ('halt', 'rate_limited')
    assert len(spawn.chamadas) == 6
    assert (work / 'HALT_SISTEMA').exists()
    from engine.application.forex_demo_relay import montar_status
    assert montar_status(work)['halt_details'] == dict(
        valor=6, limite=5, unidade='quedas_na_janela')


def test_launcher_grava_halt_antes_de_telemetria_que_lanca(tmp_path, monkeypatch):
    from engine.storage import halt_status
    from scripts import launcher_demo_continuo as launcher

    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    observed = []

    def falha(path, *_args):
        observed.append(json.loads(path.read_text())['motivo'])
        raise RuntimeError('measurement failed')

    monkeypatch.setattr(halt_status, 'write_halt_measurement', falha)
    monkeypatch.setattr(launcher, '_registra', lambda *_args: falha(work / 'HALT_SISTEMA'))
    assert launcher._halt(cfg, 'rate_limited', 'existing detail',
                          medicao={'valor': 6}) == ('halt', 'rate_limited')
    assert observed == ['rate_limited', 'rate_limited']
    assert 'medicao' not in json.loads((work / 'HALT_SISTEMA').read_text())


def test_intent_incerto_gera_halt_sem_spawn(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    d, motivo = _loop(cfg, rel, spawn,
                      audit_limpo=lambda _db, **_k: False)
    assert (d, motivo) == ('halt', 'intents_manual_review')
    assert spawn.chamadas == []
    assert (work / 'HALT_SISTEMA').exists()


def test_crash_sem_motivo_identificavel_gera_halt(tmp_path):
    # Ressalva do registro: rc de crash SO relanca com classe e
    # motivo no log duravel; cycle-log vazio/ausente = desconhecido =
    # HALT (fail-closed), sem relancamento.
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[1, 0])
    d, motivo = _loop(cfg, rel, spawn)
    assert (d, motivo) == ('halt', 'crash_sem_motivo')
    assert len(spawn.chamadas) == 1
    assert (work / 'HALT_SISTEMA').exists()


def test_rc4_stopped_by_owner_sai_limpo(tmp_path):
    cfg = _cfg(tmp_path)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel, rcs=[4])
    d, det = _loop(cfg, rel, spawn)
    assert (d, det) == ('stop', 'stopped_by_owner')
    assert not (tmp_path / 'work' / 'HALT_SISTEMA').exists()


def test_rc4_com_halt_sistema_rotulo_halt_sistema(tmp_path):
    # v22x16 (decisão registrada): o runner ve a sentinela HALT_SISTEMA
    # primeiro e sai rc 4 - o launcher rotula halt_sistema no
    # historico (stopped_by_owner confunde: nao foi parada do dono).
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    base = SpawnFalso(rel, rcs=[4])

    def spawn(c, borda):
        (work / 'HALT_SISTEMA').write_text('{"motivo":"watchdog"}',
                                           encoding='utf-8')
        return base(c, borda)
    d, det = _loop(cfg, rel, spawn)
    assert (d, det) == ('stop', 'halt_sistema')
    assert len(base.chamadas) == 1


def test_gate_reprovado_nada_roda_e_gera_halt(tmp_path):
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    d, motivo = _loop(
        cfg, rel, spawn, valida=lambda c: ('failed', ['dry_ok_falso']))
    assert (d, motivo) == ('halt', 'gate_evidencia')
    assert spawn.chamadas == []
    halt = json.loads((work / 'HALT_SISTEMA').read_text())
    assert halt['detalhe'] == ['dry_ok_falso']


def test_halt_sistema_preexistente_para_sem_spawn(tmp_path):
    cfg = _cfg(tmp_path)
    (tmp_path / 'work' / 'HALT_SISTEMA').write_text(
        '{"motivo":"watchdog"}', encoding='utf-8')
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    d, det = _loop(cfg, rel, spawn)
    assert (d, det) == ('stop', 'HALT_SISTEMA')
    assert spawn.chamadas == []


def test_real_recusado_por_construcao(tmp_path):
    cfg = _cfg(tmp_path, pin='!!!')
    rel = Relogio(1_000_000.0)
    with pytest.raises(RealModeBlocked):
        _loop(cfg, rel, SpawnFalso(rel))
    cfg2 = _cfg(tmp_path)
    argv = argv_runner(cfg2)
    proibidos = [a for a in argv if 'stake' in a.lower()
                 or a in ('--real', '--conta', '--environment')]
    assert proibidos == []
    assert '--perfil-demo-96' in argv
    # v22x36i (decisão registrada): continuo SEM --par-validado-dry fixo
    # (seletor completo; a flag segue no DRY do controlador ps1).
    assert '--par-validado-dry' not in argv
    assert cfg2.stake_usd == 1


def test_stake_diferente_de_1_reprovado(tmp_path):
    cfg = _cfg(tmp_path, stake_usd=2)
    with pytest.raises(ValueError):
        argv_runner(cfg)
    rel = Relogio(1_000_000.0)
    with pytest.raises(ValueError):
        _loop(cfg, rel, SpawnFalso(rel))


def test_runner_commit_invalido_reprovado(tmp_path):
    cfg = _cfg(tmp_path, runner_commit='curto')
    rel = Relogio(1_000_000.0)
    with pytest.raises(ValueError):
        _loop(cfg, rel, SpawnFalso(rel))


def test_runner_commit_divergente_do_checkout_reprova(tmp_path):
    (tmp_path / '.git').mkdir()  # forca o caminho git_head
    cfg = _cfg(tmp_path)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    valida_chamada = []
    d, _ = _loop(cfg, rel, spawn,
                 valida=lambda c: valida_chamada.append(1)
                 or _valida_ok(c),
                 git_head=lambda _root: 'b' * 40)
    assert d == 'runner_commit_diverge'
    assert spawn.chamadas == [] and valida_chamada == []


def test_evidencia_de_commit_divergente_do_runner_reprova(tmp_path):
    cfg = _cfg(tmp_path)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    recebidos = []

    def valida_amarrada(c):
        recebidos.append(c.runner_commit)
        if c.runner_commit == COMMIT_RUNNER:
            return 'failed', ['code_hash_divergente']
        return 'dry_evidence_ok', []

    d, motivo = _loop(cfg, rel, spawn, valida=valida_amarrada)
    assert (d, motivo) == ('halt', 'gate_evidencia')
    assert spawn.chamadas == []
    assert recebidos == [COMMIT_RUNNER]


def _arvore_com_manifesto(root, commit):
    (root / 'scripts').mkdir(parents=True, exist_ok=True)
    (root / 'scripts' / 'r.py').write_text('print(1)\n')
    (root / 'engine').mkdir(exist_ok=True)
    (root / 'engine' / 'x.py').write_text('X = 1\n')
    linhas = ['commit: ' + commit, 'zip: git archive puro']
    for rel in ('engine/x.py', 'scripts/r.py'):
        h = hashlib.sha256((root / rel).read_bytes()).hexdigest()
        linhas.append('%s  ./%s' % (h, rel))
    (root / 'MANIFEST.sha256').write_text('\n'.join(linhas) + '\n')
    (root / 'GITLEAKS-ARCHIVE.txt').write_text('[]')


def test_vinculo_por_manifesto_archive_sem_git(tmp_path):
    # Archive imutavel SEM .git (caso real do host): manifesto
    # integro prova o commit; arquivo alterado/ausente/extra = diverge.
    raiz = tmp_path / 'runner'
    _arvore_com_manifesto(raiz, COMMIT_RUNNER)
    assert _confere_manifesto(raiz, COMMIT_RUNNER) is True
    assert _confere_manifesto(raiz, 'b' * 40) is False  # commit diverge
    (raiz / 'engine' / 'x.py').write_text('X = 2\n')  # adulterado
    assert _confere_manifesto(raiz, COMMIT_RUNNER) is False
    _arvore_com_manifesto(raiz, COMMIT_RUNNER)
    (raiz / 'intruso.py').write_text('pass\n')  # arquivo estranho
    assert _confere_manifesto(raiz, COMMIT_RUNNER) is False
    (raiz / 'intruso.py').unlink()
    (raiz / 'MANIFEST.sha256').unlink()  # sem manifesto = sem prova
    assert _confere_manifesto(raiz, COMMIT_RUNNER) is False


def test_loop_aceita_runner_root_archive_sem_git(tmp_path):
    # O loop inteiro com runner_root de archive (sem .git): o vinculo
    # pelo manifesto libera; sem manifesto, runner_commit_diverge.
    raiz = tmp_path / 'runner'
    _arvore_com_manifesto(raiz, COMMIT_RUNNER)
    cfg = _cfg(tmp_path, runner_root=str(raiz))
    work = tmp_path / 'work'
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    d, _ = _loop(cfg, rel, spawn, sentinela=_para_apos(1, spawn, work),
                 manifesto=None,  # manifesto REAL (archive sem .git)
                 git_head=lambda _r: (_ for _ in ()).throw(
                     AssertionError('nao pode chamar git')))
    assert d == 'stop' and len(spawn.chamadas) == 1
    (raiz / 'MANIFEST.sha256').unlink()
    rel2 = Relogio(1_000_000.0)
    spawn2 = SpawnFalso(rel2)
    d2, _ = _loop(cfg, rel2, spawn2, manifesto=None)
    assert d2 == 'runner_commit_diverge' and spawn2.chamadas == []


def test_logs_duraveis_redigidos_por_episodio(tmp_path, monkeypatch):
    # Driver 05:13 (A): stdout/stderr DIRETO em arquivo append (duravel
    # DURANTE o episodio) + redacao POSTERIOR em disco (pin e segredos
    # de env nunca ficam em texto claro ao fim).
    monkeypatch.setenv('ODT_TEST_TOKEN_FAKE', 'segredo-super-secreto')
    cfg = _cfg(tmp_path)

    def run_falso(argv, **kw):
        kw['stdout'].write(
            ('comprou na conta %s com segredo-super-secreto\n'
             % PIN).encode())
        kw['stdout'].flush()
        kw['stderr'].write(b'aviso\n')
        kw['stderr'].flush()
        return subprocess.CompletedProcess(args=argv, returncode=0)

    proc = _spawn_default(cfg, 900000, run=run_falso)
    assert proc.returncode == 0
    ep = tmp_path / 'work' / 'episodios' / 'ep-900000-a1.stdout.txt'
    conteudo = ep.read_text()
    assert PIN not in conteudo and 'segredo-super-secreto' not in conteudo
    assert '<pin>' in conteudo and '<redigido>' in conteudo
    assert (tmp_path / 'work' / 'episodios'
            / 'ep-900000-a1.stderr.txt').read_text() == 'aviso\n'


def test_log_duravel_DURANTE_o_episodio(tmp_path):
    # Driver 05:13 (A) + 9d3 (A-extra): o filho imprime SEM flush
    # explicito; so o -u do Python filho torna a linha visivel no
    # arquivo ANTES do filho terminar (o -I ignora PYTHONUNBUFFERED). com o episodio AINDA rodando (runner lento de
    # mentira), o arquivo de stdout JA tem o que o runner imprimiu -
    # sobrevive a queda do launcher. Ao fim, redacao em disco.
    import threading
    import time
    runner_dir = tmp_path / 'scripts'
    runner_dir.mkdir()
    (runner_dir / 'aceite_1_live_demo.py').write_text(
        'import sys, time\n'
        "print('ep_iniciado')\n"
        'time.sleep(2.0)\n'
        "i = sys.argv.index('--pin')\n"
        "print('pin=' + sys.argv[i + 1], flush=True)\n",
        encoding='utf-8')
    cfg = _cfg(tmp_path, runner_root=str(tmp_path))
    caixa = {}

    def alvo():
        caixa['proc'] = _spawn_default(cfg, 900002)

    th = threading.Thread(target=alvo)
    th.start()
    ep = tmp_path / 'work' / 'episodios' / 'ep-900002-a1.stdout.txt'
    # Durante: o arquivo ja existe e tem a primeira linha.
    limite = time.time() + 10
    while time.time() < limite:
        if ep.exists() and 'ep_iniciado' in ep.read_text(
                errors='replace'):
            break
        time.sleep(0.1)
    else:
        raise AssertionError('stdout nao duravel DURANTE o episodio')
    assert 'pin=' not in ep.read_text(errors='replace')
    th.join(timeout=30)
    assert caixa['proc'].returncode == 0
    final = ep.read_text()
    assert PIN not in final and '<pin>' in final


def test_spawn_com_excecao_grava_classe_e_traceback(tmp_path):
    cfg = _cfg(tmp_path)

    def run_quebra(argv, **kw):
        raise OSError('falha de fork')

    proc = _spawn_default(cfg, 900001, run=run_quebra)
    assert proc.returncode is None
    err = (tmp_path / 'work' / 'episodios'
           / 'ep-900001-a1.stderr.txt').read_text()
    assert 'spawn_excecao: OSError' in err and 'Traceback' in err


def test_cli_help_real_em_subprocesso_isolado():
    # Driver 04:56 ponto 5: entrada direta -I -B (isolada) precisa
    # achar engine/ sem depender de pytest.
    r = subprocess.run(
        [sys.executable, '-I', '-B',
         os.path.join(RAIZ, 'scripts', 'launcher_demo_continuo.py'),
         '--help'],
        capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and 'runner-root' in r.stdout


def test_cli_arranque_real_recusa_por_gate(tmp_path):
    # CLI real, bootstrap real: evidencia ausente = gate reprovado,
    # HALT_SISTEMA gravado, NENHUM runner lancado. Driver 05:13 (D):
    # INDEPENDENTE de .git - vinculo por MANIFEST.sha256 em runner-root
    # fake; o gate recusa porque o checker do RUNNER-ROOT nao existe la.
    # 9d3 ponto 1: o stop-server REAL sobe a partir do engine/ do
    # archive (copiado de verdade) e e encerrado no finally.
    import shutil
    import socket
    work = tmp_path / 'work'
    work.mkdir()
    root = tmp_path / 'runner'
    root.mkdir()
    (root / 'LEIAME.txt').write_text('archive de teste\n', encoding='utf-8')
    shutil.copytree(os.path.join(RAIZ, 'engine'), str(root / 'engine'))
    import hashlib as _h
    linhas = ['commit: %s' % COMMIT_RUNNER, 'zip: teste']
    for arq in sorted(root.rglob('*')):
        if arq.is_file() and '__pycache__' not in arq.parts:
            h = _h.sha256(arq.read_bytes()).hexdigest()
            linhas.append('%s  ./%s' % (
                h, arq.relative_to(root).as_posix()))
    (root / 'MANIFEST.sha256').write_text('\n'.join(linhas) + '\n',
                                         encoding='utf-8')
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    porta = s.getsockname()[1]
    s.close()
    r = subprocess.run(
        [sys.executable, '-I', '-B',
         os.path.join(RAIZ, 'scripts', 'launcher_demo_continuo.py'),
         '--runner-root', str(root), '--runner-commit', COMMIT_RUNNER,
         '--work-root', str(work), '--db-path', str(tmp_path / 'db.sqlite'),
         '--evidence', str(tmp_path / 'ausente.json'),
         '--stop-port', str(porta),
         '--pin', PIN],
        capture_output=True, text=True, timeout=120)
    assert 'gate_evidencia' in (r.stdout + r.stderr)
    halt = json.loads((work / 'HALT_SISTEMA').read_text())
    assert halt['motivo'] == 'gate_evidencia'
    assert halt['detalhe'] == ['checker_ausente_no_runner_root']


def test_valida_default_checker_ausente_no_runner_root(tmp_path):
    # Driver 05:13 (B): sem scripts/check_ensaio1_live_demo.py no
    # runner-root o gate NAO valida contra o pacote do launcher.
    from scripts.launcher_demo_continuo import _valida_default
    cfg = _cfg(tmp_path, runner_root=str(tmp_path))
    status, motivos = _valida_default(cfg)
    assert status == 'checker_ausente'
    assert motivos == ['checker_ausente_no_runner_root']


def test_valida_default_usa_checker_do_runner_root(tmp_path):
    # Driver 05:13 (B): com o checker real da arvore (RAIZ como
    # runner-root), evidencia ausente = recusa 'evidencia_ausente' do
    # checker do runner-root (subprocesso isolado).
    from scripts.launcher_demo_continuo import _valida_default
    cfg = _cfg(tmp_path, runner_root=RAIZ,
               evidence_path=str(tmp_path / 'ausente.json'))
    status, motivos = _valida_default(cfg)
    assert status != 'dry_evidence_ok'
    assert 'evidencia_ausente' in motivos


def _db_com_intents(tmp_path, estados):
    import sqlite3
    db = tmp_path / 'db.sqlite'
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE order_intents (idempotency_key TEXT PRIMARY KEY, "
              "scope TEXT, decision_id INTEGER, proposal_id TEXT, "
              "ask_price REAL, created_ms INTEGER, state TEXT, "
              "contract_id INTEGER, order_id INTEGER, settle_profit TEXT, "
              "settle_status TEXT, settle_epoch INTEGER, settle_digest TEXT)")
    for i, est in enumerate(estados):
        c.execute("INSERT INTO order_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  ('k%d' % i, 's', 1, 'p', 1.0, 1, est, None, None, None,
                   None, None, None))
    c.commit()
    c.close()
    return db


def test_audit_allowlist_so_estados_terminais_liberam(tmp_path):
    # Driver 05:31 (9d3 ponto 3): audit por ALLOWLIST - so estados
    # terminais conhecidos liberam; qualquer outro (inclusive
    # 'uncertain' e estados futuros desconhecidos) = NAO limpo.
    # issue 70 fatia 2b (criterio do dono): 'unknown'/'uncertain' sao
    # os marcadores do bloqueio POR PAR - o audit os trata como limpos
    # e o launcher exclui o par do universo (nao derruba o sistema).
    # 'intent' em aberto, 'bought_unrecorded' e estados desconhecidos
    # SEGUEM sujando (HALT).
    from scripts.launcher_demo_continuo import _audit_episodio_limpo
    for est in ('intent', 'bought_unrecorded', 'bought',
                'estado_futuro_qualquer'):
        db = _db_com_intents(tmp_path, ['settled', est])
        assert _audit_episodio_limpo(str(db)) is False, est
        db.unlink()
    for est in ('unknown', 'uncertain'):
        db = _db_com_intents(tmp_path, ['settled', est])
        assert _audit_episodio_limpo(str(db)) is True, est
        db.unlink()
    db = _db_com_intents(tmp_path, ['settled', 'resolved_no_buy',
                                    'no_signal'])
    assert _audit_episodio_limpo(str(db)) is True
    # DB ausente: boot (exige_db=False) = limpo; prova terminal
    # (exige_db=True) = NAO limpo (Driver: sem tabela = HALT).
    ausente = str(tmp_path / 'sem.sqlite')
    assert _audit_episodio_limpo(ausente) is True
    assert _audit_episodio_limpo(ausente, exige_db=True) is False
    assert _audit_episodio_limpo(str(db), exige_db=True) is False  # sem orders
    corrupt = tmp_path / 'corrupt.sqlite'
    corrupt.write_bytes(b'nao-e-sqlite')
    assert _audit_episodio_limpo(str(corrupt)) is False  # fail-closed


def test_audit_ordens_fora_de_estado_terminal_bloqueiam(tmp_path):
    # 9d3 ponto 3: orders 'open' (ou qualquer status fora de
    # won/lost/sold) = episodio NAO limpo.
    import sqlite3
    from scripts.launcher_demo_continuo import _audit_episodio_limpo
    db = _db_com_intents(tmp_path, ['settled'])
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY AUTOINCREMENT,"
              " decision_id INTEGER NOT NULL, contract_id INTEGER,"
              " buy_price REAL NOT NULL, epoch_open INTEGER NOT NULL,"
              " duration_s INTEGER NOT NULL,"
              " status TEXT NOT NULL DEFAULT 'open')")
    c.execute("INSERT INTO orders (decision_id, contract_id, buy_price,"
              " epoch_open, duration_s, status)"
              " VALUES (1, 7, 1.0, 1, 60, 'won')")
    c.commit()
    c.close()
    assert _audit_episodio_limpo(str(db), exige_db=True) is True
    c = sqlite3.connect(str(db))
    c.execute("UPDATE orders SET status = 'open' WHERE id = 1")
    c.commit()
    c.close()
    assert _audit_episodio_limpo(str(db), exige_db=True) is False


def test_rc_limpo_sem_prova_no_db_gera_halt(tmp_path):
    # Driver 05:13 (C): rc 0/8 NAO avanca a borda sem prova real - um
    # intent ATIVO gravado DURANTE o episodio (DB limpo na largada)
    # derruba em terminal_sem_prova.
    import sqlite3
    from scripts.launcher_demo_continuo import _audit_episodio_limpo
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    db = _db_com_intents(tmp_path, [])
    cfg = _cfg(tmp_path, db_path=str(db))
    rel = Relogio(1_000_000.0)

    def spawn_sujo(cfg_, borda):
        c = sqlite3.connect(str(db))
        c.execute("INSERT INTO order_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  ('sujo', 's', 1, 'p', 1.0, 1, 'bought', None, None, None,
                   None, None, None))
        c.commit()
        c.close()
        return type('RC', (), {'returncode': 0})()

    d, motivo = _loop(cfg, rel, spawn_sujo,
                      audit_limpo=_audit_episodio_limpo)
    assert (d, motivo) == ('halt', 'terminal_sem_prova')
    assert (work / 'HALT_SISTEMA').exists()
    # borda NAO avancou: nenhum terminal foi gravado
    assert not (work / 'launcher-continuo-estado.json').exists()


def test_rc_limpo_sem_db_gera_halt(tmp_path):
    # Driver 05:31 (9d3 ponto 3): rc 0 com DB AUSENTE = sem prova
    # terminal = HALT; a borda NAO avanca.
    from scripts.launcher_demo_continuo import _audit_episodio_limpo
    work = tmp_path / 'work'
    cfg = _cfg(tmp_path, db_path=str(tmp_path / 'ausente.sqlite'))
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    d, motivo = _loop(cfg, rel, spawn,
                      audit_limpo=_audit_episodio_limpo)
    assert (d, motivo) == ('halt', 'terminal_sem_prova')
    assert (work / 'HALT_SISTEMA').exists()
    assert not (work / 'launcher-continuo-estado.json').exists()


def test_stop_server_indisponivel_gera_halt_sem_spawn(tmp_path):
    # decisão registrada: sem PARAR TUDO funcional NAO sobe - porta
    # ocupada ou sem bind = HALT antes de qualquer episodio.
    cfg = _cfg(tmp_path)
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    d, motivo = _loop(cfg, rel, spawn,
                      stop_server=lambda _c: (None, 'porta_ocupada'))
    assert (d, motivo) == ('halt', 'stop_server_indisponivel')
    assert spawn.chamadas == []
    assert (tmp_path / 'work' / 'HALT_SISTEMA').exists()


class SpawnComStatus:
    """9d4: spawn que escreve o arquivo EXATO do episodio com a linha
    de status final (como o _emit do runner) e devolve o rc."""

    def __init__(self, work, status, rc=0):
        self.work = work
        self.status = status
        self.rc = rc
        self.chamadas = []

    def __call__(self, cfg, borda):
        self.chamadas.append(borda)
        ep = pathlib.Path(self.work) / 'episodios'
        ep.mkdir(parents=True, exist_ok=True)
        base = 'ep-%d-a1' % borda
        (ep / (base + '.stdout.txt')).write_text(
            json.dumps({'status': self.status, 'orders_sent': 0}) + '\n',
            encoding='utf-8')
        return type('RC', (), {'returncode': self.rc,
                               'odt_run_id': base + '-l1'})()


def _db_com_orders(tmp_path, orders=(), intents_ms=(), outbox=None):
    """orders: (epoch_open, status); intents_ms: (created_ms, state,
    contract_id); outbox: None = sem tabela; lista = linhas
    (intent_key, contract_id) - espelha o DDL real do kernel Forex
    (forex_demo_terminal.DDL)."""
    import sqlite3
    db = _db_com_intents(tmp_path, [])
    c = sqlite3.connect(str(db))
    c.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY AUTOINCREMENT,"
              " decision_id INTEGER NOT NULL, contract_id INTEGER,"
              " buy_price REAL NOT NULL, epoch_open INTEGER NOT NULL,"
              " duration_s INTEGER NOT NULL,"
              " status TEXT NOT NULL DEFAULT 'open')")
    for eo, st in orders:
        c.execute("INSERT INTO orders (decision_id, contract_id,"
                  " buy_price, epoch_open, duration_s, status)"
                  " VALUES (1, 7, 1.0, ?, 60, ?)", (eo, st))
    for item in intents_ms:
        ms, est = item[0], item[1]
        cid = item[2] if len(item) > 2 else None
        c.execute("INSERT INTO order_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  ('k%s' % ms, 's', 1, 'p', 1.0, ms, est, cid, None,
                   None, None, None, None))
    if outbox is not None:
        c.execute("CREATE TABLE forex_demo_terminal_outbox ("
                  "intent_key TEXT PRIMARY KEY,"
                  " contract_id INTEGER NOT NULL UNIQUE,"
                  " settlement_digest TEXT NOT NULL,"
                  " payload TEXT NOT NULL)")
        for key, cid in outbox:
            c.execute("INSERT INTO forex_demo_terminal_outbox"
                      " VALUES (?,?,?,?)", (key, cid, 'd', '{}'))
    c.commit()
    c.close()
    return db


def test_status_final_arquivo_exato_do_episodio(tmp_path):
    # Driver 05:54 (9d4): so o arquivo do PROPRIO episodio conta.
    from scripts.launcher_demo_continuo import _status_final_episodio
    cfg = _cfg(tmp_path)
    ep = tmp_path / 'work' / 'episodios'
    ep.mkdir(parents=True)
    (ep / 'ep-1800-a1.stdout.txt').write_text(
        'texto\n{"status": "settled", "orders_sent": 1}\n',
        encoding='utf-8')
    assert _status_final_episodio(cfg, run_id='ep-1800-a1-l9') == 'settled'
    (ep / 'ep-1800-a1.stdout.txt').write_text(
        '{"status": "feed_ok"}\n{quebrado\n'
        '{"status": "no_signal_documented"}\n',
        encoding='utf-8')
    assert _status_final_episodio(cfg, run_id='ep-1800-a1-l9') == \
        'no_signal_documented'
    assert _status_final_episodio(cfg, run_id='ep-9999-a1-l9') is None
    assert _status_final_episodio(cfg, run_id=None) is None
    assert _status_final_episodio(cfg, run_id='lixo') is None
    # NUNCA le de outro episodio (a2 != a1)
    assert _status_final_episodio(cfg, run_id='ep-1800-a2-l9') is None


def test_rc0_db_vazio_sem_status_gera_halt(tmp_path):
    # Driver 05:54 (9d4, repro): DB com orders/order_intents VAZIAS +
    # rc0 SEM status = NAO avanca a borda - HALT terminal_sem_prova.
    from scripts.launcher_demo_continuo import _status_final_episodio
    work = tmp_path / 'work'
    db = _db_com_orders(tmp_path)
    cfg = _cfg(tmp_path, db_path=str(db))
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)  # rc 0, SEM arquivo de episodio
    d, motivo = _loop(cfg, rel, spawn,
                      status_final=_status_final_episodio)
    assert (d, motivo) == ('halt', 'terminal_sem_prova')
    assert (work / 'HALT_SISTEMA').exists()
    assert not (work / 'launcher-continuo-estado.json').exists()


def test_rc0_settled_exige_prova_do_episodio(tmp_path):
    # 9d4: status settled + DB SEM ordem/intent do episodio = HALT;
    # com ordem terminal + intent settled DO episodio = avanca.
    from scripts.launcher_demo_continuo import (_status_final_episodio,
                                                _prova_terminal_db,
                                                _audit_episodio_limpo)
    work = tmp_path / 'work'
    db = _db_com_orders(tmp_path)  # tabelas vazias
    cfg = _cfg(tmp_path, db_path=str(db))
    rel = Relogio(1_000_000.0)
    spawn = SpawnComStatus(work, 'settled')
    d, motivo = _loop(cfg, rel, spawn,
                      audit_limpo=_audit_episodio_limpo,
                      status_final=_status_final_episodio,
                      prova_terminal=_prova_terminal_db)
    assert (d, motivo) == ('halt', 'terminal_sem_prova')
    assert not (work / 'launcher-continuo-estado.json').exists()


def test_rc0_settled_com_prova_avanca_borda(tmp_path):
    from scripts.launcher_demo_continuo import (_status_final_episodio,
                                                _prova_terminal_db,
                                                _audit_episodio_limpo)
    work = tmp_path / 'work'
    s = 1_000_000  # t_spawn (relogio parado no spawn)
    # Caminho REAL do kernel Forex (9d5): intent settled + outbox,
    # orders 0 (tabela existe, vazia).
    db = _db_com_orders(tmp_path,
                        intents_ms=[(s * 1000, 'settled', 804)],
                        outbox=[('k%s' % (s * 1000), 804)])
    cfg = _cfg(tmp_path, db_path=str(db))
    rel = Relogio(float(s))
    spawn = SpawnComStatus(work, 'settled')
    d, det = _loop(cfg, rel, spawn,
                   audit_limpo=_audit_episodio_limpo,
                   status_final=_status_final_episodio,
                   prova_terminal=_prova_terminal_db,
                   sentinela=_para_apos(1, spawn, work))
    assert d == 'stop' and len(spawn.chamadas) == 1
    estado = json.loads(
        (work / 'launcher-continuo-estado.json').read_text())
    assert estado['ultimo_terminal'] == spawn.chamadas[0]


def test_rc8_exige_no_signal_documented_e_sem_ordem(tmp_path):
    from scripts.launcher_demo_continuo import (_status_final_episodio,
                                                _prova_terminal_db,
                                                _audit_episodio_limpo)
    # A: rc8 com status settled = HALT
    work = tmp_path / 'wa'
    work.mkdir()
    db = _db_com_orders(tmp_path)
    cfg = _cfg(tmp_path, db_path=str(db), work_root=str(work))
    rel = Relogio(1_000_000.0)
    d, motivo = _loop(cfg, rel, SpawnComStatus(work, 'settled', rc=8),
                      status_final=_status_final_episodio)
    assert (d, motivo) == ('halt', 'terminal_sem_prova')
    db.unlink()
    # B: no_signal_documented com ORDEM do episodio = HALT
    work = tmp_path / 'wb'
    work.mkdir()
    db = _db_com_orders(tmp_path, orders=[(1_000_000, 'won')],
                        intents_ms=[(1_000_000_000, 'settled', 804)],
                        outbox=[('k1000000000', 804)])
    cfg = _cfg(tmp_path, db_path=str(db), work_root=str(work))
    rel = Relogio(1_000_000.0)
    d, motivo = _loop(cfg, rel,
                      SpawnComStatus(work, 'no_signal_documented', rc=8),
                      audit_limpo=_audit_episodio_limpo,
                      status_final=_status_final_episodio,
                      prova_terminal=_prova_terminal_db)
    assert (d, motivo) == ('halt', 'terminal_sem_prova')
    db.unlink()
    # C: no_signal_documented SEM ordem = avanca
    work = tmp_path / 'wc'
    work.mkdir()
    db = _db_com_orders(tmp_path)
    cfg = _cfg(tmp_path, db_path=str(db), work_root=str(work))
    rel = Relogio(1_000_000.0)
    spawn = SpawnComStatus(work, 'no_signal_documented', rc=8)
    d, det = _loop(cfg, rel, spawn,
                   audit_limpo=_audit_episodio_limpo,
                   status_final=_status_final_episodio,
                   prova_terminal=_prova_terminal_db,
                   sentinela=_para_apos(1, spawn, work))
    assert d == 'stop' and len(spawn.chamadas) == 1
    estado = json.loads(
        (work / 'launcher-continuo-estado.json').read_text())
    assert estado['ultimo_terminal'] == spawn.chamadas[0]


def test_market_closed_reagenda_sem_avancar_borda(tmp_path):
    # 9d4: market_closed = politica explicita - reagenda a borda
    # seguinte SEM gravar terminal, sem HALT, sem contar queda.
    from scripts.launcher_demo_continuo import _status_final_episodio
    work = tmp_path / 'work'
    db = _db_com_orders(tmp_path)
    cfg = _cfg(tmp_path, db_path=str(db))
    rel = Relogio(1_000_000.0)
    spawn = SpawnComStatus(work, 'market_closed')
    d, det = _loop(cfg, rel, spawn,
                   status_final=_status_final_episodio,
                   sentinela=_para_apos(2, spawn, work))
    assert d == 'stop' and len(spawn.chamadas) == 2
    b1, b2 = spawn.chamadas
    assert b2 == b1 + 900  # reagendada, NAO terminal
    assert not (work / 'launcher-continuo-estado.json').exists()
    assert 'market_closed_reagenda' in (
        work / 'launcher-continuo.jsonl').read_text()


def test_rc0_outros_status_safe_gera_halt(tmp_path):
    # 9d4: SAFE_STATUS do runner mapeia disabled/config_valid/
    # v20_smoke_done/dry_dispatch_validated p/ rc0 - NENHUM deles e
    # terminal settled: HALT.
    from scripts.launcher_demo_continuo import _status_final_episodio
    for st in ('disabled', 'config_valid', 'v20_smoke_done',
               'dry_dispatch_validated'):
        sub = tmp_path / st.replace('_', '-')
        sub.mkdir()
        work = sub / 'work'
        work.mkdir()
        db = _db_com_orders(sub)
        cfg = _cfg(sub, db_path=str(db), work_root=str(work))
        rel = Relogio(1_000_000.0)
        d, motivo = _loop(cfg, rel, SpawnComStatus(work, st),
                          status_final=_status_final_episodio)
        assert (d, motivo) == ('halt', 'terminal_sem_prova'), st


def test_prova_terminal_db_caminho_kernel_forex_real(tmp_path):
    # Driver 06:01 (9d5, repro com o kernel REAL a7be531, sem patch):
    # pos-ciclo oficial = intent settled (contract_id 804, won),
    # outbox 1 linha, orders 0. Esse estado EXATO e a prova de rc0.
    from scripts.launcher_demo_continuo import _prova_terminal_db
    s = 1_000_000
    db = _db_com_orders(tmp_path,
                        intents_ms=[(s * 1000, 'settled', 804)],
                        outbox=[('k%s' % (s * 1000), 804)])
    assert _prova_terminal_db(str(db), rc=0, desde_s=s) is True
    db.unlink()


def test_prova_terminal_db_regras(tmp_path):
    # 9d5: prova vinculada ao episodio - intent settled + outbox
    # (kernel Forex NAO grava orders); orders so quando existirem;
    # nada fabricado, fail-closed.
    from scripts.launcher_demo_continuo import _prova_terminal_db
    s = 1_000_000
    key = 'k%s' % (s * 1000)
    casos = [
        # (orders, intents_ms, outbox, rc, esperado)
        ([], [], [], 0, False),                    # vazio
        ([], [], [], 8, True),                    # rc8 limpo
        ([], [(s * 1000, 'settled', 804)], [(key, 804)], 0, True),
        # settled SEM contract_id = sem vinculo
        ([], [(s * 1000, 'settled', None)], [], 0, False),
        # settled com cid mas SEM linha na outbox
        ([], [(s * 1000, 'settled', 804)], [], 0, False),
        # outbox com contract_id DIFERENTE
        ([], [(s * 1000, 'settled', 804)], [(key, 805)], 0, False),
        # intent ABERTO do episodio (bought_unrecorded) = integridade
        ([], [(s * 1000, 'settled', 804),
              (s * 1000 + 1, 'bought_unrecorded', 9)],
         [(key, 804)], 0, False),
        # intent ABERTO do episodio bloqueia rc8 tambem
        ([], [(s * 1000, 'unknown', None)], [], 8, False),
        # orders do episodio: todas terminais = ok; aberta = reprova
        ([(s, 'won')], [(s * 1000, 'settled', 804)],
         [(key, 804)], 0, True),
        ([(s, 'open')], [(s * 1000, 'settled', 804)],
         [(key, 804)], 0, False),
        # intent settled de episodio ANTIGO nao conta
        ([], [((s - 900) * 1000, 'settled', 804)],
         [('k%s' % ((s - 900) * 1000), 804)], 0, False),
        # rc8: ordem do episodio reprova; ordem antiga ok;
        # intent no_signal do episodio ok
        ([(s, 'won')], [], [], 8, False),
        ([(s - 900, 'won')], [], [], 8, True),
        ([], [(s * 1000, 'no_signal', None)], [], 8, True),
    ]
    for orders, intents, outbox, rc, esperado in casos:
        db = _db_com_orders(tmp_path, orders=orders,
                            intents_ms=intents, outbox=outbox)
        assert _prova_terminal_db(str(db), rc=rc, desde_s=s) is \
            esperado, (orders, intents, outbox, rc)
        db.unlink()
    # DB ausente / sem order_intents / rc0 sem outbox = False
    assert _prova_terminal_db(str(tmp_path / 'x.sqlite'), rc=0,
                              desde_s=s) is False
    db = _db_com_intents(tmp_path, [])  # sem orders nem outbox
    assert _prova_terminal_db(str(db), rc=0, desde_s=s) is False
    db.unlink()
    db = _db_com_orders(tmp_path, intents_ms=[(s * 1000, 'settled', 804)],
                        outbox=None)  # sem TABELA outbox
    assert _prova_terminal_db(str(db), rc=0, desde_s=s) is False
    db.unlink()
    # rc8 NAO exige a tabela outbox
    db = _db_com_orders(tmp_path, outbox=None)
    assert _prova_terminal_db(str(db), rc=8, desde_s=s) is True


def test_manifesto_ignora_caches_por_lista_fechada(tmp_path):
    # Driver 05:13 (correcao): __pycache__/.pytest_cache ignorados por
    # LISTA FECHADA; qualquer outro extra segue divergencia.
    root = tmp_path / 'root'
    (root / '__pycache__').mkdir(parents=True)
    (root / '.pytest_cache').mkdir()
    (root / 'a.py').write_text('x=1\n', encoding='utf-8')
    (root / '__pycache__' / 'a.pyc').write_bytes(b'\x00')
    (root / '.pytest_cache' / 'v').write_text('{}', encoding='utf-8')
    h = hashlib.sha256((root / 'a.py').read_bytes()).hexdigest()
    (root / 'MANIFEST.sha256').write_text(
        'commit: %s\nzip: t\n%s  ./a.py\n' % (COMMIT_RUNNER, h),
        encoding='utf-8')
    assert _confere_manifesto(root, COMMIT_RUNNER) is True
    (root / 'estranho.txt').write_text('?\n', encoding='utf-8')
    assert _confere_manifesto(root, COMMIT_RUNNER) is False


def test_argv_perfil_fixo_demo96_continuo(tmp_path):
    # Driver 05:19/05:21 (H): argv do episodio == linha do DRY a7be531
    # aceito 05:15 sem --dry-dispatch e SEM --symbols.
    # v22x36i (decisão registrada): sem --par-validado-dry fixo - o continuo
    # usa o seletor completo dos pares (decisão registrada).
    cfg = _cfg(tmp_path, runner_root='/R', work_root='/W', db_path='/D',
               runner_commit='a7be531' + '0' * 33, service='svc',
               username='usr', llm_service='lsvc', llm_username='lusr')
    argv = argv_runner(cfg)
    esperado = [
        '--aceite1-live-demo',
        '--code-hash', 'a7be531' + '0' * 33,
        '--max-minutes', '30',
        '--db-path', '/D',
        '--work-root', '/W',
        '--service', 'svc', '--username', 'usr',
        '--pin', PIN,
        '--llm-service', 'lsvc', '--llm-username', 'lusr',
        '--feed-reconnect', 'on',
        '--feed-tick-watchdog-s', '10',
        '--e4-memory-enabled',
        '--feed-tick-log',
        '--clock-sync',
        '--export-votes-jsonl',
        '--prompt-variant', 'anti_bias',
        '--feed-reconnect-infinito',
        '--feed-fallback-par',
        '--perfil-demo-96',
        '--universo-forex-25',
        '--persist-panel-json', '/W/painel-ciclos.json']
    import sys as _s
    assert argv == [_s.executable, '-I', '-B', '-u', '/R/scripts/'
                    'aceite_1_live_demo.py'] + esperado
    assert ('--symbols' not in argv and '--dry-dispatch' not in argv
            and '--par-validado-dry' not in argv)
    cfg2 = _cfg(tmp_path, extra_args=['--stake-usd', '50'])
    with pytest.raises(ValueError, match='extra_args_proibido'):
        argv_runner(cfg2)


def test_env_do_spawn_e_a_do_perfil(tmp_path, monkeypatch):
    # Driver 05:21 (H): env do episodio = perfil fixo (UTF8, warmup,
    # Atlas) + news paths da maquina (cfg) + ODT_RUN_ID por episodio;
    # credenciais NUNCA viram env nova.
    cfg = _cfg(tmp_path, news_db='C:\\news\\news.sqlite',
               news_status='C:\\news\\status.json')
    vistos = {}

    def run_falso(argv, **kw):
        vistos.update(kw.get('env') or {})
        kw['stdout'].write(b'ok\n')
        kw['stdout'].flush()
        return subprocess.CompletedProcess(args=argv, returncode=0)

    _spawn_default(cfg, 900004, run=run_falso)
    assert vistos['PYTHONUTF8'] == '1'
    assert vistos['PYTHONDONTWRITEBYTECODE'] == '1'
    assert vistos['ODT_FEED_WARMUP'] == '1'
    assert vistos['ODT_ATLAS_USD_FEED'] == '1'
    assert vistos['ODT_FOREX_NEWS_DB'] == 'C:\\news\\news.sqlite'
    assert vistos['ODT_FOREX_NEWS_STATUS'] == 'C:\\news\\status.json'
    assert vistos['ODT_RUN_ID'].startswith('ep-900004-a1-l')
    # Pool LLM do DRY, entra SO SE AUSENTE: groq por ultimo na
    # cadeia (item 418 revogado), fallback free de alocacao pequena
    assert vistos['AI_PROVIDERS_CHAIN'] == \
        'nvidia,gemini,openrouter,groq'
    assert vistos['AI_LLM_USERNAMES_GROQ'] == 'groq-1'
    assert vistos['AI_MODELS_GROQ'] == (
        'openai/gpt-oss-20b,openai/gpt-oss-120b,qwen/qwen3.8-27b')
    assert vistos['AI_LLM_USERNAMES_GEMINI'] == 'gemini-1,gemini-2'
    assert vistos['AI_MODELS_GEMINI'] == \
        'gemini-3.1-flash-lite,gemini-3.5-flash-lite'
    assert vistos['AI_LLM_USERNAMES_OPENROUTER'] == 'openrouter-1'
    assert vistos['AI_MODELS_OPENROUTER'] == (
        'nvidia/nemotron-3.5-lightning:free,'
        'nvidia/nemotron-3-ultra-550b-a55b:free')
    assert not any(k.startswith('ODT_CFG_') for k in vistos
                   if k not in dict(os.environ))


def test_env_pool_llm_respeita_pre_existente(tmp_path, monkeypatch):
    # Driver 05:31 (ponto 2): env pre-existente NUNCA e sobrescrita.
    monkeypatch.setenv('AI_PROVIDERS_CHAIN', 'custom-1')
    cfg = _cfg(tmp_path)
    vistos = {}

    def run_falso(argv, **kw):
        vistos.update(kw.get('env') or {})
        kw['stdout'].write(b'ok\n')
        kw['stdout'].flush()
        return subprocess.CompletedProcess(args=argv, returncode=0)

    _spawn_default(cfg, 900005, run=run_falso)
    assert vistos['AI_PROVIDERS_CHAIN'] == 'custom-1'
    assert vistos['AI_LLM_USERNAMES_GROQ'] == 'groq-1'


def test_stop_server_sobe_so_com_porta_livre_e_encerra_so_o_proprio(
        tmp_path):
    # Driver 05:21 (I) + 05:31 (9d3 ponto 1): porta livre = sobe com
    # saude real (bind) e grava o PID proprio; sem bind = (None,
    # 'sem_bind') e o processo PROPRIO morre; ocupada = (None,
    # 'porta_ocupada') e NAO toca processo alheio.
    from scripts.launcher_demo_continuo import (_stop_server_sobe,
                                                _porta_livre)
    cfg = _cfg(tmp_path)
    assert _porta_livre(cfg.stop_port) is True

    class PopenFalso:
        def __init__(self, argv, **kw):
            self.argv = argv
            self.pid = 4242
            self.terminated = False

        def terminate(self):
            self.terminated = True

        def poll(self):
            return None

    proc, erro = _stop_server_sobe(cfg, popen=PopenFalso,
                                   porta_livre=lambda _p: True,
                                   saude=lambda _p, _c: True)
    assert erro is None and proc.pid == 4242
    assert '-u' in proc.argv
    snippet = proc.argv[proc.argv.index('-c') + 1]
    assert 'm.main(sys.argv[2:])' in snippet
    i = proc.argv.index('--work-root')
    assert proc.argv[i + 1] == str(tmp_path / 'work')
    assert proc.argv[-2:] == ['--port', str(cfg.stop_port)]
    assert (tmp_path / 'work' / 'stop-server.pid').read_text() == '4242'
    # Sem bind: o processo PROPRIO morre e nada sobe.
    captura = {}

    def popen_captura(argv, **kw):
        captura['p'] = PopenFalso(argv, **kw)
        return captura['p']

    proc, erro = _stop_server_sobe(cfg, popen=popen_captura,
                                   porta_livre=lambda _p: True,
                                   saude=lambda _p, _c: False)
    assert (proc, erro) == (None, 'sem_bind')
    assert captura['p'].terminated is True
    # Ocupada: nada sobe, ninguem morre.
    proc, erro = _stop_server_sobe(cfg, popen=PopenFalso,
                                   porta_livre=lambda _p: False)
    assert (proc, erro) == (None, 'porta_ocupada')


def test_stop_server_real_sobe_e_faz_bind(tmp_path):
    # Driver 05:31 (9d3 ponto 1): com o snippet corrigido o servidor
    # REAL sobe (o argparse aceita os argumentos) e faz bind - saude
    # verificada por conexao de verdade.
    import socket
    from scripts.launcher_demo_continuo import _stop_server_sobe
    repo = str(pathlib.Path(__file__).resolve().parents[1])
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    porta = s.getsockname()[1]
    s.close()
    cfg = _cfg(tmp_path, runner_root=repo, stop_port=porta)
    proc, erro = _stop_server_sobe(cfg)
    try:
        assert erro is None, erro
        s2 = socket.socket()
        s2.settimeout(2)
        s2.connect(('127.0.0.1', porta))
        s2.close()
    finally:
        if proc is not None:
            proc.terminate()
            proc.wait(timeout=10)


def test_motivo_crash_so_do_episodio_atual(tmp_path):
    # Driver 05:18 (E): run_id de episodio ANTIGO nunca justifica
    # relancamento; so linha do episodio atual conta.
    from scripts.launcher_demo_continuo import _motivo_crash
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    clog = work / 'cycle-log.jsonl'
    clog.write_text(
        json.dumps({'run_id': 'ep-1-a1-l9', 'traceback': 'ERR ANTIGO'})
        + '\n'
        + json.dumps({'run_id': 'ep-2-a1-l9',
                      'gate_reason': 'feed_unavailable'}) + '\n',
        encoding='utf-8')
    assert _motivo_crash(cfg, run_id='ep-2-a1-l9') == \
        'gate_reason=feed_unavailable'
    assert _motivo_crash(cfg, run_id='ep-3-a1-l9') is None
    assert 'ERR ANTIGO' not in (_motivo_crash(cfg, run_id='ep-2-a1-l9')
                                or '')


def test_excecao_de_spawn_tem_traceback_redigido(tmp_path):
    # Driver 05:18 (F): a excecao de spawn pode carregar o argv (pin)
    # no texto - o traceback gravado e redigido.
    cfg = _cfg(tmp_path)

    def run_quebra(argv, **kw):
        raise OSError('falha de fork ao rodar %s' % PIN)

    proc = _spawn_default(cfg, 900003, run=run_quebra)
    assert proc.returncode is None
    err = (tmp_path / 'work' / 'episodios'
           / 'ep-900003-a1.stderr.txt').read_text()
    assert 'spawn_excecao: OSError' in err and 'Traceback' in err
    assert PIN not in err and '<pin>' in err


def test_dois_launchers_concorrentes_nao_rodam(tmp_path):
    # Driver 05:18 (G): lock exclusivo por work_root; o segundo
    # launcher sai fail-closed SEM spawnar.
    from scripts.launcher_demo_continuo import _lock_exclusivo
    cfg = _cfg(tmp_path)
    primeiro = _lock_exclusivo(cfg)
    assert primeiro is not None
    rel = Relogio(1_000_000.0)
    spawn = SpawnFalso(rel)
    d, _ = _loop(cfg, rel, spawn)
    assert d == 'lock_concorrente' and spawn.chamadas == []
    primeiro.close()


def test_equivalencia_versionada_aceita_e_recusa(tmp_path):
    # Driver 05:18 (equivalencia): arquivo versionado com E + lista
    # fechada (feed/launcher/testes) = aceito; arquivo com path fora da
    # lista (runner de decisao, binder, checker, supervisor) = recusa.
    from scripts.launcher_demo_continuo import (_commit_equivalente,
                                                _equiv_arquivos_ok)
    E = 'b' * 40
    assert _equiv_arquivos_ok(['engine/data/forex_public_feed.py',
                               'scripts/launcher_demo_continuo.py',
                               'tests/test_x.py'])
    for ruim in ('scripts/aceite_1_live_demo.py',
                 'scripts/check_ensaio1_live_demo.py',
                 'engine/forex/binder.py',
                 'scripts/runner_watchdog.py',
                 '/abs', '../sobe', [], None):
        assert not _equiv_arquivos_ok([ruim] if type(ruim) is str
                                      else ruim), ruim
    root = tmp_path / 'r'
    (root / 'ops').mkdir(parents=True)
    cfg = _cfg(tmp_path, runner_root=str(root))
    assert _commit_equivalente(cfg) is None  # sem arquivo = sem equivalencia
    (root / 'ops' / 'equivalencia-evidencia.json').write_text(
        json.dumps({'evidencia_commit': E,
                    'arquivos': ['engine/data/forex_public_feed.py']}),
        encoding='utf-8')
    assert _commit_equivalente(cfg) == E
    (root / 'ops' / 'equivalencia-evidencia.json').write_text(
        json.dumps({'evidencia_commit': E,
                    'arquivos': ['scripts/aceite_1_live_demo.py']}),
        encoding='utf-8')
    assert _commit_equivalente(cfg) is None  # runner de decisao = recusa
    (root / 'ops' / 'equivalencia-evidencia.json').write_text(
        json.dumps({'evidencia_commit': 'curto',
                    'arquivos': ['tests/x.py']}), encoding='utf-8')
    assert _commit_equivalente(cfg) is None  # E invalido = recusa


def test_spawn_sem_console_windows_kwargs(monkeypatch):
    # decisão registrada (janela preta no host, Driver 08:57): TODO
    # subprocess no Windows usa CREATE_NO_WINDOW + STARTF_USESHOWWINDOW
    # e o filho python sai pelo pythonw.exe irmao. No Linux, nada muda.
    from scripts import launcher_demo_continuo as L
    assert L._hidden_spawn_kwargs() == {}
    import subprocess as sp
    class SI:
        def __init__(self):
            self.dwFlags = 0
            self.wShowWindow = None
    monkeypatch.setattr('os.name', 'nt')
    monkeypatch.setattr(sp, 'STARTUPINFO', SI, raising=False)
    monkeypatch.setattr(sp, 'STARTF_USESHOWWINDOW', 1, raising=False)
    monkeypatch.setattr(sp, 'CREATE_NO_WINDOW', 0x08000000, raising=False)
    kw = L._hidden_spawn_kwargs()
    assert kw['creationflags'] == 0x08000000
    assert kw['startupinfo'].wShowWindow == 0
    # pythonw irmao existente = escolhido; ausente = sys.executable.
    import sys as _s
    from pathlib import Path as _P
    import os as _o
    monkeypatch.setattr(_s, 'executable', str(_P('C:/py/python.exe')))
    monkeypatch.setattr(_o.path, 'isfile', lambda _p: True)
    escolhido = L._python_sem_console()
    assert escolhido.replace('\\', '/').endswith('/pythonw.exe')
    monkeypatch.setattr(_o.path, 'isfile', lambda _p: False)
    assert L._python_sem_console().replace('\\', '/').endswith('/python.exe')


def test_spawn_default_repassa_kwargs_ocultos(tmp_path, monkeypatch):
    # O spawn do episodio recebe os kwargs ocultos (no Linux, nenhum).
    from scripts import launcher_demo_continuo as L
    cfg = _cfg(tmp_path)
    visto = {}
    monkeypatch.setattr(L, '_hidden_spawn_kwargs',
                        lambda: dict(creationflags=0x08000000))
    def run_falso(argv, **kw):
        visto.update(kw)
        kw['stdout'].write(b'ok\n')
        kw['stdout'].flush()
        kw['stderr'].write(b'')
        kw['stderr'].flush()
        return subprocess.CompletedProcess(args=argv, returncode=0)
    proc = L._spawn_default(cfg, 900010, run=run_falso)
    assert proc.returncode == 0
    assert visto.get('creationflags') == 0x08000000


# --- v22x24 (decisão registrada; Driver 09:43): state.json do
# launcher (runner INTOCADO) + troca versionada --exit-after-current ---

def _db_com_contrato_aberto(tmp_path, cid=21558133279):
    import sqlite3
    db = tmp_path / 'db-aberto.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript(
        "CREATE TABLE signals(id INTEGER, symbol TEXT, epoch INTEGER,"
        " conta TEXT);"
        "CREATE TABLE decisions(id INTEGER, signal_id INTEGER,"
        " direction TEXT, conta TEXT);"
        "CREATE TABLE order_intents(contract_id INTEGER,"
        " decision_id INTEGER, state TEXT, created_ms INTEGER);"
        "INSERT INTO signals VALUES(1,'frxEURUSD',1795431598,'DEMO');"
        "INSERT INTO decisions VALUES(1,1,'CALL','DEMO');"
        "INSERT INTO order_intents VALUES(%d,1,'bought_unrecorded',"
        "1795431600000);" % cid)
    conn.close()
    return db


def _grava_recibo(work, cid):
    import json as _json
    ev = work / 'evidence'
    ev.mkdir(exist_ok=True)
    (ev / 'evidence-1.json').write_text(_json.dumps({'receipt': {'buy': {
        'contract_id': cid, 'buy_price': 1.0, 'payout': 1.72,
        'purchase_time': 1795431600,
        'shortcode': 'CALL_FRXEURUSD_1.72_1795431600_1795432500_S0P_0'}}}),
        encoding='utf-8')


def test_state_json_payload_com_contrato_aberto_real(tmp_path):
    from scripts.launcher_demo_continuo import (_montar_state_payload,
                                                _grava_state_json)
    work = tmp_path / 'work'
    db = _db_com_contrato_aberto(tmp_path)
    cfg = _cfg(tmp_path, db_path=str(db))
    _grava_recibo(work, 21558133279)
    payload = _montar_state_payload(cfg, agora=lambda: 1795432000.0)
    assert payload['schema_version'] == 1
    assert payload['ts_epoch'] == 1795432000
    assert payload['status'] == 'operando'
    assert payload['conta'] == 'DEMO'
    assert type(payload['pid']) is int and payload['pid'] > 0
    aberto = payload['contrato_aberto']
    assert aberto['contract_id'] == 21558133279
    assert aberto['direction'] == 'CALL'
    assert aberto['stake'] == 1.0 and aberto['payout'] == 1.72
    assert aberto['vencimento'] == 1795432500
    destino = _grava_state_json(work, payload)
    lido = json.loads(destino.read_text(encoding='utf-8'))
    assert lido == payload


def test_state_json_sem_db_nao_inventa_contrato(tmp_path):
    from scripts.launcher_demo_continuo import _montar_state_payload
    cfg = _cfg(tmp_path, db_path=str(tmp_path / 'ausente.sqlite'))
    payload = _montar_state_payload(cfg, agora=lambda: 1795432000.0)
    assert payload['contrato_aberto'] is None
    assert payload['status'] == 'operando'


def test_exit_after_current_sai_limpo_apos_episodio_terminal(tmp_path):
    from scripts.launcher_demo_continuo import (_status_final_episodio,
                                                _prova_terminal_db,
                                                _audit_episodio_limpo)
    work = tmp_path / 'work'
    s = 1_000_000
    db = _db_com_orders(tmp_path,
                        intents_ms=[(s * 1000, 'settled', 804)],
                        outbox=[('k%s' % (s * 1000), 804)])
    # COM a flag: UM episodio terminal e saida limpa versionada.
    cfg = _cfg(tmp_path, db_path=str(db), exit_after_current=True)
    rel = Relogio(float(s))
    spawn = SpawnComStatus(work, 'settled')
    d, det = _loop(cfg, rel, spawn,
                   audit_limpo=_audit_episodio_limpo,
                   status_final=_status_final_episodio,
                   prova_terminal=_prova_terminal_db)
    assert d == 'exit_after_current' and det == []
    assert len(spawn.chamadas) == 1
    estado = json.loads(
        (work / 'launcher-continuo-estado.json').read_text())
    assert estado['ultimo_terminal'] == spawn.chamadas[0]
    eventos = (work / 'launcher-continuo.jsonl').read_text()
    assert 'exit_after_current' in eventos


def test_sem_exit_after_current_segue_respawnando(tmp_path):
    from scripts.launcher_demo_continuo import (_status_final_episodio,
                                                _prova_terminal_db,
                                                _audit_episodio_limpo)
    work = tmp_path / 'work'
    s = 1_000_000
    db = _db_com_orders(tmp_path,
                        intents_ms=[(s * 1000, 'settled', 804),
                                    ((s + 900) * 1000, 'settled', 805)],
                        outbox=[('k%s' % (s * 1000), 804),
                                ('k%s' % ((s + 900) * 1000), 805)])
    cfg = _cfg(tmp_path, db_path=str(db))
    rel = Relogio(float(s))
    spawn = SpawnComStatus(work, 'settled')
    d, det = _loop(cfg, rel, spawn,
                   audit_limpo=_audit_episodio_limpo,
                   status_final=_status_final_episodio,
                   prova_terminal=_prova_terminal_db,
                   sentinela=_para_apos(2, spawn, work))
    assert d == 'stop' and len(spawn.chamadas) == 2


def test_le_candles_dia_real_e_stats(tmp_path):
    # v22x26: candles M15 do DB do runner + stats do dia (settle_profit
    # REAL), leitura ro; limites sem fonte = None.
    import sqlite3
    from scripts.launcher_demo_continuo import _le_candles_dia
    db = tmp_path / 'db-candles.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript(
        "CREATE TABLE candles(symbol TEXT, granularity_s INTEGER,"
        " epoch INTEGER, open REAL, high REAL, low REAL, close REAL);"
        "INSERT INTO candles VALUES"
        " ('frxEURUSD',900,1795430700,1.1,1.2,1.0,1.15),"
        " ('frxEURUSD',900,1795431600,1.15,1.2,1.1,1.18),"
        " ('frxEURUSD',60,1795431600,9.9,9.9,9.9,9.9);"
        "CREATE TABLE order_intents(state TEXT, settle_profit TEXT,"
        " settle_epoch INTEGER);"
        "INSERT INTO order_intents VALUES"
        " ('settled','0.72',1795435500),('settled','-1.0',1795435501),"
        " ('settled','9.99',1),('bought_unrecorded',NULL,NULL);")
    conn.close()
    cfg = _cfg(tmp_path, db_path=str(db))
    candles, stats = _le_candles_dia(cfg, agora=lambda: 1795439400.0)
    # dia UTC de 1795439400 comeca em 1795392000
    assert candles['frxEURUSD'] == [[1795430700, 1.1, 1.2, 1.0, 1.15],
                                    [1795431600, 1.15, 1.2, 1.1, 1.18]]
    # v22x36b (decisão registrada, regra aprovada): stats ganham o placar
    # WIN/LOSS (dia + total) - teste acompanha a regra
    assert stats == {'resultado_dia': -0.28, 'trades_dia': 2,
                     'limite_diario': None, 'parada_automatica': None,
                     'wins_dia': 1, 'losses_dia': 1,
                     'wins_total': 2, 'losses_total': 1}
    candles2, stats2 = _le_candles_dia(
        _cfg(tmp_path, db_path=str(tmp_path / 'ausente.sqlite')))
    assert candles2 is None and stats2 is None


def test_exit_after_current_respeita_crash_rc1_pos_dispatch(tmp_path):
    # v22x32 (Driver 13:31 / decisão registrada): runner sai RC 1 depois do
    # dispatch_validated (settlement aplicado, persistencia das
    # memorias falhou); com --exit-after-current o launcher sai LIMPO
    # versionado em vez de respawnar episodio novo na borda seguinte.
    cfg = _cfg(tmp_path, exit_after_current=True)
    work = tmp_path / 'work'
    run_id = 'ep-1000800-a1-l1'

    def spawn_crash(_cfg, borda):
        spawn_crash.chamadas.append(borda)
        return type('RC', (), {'returncode': 1, 'odt_run_id': run_id})()

    spawn_crash.chamadas = []
    (work / 'cycle-log.jsonl').write_text(
        json.dumps({'run_id': run_id,
                    'gate_reason': 'settlement_memory_invalid_vote_key'})
        + '\n', encoding='utf-8')
    rel = Relogio(1_000_000.0)
    d, det = _loop(cfg, rel, spawn_crash)
    assert d == 'exit_after_current' and det == []
    assert len(spawn_crash.chamadas) == 1
    eventos = (work / 'launcher-continuo.jsonl').read_text()
    assert 'exit_after_current' in eventos
    assert 'runner_crash' in eventos


def test_sem_exit_after_current_crash_rc1_segue_religando(tmp_path):
    # v22x32: sem a flag, o comportamento anterior fica intacto -
    # crash recuperavel com motivo religa (decisão registrada: "deixar o
    # launcher religar enquanto o fix não sai").
    cfg = _cfg(tmp_path)
    work = tmp_path / 'work'
    run_id = 'ep-1000800-a1-l1'

    def spawn_crash(_cfg, borda):
        spawn_crash.chamadas.append(borda)
        return type('RC', (), {'returncode': 1, 'odt_run_id': run_id})()

    spawn_crash.chamadas = []
    (work / 'cycle-log.jsonl').write_text(
        json.dumps({'run_id': run_id,
                    'gate_reason': 'settlement_memory_invalid_vote_key'})
        + '\n', encoding='utf-8')
    rel = Relogio(1_000_000.0)
    d, det = _loop(cfg, rel, spawn_crash,
                   sentinela=_para_apos(3, spawn_crash, work))
    assert d == 'stop'
    assert len(spawn_crash.chamadas) == 3


def test_dia0_brasilia_virada_meia_noite_sp():
    # v22x35.1 (decisão registrada): o Placar do Dia vira as 00:00
    # America/Sao_Paulo, NAO na virada UTC (21:00 BRT).
    from scripts.launcher_demo_continuo import _dia0_brasilia
    from datetime import datetime, timezone
    def ep(s):
        return int(datetime.fromisoformat(s).replace(
            tzinfo=timezone.utc).timestamp())
    # 23:59:59 BRT (02:59:59 UTC) ainda pertence ao dia anterior:
    # a borda e a meia-noite BRT do dia 23 (= 03:00 UTC do dia 23).
    assert _dia0_brasilia(ep('2026-11-24T02:59:59')) == ep('2026-11-23T03:00:00')
    # 00:00:00 BRT (03:00:00 UTC): virou - a borda e a do dia 24.
    assert _dia0_brasilia(ep('2026-11-24T03:00:00')) == ep('2026-11-24T03:00:00')
    # 22:00 BRT do dia 23 (01:00 UTC do dia 24): o piso UTC seria
    # 2026-11-24T00:00Z - a borda de Brasilia e DIFERENTE (a prova do
    # bug original: UTC virava o placar as 21:00 BRT).
    assert _dia0_brasilia(ep('2026-11-24T01:00:00')) == ep('2026-11-23T03:00:00')
    assert _dia0_brasilia(ep('2026-11-24T01:00:00')) != ep('2026-11-24T00:00:00')


def test_le_candles_dia_placar_vira_meia_noite_brasilia(tmp_path):
    # v22x35.1 (decisão registrada): wins_dia/losses_dia (e resultado/trades
    # do mesmo bloco) respeitam a virada 00:00 America/Sao_Paulo.
    import sqlite3
    from scripts.launcher_demo_continuo import _le_candles_dia
    from datetime import datetime, timezone
    def ep(s):
        return int(datetime.fromisoformat(s).replace(
            tzinfo=timezone.utc).timestamp())
    db = tmp_path / 'db-placar-brt.sqlite'
    conn = sqlite3.connect(str(db))
    conn.executescript(
        "CREATE TABLE candles(symbol TEXT, granularity_s INTEGER,"
        " epoch INTEGER, open REAL, high REAL, low REAL, close REAL);"
        "CREATE TABLE order_intents(state TEXT, settle_profit TEXT,"
        " settle_epoch INTEGER);")
    # settle as 23:30 BRT do dia 23 (= 02:30 UTC do dia 24): na virada
    # UTC ele cairia no dia 24; na regra de Brasilia ele e do dia 23.
    conn.execute("INSERT INTO order_intents VALUES ('settled','1.00',?)",
                 (ep('2026-11-24T02:30:00'),))
    conn.commit()
    conn.close()
    cfg = _cfg(tmp_path, db_path=str(db))
    # Agora = 23:40 BRT do dia 23: o settle conta no placar do dia.
    _, stats = _le_candles_dia(cfg, agora=lambda: ep('2026-11-24T02:40:00'))
    assert stats['wins_dia'] == 1 and stats['trades_dia'] == 1
    assert stats['resultado_dia'] == 1.0
    # Agora = 00:10 BRT do dia 24: virou - o placar do dia zerou.
    _, stats2 = _le_candles_dia(cfg, agora=lambda: ep('2026-11-24T03:10:00'))
    assert stats2['wins_dia'] == 0 and stats2['trades_dia'] == 0
    assert stats2['resultado_dia'] == 0.0
    # Total historico NAO zera nunca.
    assert stats2['wins_total'] == 1
