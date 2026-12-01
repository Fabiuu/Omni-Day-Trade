"""O perfil fixo liga a contagem por provedor (so log) e o spawn a leva."""
from scripts.launcher_demo_continuo import _PERFIL_ENV_FIXA


def test_perfil_liga_contagem_por_provedor():
    assert _PERFIL_ENV_FIXA['ODT_LOG_CONTAGEM_PROVEDOR'] == '1'


def test_flag_so_de_log_nao_e_de_decisao():
    # a flag so aparece em log/whitelist, nunca em seletor/gate
    import pathlib
    raiz = pathlib.Path(__file__).resolve().parents[1]
    for rel in ('engine/agents/directional_selection.py',
                'engine/application/forex_demo_dispatch_kernel.py'):
        assert 'LOG_CONTAGEM_PROVEDOR' not in (raiz / rel).read_text(
            encoding='utf-8')


def test_perfil_liga_motivo_e_saude_por_agente_e_nao_timeout_teto():
    assert _PERFIL_ENV_FIXA['ODT_MOTIVO_VOTO'] == '1'
    assert _PERFIL_ENV_FIXA['ODT_SAUDE_POR_AGENTE'] == '1'
    for k in ('ODT_TIMEOUT_AGENTE', 'ODT_TETO_TOKENS_AGENTE',
              'ODT_ESFORCO_AGENTE', 'ODT_LLM_TOP_N_REAL',
              'ODT_SONDA_PAUSA_CONTRATO'):
        assert k not in _PERFIL_ENV_FIXA
