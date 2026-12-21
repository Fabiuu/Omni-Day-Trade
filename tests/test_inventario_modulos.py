"""O inventario de modulos versionado e reproduzivel: o doc bate com a saida
do script e a contagem fecha com o checa_modulos."""
import pathlib
import sys

RAIZ = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
import inventario_modulos as inv  # noqa: E402
import checa_modulos as cm  # noqa: E402


def test_doc_versionado_bate_com_a_geracao():
    doc = (RAIZ / 'docs' / 'INVENTARIO_MODULOS.md').read_text(encoding='utf-8')
    assert doc == inv.gera(RAIZ) + '\n', (
        'rode: python scripts/inventario_modulos.py --out '
        'docs/INVENTARIO_MODULOS.md')


def test_contagem_fecha_com_checa_modulos():
    todos = set(cm.modulos(RAIZ))
    alc = cm.alcancaveis(RAIZ)
    ferr = cm.alcancaveis_ferramenta(RAIZ)
    sem = todos - alc - ferr
    texto = inv.gera(RAIZ)
    assert ('modulos engine: %d; alcancaveis das raizes vivas: %d; '
            'alcancaveis so por ferramenta: %d; sem import alcancavel: %d.'
            % (len(todos), len(alc), len(ferr), len(sem))) in texto
    # todo sem-import tem exatamente uma linha na tabela
    linhas = [l for l in texto.splitlines()
              if l.startswith('| engine/')]
    assert len(linhas) == len(sem)


def test_classificacao_regras_basicas():
    c = inv.classifica
    assert c('engine/x.py', set(), set(), [], False, False, set())[0] == 'morto'
    assert c('engine/x.py', set(), {'tests/t.py'}, [], False, False,
             set())[0] == 'faltando ligacao'
    assert c('engine/x.py', set(), {'tests/t.py'}, [], False, True,
             set())[0] == 'incompleto'
    assert c('engine/x.py', set(), set(), [], True, False,
             set())[0] == 'ferramenta'
    assert c('engine/x.py', {'scripts/s.py'}, set(), [], False, False,
             set())[0] == 'ativo via script'
    assert c('engine/x.py', {'engine/y.py'}, set(), [], False, False,
             {'engine/y.py'})[0] == 'faltando ligacao'
