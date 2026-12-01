"""Teste reverso: toda fonte do painel de saude tem escritor, ou esta numa
lista explicita e justificada de SEM_REGISTRO. Fonte nova sem saude quebra o gate.

Escritor = chamada a registra/_saude/saude/_saude_oficial/serie_diaria com o nome
da fonte como literal no 2o argumento (lowercase), ou o prefixo literal
'calendario_' (concatenado) para os oficiais. Estatico (AST), sem lista manual
solta de escritores. Chamada dinamica fora desses nomes nao e vista: se um
escritor novo usar outro nome de funcao, o teste falha e obriga a declarar.
"""
import ast
from pathlib import Path

from engine.data.saude_fontes import FONTES_PAINEL

RAIZ = Path(__file__).resolve().parents[1]

# Fontes no painel que HOJE nao tem escritor: ficam visiveis como SEM_REGISTRO
# (nao alertam) ate ganharem. Cada uma com o motivo. Tirar da lista quando
# ganhar escritor; este teste falha nos dois sentidos.
SEM_ESCRITOR = {
    'calendario': 'entrada legada agregada, substituida por calendario_ecb/fomc/bea',
    'gdelt_events': 'GdeltEventsClient sem agendador',
    'gdelt_gkg': 'GdeltEventsClient sem agendador',
}


_FUNCOES = {'registra', '_saude', 'saude', '_saude_oficial', 'serie_diaria'}
# escritores em memoria do caminho quente: a fonte e o 1o argumento
_FUNCOES_ARG0 = {'marca', 'observa', '_saude_marca'}


def _nome(func):
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _escritores():
    literais = set()
    for base in ('engine', 'scripts'):
        for p in (RAIZ / base).rglob('*.py'):
            if p.name == 'saude_fontes.py':
                continue
            try:
                src = p.read_text(encoding='utf-8')
                arv = ast.parse(src)
            except (OSError, SyntaxError):
                continue
            for no in ast.walk(arv):
                if not isinstance(no, ast.Call):
                    continue
                nome = _nome(no.func)
                if nome in _FUNCOES_ARG0 and no.args:
                    a = no.args[0]
                elif nome in _FUNCOES and len(no.args) >= 2:
                    a = no.args[1]
                else:
                    continue
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    literais.add(a.value.lower())
                elif (isinstance(a, ast.BinOp) and isinstance(a.op, ast.Add)
                      and isinstance(a.left, ast.Constant)
                      and isinstance(a.left.value, str)):
                    literais.add(a.left.value.lower())
    # stooq_fng itera INDICES_STOOQ chamando serie_diaria(work_root, nome): dinamico.
    # serie_diaria so grava saude para series de FONTES_DIARIAS (DXY nao esta).
    from engine.data.stooq_fng import INDICES_STOOQ, FONTES_DIARIAS
    literais |= {k.lower() for k in INDICES_STOOQ if k in FONTES_DIARIAS}
    return literais


def _tem_escritor(fonte, literais):
    if fonte in literais:
        return True
    return fonte.startswith('calendario_') and 'calendario_' in literais


def test_toda_fonte_do_painel_tem_escritor_ou_esta_justificada():
    lit = _escritores()
    sem = {f for f in FONTES_PAINEL if not _tem_escritor(f, lit)}
    assert sem == set(SEM_ESCRITOR), (
        'fontes sem escritor: %s; lista justificada: %s'
        % (sorted(sem), sorted(SEM_ESCRITOR)))


def test_lista_justificada_so_tem_fontes_do_painel():
    assert set(SEM_ESCRITOR) <= set(FONTES_PAINEL)
    assert all(v for v in SEM_ESCRITOR.values())
