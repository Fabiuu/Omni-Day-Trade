"""Registro auditavel por decisao da borda (itens 6, 9, 12 e 17).

Monta, de forma pura e sem IO, o payload que o runner grava no
cycle-log (evento novo, gate_reason proprio) para cada candidato da
borda multi-par, com o que a prova de campo precisa conferir sem
reconstruir estado:

- item 6: peso final por papel, piso/teto vigentes, se o peso esta
  no teto ou no piso e a amostra por papel (acertos/erros global e
  do par) que sustenta o peso;
- item 9: stake configurado e limites de perda configurados
  (sessao e diario) como estavam na borda; limite ausente sai como
  None explicito (registrado, nao omitido) e o stake final do plano
  com os motivos da cadeia;
- item 12: confianca bruta, confianca apos o mapa de calibracao,
  rotulo calibrada/bruta, amostra do mapa e o tier aplicado com os
  limiares vigentes da cadeia do stake;
- item 17: regime do ciclo, peso de cada papel antes e depois do
  fator de regime, o delta por papel e se algum peso mudou;
- item 11: EV, payout e duration_s da coleta pre-staging do
  contrato de 15min e o motivo da recusa quando o candidato nao
  virou plano (inclusive recusa EV); ausencia sai como None
  explicito, nunca numero inventado.

Somente observabilidade: nada aqui decide, filtra ou altera stake,
peso ou confianca. Fail-closed de leitura: valor invalido vira None
no campo (nunca inventa numero) e a funcao nunca levanta, para o
registro nao derrubar a borda. Nenhum identificador de conta,
contrato ou pessoa entra no payload: so par, direcao, regime, papeis
e numeros da decisao.
"""
from __future__ import annotations

import math
import re

from engine.data.agent_learning import PISO_WEIGHT, TETO_WEIGHT
from engine.data.confidence_calibration import MIN_OPS as CALIBRACAO_MIN_OPS
from engine.risk.stake_cadeia import TIERS

_REGIMES = ('trend', 'sideways', 'volatile', 'unknown')
_DIRECOES = ('CALL', 'PUT')
_SIMBOLO_RE = re.compile(r'^[A-Za-z0-9_]{1,16}$')
_PAPEL_RE = re.compile(r'^[a-z0-9_]{1,32}$')
_MOTIVO_RE = re.compile(r'^[a-z0-9_.]{1,48}$')
_MAX_PAPEIS = 16
_MAX_MOTIVOS = 12


def _num(valor, *, minimo=None, maximo=None):
    """Float finito arredondado, ou None se invalido/fora da faixa."""
    if type(valor) not in (int, float) or isinstance(valor, bool):
        return None
    numero = float(valor)
    if not math.isfinite(numero):
        return None
    if minimo is not None and numero < minimo:
        return None
    if maximo is not None and numero > maximo:
        return None
    return round(numero, 6)


def _peso(valor):
    """Peso de politica como numero: aceita o texto decimal do select."""
    if type(valor) is str:
        try:
            valor = float(valor)
        except ValueError:
            return None
    return _num(valor, minimo=0.0, maximo=10.0)


def _contagem(valor):
    if type(valor) is not int or isinstance(valor, bool) or valor < 0:
        return None
    return valor


def _amostra(valor):
    """(acertos, erros) -> dict com n, ou None se invalido."""
    if type(valor) not in (tuple, list) or len(valor) != 2:
        return None
    acertos = _contagem(valor[0])
    erros = _contagem(valor[1])
    if acertos is None or erros is None:
        return None
    return {'acertos': acertos, 'erros': erros, 'n': acertos + erros}


