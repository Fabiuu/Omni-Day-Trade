"""Guarda do perfil: as flags de aprendizado ligadas no launcher sao
exatamente as documentadas em docs/FLAGS_APRENDIZADO_NO_PERFIL.md."""
import pathlib

from scripts.launcher_demo_continuo import _PERFIL_ENV_FIXA

RAIZ = pathlib.Path(__file__).resolve().parents[1]
ESPERADAS = {'ODT_APRENDIZADO_LLM', 'ODT_APRENDIZADO_NUMERICO',
             'ODT_PRE_TREINO', 'ODT_GRAFICO', 'ODT_STOOQ_FNG'}


def test_flags_de_aprendizado_do_perfil_sao_as_documentadas():
    ligadas = {k for k, v in _PERFIL_ENV_FIXA.items()
               if v == '1' and any(
                   s in k for s in ('APRENDIZADO', 'PRE_TREINO', 'GRAFICO',
                                    'STOOQ_FNG'))}
    assert ligadas == ESPERADAS


def test_doc_cita_cada_flag():
    doc = (RAIZ / 'docs' / 'FLAGS_APRENDIZADO_NO_PERFIL.md').read_text(
        encoding='utf-8')
    for f in ESPERADAS:
        assert f in doc
