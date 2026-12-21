#!/usr/bin/env python3
"""Dry/soak DEMO funcional da analise continua (frente 2):

    python scripts/dry_continua.py --cenario todos --logs-dir dry-logs

Roda scheduler + staging + dispatch continuo FORA da borda OFFLINE:
sem Deriv, sem rede, SEM BUY (aplicador dry grava intent 'intent',
nunca frame de compra; mesmo contrato do dry_3b). Gate = MESMA
composicao do runner (_gate_3b_motivo via dry_3b._Dry: PAUSAR/HALT +
limite diario re-lido por contrato); stake/limite = plano de sempre.

Prova FUNCIONAL apenas (fiacao, protecoes, idempotencia, staging
expirado fail-closed, soak escalonado dos 25 sem rajada). NAO prova
edge, acerto nem lucro: analisar aqui e deterministico e sintetico
de cenario - nenhum numero daqui vale como desempenho.

Cenarios: fora_borda_despacha, halt_barra_sem_analisar,
limite_diario_barra, staging_expirado_recusa, soak_25_escalonado,
compra_fora_borda_entry_continuo, guarda_borda_recusa, todos.
Saida: 0 ok; 3 cenario nao materializou; 2 uso invalido.
"""
import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from engine.agents.medidor_cota import MedidorCota, limites_cadeia  # noqa: E402
from engine.application.analise_continua import (  # noqa: E402
    EscalonadorContinuo, rodada_continua)
from engine.application.analise_continua_runner import (  # noqa: E402
    GuardaBordaContinua, StagingContinuo, aplicar_continuo_vivo,
    aplicar_do_staging, entry_continuo_s, loop_continuo)
from scripts.dry_3b import _Dry  # noqa: E402

# Epoch fora da guarda da borda (meio da grade M15).
EPOCH = 1_800_000_450.0


class _Relogio:
    def __init__(self, t=EPOCH):
        self.t = float(t)

    def __call__(self):
        return self.t


def _escalonador(rel, simbolos=None, rpd=10000):
    med = MedidorCota(
        limites_cadeia({'nvidia': {'m1': {'rpd': rpd,
                                          'tpd': 10_000_000,
                                          'tpm': 1_000_000}}}),
        clock=rel)
    return EscalonadorContinuo(
        medidor=med, provedor='nvidia', modelo='m1', tokens_est=500,
        simbolos=simbolos, clock=rel)


def _analisar_stageando(staging, rel, *, direcao='CALL',
                        confianca=0.8, idade_s=0.0):
    async def analisar(symbol):
        candidato = {'symbol': symbol, 'direction': direcao,
                     'confianca': confianca, 'payout': 1.9,
                     'duration_s': 900}
        pk = {'symbol': symbol, 'direction': direcao,
              'collected': {'records': {}}, 'ratio': 1.9,
              'confianca_bruta': confianca,
              'cycle_id': 'cont-dry:%s' % symbol}
        staging.registrar(symbol, candidato, pk,
                          agora=rel() - idade_s)
        return candidato
    return analisar


def _falha(cenario, msg):
    print('dry_continua [%s]: FALHOU - %s' % (cenario, msg),
          file=sys.stderr)
    return False


async def cenario_fora_borda(logs_dir):
    nome = 'fora_borda_despacha'
    dry = _Dry(nome, logs_dir)
    rel = _Relogio()
    staging = StagingContinuo(clock=rel)
    esc = _escalonador(rel, simbolos=['frxEURUSD'])

    async def aplicar_pk(pk, reserva):
        dry.log(gate_reason='dry_continua_staging', symbol=pk['symbol'],
                direction=pk['direction'], compra_real=False)
        await dry.aplicar(reserva)

    try:
        out = await rodada_continua(
            esc, analisar=_analisar_stageando(staging, rel),
            gate=dry.gate, aplicar=aplicar_do_staging(staging,
                                                      aplicar_pk))
        if dry.compras != ['frxEURUSD'] or len(staging) != 0:
            return _falha(nome, 'compras=%s staging=%d'
                          % (dry.compras, len(staging)))
        if out['despachos'][0]['duplicada']:
            return _falha(nome, 'decisao marcada duplicada')
        dry.log(gate_reason='dry_continua_resumo', cenario=nome,
                compras=list(dry.compras))
        return True
    finally:
        dry.fechar()


