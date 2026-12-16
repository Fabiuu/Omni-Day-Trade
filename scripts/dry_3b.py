#!/usr/bin/env python3
"""Dry automatizado do 3B (acelerador 6; cenarios o dono/assistente +
16:17 + 19:06, contrato CI com o Driver em dry-3b-windows.yml):

    python scripts/dry_3b.py --cenario X --logs-dir dry-logs

Roda a ORQUESTRACAO multi REAL (montar_candidatos -> executar_borda_async
com o gate por contrato do runner -> sombras da regra 20 medidas no
medidor de acerto) OFFLINE: sem Deriv, sem rede, SEM BUY (o aplicador
dry grava a intencao como 'reserved' e NUNCA emite frame de compra -
mesmo contrato do --dry-dispatch: 0 ordens). Grava 1 cycle-log JSONL por
cenario em --logs-dir (artifact dry-cycle-logs alimenta o
relatorio_pos_dry do build final).

Cenarios (obrigatorios 16:11/16:17):
  tres_aprovados_uma_sombra            4 candidatos -> 3 aprovados (teto) +
                                       1 sombra (teto) + PAUSA entre a 1a
                                       e a 2a compra (hotfix 4: so a 1a sai)
  mesma_perna_moeda_segundo_vira_sombra  EURUSD + EURJPY (mesma perna EUR):
                                       o 2o vira sombra 'perna_repetida',
                                       medida separada no medidor
  limite_diario_quase_atingido_cascata limite diario quase batido: desconto
                                       em cascata no plano (stakes 1.0 ->
                                       0.5 -> sombra) e o gate re-lido por
                                       compra barra o restante
  todos                                os 3 em sequencia

Saida: 0 = todos os cenarios pedidos materializaram as marcas esperadas
(auto-checagem nas linhas gravadas); 3 = algum cenario NAO materializou
(detalhe no stderr); 2 = uso invalido.
"""
import argparse
import asyncio
import json
import os
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.aceite_1_live_demo as runner  # noqa: E402
import scripts.acerto_direcional as ad  # noqa: E402
from engine.application.candidatos_borda import montar_candidatos  # noqa: E402
from engine.application.dispatch_multi_ciclo import executar_borda_async  # noqa: E402
from engine.risk.manager import RiskLimits, RiskManager  # noqa: E402
from engine.risk.forex_stake_cfg import cfg_do_env  # noqa: E402

REF = 'dot-' + '0' * 32
SCOPE = REF + ':forex'
EPOCH = 1_800_000_900

CANDIDATOS_4 = [
    {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8},
    {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.7},
    {'symbol': 'frxEURGBP', 'direction': 'PUT', 'confianca': 0.6},
    {'symbol': 'frxUSDCHF', 'direction': 'CALL', 'confianca': 0.5},
]
CANDIDATOS_PERNA = [
    {'symbol': 'frxEURUSD', 'direction': 'CALL', 'confianca': 0.8},
    {'symbol': 'frxEURJPY', 'direction': 'CALL', 'confianca': 0.7},
    {'symbol': 'frxGBPUSD', 'direction': 'PUT', 'confianca': 0.6},
]