def tier_confianca(confianca):
    """Item 12: tier da cadeia do stake para a confianca ja calibrada
    (ou bruta rotulada). Limiares lidos de TIERS, fonte unica:
    >= limiar cheio, >= limiar metade, abaixo disso o tier e
    'abaixo_metade' com multiplicador 0 (a cadeia decide sombra ou
    metade conforme a chave vigente; aqui so se registra)."""
    conf = _num(confianca, minimo=0.0, maximo=1.0)
    limiares = {'cheio': TIERS[0][0], 'metade': TIERS[1][0]}
    if conf is None:
        return {'tier': None, 'multiplicador': None, 'limiares': limiares}
    if conf >= TIERS[0][0]:
        return {'tier': 'cheio', 'multiplicador': TIERS[0][1],
                'limiares': limiares}
    if conf >= TIERS[1][0]:
        return {'tier': 'metade', 'multiplicador': TIERS[1][1],
                'limiares': limiares}
    return {'tier': 'abaixo_metade', 'multiplicador': 0.0,
            'limiares': limiares}


def _mapa_pesos(pesos):
    mapa = {}
    if type(pesos) in (tuple, list):
        for par in pesos:
            if type(par) in (tuple, list) and len(par) == 2:
                mapa[str(par[0])] = _peso(par[1])
    return mapa


def _papeis(pesos_finais, pesos_pre_regime, amostras,
            pesos_pos_regime=()):
    """Itens 6 e 17: uma linha por papel, na ordem recebida.

    delta_regime = peso_pos_regime - peso_pre_regime, medido ANTES do
    piso final de peso (item 17): com pre e pos abaixo do piso, o peso
    final sai no piso nos dois lados e o delta final-final seria 0,
    apagando a evidencia de que o fator de regime aplicou. O peso
    final registrado segue sendo o que entra no select (com piso).
    Sem pesos_pos_regime (legado), delta = peso final - pre."""
    pre = _mapa_pesos(pesos_pre_regime)
    pos = _mapa_pesos(pesos_pos_regime)
    amostras = amostras if type(amostras) is dict else {}
    linhas = []
    if type(pesos_finais) not in (tuple, list):
        return linhas
    for par in pesos_finais[:_MAX_PAPEIS]:
        if type(par) not in (tuple, list) or len(par) != 2:
            continue
        papel = par[0]
        if type(papel) is not str or not _PAPEL_RE.fullmatch(papel):
            continue
        peso = _peso(par[1])
        antes = pre.get(papel)
        depois = pos.get(papel)
        delta = None
        if depois is not None and antes is not None:
            delta = round(depois - antes, 6)
        elif peso is not None and antes is not None:
            delta = round(peso - antes, 6)
        amostra = amostras.get(papel)
        amostra = amostra if type(amostra) is dict else {}
        linhas.append({
            'papel': papel,
            'peso': peso,
            'peso_pre_regime': antes,
            'peso_pos_regime': depois,
            'delta_regime': delta,
            'no_teto': peso is not None and peso >= TETO_WEIGHT,
            'no_piso': peso is not None and peso <= PISO_WEIGHT,
            'amostra_global': _amostra(amostra.get('global')),
            'amostra_par': _amostra(amostra.get('par')),
        })
    return linhas


