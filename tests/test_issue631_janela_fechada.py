# Issue 631: trial da migracao inteiro em janela fechada terminava
# no_signal_documented com 0 votos, o controlador classificava
# SEM_SINAL_NA_JANELA sem conferir votos, a emissao reprovava no gate
# sem_sinal_sem_votos_gravados e o resultado virava ENSAIO1_REPROVADO
# rc 1; a bandeja entrava no backoff de falha e a producao nao voltava
# na reabertura. Correcao sem afrouxar o gate: sem votos =
# inconclusivo auditado, gerador devolve rc proprio de
# aguardando_janela e a bandeja reagenda para a virada da hora.
import importlib.util
import json
import pathlib
import sqlite3
import sys
import types

import scripts.check_ensaio1_live_demo as chk
from engine.storage.continuo_status import read_continuo_status
from scripts import gerar_evidencia_dry_instalado as gerador

RAIZ = pathlib.Path(__file__).resolve().parents[1]
COMMIT = 'a' * 40


def _helpers_checker():
    spec = importlib.util.spec_from_file_location(
        '_t_ensaio1_checker_631',
        RAIZ / 'tests' / 'test_ensaio1_checker.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- checker: inconclusivo publica votos gravados --------------------

def test_checker_post_inconclusivo_publica_votos(tmp_path, capsys):
    h = _helpers_checker()
    work, db, out = h._fixture_dry_sem_sinal(
        tmp_path, 'no_signal_documented')
    rc = chk.main(['--post', '--dry', '--work-root', str(work),
                   '--db-path', str(db), '--stdout-json', str(out)])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 2
    assert doc['status'] == 'inconclusive'
    assert doc['votos_gravados'] == 0
    # Com votos gravados a contagem prova o caminho aceito (gate da
    # emissao segue o mesmo: sem votos reprova, com votos emite).
    conn = sqlite3.connect(db)
    for i in range(3):
        conn.execute(
            'INSERT INTO votes(signal_id,agent_name,approve,confidence,'
            "rationale) VALUES(1,?,0,0.5,'sem quorum')",
            ('agente%d' % i,))
    conn.commit()
    conn.close()
    rc = chk.main(['--post', '--dry', '--work-root', str(work),
                   '--db-path', str(db), '--stdout-json', str(out)])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 2 and doc['votos_gravados'] == 3


# --- controlador: SEM_SINAL so com votos provados --------------------

def test_controlador_sem_sinal_exige_votos():
    t = (RAIZ / 'ops' / 'host'
         / 'controlador-ensaio1-live-demo.ps1').read_text(
             encoding='utf-8-sig')
    i2 = t.index('if($rcDryPost -eq 2){')
    ielse = t.index(
        "elseif($rcDryPost -ne 0){throw 'ENSAIO1_DRY_REPROVADO'}")
    ramo = t[i2:ielse]
    # votos vem do checker --post, nao de inferencia
    assert '.votos_gravados' in ramo
    assert '$script:Diag.votos_gravados=$votosDry' in ramo
    # SEM_SINAL_NA_JANELA (evidencia aceita) so com votos > 0; sem
    # votos o Resultado segue ENSAIO1_INCONCLUSIVO (rc 2)
    assert ("if($stDry -eq 'no_signal_documented' -and "
            "$null -ne $votosDry -and [int]$votosDry -gt 0){") in ramo
    assert "$script:Resultado='ENSAIO1_INCONCLUSIVO'" in ramo


# --- gerador: aguardando_janela nao e falha --------------------------

def test_proxima_reabertura_e_virada_da_hora_mais_folga():
    # meio da hora fechada -> virada seguinte + folga
    assert gerador.proxima_reabertura_ts(3600 * 10 + 1800) == \
        3600 * 11 + gerador.REABERTURA_FOLGA_S
    # logo antes da virada -> a virada que vem, nao a outra
    assert gerador.proxima_reabertura_ts(3600 * 11 - 30) == \
        3600 * 11 + gerador.REABERTURA_FOLGA_S
    # exatamente na virada -> proxima (feed ainda voltando)
    assert gerador.proxima_reabertura_ts(3600 * 11) == \
        3600 * 12 + gerador.REABERTURA_FOLGA_S


# Meia-noite UTC de um dia qualquer; a janela diaria de oferta
# bloqueia 21:00-24:00 UTC e a borda bloqueada e pulada antes da
# coleta (0 votos). Horas abaixo sao UTC.
_DIA = 86400 * 20000


def test_trial_sem_borda_aberta_na_janela_diaria():
    # Retomada da issue 625 dentro da janela diaria: janela
    # restante de 945s so com bordas bloqueadas nao alcanca borda
    # aberta; o retry e o inicio cuja janela cheia alcanca a
    # primeira borda aberta (meia-noite UTC) com folga, nunca a
    # virada da hora ainda fechada.
    agora = _DIA + 22 * 3600 + 28 * 60 + 14
    assert gerador.janela_retomada_s(agora - 855, agora) == 945
    assert not gerador.trial_alcanca_borda_aberta(agora, 945)
    assert not gerador.trial_alcanca_borda_aberta(
        agora, gerador.JANELA_MIGRACAO_S)
    retry = _DIA + 86400 + gerador.FOLGA_POS_BORDA_S \
        - gerador.JANELA_MIGRACAO_S
    assert gerador.proxima_reabertura_ts(agora) == retry
    # No retry a janela cheia alcanca a borda da reabertura.
    assert gerador.trial_alcanca_borda_aberta(
        retry, gerador.JANELA_MIGRACAO_S)
    # Fim de trial inconclusivo dentro da janela diaria reagenda
    # para o mesmo inicio, nao para a proxima virada da hora.
    fim = _DIA + 22 * 3600 + 48 * 60 + 15
    assert gerador.proxima_reabertura_ts(fim) == retry
    # Comecar antes do fechamento sem borda aberta na janela
    # tambem nao alcanca; com borda aberta alcanca.
    assert not gerador.trial_alcanca_borda_aberta(
        _DIA + 20 * 3600 + 50 * 60, gerador.JANELA_MIGRACAO_S)
    assert gerador.trial_alcanca_borda_aberta(
        _DIA + 20 * 3600 + 20 * 60, gerador.JANELA_MIGRACAO_S)
    # Dentro da janela diaria mas com a reabertura na janela do
    # trial, roda normal.
    assert gerador.trial_alcanca_borda_aberta(
        _DIA + 23 * 3600 + 45 * 60, gerador.JANELA_MIGRACAO_S)


def test_main_sem_borda_aberta_nao_roda_trial(tmp_path, monkeypatch):
    (tmp_path / 'COMMIT').write_text(COMMIT, encoding='utf-8')
    agora = _DIA + 22 * 3600 + 28 * 60 + 14
    monkeypatch.setattr(gerador.time, 'time', lambda: agora)
    chamou = []
    monkeypatch.setattr(
        gerador, '_main_gerador',
        lambda *a, **k: chamou.append(1) or 0)
    rc = gerador.main(['--install-dir', str(tmp_path)])
    assert rc == gerador.RC_AGUARDANDO_JANELA
    assert chamou == []
    doc = json.loads((tmp_path / 'work'
                      / 'migracao-evidencia.json').read_text())
    assert doc['status'] == 'aguardando_janela'
    assert doc['rc'] == gerador.RC_AGUARDANDO_JANELA
    assert doc['retry_after_ts'] == (
        _DIA + 86400 + gerador.FOLGA_POS_BORDA_S
        - gerador.JANELA_MIGRACAO_S)
    # nenhum trial/pasta de ensaio criado e nada de HALT
    assert not list((tmp_path / 'work').glob('evidencia-dry-*'))
    assert not list(tmp_path.rglob('HALT_SISTEMA'))
    assert gerador.ler_checkpoint(tmp_path) is None


def test_aguardando_janela_so_inconclusivo_fechado():
    inc = 'ENSAIO1_INCONCLUSIVO'
    assert gerador.aguardando_janela(
        inc, {'motivo_inconclusivo': 'market_closed'})
    assert gerador.aguardando_janela(
        inc, {'motivo_inconclusivo': 'no_signal_documented',
              'votos_gravados': 0})
    # com votos nao e janela fechada: nao mascara outro desfecho
    assert not gerador.aguardando_janela(
        inc, {'motivo_inconclusivo': 'no_signal_documented',
              'votos_gravados': 11})
    # votos desconhecidos nao provam janela fechada (fail-closed)
    assert not gerador.aguardando_janela(
        inc, {'motivo_inconclusivo': 'no_signal_documented'})
    assert not gerador.aguardando_janela(
        inc, {'motivo_inconclusivo': 'no_signal_documented',
              'votos_gravados': None})
    # feed persistente/stop do dono seguem falha com backoff
    for motivo in ('feed_unavailable_persistent', 'stopped_by_owner',
                   'halt_sistema', ''):
        assert not gerador.aguardando_janela(
            inc, {'motivo_inconclusivo': motivo, 'votos_gravados': 0})
    # reprovado/revisao nunca vira aguardando
    for resultado in ('ENSAIO1_REPROVADO', 'ENSAIO1_REVISAO_MANUAL',
                      'ENSAIO1_DRY_OK', 'SEM_SINAL_NA_JANELA', None):
        assert not gerador.aguardando_janela(
            resultado, {'motivo_inconclusivo': 'market_closed'})
    assert not gerador.aguardando_janela(inc, None)


def _instala_fakes(monkeypatch, tmp_path, diag, resultado_linha, rc_ctrl):
    """_main_gerador com controlador falso: escreve log + diag como o
    controlador real e devolve o rc dado. Sem rede/segredo/ordem."""
    boot = types.ModuleType('engine.application.omni_app_bootstrap')
    boot.ALVO_TOKEN = 'alvo'
    boot._ler_token = lambda alvo: 'token-fixture'
    boot.montar_plano = lambda install: {'motor': [
        'pythonw', 'launcher.py', '--service', 'svc',
        '--username', 'user', '--pin', 'x',
        '--llm-service', 'svc-llm', '--llm-username', 'user-llm']}
    cfg = types.ModuleType('engine.api.config_local')
    cfg.derivar_loginid_demo = lambda token: 'pin-fixture'
    launcher = types.ModuleType('scripts.launcher_demo_continuo')
    launcher._PERFIL_ENV_FIXA = {}
    launcher._PERFIL_ENV_POOL_LLM = {}
    launcher.caminho_evidencia = lambda work, commit: (
        work / 'evidence' / commit[:12] / 'ensaio1-dry-evidence.json')
    checker = types.ModuleType('scripts.check_ensaio1_live_demo')
    checker.valida_dry_evidence = lambda *a, **k: ('failed', ['x'])
    # sys.modules E atributo do pacote pai: se outro teste ja importou
    # o modulo real, `from pacote import modulo` usa o atributo.
    import engine.api
    import engine.application
    import scripts
    for nome, mod, pai, atributo in (
            ('engine.application.omni_app_bootstrap', boot,
             engine.application, 'omni_app_bootstrap'),
            ('engine.api.config_local', cfg,
             engine.api, 'config_local'),
            ('scripts.launcher_demo_continuo', launcher,
             scripts, 'launcher_demo_continuo'),
            ('scripts.check_ensaio1_live_demo', checker,
             scripts, 'check_ensaio1_live_demo')):
        monkeypatch.setitem(sys.modules, nome, mod)
        monkeypatch.setattr(pai, atributo, mod, raising=False)
    out_dir = tmp_path / 'work' / 'evidencia-dry-1' / 'out'

    def fake_popen(cmd, stdout=None, stderr=None, env=None,
                   cwd=None, **kwargs):
        (out_dir / 'controlador-ensaio1-diag.json').write_text(
            json.dumps(diag), encoding='utf-8')
        stdout.write((resultado_linha + '\n').encode('utf-8'))
        return types.SimpleNamespace(
            pid=1, wait=lambda timeout=None: rc_ctrl)

    monkeypatch.setattr(gerador.subprocess, 'Popen', fake_popen)
    (tmp_path / 'COMMIT').write_text(COMMIT, encoding='utf-8')
    return out_dir


def test_gerador_janela_fechada_rc_aguardando_sem_halt(
        tmp_path, monkeypatch, capsys):
    out_dir = _instala_fakes(
        monkeypatch, tmp_path,
        {'motivo_inconclusivo': 'no_signal_documented',
         'votos_gravados': 0},
        'ENSAIO1_INCONCLUSIVO', 2)
    rc = gerador._main_gerador(tmp_path, out_dir=out_dir)
    assert rc == gerador.RC_AGUARDANDO_JANELA
    doc = json.loads(capsys.readouterr().out)
    assert doc['status'] == 'aguardando_janela'
    # retry sem backoff de falha: virada da hora + folga fora da
    # janela diaria, ou inicio que alcanca a primeira borda aberta
    assert doc['retry_after_ts'] % 3600 == gerador.REABERTURA_FOLGA_S \
        or gerador.trial_alcanca_borda_aberta(
            doc['retry_after_ts'], gerador.JANELA_MIGRACAO_S)
    # evidence intocada e nenhum HALT gravado
    assert not (tmp_path / 'evidence').exists()
    assert not list(tmp_path.rglob('HALT_SISTEMA'))


def test_gerador_inconclusivo_com_votos_segue_falha(
        tmp_path, monkeypatch, capsys):
    out_dir = _instala_fakes(
        monkeypatch, tmp_path,
        {'motivo_inconclusivo': 'no_signal_documented',
         'votos_gravados': 11},
        'ENSAIO1_INCONCLUSIVO', 2)
    rc = gerador._main_gerador(tmp_path, out_dir=out_dir)
    assert rc == 1
    assert json.loads(capsys.readouterr().out)['status'] == \
        'dry_nao_aceito'


def test_main_aguardando_grava_status_proprio(tmp_path, monkeypatch):
    (tmp_path / 'COMMIT').write_text(COMMIT, encoding='utf-8')
    monkeypatch.setattr(
        gerador, '_main_gerador',
        lambda install, janela_s=None, out_dir=None:
        gerador.RC_AGUARDANDO_JANELA)
    monkeypatch.setattr(
        gerador, 'trial_alcanca_borda_aberta', lambda *a: True)
    rc = gerador.main(['--install-dir', str(tmp_path)])
    assert rc == gerador.RC_AGUARDANDO_JANELA
    doc = json.loads((tmp_path / 'work'
                      / 'migracao-evidencia.json').read_text())
    assert doc['status'] == 'aguardando_janela'
    assert doc['rc'] == gerador.RC_AGUARDANDO_JANELA
    assert doc['retry_after_ts'] % 3600 == gerador.REABERTURA_FOLGA_S \
        or gerador.trial_alcanca_borda_aberta(
            doc['retry_after_ts'], gerador.JANELA_MIGRACAO_S)
    # nao e checkpoint de retomada: proxima rodada e janela cheia
    assert gerador.ler_checkpoint(tmp_path) is None


# --- bandeja: rc aguardando reagenda sem backoff de falha ------------

def test_bandeja_rc_aguardando_reagenda_sem_backoff():
    t = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(
        encoding='ascii')
    j = t.index('function Vigiar-Motor')
    vigia = t[j:t.index('$timerMotor=', j)]
    i4 = vigia.index('elseif($rcMigracao -eq 4){')
    ielse = vigia.index('# Bug 37: retry com backoff exponencial', i4)
    ramo = vigia[i4:ielse]
    # reagenda para o retry_after_ts do gerador (a janela diaria
    # nao reabre na virada da hora), com fallback para logo apos a
    # virada da hora, e alinha o respawn
    assert 'retry_after_ts' in ramo
    assert 'FromUnixTimeSeconds($retryTs)' in ramo
    assert 'AddHours($agoraMig.Hour+1).AddMinutes(1)' in ramo
    assert '$script:proximoRespawn=$script:proximaMigracao' in ramo
    # nao incrementa tentativas de falha nem usa espera exponencial
    assert 'migracaoTentativas++' not in ramo
    assert 'esperaMig' not in ramo
    # falha real segue no backoff do bug 37
    assert '$script:migracaoTentativas++' in vigia[ielse:]


# --- painel: aguardando_janela visivel com falta ---------------------

def test_painel_aguardando_janela_com_falta(tmp_path):
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps({'symbol': 'frxEURJPY', 'ts_epoch': 1000.0,
                    'gate_reason': 'analise_continua_sem_quorum',
                    't_ciclo_s': 9.0,
                    'timing_etapas_s': {'coleta_s': 10.0}}) + '\n',
        encoding='utf-8')
    (tmp_path / 'migracao-evidencia.json').write_text(json.dumps(
        {'status': 'aguardando_janela', 'rc': 4, 'ts': 1000,
         'retry_after_ts': 3660}), encoding='utf-8')
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=1020.0)
    mig = out['migracao_evidencia']
    assert mig['status'] == 'aguardando_janela'
    assert mig['etapa'] == 'aguardando_janela'
    assert mig['falta_s'] == 2640.0
    assert out['estado_robo'] == 'migrando_evidencia'
    assert out['live'] is False
