"""Politica multi-par por borda (item 1 rev4) + regra de pernas (item 16).

Sem teto numerico de pares por borda (requisito da versao final):
agentes abrem quantas operacoes quiserem em pares diferentes, maximo
1 operacao por par, sem duas apostas na mesma PERNA (moeda, mesmo
sinal; item 16, protecao de exposicao mantida):
EURUSD CALL = EUR+ USD-; se uma moeda repetir com o MESMO sinal em outra
aposta, a 2a e recusada (ex.: EURUSD CALL x GBPUSD CALL = USD- repetido).
Prioridade entre candidatos = confianca ajustada (maior primeiro).

Pura, sem IO, fail-closed: candidato invalido e recusado com motivo.
SINTETICO E PROIBIDO no Omni (decisao firme dono, assistente): simbolo
fora do universo canonico dos 25 pares (FOREX_UNIVERSE_20261112, mesma
fonte do invalid_symbol fail-closed) e RECUSADO antes de qualquer regra
- motivo 'sintetico_proibido' (formato nao-forex, ex.: R_100) ou
'simbolo_fora_do_universo' (formato frx fora da lista); NUNCA aprovado,
NUNCA conta no teto, NUNCA ocupa par. NENHUMA compra aqui; o caminho de
compra (reserva/ledger cycle_id+symbol) e ligado no 3B com dry + soak.
"""
import re
from collections import Counter

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

# Default = tamanho do universo elegivel: com 1 operacao por par e
# simbolo fora do universo recusado, nenhum candidato valido e
# cortado por quantidade. max_pares explicito menor so existe como
# seam de teste/dry da sombra de recusados (regra 20); nenhum
# chamador de producao passa valor menor que o universo.
MAX_PARES_BORDA = len(FOREX_UNIVERSE_20261112)
_DIRECOES = ('CALL', 'PUT')


def pernas(symbol, direction):
    """{moeda: +1|-1} de uma aposta, ou None fora do forex 6 letras.
    CALL = base+, quote-; PUT = base-, quote+."""
    if type(symbol) is not str or type(direction) is not str:
        return None
    s = symbol[3:] if symbol.startswith('frx') else symbol
    if len(s) != 6 or not s.isalpha() or not s.isupper():
        return None
    if direction not in _DIRECOES:
        return None
    base, quote = s[:3], s[3:]
    if direction == 'CALL':
        return {base: 1, quote: -1}
    return {base: -1, quote: 1}


def conflito_pernas(a, b):
    """Moeda em comum com o MESMO sinal? (a, b = dicts de pernas)."""
    if not a or not b:
        return None
    for moeda in a:
        if moeda in b and a[moeda] == b[moeda]:
            return moeda
    return None


_FORMA_FRX = re.compile(r'frx[A-Z]{6}$')


def _motivo_simbolo(sim):
    """None = simbolo do universo canonico; senao o motivo da recusa.
    Sintetico (qualquer formato nao-frx, ex.: R_100) = proibido (15:16).
    """
    if type(sim) is not str or not sim:
        return 'candidato_invalido'
    if sim in FOREX_UNIVERSE_20261112:
        return None
    if _FORMA_FRX.fullmatch(sim):
        return 'simbolo_fora_do_universo'
    return 'sintetico_proibido'


def _candidato_valido(c):
    return (type(c) is dict
            and _motivo_simbolo(c.get('symbol')) is None
            and c.get('direction') in _DIRECOES
            and type(c.get('confianca')) in (int, float)
            and not isinstance(c.get('confianca'), bool))


def seleciona(candidatos, ativos, max_pares=MAX_PARES_BORDA, *, sombra_sem_disputa=None):
    """Escolhe quais candidatos podem abrir nesta borda.
    candidatos: [{'symbol','direction','confianca'}] (qualquer ordem).
    ativos: [{'symbol','direction'}] das operacoes ja abertas.
    Retorna {'aprovados': [...], 'recusados': [{...,'motivo'}]}; aprovados
    em ordem de prioridade (confianca desc). No default (universo
    inteiro) nao ha corte por quantidade: so par ja em operacao e
    perna repetida recusam. Teto explicito conta ativos+aprovados,
    exceto a sombra de auditoria indicada pelo chamador (item 14).
    """
    if type(max_pares) is not int or isinstance(max_pares, bool) \
            or not 1 <= max_pares <= MAX_PARES_BORDA:
        raise ValueError('max_pares invalido')
    cand = [c for c in (candidatos if type(candidatos) is list else [])
            if _candidato_valido(c)]
    cand.sort(key=lambda c: float(c['confianca']), reverse=True)
    repeticoes = Counter(c['symbol'] for c in cand) if sombra_sem_disputa else {}
    atv = [a for a in (ativos if type(ativos) is list else [])
           if type(a) is dict and type(a.get('symbol')) is str]
    ocupados = {a['symbol'] for a in atv}
    pernas_abertas = [pernas(a['symbol'], a.get('direction')) for a in atv]
    aprovados, recusados = [], []
    for c in cand:
        sim = c['symbol']
        if sim in ocupados:
            recusados.append({**c, 'motivo': 'par_ja_em_operacao'})
            continue
        # O runner traz um candidato por simbolo. Duplicatas de chamadores
        # diretos mantem o caminho preexistente para evitar dois planos do par.
        if sombra_sem_disputa and repeticoes[sim] == 1 and sombra_sem_disputa(c):
            aprovados.append(c)
            continue
        if len(ocupados) >= max_pares:
            recusados.append({**c, 'motivo': 'teto_pares_borda'})
            continue
        p = pernas(sim, c['direction'])
        moeda = None
        for q in pernas_abertas:
            moeda = conflito_pernas(p, q)
            if moeda:
                break
        if moeda:
            recusados.append({**c, 'motivo': 'perna_repetida',
                              'moeda': moeda})
            continue
        aprovados.append(c)
        ocupados.add(sim)
        pernas_abertas.append(p)
    # candidatos invalidos tambem aparecem (auditavel), sem derrubar
    # nada; simbolo proibido/fora do universo leva o motivo especifico
    for c in (candidatos if type(candidatos) is list else []):
        if _candidato_valido(c):
            continue
        motivo = 'candidato_invalido'
        if type(c) is dict:
            m = _motivo_simbolo(c.get('symbol'))
            if m is not None:
                motivo = m
        rec = {'raw_tipo': type(c).__name__, 'motivo': motivo}
        if type(c) is dict and type(c.get('symbol')) is str:
            rec['symbol'] = c['symbol']
        recusados.append(rec)
    return {'aprovados': aprovados, 'recusados': recusados}
