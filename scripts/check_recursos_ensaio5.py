#!/usr/bin/env python3
"""Validador SOMENTE-LEITURA do ensaio 5 (recursos 2h, v22n f8/f9).

Driver (revisões registradas): cobertura >= 7200s CONTINUOS;
orders/intents/outbox == 0; amostrador soma a ARVORE INTEIRA (runner +
filhos + painel, decisão registrada) e reporta POR PROCESSO e
TOTAL, media/p95/pico + tempo acima SEPARADOS (o dono decide o
agregado); meta de RAM < 500 MB DECIMAL (500.000.000 B; reporta MiB
tambem) e CPU < 5% sobre o TOTAL; CPU% = 100*deltaCPU/(deltaWall*
CPUsLogicas) por processo; amostra invalida = nula, NUNCA 0 falso;
sondas com CADENCIA (primeira logo apos a auth, final proxima do fim,
run_id consistente) e todas ok; PRAGMA integrity_check = ok; SEM
PAINEL medido o resultado e PARCIAL (rc 3), NUNCA recursos_ok — a
meta <500 MB vale para engine+painel (decisão registrada). Runner que
termina antes invalida (cobertura pega); guard de producao.

Contrato do CSV (cultura INVARIANT, UTF-8 sem BOM, ~5s, UMA linha por
processo por amostra):
    ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct,monotonic_s
cpu_pct vazio = amostra invalida (sem baseline ou contador estranho).
O validador RECOMPUTA cpu_pct por pid (tolerancia 0.5 p.p.) usando os
deltas de monotonic_s do amostrador (NUNCA UTC inteiro) e as
cpus_logicas do diagnostico (--diag OBRIGATORIO, NUNCA os.cpu_count
local); csv com ',' decimal (pt-BR) e RECUSADO. processos.csv
OBRIGATORIO (--processos-csv): pid,creation_date,path,papel - toda
linha de amostra precisa de identidade registrada.

f9c (Driver 01:21-01:24, decisão registrada):
CSV ganha monotonic_s (Stopwatch do amostrador; NUNCA recomputar por
UTC) e o diagnostico exporta cpus_logicas (--diag OBRIGATORIO: o
validador USA esses valores, nunca os.cpu_count local); processos.csv
OBRIGATORIO (identidade pid+creation+path+papel: toda linha do CSV
precisa de identidade registrada); cobertura por PAPEL (painel que
some = REPROVADO, nunca verde); gap entre sondas <= 2x a cadencia;
agregados DECIDIDOS: CPU MEDIA total < 5% e RAM p95 total
< 500.000.000 B EXCLUINDO os 300s iniciais sao META (estouro =
ensaio_reprovado, relatado; NUNCA cortar agente/fonte/tela); pico so
registrado; vazamento: RAM media 90-120 min <= 1.15x de 30-60 min
(ensaio de 2h completo); saida separa dados_validos vs desempenho.

Saida: UMA linha JSON separando dados_validos de desempenho
(agregados, meta e vazamento). rc: 0 recursos_ok; 2 config_invalid;
3 parcial (engine ok, painel ausente); 4 dados_invalidos;
5 ensaio_reprovado. Metas DECIDIDAS (estouro = rc 5, NUNCA cortar
agente/fonte/tela): CPU MEDIA total < 5% e RAM p95 total
< 500.000.000 B, excluindo os 300s iniciais quando ha amostras alem
deles; vazamento: RAM media 90-120 min <= 1.15x a de 30-60 min do
tempo decorrido da sessao (decisão registrada), avaliado so
quando as duas janelas existem.
"""
import argparse
import csv
import json
import os
import sqlite3
import sys

# f9c (D): monotonic_s do Stopwatch do amostrador (deltas de CPU
# NUNCA por UTC inteiro).
HEADER = ('ts_epoch', 'pid', 'cpu_total_s', 'rss_bytes', 'cpu_pct',
        'monotonic_s')
