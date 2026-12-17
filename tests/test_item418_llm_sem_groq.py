"""Item 418 revogado (ordem do dono): Groq free volta ao roteamento
como fallback de alocacao pequena (ultimo da cadeia); provedores
pagos seguem bloqueados e a falha fechada segue com erro claro."""
from pathlib import Path

import pytest

from engine.application import omni_app_bootstrap as boot

RAIZ = Path(__file__).resolve().parents[1]
SUP = (RAIZ / 'ops' / 'host' / 'supervisor_producao.ps1').read_text(
    encoding='utf-8')
LAN = (RAIZ / 'scripts' / 'launcher_demo_continuo.py').read_text(
    encoding='utf-8')


def test_pool_fixo_tem_groq_por_ultimo():
    # groq-1 entra como fallback (ultimo); rotas free seguem no pool
    assert boot._USUARIOS_POOL_FIXO[-1] == 'groq-1'
    for u in ('nvidia-1', 'gemini-1', 'gemini-2', 'openrouter-1'):
        assert u in boot._USUARIOS_POOL_FIXO
    assert 'groq' in boot._PROVEDORES_FREE
    assert 'groq' not in boot._PROVEDORES_BLOQUEADOS
    assert 'groq-1' in boot._LABELS_FREE_CONHECIDOS


def test_erro_claro_na_falha_fechada(tmp_path):
    # a falha fechada NOMEIA a cadeia tentada, em ordem (codigo real)
    with pytest.raises(boot.SemConfigLLM) as exc:
        boot._labels_llm({}, tmp_path)
    msg = str(exc.value)
    assert 'labels_llm_ausentes' in msg
    assert 'servico fixo' in msg and 'OmniDayTrade/LLM' in msg
    assert 'ODT_CFG_LLM_SERVICE' in msg and 'llm-labels.json' in msg


def test_supervisor_resolve_groq_por_ultimo():
    # groq entra por ultimo na cadeia default, com usuario/modelos
    assert "'nvidia,gemini,openrouter,groq'" in SUP
    assert 'AI_LLM_USERNAMES_GROQ' in SUP
    assert 'AI_MODELS_GROQ' in SUP
    assert 'openai/gpt-oss-20b' in SUP


def test_launcher_resolve_groq_por_ultimo():
    assert "'AI_PROVIDERS_CHAIN': 'nvidia,gemini,openrouter,groq'" in LAN
    assert "'AI_LLM_USERNAMES_GROQ': 'groq-1'" in LAN
    assert "'AI_MODELS_GROQ':" in LAN
    assert 'openai/gpt-oss-120b' in LAN


class _CredFalso:
    """windows_credential de mentira: mapa alvo->segredo; alvo ausente
    devolve None; 'quebrado' simula CM ilegivel."""

    def __init__(self, entradas=None, quebrado=False):
        self.entradas = entradas or {}
        self.quebrado = quebrado

    def ler_credencial(self, alvo):
        if self.quebrado:
            raise OSError('cm ilegivel')
        return self.entradas.get(alvo)


def test_label_groq_com_credencial_viva_resolve(tmp_path):
    # item 418 revogado: label groq-1 com credencial viva resolve
    cred = _CredFalso({'groq-1@svc-x': 'k', 'gemini-1@svc-x': 'k'})
    env = {'ODT_CFG_LLM_SERVICE': 'svc-x', 'ODT_CFG_LLM_USERNAME': 'groq-1'}
    assert boot._labels_llm(env, tmp_path, cred=cred) == ('svc-x', 'groq-1')


def test_label_groq_sem_credencial_viva_falha_fechado(tmp_path):
    cred = _CredFalso({})
    env = {'ODT_CFG_LLM_SERVICE': 'svc-x', 'ODT_CFG_LLM_USERNAME': 'groq-1'}
    with pytest.raises(boot.SemConfigLLM):
        boot._labels_llm(env, tmp_path, cred=cred)