async def cenario_halt(logs_dir):
    nome = 'halt_barra_sem_analisar'
    dry = _Dry(nome, logs_dir)
    rel = _Relogio()
    esc = _escalonador(rel, simbolos=['frxEURUSD'])
    chamadas = []
    voltas = {'n': 0}

    async def analisar(symbol):
        chamadas.append(symbol)
        return None

    async def dormir(_s):
        rel.t += 5.0
        voltas['n'] += 1

    try:
        cont = await loop_continuo(
            esc, analisar=analisar, gate=lambda: 'halt',
            aplicar=lambda r: None,
            parar=lambda: voltas['n'] >= 3,
            agora=rel, dormir=dormir)
        if chamadas or cont['barrado_gate'] != 3 or cont['rodadas']:
            return _falha(nome, 'chamadas=%s cont=%s'
                          % (chamadas, cont))
        dry.log(gate_reason='dry_continua_resumo', cenario=nome,
                barrado_gate=cont['barrado_gate'])
        return True
    finally:
        dry.fechar()


async def cenario_limite(logs_dir):
    nome = 'limite_diario_barra'
    dry = _Dry(nome, logs_dir)
    rel = _Relogio()
    staging = StagingContinuo(clock=rel)
    esc = _escalonador(rel, simbolos=['frxEURUSD'])

    async def aplicar_pk(pk, reserva):
        await dry.aplicar(reserva)

    try:
        dry.semear_perda_hoje(9.5)
        out = await rodada_continua(
            esc, analisar=_analisar_stageando(staging, rel),
            gate=dry.gate,
            aplicar=aplicar_do_staging(staging, aplicar_pk),
            limite_diario_usd=10.0, perda_acumulada_usd=9.5)
        despacho = out['despachos'][0]
        executadas = (despacho['execucao'] or {}).get('executadas', [])
        if dry.compras or executadas:
            return _falha(nome, 'comprou com limite estourado: %s'
                          % dry.compras)
        dry.log(gate_reason='dry_continua_resumo', cenario=nome,
                compras=[], sombras=len(despacho['sombras']),
                bloqueadas=len((despacho['execucao'] or {})
                               .get('bloqueadas', [])))
        return True
    finally:
        dry.fechar()


async def cenario_staging_expirado(logs_dir):
    nome = 'staging_expirado_recusa'
    dry = _Dry(nome, logs_dir)
    rel = _Relogio()
    staging = StagingContinuo(ttl_s=60.0, clock=rel)
    esc = _escalonador(rel, simbolos=['frxEURUSD'])

    async def aplicar_pk(pk, reserva):
        await dry.aplicar(reserva)

    try:
        try:
            await rodada_continua(
                esc,
                analisar=_analisar_stageando(staging, rel,
                                             idade_s=120.0),
                gate=dry.gate,
                aplicar=aplicar_do_staging(staging, aplicar_pk))
        except Exception as exc:
            if type(exc).__name__ != 'StagingExpirado':
                return _falha(nome, 'excecao inesperada %s'
                              % type(exc).__name__)
        else:
            return _falha(nome, 'staging expirado despachou')
        if dry.compras:
            return _falha(nome, 'comprou com staging expirado')
        dry.log(gate_reason='dry_continua_resumo', cenario=nome,
                compras=[])
        return True
    finally:
        dry.fechar()


async def cenario_soak(logs_dir):
    nome = 'soak_25_escalonado'
    dry = _Dry(nome, logs_dir)
    rel = _Relogio()
    esc = _escalonador(rel)
    por_rodada = []

    async def analisar(symbol):
        por_rodada.append(symbol)
        return None

    async def dormir(s):
        rel.t += max(s, 12.0)

    try:
        cont = await loop_continuo(
            esc, analisar=analisar, gate=lambda: None,
            aplicar=lambda r: None, parar=lambda: False,
            agora=rel, dormir=dormir, max_rodadas=30,
            guard_borda_s=0.0)
        # Sem rajada: 30 rodadas aceleradas analisam no maximo o
        # universo uma vez + reanalises vencidas, nunca 25 de uma vez
        # na primeira rodada.
        if cont['analisados'] < 25 or len(set(por_rodada)) != 25:
            return _falha(nome, 'soak nao cobriu os 25: %s' % cont)
        dry.log(gate_reason='dry_continua_resumo', cenario=nome,
                analisados=cont['analisados'], rodadas=cont['rodadas'])
        return True
    finally:
        dry.fechar()