# f9z (decisão registrada): schema v7 ADITIVO - private_bytes (Private
# Bytes/commit) por processo junto do working set: o Windows pode
# aparar o RSS de processo ocioso/minimizado e a meta nao pode passar
# so por causa do trim. CSVs v1 (6 colunas) seguem validos.
HEADER_V7 = HEADER + ('private_bytes',)
PROC_HEADER = ('pid', 'creation_date', 'path', 'papel')
LIMIAR_RAM_BYTES = 500_000_000          # 500 MB DECIMAL (decisão registrada)
LIMIAR_CPU_PCT = 5.0                    # 5% sobre o total (decisão registrada)
TOL_CPU_PP = 0.5
TABELAS_ORDEM = ('orders', 'order_intents', 'forex_demo_terminal_outbox')
TABELAS_PAINEL = ('signals', 'votes', 'decisions')
AQUECIMENTO_S = 300.0              # 5 min iniciais fora da meta (01:23:56)
REGIME_SPLIT_S = 900.0             # aquecimento 0-15 vs estavel 15+ (09:40:40)
JANELA_VAZ_SEG = (1800.0, 3600.0)    # 30-60 min decorridos (01:24:14)
JANELA_VAZ_ULT = (5400.0, 7200.0)    # 90-120 min decorridos (01:24:14)
FATOR_VAZAMENTO = 1.15               # ultima meia hora <= 1.15x a 2a
SONDA_MARGEM_INICIO_S = 600             # 1a sonda logo apos a auth
SONDA_MARGEM_FIM_S = 600                # sonda final proxima do fim
MIB = 1024.0 * 1024.0


def _emit(status, rc, **kw):
    print(json.dumps(dict(status=status, **kw), allow_nan=False,
                     sort_keys=True))
    return rc


def _float_invariant(txt):
    if type(txt) is not str or not txt or ',' in txt:
        return None
    try:
        v = float(txt)
    except ValueError:
        return None
    if v != v or v in (float('inf'), float('-inf')):
        return None
    return v


def _int_invariant(txt):
    if type(txt) is not str or not txt or ',' in txt or '.' in txt:
        return None
    try:
        return int(txt)
    except ValueError:
        return None


def _percentil(valores, q):
    if not valores:
        return None
    vs = sorted(valores)
    k = (len(vs) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(vs) - 1)
    return vs[lo] + (vs[hi] - vs[lo]) * (k - lo)


def _p95(valores):
    return _percentil(valores, 0.95)


def _p50(valores):
    return _percentil(valores, 0.50)


def _agrega(valores, tempos, limiar):
    if not valores:
        return None
    acima_s = sum(t for v, t in zip(valores, tempos) if v > limiar)
    return dict(media=sum(valores) / len(valores),
                p50=_p50(valores), p95=_p95(valores), pico=max(valores),
                amostras=len(valores), acima_limiar_s=acima_s)


def _com_mib(agg):
    if agg is None:
        return None
    out = dict(agg)
    for k in ('media', 'p50', 'p95', 'pico'):
        out[k + '_mib'] = agg[k] / MIB
    return out


def _le_amostras(csv_path):
    try:
        raw = open(csv_path, 'rb').read()
    except OSError:
        return None, 'csv_ausente', False
    if raw.startswith(b'\xef\xbb\xbf'):
        return None, 'csv_com_bom', False
    try:
        texto = raw.decode('utf-8')
    except UnicodeDecodeError:
        return None, 'csv_nao_utf8', False
    linhas = list(csv.reader(texto.splitlines()))
    if not linhas or tuple(linhas[0]) not in (HEADER, HEADER_V7):
        return None, 'csv_header_invalido', False
    header = tuple(linhas[0])
    v7 = header == HEADER_V7
    amostras = []
    for i, row in enumerate(linhas[1:], start=2):
        if len(row) != len(header):
            return None, 'csv_linha_%d_campos' % i, False
        ts = _int_invariant(row[0])
        pid = _int_invariant(row[1])
        cpu_total = _float_invariant(row[2])
        rss = _int_invariant(row[3])
        priv = _int_invariant(row[6]) if v7 else 0
        cpu_pct = (_float_invariant(row[4]) if row[4] != '' else None)
        if row[4] != '' and cpu_pct is None:
            return None, 'csv_linha_%d_locale' % i, False
        mono = _float_invariant(row[5])
        if (ts is None or pid is None or cpu_total is None
                or rss is None or mono is None or priv is None):
            return None, 'csv_linha_%d_invalida' % i, False
        amostras.append(dict(ts=ts, pid=pid, cpu_total_s=cpu_total,
                             rss_bytes=rss, cpu_pct=cpu_pct,
                             monotonic_s=mono, private_bytes=priv))
    if not amostras:
        return None, 'csv_sem_amostras', False
    return amostras, None, v7


