"""v22x37zv: cada flag entra no perfil fixo do launcher so depois do dry
aprovado (decisão registrada). Dry 1 verde 16:45: STOOQ_FNG e ATLAS_CALIBRA; dry 2 verde 17:00
(Driver, relay do parent): ATLAS_MOEDAS.
As demais seguem FORA ate o proprio dry."""
import scripts.launcher_demo_continuo as L

APROVADAS = {'ODT_FEED_WARMUP', 'ODT_ATLAS_USD_FEED',
             'ODT_APRENDIZADO_LLM', 'ODT_STOOQ_FNG', 'ODT_ATLAS_CALIBRA',
             'ODT_ATLAS_MOEDAS', 'ODT_APRENDIZADO_NUMERICO',
             'ODT_PRE_TREINO', 'ODT_GRAFICO'}
AINDA_FORA = ()


def test_perfil_fixo_tem_as_aprovadas_em_1():
    for k in APROVADAS:
        assert L._PERFIL_ENV_FIXA[k] == '1'


def test_flags_ainda_sem_dry_nao_entram():
    for k in AINDA_FORA:
        assert k not in L._PERFIL_ENV_FIXA


def test_nenhum_segredo_nem_conf_baixa_no_perfil():
    chaves = ' '.join(L._PERFIL_ENV_FIXA).lower()
    for ruim in ('token', 'secret', 'pin', 'key', 'conf_min'):
        assert ruim not in chaves
    # update1: 'real' como substring dava falso positivo em
    # ODT_VOTOS_LOG_REAL (flag de log, assistente 30/11); a proibicao real
    # e de flags de ORDEM REAL, por nome exato.
    for proibida in ('odt_real', 'odt_e105'):
        assert proibida not in chaves.split()
