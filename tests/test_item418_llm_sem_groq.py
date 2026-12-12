"""Item 418 (ordem expressa do dono): Groq morto para inferencia e
removido - a resolucao NUNCA cai no groq-1; o fallback segue em ordem
(servico fixo -> env -> llm-labels.json) e falha fechado com erro
claro. Nao e cortar provedor: e o estado vigente."""
from pathlib import Path

import pytest

from engine.application import omni_app_bootstrap as boot

RAIZ = Path(__file__).resolve().parents[1]
SUP = (RAIZ / 'ops' / 'host' / 'supervisor_producao.ps1').read_text(
    encoding='utf-8')
LAN = (RAIZ / 'scripts' / 'launcher_demo_continuo.py').read_text(
    encoding='utf-8')


def test_pool_fixo_nunca_tem_groq():
    assert 'groq-1' not in boot._USUARIOS_POOL_FIXO
    # rotas free vivas seguem no pool (nada de cortar funcionalidade)
    for u in ('nvidia-1', 'gemini-1', 'gemini-2', 'openrouter-1'):
        assert u in boot._USUARIOS_POOL_FIXO


def test_erro_claro_na_falha_fechada(tmp_path):
    # a falha fechada NOMEIA a cadeia tentada, em ordem (codigo real)
    with pytest.raises(boot.SemConfigLLM) as exc:
        boot._labels_llm({}, tmp_path)
    msg = str(exc.value)
    assert 'labels_llm_ausentes' in msg
    assert 'servico fixo' in msg and 'OmniDayTrade/LLM' in msg
    assert 'ODT_CFG_LLM_SERVICE' in msg and 'llm-labels.json' in msg


def test_supervisor_nunca_resolve_groq_por_padrao():
    # o default da cadeia nao lista groq
    assert "'groq,nvidia" not in SUP
    assert "'nvidia,gemini,openrouter'" in SUP
    # e nenhum default de usuario/modelo groq e semeado no ambiente
    assert 'AI_LLM_USERNAMES_GROQ' not in SUP
    assert 'AI_MODELS_GROQ' not in SUP


def test_launcher_nunca_resolve_groq_por_padrao():
    assert "'AI_PROVIDERS_CHAIN': 'nvidia,gemini,openrouter'" in LAN
    assert "'AI_PROVIDERS_CHAIN': 'groq" not in LAN
    # nenhuma SEMEADURA default de usuario/modelo groq no perfil
    assert "'AI_LLM_USERNAMES_GROQ':" not in LAN
    assert "'AI_MODELS_GROQ':" not in LAN
    # a rota opt-in qwen/groq (ODT_POLICY_CADEIA) segue dormente e
    # falha fechada: sem usuarios groq semeados, nenhum cliente groq
    # nasce (a LEITURA env.get so existe no caminho opt-in)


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


def test_label_groq_pula_pro_proximo_free_vivo(tmp_path):
    # ordem expressa do dono: label que resolve pra Groq PULA para o
    # proximo provedor free vivo MESMO servico (pool em ordem)
    cred = _CredFalso({'groq-1@svc-x': 'k', 'gemini-1@svc-x': 'k'})
    env = {'ODT_CFG_LLM_SERVICE': 'svc-x', 'ODT_CFG_LLM_USERNAME': 'groq-1'}
    assert boot._labels_llm(env, tmp_path, cred=cred) == ('svc-x', 'gemini-1')


def test_label_groq_sem_nenhuma_viva_falha_fechado(tmp_path):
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


def test_labels_json_apontando_groq_pula(tmp_path):
    (tmp_path / 'llm-labels.json').write_text(
        '{"llm_service": "svc-z", "llm_username": "groq-1"}')
    cred = _CredFalso({'nvidia-1@svc-z': 'k'})
    assert boot._labels_llm({}, tmp_path, cred=cred) == ('svc-z', 'nvidia-1')


def test_servico_fixo_devolve_o_username_que_bateu():
    cred = _CredFalso({'gemini-1@OmniDayTrade/LLM': 'k'})
    assert boot._labels_llm({}, None, cred=cred) == (
        'OmniDayTrade/LLM', 'gemini-1')