def _le_diag(path):
    # f9c: cpus_logicas vem do diagnostico do amostrador, NUNCA do
    # os.cpu_count do host onde o validador roda (Driver 01:24).
    try:
        raw = open(path, 'rb').read()
    except OSError:
        return None, False, 'diag_ausente'
    try:
        j = json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        return None, False, 'diag_invalido'
    cpus = j.get('cpus_logicas') if type(j) is dict else None
    if type(cpus) is not int or cpus < 1:
        return None, False, 'diag_sem_cpus_logicas'
    # fim_normal (decisão registrada): o controlador registra
    # 'fim_normal_ensaio' quando o runner encerra a engine NO fim
    # planejado. Com a marca, a cobertura da engine e exigida ate o
    # fim planejado (nao depois); sem ela, vale a regra antiga.
    fim_normal = False
    phases = j.get('phases') if type(j) is dict else None
    if type(phases) is list:
        for ph in phases:
            if type(ph) is dict and ph.get('action') == 'fim_normal_ensaio':
                fim_normal = True
    return cpus, fim_normal, None


def _le_processos(path):
    # f9c: identidade por processo OBRIGATORIA (pid+creation+path+papel).
    try:
        raw = open(path, 'rb').read()
    except OSError:
        return None, 'processos_csv_ausente'
    if raw.startswith(b'\xef\xbb\xbf'):
        return None, 'processos_csv_com_bom'
    try:
        texto = raw.decode('utf-8')
    except UnicodeDecodeError:
        return None, 'processos_csv_nao_utf8'
    linhas = list(csv.reader(texto.splitlines()))
    if not linhas or tuple(linhas[0]) != PROC_HEADER:
        return None, 'processos_csv_header_invalido'
    ident = {}
    chaves_pid = {}
    for i, row in enumerate(linhas[1:], start=2):
        if len(row) != len(PROC_HEADER):
            return None, 'processos_csv_linha_%d_campos' % i
        pid = _int_invariant(row[0])
        # f9d (Driver 04:46, negativo 3): identidade INTEGRA por
        # amostra - path vazio = identidade incompleta (rc4).
        if (pid is None or not row[1] or not row[2]
                or row[3] not in ('engine', 'painel')):
            return None, 'processos_csv_linha_%d_invalida' % i
        # f9d (Driver 04:47): pid reutilizado com (creation, path)
        # DISTINTO torna a atribuicao das amostras ambigua = reprova.
        chaves_pid.setdefault(pid, set()).add((row[1], row[2]))
        ident.setdefault(pid, []).append(
            dict(creation=row[1], path=row[2], papel=row[3]))
    if not ident:
        return None, 'processos_csv_vazio'
    for pid, chaves in chaves_pid.items():
        if len(chaves) > 1:
            return None, 'processos_csv_pid_reuso_ambiguo'
    return ident, None


