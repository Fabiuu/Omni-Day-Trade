"""Checagem de presenca de credenciais do DRY: so booleano, nunca valor."""
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import checa_credenciais_dry as cc  # noqa: E402

SEGREDOS = {'valor-deriv-123', 'valor-llm-groq-abc', 'valor-llm-or-xyz',
            'valor-fx-777', 'valor-relay-555', 'valor-backup-999'}

ENV = {'ODT_CFG_SERVICE': 'svc-deriv', 'ODT_CFG_USERNAME': 'usr-deriv',
       'ODT_CFG_LLM_SERVICE': 'svc-llm',
       'AI_PROVIDERS_CHAIN': 'groq,openrouter,nvidia',
       'AI_LLM_USERNAMES_GROQ': 'groq-1',
       'AI_LLM_USERNAMES_OPENROUTER': 'openrouter-1, openrouter-2',
       'ODT_CFG_LLM_USERNAME': 'nv-legado'}


def _cofre(faltam=()):
    segredos = ['valor-deriv-123', 'valor-llm-groq-abc', 'valor-llm-or-xyz',
                'valor-fx-777', 'valor-relay-555']

    def ler(svc, usr):
        if (svc, usr) in faltam:
            return None
        return segredos[hash((svc, usr)) % len(segredos)]
    return ler


def test_alvos_vem_do_env_e_das_constantes_por_nome():
    alvos = cc.monta_alvos(ENV, 'svc-fx', 'usr-fx')
    chaves = [(g, s, u) for g, s, u in alvos]
    assert ('DERIV', 'svc-deriv', 'usr-deriv') in chaves
    assert ('LLM/groq', 'svc-llm', 'groq-1') in chaves
    assert ('LLM/openrouter', 'svc-llm', 'openrouter-2') in chaves
    # nvidia cai no legado ODT_CFG_LLM_USERNAME
    assert ('LLM/nvidia', 'svc-llm', 'nv-legado') in chaves
    assert ('FXNEWSBIAS', 'svc-fx', 'usr-fx') in chaves
    for u in ('supabase_url', 'supabase_key', 'hmac_secret'):
        assert ('RELAY', 'ODT_CFG_RELAY', u) in chaves


def test_nenhum_valor_sai_e_tudo_presente_da_rc_0():
    out = io.StringIO()
    rc = cc.checa(cc.monta_alvos(ENV, 'svc-fx', 'usr-fx'), _cofre(),
                  lambda alvo: 'valor-backup-999', ENV, out)
    txt = out.getvalue()
    assert rc == 0 and 'AUSENTE' not in txt
    assert txt.count('presente') >= 9
    for sg in SEGREDOS:
        assert sg not in txt
    assert 'BACKUP OmniDayTrade/BackupSenha: presente' in txt


def test_ausente_vira_linha_ausente_e_rc_4_sem_valor():
    faltam = {('svc-llm', 'openrouter-2'), ('ODT_CFG_RELAY', 'hmac_secret')}
    out = io.StringIO()
    rc = cc.checa(cc.monta_alvos(ENV, 'svc-fx', 'usr-fx'), _cofre(faltam),
                  lambda alvo: None, ENV, out)
    txt = out.getvalue()
    assert rc == 4
    assert 'LLM/openrouter svc-llm/openrouter-2: AUSENTE' in txt
    assert 'RELAY ODT_CFG_RELAY/hmac_secret: AUSENTE' in txt
    assert 'BACKUP OmniDayTrade/BackupSenha: AUSENTE' in txt
    for sg in SEGREDOS:
        assert sg not in txt


def test_backup_fallback_por_env_e_erro_do_cofre_vira_ausente():
    def estoura(*a):
        raise RuntimeError('valor-backup-999')
    out = io.StringIO()
    env = dict(ENV, OMNI_BACKUP_PASS='valor-backup-999')
    rc = cc.checa([('DERIV', 'a', 'b')], estoura, estoura, env, out)
    txt = out.getvalue()
    assert rc == 4 and 'DERIV a/b: AUSENTE' in txt
    assert 'presente (env_fallback)' in txt
    assert 'valor-backup-999' not in txt


def test_servico_ou_usuario_vazio_e_ausente_sem_consultar_o_cofre():
    chamadas = []

    def ler(svc, usr):
        chamadas.append((svc, usr))
        return 'x'
    out = io.StringIO()
    cc.checa([('DERIV', '', 'u'), ('DERIV', 's', '')], ler,
             lambda a: 'x', {}, out)
    assert chamadas == []
    assert out.getvalue().count('AUSENTE') == 2


def test_alvos_genericos_so_booleano():
    out = io.StringIO()
    vistos = []

    def ler(alvo):
        vistos.append(alvo)
        return None if alvo.endswith('DriveToken') else 'valor-backup-999'
    rc = cc.checa([], lambda a, b: 'x', ler, {}, out)
    txt = out.getvalue()
    assert rc == 4
    assert 'GENERICO OmniDayTrade/DerivTokenDemo: presente' in txt
    assert 'GENERICO OmniDayTrade/DriveToken: AUSENTE' in txt
    assert 'valor-backup-999' not in txt
    assert 'OmniDayTrade/DerivTokenReal' not in vistos
