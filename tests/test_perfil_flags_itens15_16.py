"""Itens 15 e 16 ligados no perfil do instalador, default do codigo OFF."""
import pathlib

from scripts.launcher_demo_continuo import _PERFIL_ENV_FIXA

RAIZ = pathlib.Path(__file__).resolve().parents[1]
FLAGS = ('ODT_FLAG_STREAK_STAKE', 'ODT_FLAG_EXPOSICAO_MOEDA')


def test_flags_itens15_16_ligadas_no_perfil():
    for flag in FLAGS:
        assert _PERFIL_ENV_FIXA[flag] == '1', flag


def test_flags_itens15_16_no_quadro():
    quadro = (RAIZ / 'docs' / 'FLAGS_OPT_IN.md').read_text(encoding='utf-8')
    for flag in FLAGS:
        linha = next(l for l in quadro.splitlines()
                     if l.startswith('| %s |' % flag))
        assert '| `1` |' in linha, linha
