"""Medicao de latencia do caminho de compra (item 13 rev4, fase A).

Telemetria PURA, sem IO, fail-closed: campo ausente ou invalido = None,
NUNCA inventado. Tres leituras por operacao, quando os dados existem:

- borda_intencao_s: fim da janela do sinal -> reserva da intencao
  (created_ms do order_intents). Mede "compra na borda da janela".
- intencao_preenchimento_s: reserva -> preenchimento real
  (epoch_open = purchase_time/start_time do recibo Deriv).
- slippage_preco: buy_price - ask_price, so quando ambos existem
  (forex com ask fixo 1 nao gera slippage de preco).

Unidades: segundos (float). Nenhuma decisao e tomada aqui; quem consome
(relay/diario/painel) rotula e decide.
"""


def _num(v):
    if type(v) in (int, float) and not isinstance(v, bool):
        f = float(v)
        if f == f and f not in (float('inf'), float('-inf')):
            return f
    return None


def etapas(registro):
    """Extrai as latencias de um registro. Entrada esperada (dict):
    signal_epoch (s), intent_ms (ms), fill_epoch (s), ask_price, buy_price.
    Retorna dict com as 3 chaves, None onde nao da para medir.
    Registro que nao e dict vira tudo None."""
    vazio = {'borda_intencao_s': None, 'intencao_preenchimento_s': None,
             'slippage_preco': None}
    if type(registro) is not dict:
        return dict(vazio)
    out = dict(vazio)
    sig = _num(registro.get('signal_epoch'))
    intent = _num(registro.get('intent_ms'))
    fill = _num(registro.get('fill_epoch'))
    if sig is not None and intent is not None:
        out['borda_intencao_s'] = intent / 1000.0 - sig
    if intent is not None and fill is not None:
        out['intencao_preenchimento_s'] = fill - intent / 1000.0
    ask = _num(registro.get('ask_price'))
    buy = _num(registro.get('buy_price'))
    if ask is not None and buy is not None:
        out['slippage_preco'] = buy - ask
    return out


def _percentil(valores, q):
    """Percentil linear sobre lista ordenada (q em [0,1])."""
    if not valores:
        return None
    if len(valores) == 1:
        return valores[0]
    pos = q * (len(valores) - 1)
    base = int(pos)
    frac = pos - base
    if base + 1 < len(valores):
        return valores[base] + frac * (valores[base + 1] - valores[base])
    return valores[base]


def _stats(valores):
    vals = sorted(v for v in valores if v is not None)
    if not vals:
        return None
    return {'n': len(vals), 'media': sum(vals) / len(vals),
            'p50': _percentil(vals, 0.5), 'p95': _percentil(vals, 0.95),
            'min': vals[0], 'max': vals[-1]}


def resumo(registros):
    """Agrega etapas() de varios registros. Entrada nao-lista vira {}.
    Cada estagio vira None quando nao ha nenhuma medida valida."""
    chaves = ('borda_intencao_s', 'intencao_preenchimento_s', 'slippage_preco')
    col = {k: [] for k in chaves}
    n_reg = 0
    if type(registros) is list:
        for reg in registros:
            e = etapas(reg)
            n_reg += 1
            for k in chaves:
                if e[k] is not None:
                    col[k].append(e[k])
    out = {k: _stats(col[k]) for k in chaves}
    out['registros'] = n_reg
    return out
