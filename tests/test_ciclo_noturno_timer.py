"""Timer do ciclo noturno no processo pai (issue 342): checagem
periodica durante o episodio e nos loops de pausa, log do motivo do
adiamento e retry de erro no mesmo dia. Relogio falso, sem rede."""
import json
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SP = ZoneInfo('America/Sao_Paulo')


def _epoch_sp(hora, minuto=0):
    return int(datetime(2027, 1, 10, hora, minuto,
                        tzinfo=SP).timestamp())


def _cfg(tmp_path, work):
    from scripts.launcher_demo_continuo import ConfigContinuo
    return ConfigContinuo(runner_root=str(tmp_path),
                          runner_commit='a' * 40, work_root=str(work),
                          db_path=str(tmp_path / 'db.sqlite'),
                          evidence_path=str(tmp_path / 'ev.json'),
                          pin='VRTC123456')


def _eventos(work):
    return [json.loads(linha) for linha in
            (work / 'launcher-continuo.jsonl').read_text(
                encoding='utf-8').splitlines()]


def _loop(cfg, relogio, spawn, ciclo, sentinela, dormir=None):
    from scripts.launcher_demo_continuo import loop_continuo

    class _StopSrv:
        pid = 1

        def terminate(self):
            pass

    return loop_continuo(
        cfg, agora=lambda: relogio[0],
        dormir=dormir or (lambda s: relogio.__setitem__(
            0, relogio[0] + s)),
        spawn=spawn, valida=lambda _cfg: ('dry_evidence_ok', []),
        sentinela=sentinela, git_head=lambda _root: cfg.runner_commit,
        manifesto=lambda _root, _commit: True,
        audit_limpo=lambda _db, **_kw: True,
        stop_server=lambda _cfg: (_StopSrv(), None),
        status_final=lambda _cfg, run_id=None: 'settled',
        prova_terminal=lambda _db, **_kw: True,
        state_writer=lambda _cfg: {'stop': False},
        ciclo_noturno=ciclo, ciclo_intervalo_s=0.01)


def test_episodio_que_atravessa_o_horario_grava_sem_esperar_o_fim(tmp_path):
    # Issue 342: episodio comeca antes do horario e termina depois;
    # o timer grava ate um minuto apos o horario, com o episodio
    # ainda em curso (spawn ainda nao retornou).
    from scripts.launcher_demo_continuo import sentinela_presente
    work = tmp_path / 'work'
    work.mkdir()
    cfg = _cfg(tmp_path, work)
    relogio = [_epoch_sp(2, 19) + 0.0]
    gravado = threading.Event()
    registros = []

    def ciclo(_cfg, agora_s):
        if agora_s < _epoch_sp(2, 30):
            return None
        registros.append(agora_s)
        gravado.set()
        return dict(status='sem_troca', troca=False, motivo='teste')

    spawns = []
    viu_gravado_no_episodio = []

    def spawn(_cfg, borda):
        spawns.append(borda)
        relogio[0] = _epoch_sp(2, 31) + 0.0
        viu_gravado_no_episodio.append(gravado.wait(timeout=5))
        return type('RC', (), {'returncode': 0})()

    def sentinela(_work):
        if spawns:
            (work / 'STOP_DONO').touch()
        return sentinela_presente(str(work))

    desfecho, _detalhe = _loop(cfg, relogio, spawn, ciclo, sentinela)
    assert desfecho == 'stop'
    assert viu_gravado_no_episodio == [True]
    assert len(registros) == 1
    assert registros[0] <= _epoch_sp(2, 31)
    assert any(e.get('evento') == 'ciclo_noturno'
               for e in _eventos(work))