def _recomputa_por_pid(amostras, cpus):
    """CPU% por amostra a partir dos contadores crus DO MESMO pid.
    Primeira amostra do pid (sem baseline) e contador estranho = None
    (NUNCA 0). Devolve {indice: cpu_pct_ou_None}."""
    ultimo = {}
    out = {}
    for i, a in enumerate(amostras):
        ant = ultimo.get(a['pid'])
        if ant is not None:
            dt = a['monotonic_s'] - ant['monotonic_s']
            dc = a['cpu_total_s'] - ant['cpu_total_s']
            if dt > 0 and dc >= 0:
                out[i] = 100.0 * dc / (dt * cpus)
            else:
                out[i] = None
        else:
            out[i] = None
        ultimo[a['pid']] = a
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--csv', required=True)
    ap.add_argument('--db-path', required=True)
    ap.add_argument('--work-root', required=True)
    ap.add_argument('--diag', required=True)
    ap.add_argument('--processos-csv', required=True)
    ap.add_argument('--painel', choices=['presente', 'ausente'],
                    default='ausente')
    ap.add_argument('--min-cobertura-s', type=float, default=7200.0)
    ap.add_argument('--max-gap-s', type=float, default=15.0)
    ap.add_argument('--sonda-cadencia-s', type=float, default=300.0)
    # relatorio final (13:32:48): jsonl do --feed-tick-log para contar
    # reconexoes pelos FEED_RESUBSCRIBE (decisão registrada), nao pelo
    # contador. Opcional: sem ele o campo fica None, nunca reprova.
    ap.add_argument('--feed-log', default=None)
    args = ap.parse_args(argv)
    if (type(args.min_cobertura_s) is not float
            or not 1.0 <= args.min_cobertura_s <= 86400.0
            or type(args.max_gap_s) is not float
            or not 1.0 <= args.max_gap_s <= 3600.0
            or type(args.sonda_cadencia_s) is not float
            or not 1.0 <= args.sonda_cadencia_s <= 3600.0):
        return _emit('config_invalid', 2, fields=['cobertura'])

    amostras, erro, v7 = _le_amostras(args.csv)
    if erro is not None:
        return _emit('dados_invalidos', 4, motivo=erro)
    cpus, fim_normal, erro = _le_diag(args.diag)
    if erro is not None:
        return _emit('dados_invalidos', 4, motivo=erro)
    ident, erro = _le_processos(args.processos_csv)
    if erro is not None:
        return _emit('dados_invalidos', 4, motivo=erro)
    for a in amostras:
        if a['pid'] not in ident:
            return _emit('dados_invalidos', 4,
                         motivo='pid_sem_identidade', pid=a['pid'])

    por_pid_cpu = _recomputa_por_pid(amostras, cpus)
    for i, a in enumerate(amostras):
        rec = por_pid_cpu[i]
        if rec is None:
            if a['cpu_pct'] is not None:
                return _emit('dados_invalidos', 4,
                             motivo='cpu_sem_baseline_com_valor')
        elif a['cpu_pct'] is not None and abs(
                a['cpu_pct'] - rec) > TOL_CPU_PP:
            return _emit('dados_invalidos', 4, motivo='cpu_divergente')

    # cobertura continua (eixo de tempo, qualquer pid)
    eixo = sorted({a['ts'] for a in amostras})
    cobertura = eixo[-1] - eixo[0]
    gap = max((eixo[i] - eixo[i - 1]
               for i in range(1, len(eixo))), default=0)
    if cobertura < args.min_cobertura_s:
        return _emit('ensaio_reprovado', 5, motivo='cobertura_curta',
                     cobertura_s=cobertura)
    if gap > args.max_gap_s:
        return _emit('ensaio_reprovado', 5, motivo='cobertura_com_gap',
                     gap_s=gap)

    # f9d (Driver 04:47, negativo 4): duracao/gaps TAMBEM no eixo
    # MONOTONICO e coerencia com o UTC (CSV com UTC 7200s e monotonic
    # 1s = dados invalidos, nunca recursos_ok).
    eixo_mono = sorted({a['monotonic_s'] for a in amostras})
    cobertura_mono = eixo_mono[-1] - eixo_mono[0]
    if cobertura_mono < args.min_cobertura_s:
        return _emit('dados_invalidos', 4, motivo='cobertura_mono_curta',
                     cobertura_mono_s=cobertura_mono)
    gap_mono = max((eixo_mono[i] - eixo_mono[i - 1]
                    for i in range(1, len(eixo_mono))), default=0)
    if gap_mono > args.max_gap_s:
        return _emit('dados_invalidos', 4, motivo='eixo_mono_com_gap',
                     gap_s=gap_mono)
    if abs(cobertura - cobertura_mono) > args.max_gap_s:
        return _emit('dados_invalidos', 4, motivo='eixo_mono_diverge_utc',
                     cobertura_s=cobertura, cobertura_mono_s=cobertura_mono)

    # sondas: cadeia saudavel (f9q: reconexao/transitorio recuperado
    # contam, fatal 2x ou sem recuperacao reprovam), >=2, cadencia
    # (1a logo apos a auth = antes da 1a amostra + margem; final
    # proxima do fim), run_id consistente
    sondas = []
    probe_path = os.path.join(args.work_root, 'token-probe.jsonl')
    try:
        with open(probe_path, encoding='utf-8') as f:
            for linha in f:
                if not linha.strip():
                    continue
                try:
                    j = json.loads(linha)
                except ValueError:
                    return _emit('dados_invalidos', 4,
                                 motivo='sonda_linha_invalida')
                if j.get('type') != 'TOKEN_PROBE':
                    continue
                if type(j.get('probe_epoch')) not in (int, float):
                    return _emit('dados_invalidos', 4,
                                 motivo='sonda_sem_epoch')
                sondas.append(j)
    except OSError:
        return _emit('dados_invalidos', 4, motivo='sondas_ausentes')
    if not sondas:
        return _emit('dados_invalidos', 4, motivo='sondas_ausentes')
    # f9q (Driver 08:18 + decisão registrada): a sonda OBSERVA, nao
    # derruba. 'reconectado' e transitorio RECUPERADO (ok posterior)
    # sao registrados/contados no relatorio e NAO reprovam. Reprovam:
    # 'fatal' (codigo explicito confirmado 2x) e erro sem 'ok'
    # posterior ate o fim. Cobertura, gaps, ordens e demais criterios
    # INTOCADOS.
    resultados = [j.get('result') for j in sondas]
    if 'fatal' in resultados:
        j = sondas[resultados.index('fatal')]
        return _emit('ensaio_reprovado', 5, motivo='token_invalido',
                     erro=j.get('codigo') or j.get('error')
                     or 'desconhecido')
    sondas_reconectadas = 0
    sondas_recuperadas = 0
    for k, j in enumerate(sondas):
        r = j.get('result')
        if r == 'ok':
            continue
        if r == 'reconectado':
            sondas_reconectadas += 1
            continue
        if r in ('erro', 'reconnect_erro'):
            if 'ok' in resultados[k + 1:]:
                sondas_recuperadas += 1
                continue
            return _emit('ensaio_reprovado', 5,
                         motivo='sonda_sem_recuperacao',
                         erro=j.get('error') or 'desconhecido')
        return _emit('dados_invalidos', 4,
                     motivo='sonda_result_desconhecido')
    if len(sondas) < 2:
        return _emit('ensaio_reprovado', 5, motivo='sondas_insuficientes',
                     sondas=len(sondas))
    run_ids = {j.get('run_id') for j in sondas}
    if len(run_ids) != 1 or not run_ids.pop():
        return _emit('dados_invalidos', 4, motivo='sonda_run_id')
    epochs = sorted(j['probe_epoch'] for j in sondas)
    # margens limitadas pela cobertura: em janelas curtas a margem
    # encolhe junto (na 2h real valem os 600s cheios)
    margem = min(SONDA_MARGEM_INICIO_S, max(1.0, cobertura / 4.0))
    if epochs[0] > eixo[0] + margem:
        return _emit('ensaio_reprovado', 5,
                     motivo='sonda_inicial_fora_da_cadencia',
                     sonda_inicial=epochs[0])
    if epochs[-1] < eixo[-1] - margem:
        return _emit('ensaio_reprovado', 5,
                     motivo='sonda_final_fora_da_cadencia',
                     sonda_final=epochs[-1])
    # f9c (Driver 01:24): gap INTERNO entre sondas <= 2x a cadencia
    for k in range(1, len(epochs)):
        g = epochs[k] - epochs[k - 1]
        if g > 2.0 * args.sonda_cadencia_s:
            return _emit('ensaio_reprovado', 5, motivo='sonda_gap',
                         gap_s=g)

    # banco: integrity_check + ordens/intents/outbox 0 + guard conta
    try:
        conn = sqlite3.connect('file:%s?mode=ro' % args.db_path, uri=True)
    except sqlite3.Error:
        return _emit('dados_invalidos', 4, motivo='db_ausente')
    try:
        integ = conn.execute('PRAGMA integrity_check').fetchone()
        if not integ or integ[0] != 'ok':
            return _emit('dados_invalidos', 4,
                         motivo='integrity_check_falhou')
        contagens = {}
        for tabela in TABELAS_ORDEM:
            tem = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table'"
                ' AND name=?', (tabela,)).fetchone()
            if not tem:
                return _emit('dados_invalidos', 4,
                             motivo='tabela_ausente:' + tabela)
            contagens[tabela] = conn.execute(
                'SELECT COUNT(*) FROM ' + tabela).fetchone()[0]
        if sum(contagens.values()) != 0:
            return _emit('ensaio_reprovado', 5, motivo='ordem_no_ensaio',
                         contagens=contagens)
        for tabela in TABELAS_PAINEL:
            tem = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table'"
                ' AND name=?', (tabela,)).fetchone()
            if not tem:
                continue
            cols = [r[1] for r in conn.execute(
                'PRAGMA table_info(' + tabela + ')')]
            if 'conta' not in cols:
                return _emit('ensaio_reprovado', 5,
                             motivo='registro_sem_conta:' + tabela)
            n = conn.execute(
                "SELECT COUNT(*) FROM " + tabela
                + " WHERE conta IS NULL OR conta NOT IN ('DEMO','REAL')"
                ).fetchone()[0]
            if n:
                return _emit('ensaio_reprovado', 5,
                             motivo='conta_invalida:' + tabela)
            n = conn.execute(
                "SELECT COUNT(*) FROM " + tabela
                + " WHERE conta='REAL'").fetchone()[0]
            if n:
                return _emit('ensaio_reprovado', 5,
                             motivo='producao_recusado:' + tabela)
    finally:
        conn.close()

    # f9d (Driver 04:46 negativos 1/2; decisão registrada): cobertura
    # CONTINUA por PAPEL - engine SEMPRE, painel quando presente:
    # amostras do PRIMEIRO ao ULTIMO tick do eixo E gap interno <=
    # max-gap-s (default 15s, amostrador de 5s). Papel que some ou
    # fura o teto = REPROVADO, nunca verde.
    papeis = ['engine'] + (['painel'] if args.painel == 'presente' else [])
    for papel in papeis:
        pids_papel = {pid for pid, regs in ident.items()
                      if any(r['papel'] == papel for r in regs)}
        if papel == 'painel' and not pids_papel:
            return _emit('dados_invalidos', 4,
                         motivo='painel_sem_identidade')
        ts_papel = sorted(a['ts'] for a in amostras
                          if a['pid'] in pids_papel)
        # fim planejado (decisão registrada, aderencia literal 14:13): a
        # engine precisa estar viva em TODAS as amostras de 0 ate o
        # fim planejado (eixo[0] + min_cobertura_s), SEM margem na
        # borda; --max-gap-s vale so para os gaps internos. Com o
        # controlador em fim_normal, amostras DEPOIS do fim planejado
        # podem faltar (o controlador parou de amostrar porque o
        # runner encerrou a engine no fim). Sem a marca, vale a regra
        # antiga (cobertura ate o fim do eixo). Engine que morre antes
        # do fim planejado (ex.: 7190s de 7200s) reprova nos dois.
        exigido_ate = eixo[-1]
        if fim_normal and papel == 'engine':
            exigido_ate = min(eixo[-1], eixo[0] + args.min_cobertura_s)
        if (not ts_papel or min(ts_papel) > eixo[0]
                or max(ts_papel) < exigido_ate):
            return _emit('ensaio_reprovado', 5, motivo=papel + '_sumiu')
        gap_papel = max((ts_papel[i] - ts_papel[i - 1]
                         for i in range(1, len(ts_papel))), default=0)
        if gap_papel > args.max_gap_s:
            return _emit('ensaio_reprovado', 5,
                         motivo=papel + '_gap_interno', gap_s=gap_papel)

    # agregados POR PROCESSO e TOTAL (decisão registrada: meta sobre o total;
    # 00:47:59: 500 MB decimal reportando MiB)
    pids = sorted({a['pid'] for a in amostras})
    por_processo = {}
    for pid in pids:
        idx = [i for i, a in enumerate(amostras) if a['pid'] == pid]
        serie = [amostras[i] for i in idx]
        temps = [float(serie[k]['ts'] - serie[k - 1]['ts'])
                 if k else 0.0 for k in range(len(serie))]
        por_processo[str(pid)] = dict(
            ram=_com_mib(_agrega([a['rss_bytes'] for a in serie],
                                 temps, LIMIAR_RAM_BYTES)),
            cpu=_agrega([por_pid_cpu[i] for i in idx
                         if por_pid_cpu[i] is not None],
                        [temps[k] for k, i in enumerate(idx)
                         if por_pid_cpu[i] is not None],
                        LIMIAR_CPU_PCT),
            amostras=len(serie))
        if v7:
            # f9z: commit por processo, mesma agregacao do RSS
            por_processo[str(pid)]['ram_privada'] = _com_mib(_agrega(
                [a['private_bytes'] for a in serie], temps,
                LIMIAR_RAM_BYTES))
    # total por instante: soma do rss e do cpu% dos pids amostrados
    por_ts = {}
    for i, a in enumerate(amostras):
        slot = por_ts.setdefault(a['ts'], dict(rss=0, cpu=0.0, n=0,
                                               priv=0))
        slot['rss'] += a['rss_bytes']
        slot['priv'] += a['private_bytes']
        if por_pid_cpu[i] is not None:
            slot['cpu'] += por_pid_cpu[i]
            slot['n'] += 1  # n = pids com delta de cpu valido no tick
    eixo_temps = [float(eixo[k] - eixo[k - 1]) if k else 0.0
                  for k in range(len(eixo))]
    ram_total = _com_mib(_agrega([por_ts[t]['rss'] for t in eixo],
                                 eixo_temps, LIMIAR_RAM_BYTES))
    cpu_total = _agrega([por_ts[t]['cpu'] for t in eixo
                         if por_ts[t]['n']],
                        [eixo_temps[k] for k, t in enumerate(eixo)
                         if por_ts[t]['n']],
                        LIMIAR_CPU_PCT)

    # f9c (decisão registrada): metas DECIDIDAS sobre o tempo
    # decorrido da sessao (monotonic_s), excluindo os 300s iniciais
    # quando ha amostras alem deles; vazamento 30-60 vs 90-120 min.
    mono0 = min(a['monotonic_s'] for a in amostras)
    decorrido = {}
    for a in amostras:
        d = a['monotonic_s'] - mono0
        cur = decorrido.get(a['ts'])
        decorrido[a['ts']] = d if cur is None else max(cur, d)
    meta_ticks = [t2 for t2 in eixo if decorrido[t2] > AQUECIMENTO_S]
    if not meta_ticks:
        # ensaio curto demais para excluir aquecimento: meta sobre tudo
        meta_ticks = list(eixo)
    temps_por_ts = dict(zip(eixo, eixo_temps))
    ram_meta = _agrega([por_ts[t2]['rss'] for t2 in meta_ticks],
                       [temps_por_ts[t2] for t2 in meta_ticks],
                       LIMIAR_RAM_BYTES)
    cpu_vals = [por_ts[t2]['cpu'] for t2 in meta_ticks if por_ts[t2]['n']]
    cpu_media_meta = (sum(cpu_vals) / len(cpu_vals)) if cpu_vals else None
    j_seg = [por_ts[t2]['rss'] for t2 in eixo
             if JANELA_VAZ_SEG[0] <= decorrido[t2] < JANELA_VAZ_SEG[1]]
    j_ult = [por_ts[t2]['rss'] for t2 in eixo
             if JANELA_VAZ_ULT[0] <= decorrido[t2] <= JANELA_VAZ_ULT[1]]
    if j_seg and j_ult:
        m_seg = sum(j_seg) / len(j_seg)
        m_ult = sum(j_ult) / len(j_ult)
        vazamento = dict(media_30_60=m_seg, media_90_120=m_ult,
                         razao=(m_ult / m_seg if m_seg > 0 else None),
                         fator_limite=FATOR_VAZAMENTO)
    else:
        vazamento = None
    # regime separado (decisão registrada): aquecimento 0-15 min e
    # estavel 15+ reportados lado a lado (p50/p95/media de RAM e CPU
    # do TOTAL por instante). Janela vazia = None, nunca inventa.
    def _janela(lo, hi):
        ticks = [t2 for t2 in eixo if lo <= decorrido[t2] < hi]
        if not ticks:
            return None
        tt = [temps_por_ts[t2] for t2 in ticks]
        cpu_j = [por_ts[t2]['cpu'] for t2 in ticks if por_ts[t2]['n']]
        cpu_tt = [temps_por_ts[t2] for t2 in ticks if por_ts[t2]['n']]
        return dict(amostras=len(ticks),
                    ram=_com_mib(_agrega([por_ts[t2]['rss'] for t2 in ticks],
                                         tt, LIMIAR_RAM_BYTES)),
                    cpu=_agrega(cpu_j, cpu_tt, LIMIAR_CPU_PCT))
    janelas = dict(aquecimento_0_15=_janela(0.0, REGIME_SPLIT_S),
                   estavel_15_mais=_janela(REGIME_SPLIT_S,
                                           float('inf')))
    desempenho = dict(
        ram_total=ram_total, cpu_total=cpu_total,
        por_processo=por_processo,
        janelas=janelas,
        **(dict(ram_privada_total=_com_mib(_agrega(
            [por_ts[t]['priv'] for t in eixo], eixo_temps,
            LIMIAR_RAM_BYTES))) if v7 else {}),
        meta=dict(amostras=len(meta_ticks),
                  aquecimento_s=AQUECIMENTO_S,
                  ram_p95=(ram_meta['p95'] if ram_meta else None),
                  cpu_media=cpu_media_meta),
        vazamento=vazamento)
    # reconexoes do feed contadas pelos FEED_RESUBSCRIBE do jsonl
    # (decisão registrada: NAO pelo contador FEED_RECONNECT). --feed-log
    # ausente = None; arquivo ausente = dados_invalidos.
    reconexoes_feed = None
    if args.feed_log is not None:
        try:
            with open(args.feed_log, encoding='utf-8') as fh:
                resubs = []
                for linha in fh:
                    try:
                        ev = json.loads(linha)
                    except (ValueError, TypeError):
                        continue
                    if (type(ev) is dict
                            and ev.get('type') == 'FEED_RESUBSCRIBE'
                            and type(ev.get('monotonic_s')) in (int, float)):
                        resubs.append(ev)
        except OSError:
            return _emit('dados_invalidos', 4, motivo='feed_log_ausente')
        por_symbol = {}
        for ev in resubs:
            s = ev.get('symbol') or '?'
            por_symbol[s] = por_symbol.get(s, 0) + 1
        monos = sorted(ev['monotonic_s'] for ev in resubs)
        intervalos = [monos[k] - monos[k - 1]
                      for k in range(1, len(monos))]
        reconexoes_feed = dict(
            total=len(resubs), por_symbol=por_symbol,
            intervalo_min_s=(min(intervalos) if intervalos else None),
            intervalo_p50_s=(_p50(intervalos) if intervalos else None),
            intervalo_max_s=(max(intervalos) if intervalos else None))
    base = dict(cobertura_s=cobertura, sondas=len(sondas),
                sondas_reconectadas=sondas_reconectadas,
                sondas_recuperadas=sondas_recuperadas,
                reconexoes_feed=reconexoes_feed,
                orders=0, intents=0, outbox=0,
                dados_validos=True, desempenho=desempenho,
                limiares=dict(ram_bytes=LIMIAR_RAM_BYTES,
                              ram_mib=LIMIAR_RAM_BYTES / MIB,
                              cpu_pct=LIMIAR_CPU_PCT))
    falhas = []
    if ram_meta is not None and ram_meta['p95'] >= LIMIAR_RAM_BYTES:
        falhas.append('meta_ram_p95')
    if cpu_media_meta is not None and cpu_media_meta >= LIMIAR_CPU_PCT:
        falhas.append('meta_cpu_media')
    if falhas:
        return _emit('ensaio_reprovado', 5, motivo='meta_estourada',
                     falhas=falhas, **base)
    if (vazamento is not None and vazamento['razao'] is not None
            and vazamento['razao'] > FATOR_VAZAMENTO):
        return _emit('ensaio_reprovado', 5, motivo='vazamento_ram',
                     **base)
    if args.painel == 'ausente':
        # decisão registrada: sem painel medido NUNCA passa como
        # engine+painel: engine sozinho e PARCIAL.
        return _emit('parcial', 3, motivo='painel_ausente', **base)
    return _emit('recursos_ok', 0, **base)


if __name__ == '__main__':
    sys.exit(main())
