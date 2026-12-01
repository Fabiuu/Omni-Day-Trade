"""A tabela docs/FLAGS_OPT_IN.md e gerada do codigo; as flags novas do
pacote 5 ficam FORA do perfil; toda flag do perfil aparece na tabela."""
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
import inventario_flags as inv  # noqa: E402

FORA_DO_PERFIL = ('ODT_RECONCILIA_UNKNOWN',
                  # ODT_MEMORIA_CONSOLIDADA saiu: LIGADA no perfil no
                  # 1o update (decisão registrada.
                  'ODT_RESERVA_FALLBACK_PCT', 'ODT_TIMEOUT_AGENTE',
                  'ODT_TETO_TOKENS_AGENTE', 'ODT_ESFORCO_AGENTE',
                  'ODT_LLM_TOP_N_REAL', 'ODT_SONDA_PAUSA_CONTRATO')


def test_tabela_igual_a_geracao():
    atual = (RAIZ / 'docs' / 'FLAGS_OPT_IN.md').read_text(encoding='utf-8')
    assert atual == inv.gera(RAIZ)


def test_flags_novas_fora_do_perfil_e_perfil_na_tabela():
    lidas, _ = inv.coleta(RAIZ)
    perf = inv.perfil(RAIZ)
    for f in FORA_DO_PERFIL:
        assert f in lidas and f not in perf, f
    for f in perf:
        if f.startswith('ODT_'):
            assert f in lidas, f


def test_toda_nota_aponta_flag_existente():
    lidas, _ = inv.coleta(RAIZ)
    assert set(inv.notas(RAIZ)) <= set(lidas)