def test_pausa_pre_spawn_grava_no_horario_sem_spawn(tmp_path):
    # Issue 342: PAUSA_NORMAL presente antes do spawn nao volta ao
    # topo do loop; o timer grava mesmo assim e nada spawna.
    from scripts.launcher_demo_continuo import sentinela_presente
    work = tmp_path / 'work'
    work.mkdir()
    (work / 'PAUSA_NORMAL').touch()
    cfg = _cfg(tmp_path, work)
    relogio = [_epoch_sp(2, 29) + 0.0]
    gravado = threading.Event()
    registros = []

    def ciclo(_cfg, agora_s):
        if agora_s < _epoch_sp(2, 30):
            return None
        registros.append((agora_s, (work / 'PAUSA_NORMAL').exists()))
        gravado.set()
        return dict(status='sem_troca', troca=False, motivo='teste')

    spawns = []

    def spawn(_cfg, borda):
        spawns.append(borda)
        return type('RC', (), {'returncode': 0})()

    def dormir(_s):
        relogio[0] += 60
        time.sleep(0.2)
        if gravado.is_set():
            (work / 'STOP_DONO').touch()

    desfecho, _detalhe = _loop(
        cfg, relogio, spawn, ciclo,
        lambda _w: sentinela_presente(str(work)), dormir=dormir)
    assert desfecho == 'stop'
    assert spawns == []
    assert len(registros) == 1
    assert registros[0][0] <= _epoch_sp(2, 31)
    assert registros[0][1] is True


def test_erro_do_ciclo_nao_suprime_a_data(tmp_path):
    # Issue 342: excecao na primeira tentativa agenda retry com
    # backoff no mesmo dia; a data so fecha com sucesso.
    from scripts.launcher_demo_continuo import sentinela_presente
    work = tmp_path / 'work'
    work.mkdir()
    cfg = _cfg(tmp_path, work)
    relogio = [_epoch_sp(3, 0) + 0.0]
    chamadas = []

    def ciclo(_cfg, agora_s):
        chamadas.append(agora_s)
        if len(chamadas) == 1:
            raise RuntimeError('fixture')
        return dict(status='sem_troca', troca=False, motivo='teste')

    spawns = []

    def spawn(_cfg, borda):
        spawns.append(borda)
        relogio[0] += 61
        return type('RC', (), {'returncode': 0})()

    def sentinela(_work):
        if len(spawns) >= 2:
            (work / 'STOP_DONO').touch()
        return sentinela_presente(str(work))

    desfecho, _detalhe = _loop(cfg, relogio, spawn, ciclo, sentinela)
    assert desfecho == 'stop'
    assert len(chamadas) == 2
    eventos = _eventos(work)
    erros = [e for e in eventos
             if e.get('evento') == 'ciclo_noturno_erro']
    assert len(erros) == 1
    assert erros[0]['tentativa'] == 1
    assert erros[0]['retry_em_s'] == 60
    assert any(e.get('evento') == 'ciclo_noturno' for e in eventos)


def test_status_de_erro_do_ciclo_tambem_tenta_de_novo(tmp_path):
    # Issue 342: registro com status de erro nao marca a data como
    # feita; retry so apos o backoff.
    from scripts.launcher_demo_continuo import _AgendaCicloNoturno
    work = tmp_path / 'work'
    work.mkdir()
    cfg = _cfg(tmp_path, work)
    relogio = [_epoch_sp(3, 0) + 0.0]
    chamadas = []

    def ciclo(_cfg, agora_s):
        chamadas.append(agora_s)
        if len(chamadas) == 1:
            return dict(status='erro_casos', troca=False,
                        motivo='fixture')
        return dict(status='sem_troca', troca=False, motivo='teste')

    agenda = _AgendaCicloNoturno(cfg, ciclo, lambda: relogio[0])
    assert agenda.checa() is None
    relogio[0] += 30
    assert agenda.checa() is None
    assert len(chamadas) == 1
    relogio[0] += 31
    assert agenda.checa()['status'] == 'sem_troca'
    assert len(chamadas) == 2
    assert agenda.checa() is None
    assert len(chamadas) == 2