async def cenario_compra_fora_borda(logs_dir):
    # Aplicador VIVO (mesmo do runner) com tail dry: entry continuo
    # fora da grade M15, dispatch pelo plano/gate de sempre, intent
    # dry sem BUY. Prova fiacao da compra fora da borda, sem edge.
    nome = 'compra_fora_borda_entry_continuo'
    dry = _Dry(nome, logs_dir)
    rel = _Relogio()
    staging = StagingContinuo(clock=rel)
    esc = _escalonador(rel, simbolos=['frxEURUSD'])
    vistos = []

    async def tail_dry(pk, *, conf_3b=None, continuo=False):
        entry = entry_continuo_s(rel())
        vistos.append((entry, continuo, pk.get('multi_3b'),
                       conf_3b['confianca_bruta']))
        # Janelas do tail/binder com o entry continuo.
        assert entry % 900 != 0
        assert 0 < entry - (entry - 1.5) <= 60
        assert abs((entry - 1.5) - entry) <= 5
        await dry.aplicar({'symbol': pk['symbol'],
                           'direction': pk['direction'],
                           'stake': 1.0,
                           'proposal_id': conf_3b['proposal_id']})
        return 'stop_borda'

    try:
        out = await rodada_continua(
            esc, analisar=_analisar_stageando(staging, rel),
            gate=dry.gate,
            aplicar=aplicar_continuo_vivo(staging, tail_dry,
                                          agora=rel))
        if dry.compras != ['frxEURUSD'] or len(staging) != 0:
            return _falha(nome, 'compras=%s staging=%d'
                          % (dry.compras, len(staging)))
        if not vistos or vistos[0][1:] != (True, True, 0.8):
            return _falha(nome, 'tail nao continuo: %s' % (vistos,))
        if out['despachos'][0]['duplicada']:
            return _falha(nome, 'decisao marcada duplicada')
        dry.log(gate_reason='dry_continua_resumo', cenario=nome,
                compras=list(dry.compras), entry_s=vistos[0][0])
        return True
    finally:
        dry.fechar()


async def cenario_guarda_borda(logs_dir):
    # Decisao termina dentro da guarda: aplicador vivo recusa sem
    # consumir o pacote (merge 3B segue possivel) e sem compra.
    nome = 'guarda_borda_recusa'
    dry = _Dry(nome, logs_dir)
    rel = _Relogio(1_800_000_900.0 - 50.0)
    staging = StagingContinuo(clock=rel)
    esc = _escalonador(rel, simbolos=['frxEURUSD'])

    async def tail_dry(pk, *, conf_3b=None, continuo=False):
        raise AssertionError('tail chamado dentro da guarda')

    try:
        try:
            await rodada_continua(
                esc, analisar=_analisar_stageando(staging, rel),
                gate=dry.gate,
                aplicar=aplicar_continuo_vivo(staging, tail_dry,
                                              agora=rel))
        except GuardaBordaContinua:
            pass
        else:
            return _falha(nome, 'despachou dentro da guarda')
        if dry.compras or len(staging) != 1:
            return _falha(nome, 'compras=%s staging=%d'
                          % (dry.compras, len(staging)))
        dry.log(gate_reason='dry_continua_resumo', cenario=nome,
                compras=[], staging_preservado=1)
        return True
    finally:
        dry.fechar()


CENARIOS = {
    'fora_borda_despacha': cenario_fora_borda,
    'halt_barra_sem_analisar': cenario_halt,
    'limite_diario_barra': cenario_limite,
    'staging_expirado_recusa': cenario_staging_expirado,
    'soak_25_escalonado': cenario_soak,
    'compra_fora_borda_entry_continuo': cenario_compra_fora_borda,
    'guarda_borda_recusa': cenario_guarda_borda,
}


async def _main_async(cenario, logs_dir):
    Path(logs_dir).mkdir(parents=True, exist_ok=True)
    nomes = list(CENARIOS) if cenario == 'todos' else [cenario]
    ok = True
    for nome in nomes:
        if not await CENARIOS[nome](logs_dir):
            ok = False
    return 0 if ok else 3


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--cenario', default='todos',
                    choices=list(CENARIOS) + ['todos'])
    ap.add_argument('--logs-dir', default='dry-logs')
    args = ap.parse_args(argv)
    return asyncio.run(_main_async(args.cenario, args.logs_dir))


if __name__ == '__main__':
    raise SystemExit(main())