class _Dry:
    """Contexto de UM cenario: sqlite real (schema do runner), gate na
    MESMA composicao do _gate_3b do runner (PAUSAR pela fonte unica
    _motivo_pausa_gate + limite diario re-lido por compra, regra F16),
    log JSONL no formato do cycle-log. NUNCA compra: o aplicador grava
    a intencao 'reserved' (reservada, sem frame) e loga."""

    def __init__(self, cenario, logs_dir):
        self.cenario = cenario
        self.work_root = Path(tempfile.mkdtemp(prefix='dry3b-'))
        self.db = self.work_root / 'run.sqlite'
        self.conn = sqlite3.connect(str(self.db), isolation_level=None)
        self.conn.execute('PRAGMA synchronous=FULL')
        self.conn.executescript(
            runner.SCHEMA_SQL.read_text(encoding='utf-8'))
        runner.install_intent_schema(self.conn)
        self.risk = RiskManager(RiskLimits(), journal_conn=self.conn,
                                intent_conn=self.conn, scope=REF,
                                forex_cfg=cfg_do_env({"ODT_FOREX_LIMITE_PERDA_SESSAO_USD": "10", "ODT_FOREX_LIMITE_PERDA_DIARIA_USD": "10"}))
        self.logs_path = Path(logs_dir) / ('cycle-log-%s.jsonl' % cenario)
        self.compras = []
        self.seq = 0

    def log(self, **kw):
        self.seq += 1
        linha = {'run_id': os.environ.get('ODT_RUN_ID') or 'dry-3b',
                 'pid': os.getpid(), 'ts': round(time.time(), 3),
                 'seq': self.seq, 'cenario': self.cenario}
        linha.update(kw)
        with open(self.logs_path, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(linha, sort_keys=True) + '\n')

    def gate(self):
        # Fonte UNICA module-level do runner (_gate_3b_motivo, v22x38c):
        # PAUSAR + limite diario re-lido ANTES de cada compra. O dry NAO
        # tem copia propria da composicao - mesma funcao de producao.
        return runner._gate_3b_motivo(self.conn, self.risk, REF,
                                      self.work_root)

    def semear_perda_hoje(self, total):
        # Perda real do dia (state settled, settle_profit negativo) em
        # scopes POR PAR ('ref:forex:<par>', como o DEMO multi-par grava
        # de verdade): alimenta _perda_real_hoje_conta na leitura do
        # gate. Match exato com o ref leria SEMPRE 0 (achado v22x38c).
        agora = int(time.time())
        metade = total / 2.0
        for i, par in enumerate(('frxAUDUSD', 'frxUSDCAD')):
            self.conn.execute(
                "INSERT INTO order_intents(idempotency_key,scope,"
                "decision_id,proposal_id,ask_price,created_ms,state,"
                "contract_id,settle_profit,settle_epoch) VALUES(?,?,?,?,"
                "1,?,'settled',?,?,?)",
                ('%s:forex:%s:decision:dry%d' % (REF, par, i),
                 SCOPE + ':' + par, 1000 + i, 'pdry%d' % i,
                 agora * 1000, 9000 + i, '%.2f' % (-metade), agora))

    async def aplicar(self, reserva):
        # DRY: NUNCA frame BUY. A intencao fica 'intent' (reservada, SEM
        # frame - expira sem ordem, mesmo contrato do --dry-dispatch),
        # ativa para o reserved_count do gate da proxima compra (como uma
        # compra de verdade); a linha prova o que seria comprado.
        self.compras.append(reserva['symbol'])
        self.conn.execute(
            "INSERT INTO order_intents(idempotency_key,scope,decision_id,"
            "proposal_id,ask_price,created_ms,state,contract_id)"
            " VALUES(?,?,?,?,1,?,'intent',NULL)",
            (reserva.get('proposal_id') or
             '%s:forex:%s:decision:dry' % (REF, reserva['symbol']),
             SCOPE + ':' + reserva['symbol'], 2000 + len(self.compras),
             'p' + reserva['symbol'], int(time.time() * 1000)))
        self.log(gate_reason='dry_aplicacao_3b',
                 symbol=reserva['symbol'],
                 direction=reserva.get('direction'),
                 stake=reserva.get('stake'), compra_real=False)

    def registrar_sombra(self, sombra):
        self.log(gate_reason='sombra_regra20_3b', symbol=sombra.get('symbol'),
                 direction=sombra.get('direction'), approved=False,
                 cycle_id=sombra.get('cycle_id'))

    async def rodar(self, selecoes, *, pausar_apos_primeira=False,
                    limite_diario_usd=None, perda_acumulada_usd=0.0):
        mc = montar_candidatos(selecoes)
        aplicar = self.aplicar
        if pausar_apos_primeira:
            async def aplicar_p(reserva):
                await self.aplicar(reserva)
                # Operador pausa apos a 1a compra (hotfix 4: o gate
                # re-lido ANTES da 2a tem que barrar so as seguintes).
                (self.work_root / 'PAUSA_NORMAL').touch()
            aplicar = aplicar_p
        out = await executar_borda_async(
            mc['candidatos'], [], cycle_id='borda3b:%d' % EPOCH,
            calibrada=mc['calibrada'], gate=self.gate, aplicar=aplicar,
            # seam explicito do dry: prova a sombra de recusados
            # (regra 20); producao usa o default = universo inteiro.
            registrar_sombra=self.registrar_sombra, max_pares=3,
            limite_diario_usd=limite_diario_usd,
            perda_acumulada_usd=perda_acumulada_usd)
        # Regra 20 (16:11/16:17 + 19:07): recusado por DECISAO vira sombra
        # MEDIDA, separada por motivo (mesma ligacao do runner).
        sombras_dec = runner._registrar_sombra_recusados_3b(out['recusados'])
        for sr in sombras_dec:
            self.registrar_sombra(dict(sr, cycle_id='borda3b:%d' % EPOCH))
            runner._persist_sombra_decisao_3b(
                self.conn, symbol=sr['symbol'], direction=sr['direction'],
                epoch=EPOCH, motivo=sr['motivo'])
        for b in out['execucao']['bloqueadas']:
            self.log(gate_reason='dry_bloqueada_3b',
                     symbol=b['reserva']['symbol'], motivo=b['motivo'])
        self.log(gate_reason='orquestracao_3b', symbol=None,
                 approved=bool(out['execucao']['executadas']),
                 cycle_id='borda3b:%d' % EPOCH,
                 executadas=len(out['execucao']['executadas']),
                 bloqueadas=len(out['execucao']['bloqueadas']),
                 sombras=len(out['sombras']) + len(sombras_dec),
                 recusados=len(out['recusados']),
                 gate_chamadas=out['execucao']['gate_chamadas'])
        return out, sombras_dec

    def fechar(self):
        self.conn.close()