def test_none_vencido_registra_motivo_uma_vez(tmp_path, monkeypatch):
    # Issue 342: vencido mas bloqueado devolve None com motivo na
    # trilha; antes do horario e ja executado nao registram adiamento.
    from scripts.launcher_demo_continuo import _ciclo_noturno_default
    work = tmp_path / 'work'
    work.mkdir()
    cfg = _cfg(tmp_path, work)
    assert _ciclo_noturno_default(cfg, _epoch_sp(2, 0)) is None
    assert not (work / 'launcher-continuo.jsonl').exists()
    assert _ciclo_noturno_default(cfg, _epoch_sp(3, 0)) is None
    assert _ciclo_noturno_default(cfg, _epoch_sp(3, 5)) is None
    adiados = [e for e in _eventos(work)
               if e.get('evento') == 'ciclo_noturno_adiado']
    assert len(adiados) == 1
    assert adiados[0]['motivo'] == 'sem_banco'
    assert adiados[0]['data_local'] == '2027-01-10'
    sqlite3.connect(str(tmp_path / 'db.sqlite')).close()
    assert _ciclo_noturno_default(cfg, _epoch_sp(3, 10)) is None
    adiados = [e for e in _eventos(work)
               if e.get('evento') == 'ciclo_noturno_adiado']
    assert [e['motivo'] for e in adiados] == [
        'sem_banco', 'sem_memoria_agentes']
    (work / 'agents-memory').mkdir()
    monkeypatch.setenv('ODT_CICLO_NOTURNO', '0')
    assert _ciclo_noturno_default(cfg, _epoch_sp(3, 15)) is None
    adiados = [e for e in _eventos(work)
               if e.get('evento') == 'ciclo_noturno_adiado']
    assert adiados[-1]['motivo'] == 'opt_out'
    monkeypatch.delenv('ODT_CICLO_NOTURNO')
    (work / 'cerebro_estado.json').write_text(
        json.dumps({'ultima_execucao_data': '2027-01-10'}),
        encoding='utf-8')
    total = len(_eventos(work))
    assert _ciclo_noturno_default(cfg, _epoch_sp(4, 0)) is None
    assert len(_eventos(work)) == total


def _argv_portatil(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    return ['--runner-root', str(repo),
            '--runner-commit', _commit_repo(repo),
            '--work-root', str(tmp_path),
            '--db-path', str(tmp_path / 'db.sqlite'),
            '--service', 'svc', '--username', 'usr',
            '--pin', 'VRTC123456', '--max-minutes', '210',
            '--stop-port', '49154']


def _commit_repo(repo):
    import subprocess
    return subprocess.run(
        ['git', '-C', str(repo), 'rev-parse', 'HEAD'],
        capture_output=True, text=True, check=True).stdout.strip()


def test_portatil_grava_durante_o_episodio(tmp_path):
    # Issue 342: a entrada portatil tambem tem timer; episodio que
    # atravessa o horario grava sem esperar o fim.
    from scripts import longa_demo_portatil as longa
    relogio = [_epoch_sp(2, 19) + 0.0]
    gravado = threading.Event()
    registros = []

    def ciclo(_cfg, agora_s):
        if agora_s < _epoch_sp(2, 30):
            return None
        registros.append(agora_s)
        gravado.set()
        return dict(status='sem_troca', troca=False, motivo='teste')

    viu = []

    def run_func(_cmd, _work_root):
        relogio[0] = _epoch_sp(2, 31) + 0.0
        viu.append(gravado.wait(timeout=5))
        return 'ok'

    assert longa.main(_argv_portatil(tmp_path), run_func=run_func,
                      ciclo_func=ciclo,
                      agora_func=lambda: relogio[0],
                      ciclo_intervalo_s=0.01) == 'ok'
    assert viu == [True]
    assert len(registros) == 1
    assert registros[0] <= _epoch_sp(2, 31)


def test_portatil_erro_do_ciclo_registra_e_nao_mascara(tmp_path):
    # Issue 342: sem except silencioso; o erro fica na trilha e o
    # resultado do episodio segue intacto.
    from scripts import longa_demo_portatil as longa
    chamadas = []

    def ciclo(_cfg, _agora_s):
        chamadas.append(1)
        raise RuntimeError('fixture')

    assert longa.main(_argv_portatil(tmp_path),
                      run_func=lambda *a: 'ok', ciclo_func=ciclo,
                      agora_func=lambda: _epoch_sp(3, 0) + 0.0,
                      ciclo_intervalo_s=0.01) == 'ok'
    assert len(chamadas) == 1
    eventos = _eventos(tmp_path)
    erros = [e for e in eventos
             if e.get('evento') == 'ciclo_noturno_erro']
    assert len(erros) == 1
    assert erros[0]['erro'] == 'RuntimeError'