def monta_auditoria_decisao(*, symbol, direction, regime=None,
                            pesos_finais=(), pesos_pre_regime=(),
                            pesos_pos_regime=(),
                            amostras=None, versao_pesos=None,
                            stake_configurado_usd=None,
                            limite_perda_sessao_usd=None,
                            limite_perda_diaria_usd=None,
                            confianca_bruta=None,
                            confianca_aplicada=None, calibrada=None,
                            calibracao_amostra=None,
                            plano=None, regra20_ativa=None,
                            kelly_apto=None, ev=None, payout=None,
                            duration_s=None, motivo_recusa=None, ativos=None):
    """Payload auditavel de uma decisao da borda (itens 6, 9, 11, 12, 17).

    plano: o dict do plano da borda ({'stake','sombra','motivos',
    'confianca_rotulo'}) quando o candidato foi planejado; recusado
    antes do plano entra com plano=None e stake_final_usd=None, sem
    perder os blocos de peso/confianca/stake configurado.
    ev/payout/duration_s: coleta pre-staging do item 11 (o plano
    validado quando houve plano; a coleta cotada quando recusado);
    motivo_recusa: motivo auditavel da recusa sem plano.
    """
    plano = plano if type(plano) is dict else {}
    motivos = plano.get('motivos')
    motivos = [m for m in motivos[:_MAX_MOTIVOS]
               if type(m) is str and _MOTIVO_RE.fullmatch(m)] \
        if type(motivos) is list else []
    rotulo = plano.get('confianca_rotulo')
    if rotulo not in ('calibrada', 'bruta_nao_calibrada'):
        rotulo = None
        if calibrada is True:
            rotulo = 'calibrada'
        elif calibrada is False:
            rotulo = 'bruta_nao_calibrada'
    papeis = _papeis(pesos_finais, pesos_pre_regime, amostras,
                     pesos_pos_regime)
    ativos_lista = [
        {'symbol': a['symbol'], 'direction': a['direction']}
        for a in (ativos or ())[:32]
        if type(a) is dict and type(a.get('symbol')) is str
        and _SIMBOLO_RE.fullmatch(a['symbol'])
        and a.get('direction') in _DIRECOES]
    mudaram = [p['papel'] for p in papeis
               if p['delta_regime'] not in (None, 0.0)]
    return {
        'symbol': symbol if type(symbol) is str
        and _SIMBOLO_RE.fullmatch(symbol) else None,
        'direction': direction if direction in _DIRECOES else None,
        'regime': regime if regime in _REGIMES else None,
        'item6_pesos': {
            'versao': versao_pesos if type(versao_pesos) is str
            and re.fullmatch(r'[a-z0-9_.-]{1,48}', versao_pesos)
            else None,
            'piso': PISO_WEIGHT,
            'teto': TETO_WEIGHT,
            'papeis': papeis,
        },
        'item17_regime': {
            'regime': regime if regime in _REGIMES else None,
            'pesos_mudaram': bool(mudaram),
            'papeis_que_mudaram': mudaram,
        },
        'item9_stake': {
            'stake_configurado_usd': _num(
                stake_configurado_usd, minimo=0.0),
            'limite_perda_sessao_usd': _num(
                limite_perda_sessao_usd, minimo=0.0),
            'limite_perda_diaria_usd': _num(
                limite_perda_diaria_usd, minimo=0.0),
            'stake_final_usd': _num(plano.get('stake'), minimo=0.0),
            'sombra': plano.get('sombra')
            if type(plano.get('sombra')) is bool else None,
            'motivos': motivos,
            'regra20_ativa': regra20_ativa
            if type(regra20_ativa) is bool else None,
            'kelly_apto': kelly_apto
            if type(kelly_apto) is bool else None,
        },
        'item12_confianca': {
            'bruta': _num(confianca_bruta, minimo=0.0, maximo=1.0),
            'aplicada': _num(confianca_aplicada, minimo=0.0, maximo=1.0),
            'calibrada': calibrada if type(calibrada) is bool else None,
            'rotulo': rotulo,
            'calibracao_amostra': _contagem(calibracao_amostra),
            'calibracao_min_ops': CALIBRACAO_MIN_OPS,
            **tier_confianca(confianca_aplicada),
        },
        'ativos_abertos': ativos_lista,
        'empilhou_mesma_direcao': any(
            a['symbol'] == symbol and a['direction'] == direction
            for a in ativos_lista),
        'item11_ev': {
            'ev': _num(ev, minimo=-1.0, maximo=10.0),
            'payout': _num(payout, minimo=0.0, maximo=100.0),
            'duration_s': _contagem(duration_s),
            'motivo_recusa': motivo_recusa
            if type(motivo_recusa) is str
            and _MOTIVO_RE.fullmatch(motivo_recusa) else None,
        },
    }
