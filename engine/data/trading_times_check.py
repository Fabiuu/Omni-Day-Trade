"""Confere a tabela de janela do motor (forex_pair_ranking.janela_bloqueada) com o
trading_times PUBLICO da Deriv, 1x/h (gate de tempo exato). So le; nunca muda a janela de
operacao. Veredito assimetrico (o dono 28/11):
  tt_fechado : trading_times diz FECHADO e a tabela diz aberto (feriado nao previsto)
               => painel e mercado_aberto do /saude tratam como fechado (direcao segura).
  tt_aberto  : trading_times diz ABERTO e a tabela diz fechado => so alerta (ATENCAO).
  igual      : concordam.
Fora do coletor pinado: nao importa o modulo dele. Nunca levanta."""
from __future__ import annotations

import asyncio
import json
import time

ENDPOINT = 'wss://api.derivws.com/trading/v1/options/ws/public'
INTERVALO_S = 3600.0          # 1 busca por hora, contada desde o ultimo OK
ESPERA_APOS_ERRO_S = 600.0    # erro nao martela o endpoint
TIMEOUT_S = 8.0
FONTE = 'trading_times'
ERRO_TT_ABERTO = 'tabela_fechada_mas_trading_times_aberto'


def _segundos(tm):
    return tm.tm_hour * 3600 + tm.tm_min * 60 + tm.tm_sec


def veredito(agenda, agora):
    """agenda = parse_trading_times_day(...) ({sym: (dia, intervalos)}). None se nao
    houver par frx (sem agenda = fail-closed, vira erro)."""
    from engine.data.forex_pair_ranking import janela_bloqueada
    frx = {s: v for s, v in (agenda or {}).items()
           if type(s) is str and s.startswith('frx')}
    if not frx:
        return None
    tm = time.gmtime(agora)
    seg = _segundos(tm)
    aberto_tt = any(a <= seg < b for _d, iv in frx.values() for a, b in iv)
    bloqueada = janela_bloqueada(agora, tm_gmt=tm)
    if not aberto_tt and not bloqueada:
        return 'tt_fechado'
    if aberto_tt and bloqueada:
        return 'tt_aberto'
    return 'igual'


async def busca_agenda(dia, *, abre_ws=None, timeout=TIMEOUT_S):
    """1 requisicao trading_times (publica, sem token) e parse estrito."""
    from engine.data.forex_public_feed import parse_trading_times_day
    pedido = json.dumps({'trading_times': dia, 'req_id': 1})

    async def _go():
        if abre_ws is None:
            import websockets
            cm = websockets.connect(ENDPOINT, max_size=2_000_000, open_timeout=timeout)
        else:
            cm = abre_ws()
        async with cm as ws:
            await ws.send(pedido)
            return json.loads(await ws.recv())
    dados = await asyncio.wait_for(_go(), timeout=timeout)
    return parse_trading_times_day(dados, expected={1: dia})


def deve_rodar(work_root, agora):
    """Gate exato: >= 1 h desde o ultimo OK; apos erro espera 10 min. Le o arquivo de
    saude (sobrevive a reinicio). Erro de leitura = roda (nunca silencia)."""
    try:
        from engine.data import saude_fontes as sf
        it = sf._le(work_root).get(FONTE)
        if type(it) is not dict:
            return True
        ok = it.get('ultimo_ok')
        er = it.get('ultimo_erro')
        if type(ok) in (int, float) and agora - ok < INTERVALO_S:
            return False
        if type(er) in (int, float) and agora - er < ESPERA_APOS_ERRO_S:
            return False
        return True
    except Exception:
        return True


async def passo(work_root, agora, *, abre_ws=None):
    """1 verificacao (sem gate). Grava saude + veredito. Devolve o veredito, 'erro' ou
    'desligado'. Nunca levanta."""
    from engine.data import saude_fontes as sf
    try:
        t = float(agora)
        dia = time.strftime('%Y-%m-%d', time.gmtime(t))
        agenda = await busca_agenda(dia, abre_ws=abre_ws)
        v = veredito(agenda, t)
        if v is None:
            raise ValueError('agenda_vazia')
        if v == 'tt_aberto':
            sf.registra(work_root, 'trading_times', False, ERRO_TT_ABERTO, agora=t)
        else:
            sf.registra(work_root, 'trading_times', True, agora=t)
        sf._atualiza(work_root, {FONTE: {'veredito': v, 'veredito_em': t}})
        return v
    except Exception as exc:
        sf.fallback('trading_times', exc)
        sf.registra(work_root, 'trading_times', False, type(exc).__name__, agora=agora)
        return 'erro'