def test_label_sem_credencial_viva_pula(tmp_path):
    # rota sem credencial viva tambem pula pro proximo vivo
    cred = _CredFalso({'openrouter-1@svc-y': 'k'})
    env = {'ODT_CFG_LLM_SERVICE': 'svc-y', 'ODT_CFG_LLM_USERNAME': 'nvidia-1'}
    assert boot._labels_llm(env, tmp_path, cred=cred) == ('svc-y', 'openrouter-1')


def test_labels_ausente_e_env_presente(tmp_path):
    # sem labels.json e com env nao-groq: a env vale (CM ilegivel nao
    # impede; a leitura do runner falha fechada depois se faltar)
    cred = _CredFalso(quebrado=True)
    env = {'ODT_CFG_LLM_SERVICE': 'svc-y', 'ODT_CFG_LLM_USERNAME': 'gemini-2'}
    assert boot._labels_llm(env, tmp_path, cred=cred) == ('svc-y', 'gemini-2')


def test_labels_json_apontando_groq_resolve(tmp_path):
    (tmp_path / 'llm-labels.json').write_text(
        '{"llm_service": "svc-z", "llm_username": "groq-1"}')
    cred = _CredFalso({'groq-1@svc-z': 'k'})
    assert boot._labels_llm({}, tmp_path, cred=cred) == ('svc-z', 'groq-1')


def test_servico_fixo_devolve_o_username_que_bateu():
    cred = _CredFalso({'gemini-1@OmniDayTrade/LLM': 'k'})
    assert boot._labels_llm({}, None, cred=cred) == (
        'OmniDayTrade/LLM', 'gemini-1')


def test_fallback_nunca_entra_em_provedor_pago(tmp_path):
    # ordem expressa do dono: a cadeia NUNCA entra em provedor pago.
    # Label pago (anthropic-1/openai-1) COM credencial viva tambem pula
    # para o proximo free vivo do pool no mesmo servico.
    cred = _CredFalso({'anthropic-1@svc-p': 'k', 'gemini-2@svc-p': 'k'})
    env = {'ODT_CFG_LLM_SERVICE': 'svc-p',
           'ODT_CFG_LLM_USERNAME': 'anthropic-1'}
    assert boot._labels_llm(env, tmp_path, cred=cred) == ('svc-p', 'gemini-2')
    # e sem nenhum free vivo: falha fechada (nunca o pago)
    cred2 = _CredFalso({'anthropic-1@svc-p': 'k'})
    with pytest.raises(boot.SemConfigLLM):
        boot._labels_llm(env, tmp_path, cred=cred2)
    # todo username do pool deriva para provedor FREE (allowlist)
    for u in boot._USUARIOS_POOL_FIXO:
        assert boot._provedor_do_label(u) in boot._PROVEDORES_FREE


def test_log_da_falha_fechada_nao_vaza_username_nem_segredo(tmp_path):
    # o erro NOMEIA a cadeia tentada, mas NUNCA o username do label
    # pulado nem qualquer segredo lido do CM
    cred = _CredFalso({'anthropic-1@svc-x': 'SEGREDO_SUPER_SIGILOSO'})
    env = {'ODT_CFG_LLM_SERVICE': 'svc-x', 'ODT_CFG_LLM_USERNAME': 'anthropic-1'}
    with pytest.raises(boot.SemConfigLLM) as exc:
        boot._labels_llm(env, tmp_path, cred=cred)
    msg = str(exc.value)
    assert 'SEGREDO_SUPER_SIGILOSO' not in msg
    assert 'anthropic-1' not in msg
    assert 'svc-x' not in msg
    # a main do bootstrap imprime so a FLAG, nunca o texto da excecao
    import json as _json
    from io import StringIO
    import contextlib
    buf = StringIO()
    with contextlib.redirect_stdout(buf):
        rc = boot.main(['--install-dir', str(tmp_path)])
    saida = buf.getvalue()
    assert 'SEGREDO_SUPER_SIGILOSO' not in saida
    assert 'anthropic-1' not in saida
    try:
        _json.loads(saida)
    except ValueError:
        raise AssertionError('saida do bootstrap nao e JSON')