def _falha(cenario, msg):
    print('dry_3b [%s]: FALHOU - %s' % (cenario, msg), file=sys.stderr)
    return False


async def cenario_tres_aprovados_uma_sombra(logs_dir):
    nome = 'tres_aprovados_uma_sombra'
    dry = _Dry(nome, logs_dir)
    try:
        out, sombras_dec = await dry.rodar(CANDIDATOS_4,
                                           pausar_apos_primeira=True)
        ex = out['execucao']
        if len(ex['executadas']) != 1 or dry.compras != ['frxEURUSD']:
            return _falha(nome, 'esperada 1 compra (pausa apos a 1a), '
                          'veio %s' % dry.compras)
        if [b['motivo'] for b in ex['bloqueadas']] != ['pausa_normal'] * 2:
            return _falha(nome, 'bloqueadas sem motivo pausa_normal: %s'
                          % [b['motivo'] for b in ex['bloqueadas']])
        if [s['motivo'] for s in sombras_dec] != ['teto_pares_borda']:
            return _falha(nome, 'sombra do 4o (teto) ausente: %s'
                          % sombras_dec)
        por_motivo = ad.relatorio_sombras(dry.conn)
        if por_motivo.get('teto_pares_borda', {}).get('sinais') != 1:
            return _falha(nome, 'sombra teto nao entrou no medidor')
        return True
    finally:
        dry.fechar()


async def cenario_mesma_perna(logs_dir):
    nome = 'mesma_perna_moeda_segundo_vira_sombra'
    dry = _Dry(nome, logs_dir)
    try:
        out, sombras_dec = await dry.rodar(CANDIDATOS_PERNA)
        if sorted(dry.compras) != ['frxEURUSD', 'frxGBPUSD']:
            return _falha(nome, 'esperadas 2 compras, veio %s' % dry.compras)
        if sombras_dec != [dict(symbol='frxEURJPY', direction='CALL',
                                motivo='perna_repetida')]:
            return _falha(nome, '2o da mesma perna nao virou sombra: %s'
                          % sombras_dec)
        por_motivo = ad.relatorio_sombras(dry.conn)
        if set(por_motivo) != {'perna_repetida'}:
            return _falha(nome, 'medidor sem perna_repetida separada: %s'
                          % sorted(por_motivo))
        return True
    finally:
        dry.fechar()


async def cenario_limite_cascata(logs_dir):
    nome = 'limite_diario_quase_atingido_cascata'
    dry = _Dry(nome, logs_dir)
    try:
        # Limite de sessao USD 10 (check_forex_session): perda do dia
        # 8.5 -> a 1a compra cabe (-8.5-0-1 = -9.5); reservada ela, a 2a
        # estoura (-8.5-1-1 = -10.5) e o gate barra em cascata. No plano,
        # o MESMO limite (10) desconta em cascata: stake 1.0 -> 0.5 ->
        # sombra (16:17: desconto em cascata entre as compras da borda).
        dry.semear_perda_hoje(8.5)
        out, _ = await dry.rodar(
            CANDIDATOS_4[:3], limite_diario_usd=10.0,
            perda_acumulada_usd=8.5)
        ex = out['execucao']
        if dry.compras != ['frxEURUSD']:
            return _falha(nome, 'esperada so a 1a compra, veio %s'
                          % dry.compras)
        motivos = [b['motivo'] for b in ex['bloqueadas']]
        if not motivos or not all(m.startswith('limite_diario_')
                                  for m in motivos):
            return _falha(nome, 'gate nao barrou por limite: %s' % motivos)
        sombras_lim = [s for s in out['sombras']]
        stakes = [(p['symbol'], p['stake'], p['sombra'])
                  for p in out['plano']]
        if not any('limite_diario' in m for p in out['plano']
                   for m in p['motivos']):
            return _falha(nome, 'plano sem desconto em cascata: %s' % stakes)
        dry.log(gate_reason='dry_limite_cascata_resumo', plano=stakes,
                sombras_limite=len(sombras_lim))
        return True
    finally:
        dry.fechar()


CENARIOS = {
    'tres_aprovados_uma_sombra': cenario_tres_aprovados_uma_sombra,
    'mesma_perna_moeda_segundo_vira_sombra': cenario_mesma_perna,
    'limite_diario_quase_atingido_cascata': cenario_limite_cascata,
}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--cenario', required=True,
                    choices=sorted(CENARIOS) + ['todos'])
    ap.add_argument('--logs-dir', required=True)
    a = ap.parse_args(argv)
    logs_dir = Path(a.logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)
    nomes = sorted(CENARIOS) if a.cenario == 'todos' else [a.cenario]
    falhas = 0
    for nome in nomes:
        ok = asyncio.run(CENARIOS[nome](logs_dir))
        print('dry_3b [%s]: %s (log: %s)'
              % (nome, 'OK' if ok else 'FALHOU',
                 str(logs_dir / ('cycle-log-%s.jsonl' % nome))))
        falhas += 0 if ok else 1
    return 3 if falhas else 0


if __name__ == '__main__':
    sys.exit(main())
