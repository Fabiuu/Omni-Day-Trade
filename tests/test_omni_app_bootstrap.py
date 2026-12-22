# v22x35.1 (decisão registrada, opcao a): bootstrap do app instalado na
# host. Sem rede/Windows: ler/validar injetados. Pinos: sem token
# = SemToken; evidencia ausente/legada = migracao automatica pedida
# no plano (bug 17, motor segurado pela bandeja ate a prova nova);
# token NUNCA no plano; commit do arquivo COMMIT (40 hex).
import json

import pytest

from engine.application import omni_app_bootstrap as boot

TOKEN = 'AbC123tokenDemoXyZ'
LOGINID = 'VRTC1234567'
COMMIT = '9' * 40


def _ler_ok(alvo):
    assert alvo == boot.ALVO_TOKEN
    return TOKEN


def _val_ok(token):
    assert token == TOKEN
    return {'loginid': LOGINID, 'moeda': 'USD'}


@pytest.fixture()
def instalacao(tmp_path):
    (tmp_path / 'app' / 'scripts').mkdir(parents=True)
    (tmp_path / 'app' / 'ops' / 'painel').mkdir(parents=True)
    (tmp_path / 'work').mkdir()
    (tmp_path / 'data').mkdir()
    (tmp_path / 'evidence').mkdir()
    (tmp_path / 'evidence' / 'dry-evidence.json').write_text('{}')
    (tmp_path / 'COMMIT').write_text(COMMIT)
    return tmp_path


ENV_LLM = {'ODT_CFG_LLM_SERVICE': 'ODT_CFG_LLM_SERVICE',
           'ODT_CFG_LLM_USERNAME': 'nvidia-teste'}


def test_plano_completo(instalacao):
    plano = boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                              env=dict(ENV_LLM))
    motor = plano['motor']
    assert motor[0].endswith('pythonw.exe')
    assert 'launcher_demo_continuo.py' in motor[1]
    for esperado in ('--runner-commit', COMMIT, '--pin', LOGINID,
                     '--service', boot.ALVO_TOKEN,
                     '--username', boot.USUARIO_TOKEN,
                     'dry-evidence.json', 'omni.db'):
        assert any(esperado in arg for arg in motor), esperado
    # v22x35.1 (Driver 22:21): labels LLM da maquina no argv do motor
    i = motor.index('--llm-service')
    assert motor[i + 1] == 'ODT_CFG_LLM_SERVICE'
    j = motor.index('--llm-username')
    assert motor[j + 1] == 'nvidia-teste'
    assert 'relay_demo_continuo.py' in plano['relay'][1]
    assert plano['pin_mascarado'] == 'VRTC***67'
    # O token NUNCA aparece no plano (nem serializado).
    assert TOKEN not in json.dumps(plano)


def test_sem_labels_llm_fail_closed(instalacao):
    with pytest.raises(boot.SemConfigLLM):
        boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                          env={})
    with pytest.raises(boot.SemConfigLLM):
        boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                          env={'ODT_CFG_LLM_SERVICE': 'svc'})


def test_labels_do_arquivo_do_payload(instalacao):
    # registro: app pelo Explorer/logon NAO herda as envs; o
    # payload leva llm-labels.json (gravado no build).
    (instalacao / 'llm-labels.json').write_text(
        '{"llm_service": "svc-arq", "llm_username": "usr-arq"}')
    plano = boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                              env={})
    i = plano['motor'].index('--llm-service')
    assert plano['motor'][i + 1] == 'svc-arq'
    j = plano['motor'].index('--llm-username')
    assert plano['motor'][j + 1] == 'usr-arq'


def test_env_ganha_do_arquivo(instalacao):
    (instalacao / 'llm-labels.json').write_text(
        '{"llm_service": "svc-arq", "llm_username": "usr-arq"}')
    plano = boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                              env=dict(ENV_LLM))
    i = plano['motor'].index('--llm-service')
    assert plano['motor'][i + 1] == 'ODT_CFG_LLM_SERVICE'


def test_news_repasse_so_quando_presente(instalacao):
    env = dict(ENV_LLM)
    env['ODT_FOREX_NEWS_DB'] = r'C:\news\news.sqlite'
    plano = boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                              env=env)
    i = plano['motor'].index('--news-db')
    assert plano['motor'][i + 1] == r'C:\news\news.sqlite'
    assert '--news-status' not in plano['motor']
    plano2 = boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                               env=dict(ENV_LLM))
    assert '--news-db' not in plano2['motor']


def test_cli_sem_config_llm_sinaliza_sem_vazar(instalacao, capsys,
                                               monkeypatch):
    for v in ('ODT_CFG_LLM_SERVICE', 'ODT_CFG_LLM_USERNAME'):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(boot, '_ler_token', lambda alvo: TOKEN)
    monkeypatch.setattr(boot, '_validar', _val_ok)
    rc = boot.main(['--install-dir', str(instalacao)])
    assert rc == 0
    saida = json.loads(capsys.readouterr().out)
    assert saida == {'sem_config_llm': True}


def test_sem_token_levanta_sem_token(instalacao):
    with pytest.raises(boot.SemToken):
        boot.montar_plano(instalacao, ler=lambda alvo: None,
                          validar=_val_ok)


def test_conta_real_propaga_recusa(instalacao):
    from engine.api.config_local import _ContaNaoDemo

    def nao_demo(token):
        raise _ContaNaoDemo()
    with pytest.raises(_ContaNaoDemo):
        boot.montar_plano(instalacao, ler=_ler_ok, validar=nao_demo,
                          env=dict(ENV_LLM))


def test_evidencia_ausente_pede_migracao_automatica(instalacao):
    # Bug 17: antes era RuntimeError terminal e ninguem gerava a
    # evidencia; agora o plano pede a migracao e a bandeja gera.
    (instalacao / 'evidence' / 'dry-evidence.json').unlink()
    plano = boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                              env=dict(ENV_LLM))
    assert plano['evidencia_migracao']['precisa'] is True
    assert plano['evidencia_migracao']['motivos'] == ['evidencia_ausente']
    assert TOKEN not in json.dumps(plano)


def test_commit_ausente_ou_invalido(instalacao):
    (instalacao / 'COMMIT').unlink()
    with pytest.raises(RuntimeError, match='commit'):
        boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                          env=dict(ENV_LLM))
    (instalacao / 'COMMIT').write_text('curto')
    with pytest.raises(RuntimeError, match='commit'):
        boot.montar_plano(instalacao, ler=_ler_ok, validar=_val_ok,
                          env=dict(ENV_LLM))


def test_cli_sem_token_e_erro_nunca_vazam_segredo(instalacao, capsys):
    rc = boot.main(['--install-dir', str(instalacao)])
    assert rc == 1
    saida = json.loads(capsys.readouterr().out)
    assert saida == {'erro': 'RuntimeError'}  # _ler_token real off-Windows
    assert TOKEN not in json.dumps(saida)