def test_label_desconhecido_aceito_com_aviso_1x_sem_segredo(tmp_path, capsys):
    # ordem expressa do dono: label DESCONHECIDO (fora da lista de free
    # conhecidos, fora dos bloqueados) e ACEITO mas loga AVISO 1x por
    # spawn, so o provedor derivado, nunca segredo
    boot._AVISO_LABEL_REGISTRADO = False
    cred = _CredFalso(quebrado=True)
    env = {'ODT_CFG_LLM_SERVICE': 'svc-n',
           'ODT_CFG_LLM_USERNAME': 'provedor_novo-1'}
    assert boot._labels_llm(env, tmp_path, cred=cred) == (
        'svc-n', 'provedor_novo-1')
    # 1x por spawn: segunda resolucao NAO repete o aviso
    assert boot._labels_llm(env, tmp_path, cred=cred) == (
        'svc-n', 'provedor_novo-1')
    err = capsys.readouterr().err
    assert err.count('aviso=label_llm_desconhecido') == 1
    assert 'provedor=provedor_novo' in err
    assert 'provedor_novo-1' not in err  # label completo nao sai no log
    # o prefixo logado e SEMPRE um token curto: corta no primeiro
    # '-' ou ':' e tem teto - nunca vaza nome de conta (ordem do dono)
    assert boot._provedor_do_label('ProvedorX:conta-secretissima') == 'provedorx'
    assert boot._provedor_do_label('provedor-muito-longo-de-mais-1') == 'provedor'
    tok = boot._provedor_do_label('provedorcompostosemseparadoreslongodemaisp')
    assert len(tok) <= 16 and '-' not in tok and ':' not in tok
    boot._AVISO_LABEL_REGISTRADO = False
    cred3 = _CredFalso(quebrado=True)
    env3 = {'ODT_CFG_LLM_SERVICE': 'svc-c',
            'ODT_CFG_LLM_USERNAME': 'Conta:DoFulano-9'}
    boot._labels_llm(env3, tmp_path, cred=cred3)
    err3 = capsys.readouterr().err
    assert 'dofulano' not in err3.lower()
    assert 'provedor=conta ' in err3
    # nemotron-3-ultra e FREE CONHECIDO: sem aviso
    boot._AVISO_LABEL_REGISTRADO = False
    cred2 = _CredFalso({'nemotron-3-ultra@svc-pc': 'SEGREDO_X'})
    env2 = {'ODT_CFG_LLM_SERVICE': 'svc-pc',
            'ODT_CFG_LLM_USERNAME': 'nemotron-3-ultra'}
    assert boot._labels_llm(env2, tmp_path, cred=cred2) == (
        'svc-pc', 'nemotron-3-ultra')
    err2 = capsys.readouterr().err
    assert 'aviso=label_llm_desconhecido' not in err2
    assert 'SEGREDO_X' not in err2
    # a lista de free conhecidos cobre os labels em uso
    for u in ('nvidia-1', 'gemini-1', 'gemini-2', 'openrouter-1',
              'groq-1', 'nemotron-3-ultra'):
        assert u in boot._LABELS_FREE_CONHECIDOS


def test_campo_chave_groq_setup_e_configuracoes():
    # campo da chave Groq existe no setup/configuracoes (engrenagem)
    # e grava no cofre como groq-1; nenhum segredo no repo
    from engine.api import config_local
    assert config_local._ALVOS_SEGREDOS['llm-groq'] == (
        'groq-1@OmniDayTrade/LLM', 'groq-1')
    ui = (RAIZ / 'web' / 'app' / 'config'
          / 'config-extras.tsx').read_text(encoding='utf-8')
    assert 'nome="llm-groq"' in ui
