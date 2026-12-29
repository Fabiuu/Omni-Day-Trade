"""Leitor SOMENTE-LEITURA dos registros REAIS do runner continuo
(Driver 06:47, contrato do painel; decisao do Driver via parent
07:00: opcao B - so painel, runner v22x10 intocado).

Fontes reais do continuo (o runner roda Orchestrator(conn=None), logo
NENHUM forex_directional_* chega ao journal do run.sqlite):
- work/cycle-log.jsonl: 1 linha por ciclo (run_id/pid, symbol, votes
  REAIS da coleta Groq por agente, tokei, atlas, gate_reason, payout,
  quorum, payout_abaixo_piso, par_trocado_*, llm_routes);
- run.sqlite tabela decisions (reasons, ex. abortada=reservation_refused);
- journal kind v20_smoke_cycle (smoke; NAO e o fluxo continuo).

Regras duras (contrato): NADA de votos sintetizados - agente sem
registro na linha aparece 'unavailable'; shadow/hipotetico NUNCA vira
BUY; falha de leitura = indisponivel honesto, nunca inventa dado.
"""
import hashlib
import json
import math
import sqlite3
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112
from engine.storage.forex_status import ROSTER
from engine.ops.linkguard import is_link

# update1 (decisão registrada via parent): whitelist alargada para o universo
# dos 25 pares do seletor (fonte canonica, a mesma de forex_status.py).
# Causa provada no PC (Driver 12:04): com 3 pares fixos, o par operado
# pelo seletor (ex. frxAUDCAD) tomava invalid_symbol (422). R_100 e
# sinteticos seguem FORA do universo = invalid_symbol (fail-closed).
_SYMBOLS = FOREX_UNIVERSE_20261112
_TAIL_BYTES = 262144
_MAX_LINE_BYTES = 65536


# Item 31 (CPU do painel): o polling relia e reparseava a cauda do
# cycle-log e a cauda de TODOS os votes-*.jsonl a cada chamada,
# mesmo sem nada novo. Cache por assinatura (mtime_ns + tamanho):
# arquivo mudou, rele na chamada seguinte; nunca serve alem dela.
_CACHE_TAIL = {}
_CACHE_EXPORT = {}


def _assinatura(path):
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _tail_linhas(path):
    """Ultimas linhas do cycle-log (cauda limitada; arquivo grande nao
    e lido inteiro). Linhas truncadas/corrompidas sao ignoradas."""
    p = Path(path)
    if any(is_link(q) for q in (p, *p.parents)):
        raise ValueError('symlink_forbidden')
    if not p.is_file():
        return []
    sig = _assinatura(p)
    if sig is None:
        return []
    ant = _CACHE_TAIL.get(str(p))
    if ant is not None and ant[0] == sig:
        return [obj for obj, _n in ant[2]]
    tamanho = sig[1]
    # Incremental: append le e parseia so os bytes novos, aparando a
    # janela para os ultimos _TAIL_BYTES (mesma semantica da cauda).
    if ant is not None and ant[1] <= tamanho <= ant[1] + 8 * 1024 * 1024:
        ini = max(0, ant[1] - 4096)
        try:
            with open(p, 'rb') as fh:
                fh.seek(ini)
                bruto = fh.read()
        except OSError:
            bruto = None
        if bruto is not None and len(bruto) == tamanho - ini and \
                hashlib.sha256(bruto[:ant[1] - ini]).digest() == ant[3]:
            dados = bruto[ant[1] - ini:]
            corte = dados.rfind(b'\n')
            if corte < 0:
                _CACHE_TAIL[str(p)] = (sig, ant[1], ant[2], ant[3])
                return [obj for obj, _n in ant[2]]
            itens = list(ant[2])
            for raw in dados[:corte].split(b'\n'):
                if not raw or len(raw) > _MAX_LINE_BYTES:
                    continue
                try:
                    obj = json.loads(raw.decode('utf-8'))
                except (ValueError, UnicodeDecodeError):
                    continue
                if type(obj) is dict:
                    itens.append((obj, len(raw) + 1))
            total = sum(n for _o, n in itens)
            while itens and total > _TAIL_BYTES:
                total -= itens.pop(0)[1]
            if _assinatura(p) == sig:
                _CACHE_TAIL.clear()
                novo = ant[1] + corte + 1
                _CACHE_TAIL[str(p)] = (
                    sig, novo, itens,
                    hashlib.sha256(
                        bruto[max(0, novo - 4096) - ini:
                              novo - ini]).digest())
            return [obj for obj, _n in itens]
    with open(p, 'rb') as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - _TAIL_BYTES))
        data = fh.read()
    corte = data.rfind(b'\n')
    itens = []
    for raw in data[:corte].split(b'\n') if corte >= 0 else []:
        if not raw or len(raw) > _MAX_LINE_BYTES:
            continue
        try:
            obj = json.loads(raw.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            continue
        if type(obj) is dict:
            itens.append((obj, len(raw) + 1))
    offset = (max(0, size - _TAIL_BYTES) + corte + 1
              if corte >= 0 else size)
    if _assinatura(p) == sig:
        try:
            with open(p, 'rb') as fh:
                fh.seek(max(0, offset - 4096))
                prefixo = fh.read(offset - max(0, offset - 4096))
        except OSError:
            prefixo = b''
        _CACHE_TAIL.clear()
        _CACHE_TAIL[str(p)] = (sig, offset, itens,
                               hashlib.sha256(prefixo).digest())
    return [obj for obj, _n in itens]


def _ts_epoch(obj):
    # Parcial bug 9: a linha real tambem grava ts_epoch numerico; sem
    # le-lo, a idade caia para o mtime do arquivo e voto de borda
    # antiga parecia fresco a cada escrita nova de outro par.
    ep = obj.get('ts_epoch')
    if type(ep) in (int, float) and not isinstance(ep, bool) \
            and ep > 0:
        return float(ep)
    ts = obj.get('ts')
    if type(ts) is not str:
        return None
    try:
        return datetime.fromisoformat(
            ts.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def _export_votos_sem_cache(work_root, dia=None):
    """Driver gate v22x11 item 1: o export --export-votes-jsonl grava
    votos REAIS em work/votes-YYYY-MM-DD.jsonl ANTES dos gates de
    coleta/reserva (o cycle-log dessas bordas sai SEM votes). Chave de
    juncao honesta: cycle_id (a linha do cycle-log tem symbol; a do
    export nao - juntar por cycle_id evita mostrar voto de OUTRO par).
    Devolve {cycle_id: linha}."""
    root = Path(work_root)
    dias = [dia] if dia else None
    if dias is None:
        try:
            dias = sorted(p.name for p in root.glob('votes-*.jsonl'))
        except OSError:
            return {}
    por_ciclo = {}
    for nome in dias:
        p = root / nome
        if any(is_link(q) for q in (p, *p.parents)) or not p.is_file():
            continue
        try:
            with open(p, 'rb') as fh:
                fh.seek(0, 2)
                size = fh.tell()
                fh.seek(max(0, size - _TAIL_BYTES))
                data = fh.read()
        except OSError:
            continue
        for raw in data.split(b'\n'):
            if not raw or len(raw) > _MAX_LINE_BYTES:
                continue
            try:
                obj = json.loads(raw.decode('utf-8'))
            except (ValueError, UnicodeDecodeError):
                continue
            if type(obj) is dict and type(obj.get('votes')) is dict \
                    and obj.get('cycle_id') is not None:
                por_ciclo[obj['cycle_id']] = obj
    return por_ciclo


def _export_votos(work_root, dia=None):
    """_export_votos_sem_cache com cache por assinatura dos arquivos
    votes-*.jsonl (item 31): sem cache, cada poll relia a cauda de
    todos os dias gravados. Dia explicito nao usa cache."""
    if dia:
        return _export_votos_sem_cache(work_root, dia)
    root = Path(work_root)
    try:
        sig = tuple(sorted(
            (p.name, st.st_mtime_ns, st.st_size)
            for p in root.glob('votes-*.jsonl')
            for st in (p.stat(),)))
    except OSError:
        return _export_votos_sem_cache(work_root)
    chave = str(root)
    ant = _CACHE_EXPORT.get(chave)
    if ant is not None and ant[0] == sig:
        return dict(ant[1])
    out = _export_votos_sem_cache(work_root)
    _CACHE_EXPORT.clear()
    _CACHE_EXPORT[chave] = (sig, out)
    return dict(out)


def _base(symbol):
    return dict(schema_version=1, symbol=symbol, conta=None,
                execution_allowed=False, real_activation_available=False,
                source='cycle_log', live=False, status='unavailable',
                age_s=None, run_id=None, cycle_id=None, gate_reason=None,
                age_fonte=None,
                agents=[dict(id=i, name=n, role=r, status='unavailable',
                             direction=None, confidence=None)
                        for i, n, r in ROSTER],
                tokei=dict(status='unavailable', block_new_entries=True,
                           reason_code='unknown'),
                atlas=dict(status='unavailable', adjustment=None,
                           confidence=None, calibrated=False))


def _migracao_evidencia(work_root, now_epoch):
    """Bug 30: status da migracao automatica de evidencia DRY
    (work/migracao-evidencia.json, gravado pelo gerador). Sem
    isso, motor aguardando a prova da versao atual parecia so
    'unavailable' no painel, sem motivo. So codigos fechados
    e idade; arquivo ausente/invalido = None (nada inventado,
    nenhum voto de outro par atribuido)."""
    p = Path(work_root) / 'migracao-evidencia.json'
    if any(is_link(q) for q in (p, *p.parents)) or not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if type(doc) is not dict:
        return None
    status = doc.get('status')
    if status not in ('rodando', 'ok', 'falhou', 'aguardando_janela'):
        return None
    rc = doc.get('rc')
    if rc is not None and type(rc) is not int:
        return None
    ts = doc.get('ts')
    idade = None
    if type(ts) in (int, float) and not isinstance(ts, bool) \
            and math.isfinite(ts) and ts > 0:
        idade = max(0.0, float(now_epoch) - float(ts))
    out = dict(status=status, rc=rc, idade_s=idade)
    if status == 'aguardando_janela':
        # Issue 631: janela fechada/sem votos nao e falha; o painel
        # mostra quanto falta para o retry da reabertura.
        retry = doc.get('retry_after_ts')
        if type(retry) in (int, float) \
                and not isinstance(retry, bool) \
                and math.isfinite(retry) and retry > 0:
            out['retry_after_ts'] = float(retry)
            out['falta_s'] = max(0.0, float(retry)
                                 - float(now_epoch))
        out['etapa'] = 'aguardando_janela'
        return out
    if status != 'rodando':
        return out
    # Etapa/tempo/falta: o ensaio DRY tem teto de 30 min por
    # tentativa e as bordas sao de 15 min; sem isso o painel
    # nao mostrava em que etapa estava, quanto faltava nem
    # quando a proxima borda dependente chegava.
    # Issue 625: retomada apos update carrega prazo_ts do
    # checkpoint; idade/falta seguem do inicio original, sem
    # zerar a contagem a cada instalacao.
    prazo = doc.get('prazo_ts')
    if type(prazo) in (int, float) and not isinstance(prazo, bool) \
            and math.isfinite(prazo) and prazo > 0 \
            and idade is not None:
        out['teto_s'] = max(1800.0, float(prazo) - float(ts))
        out['falta_s'] = max(0.0, float(prazo) - float(now_epoch))
        out['retomada'] = doc.get('retomada') is True
    else:
        out['teto_s'] = 1800.0
        out['falta_s'] = (max(0.0, 1800.0 - idade)
                          if idade is not None else None)
    # Gerador morto no meio (instalacao/rollback por cima mata a
    # arvore) nunca grava falhou: o 'rodando' orfao nao pode segurar
    # o continuo para sempre. Alem do teto + folga do deadline do
    # controlador (janela+300s), a tentativa esta expirada: o painel
    # mostra o fato, mas estado/live voltam a seguir o ciclo real.
    # O gate de evidencia do motor nao muda (bootstrap/bandeja).
    if type(prazo) in (int, float) and not isinstance(prazo, bool) \
            and math.isfinite(prazo) and prazo > 0:
        out['expirada'] = float(now_epoch) > float(prazo) + 300.0
    else:
        out['expirada'] = bool(idade is not None
                               and idade > out['teto_s'] + 300.0)
    out['proxima_borda_em_s'] = 900.0 - (float(now_epoch) % 900.0)
    out['etapa'] = 'gerando_prova'
    out['bordas_tentadas'] = None
    out['ultimo_sinal_idade_s'] = None
    out['parada_maior_5min'] = False
    # Trial mais recente do gerador: etapa pelo ultimo gate do
    # cycle-log dele e sinal de vida pelo mtime mais novo dos
    # arquivos que ele escreve (telemetria/feed/ciclo). Parada
    # maior que 5 min sem nenhum sinal vira estado proprio.
    try:
        trials = sorted(
            Path(work_root).glob(
                'evidencia-dry-*/out/trial_*/work/cycle-log.jsonl'),
            key=lambda q: q.stat().st_mtime)
    except OSError:
        trials = []
    if trials:
        ciclo = trials[-1]
        if not any(is_link(q) for q in (ciclo, *ciclo.parents)):
            linhas = _tail_linhas(ciclo)
            gates = [o.get('gate_reason') for o in linhas
                     if type(o.get('gate_reason')) is str]
            if gates:
                out['bordas_tentadas'] = gates.count('resumo_ciclo')
                ultimo = gates[-1]
                if ultimo in ('resumo_ciclo', 'e8_sem_sinal',
                              'cobertura_janela',
                              'fallback_sem_orcamento'):
                    out['etapa'] = 'aguardando_proxima_borda'
                elif ultimo in ('collect_window', 'pre_coleta_paralela',
                                'fila_borda', 'onda_votacao_paralela'):
                    out['etapa'] = 'coletando_borda'
                elif ultimo in ('dispatch_validated',
                                'dry_dispatch_validated'):
                    out['etapa'] = 'dispatch_validado'
                elif ultimo.startswith('sonda_'):
                    out['etapa'] = 'aguardando_borda'
            sinais = []
            for nome in ('telemetria.jsonl', 'feed-ticks.jsonl',
                         'cycle-log.jsonl'):
                q = ciclo.parent / nome
                try:
                    if q.is_file() and not is_link(q):
                        sinais.append(q.stat().st_mtime)
                except OSError:
                    pass
            if sinais:
                sinal_idade = max(0.0, float(now_epoch) - max(sinais))
                out['ultimo_sinal_idade_s'] = sinal_idade
                out['parada_maior_5min'] = sinal_idade > 300.0
    return out


def _simbolo_padrao(linhas, work_root):
    """Bug 40: sem symbol explicito, o endpoint ancora no ultimo
    ciclo com votos reais (cycle-log ou export da mesma borda), nao
    num par fixo que pode nao ter linha na cauda. Sem ciclo com
    votos, usa o ultimo simbolo valido; sem log, o padrao historico.
    Simbolo explicito nunca e trocado."""
    exportados = None
    for obj in reversed(linhas):
        simbolo = obj.get('symbol')
        if simbolo not in _SYMBOLS:
            continue
        votos = obj.get('votes')
        if type(votos) is dict and votos:
            return simbolo
        ciclo = obj.get('cycle_id')
        if ciclo is not None:
            if exportados is None:
                exportados = _export_votos(work_root)
            if ciclo in exportados:
                return simbolo
    for obj in reversed(linhas):
        if obj.get('symbol') in _SYMBOLS:
            return obj['symbol']
    return 'frxEURUSD'


def read_continuo_status(work_root, *, symbol=None, now_epoch):
    """Ultimo ciclo REAL do continuo para o simbolo, na mesma forma de
    exibicao de read_forex_status (mesma fileira de 11 do painel).
    symbol=None ancora no ultimo ciclo com votos (bug 40)."""
    if symbol is not None and symbol not in _SYMBOLS:
        raise ValueError('invalid_symbol')
    if type(now_epoch) not in (int, float) or not math.isfinite(now_epoch) \
            or now_epoch <= 0:
        raise ValueError('invalid_now')
    linhas = _tail_linhas(Path(work_root) / 'cycle-log.jsonl')
    symbol_padrao = symbol is None
    if symbol_padrao:
        symbol = _simbolo_padrao(linhas, work_root)
    base = _base(symbol)
    base['symbol_padrao_ultimo_ciclo'] = symbol_padrao
    if (Path(work_root) / 'HALT_SISTEMA').exists():
        from engine.storage.halt_status import halt_diagnostics
        code, detail = halt_diagnostics(work_root)
        base.update(estado_robo='halt', halt_reason=code, halt_details=detail)
    elif (Path(work_root) / 'PAUSA_NORMAL').exists():
        base['estado_robo'] = 'pausado'
    migracao = _migracao_evidencia(work_root, now_epoch)
    if migracao is not None:
        base['migracao_evidencia'] = migracao
        # HALT/pausa mandam no estado; migracao rodando explica
        # o unavailable (motor sobe so com a prova nova) e
        # parada maior que 5 min sem sinal vira estado proprio.
        if migracao['status'] in ('rodando', 'aguardando_janela') \
                and not migracao.get('expirada') \
                and 'estado_robo' not in base:
            base['estado_robo'] = (
                'migracao_parada'
                if migracao.get('parada_maior_5min')
                else 'migrando_evidencia')

    escolhida = None
    for obj in reversed(linhas):
        if obj.get('symbol') == symbol:
            escolhida = obj
            break
    # Painel divergente do ciclo: par sem linha na cauda nao pode
    # parecer motor parado. Publica o ultimo ciclo real (simbolo e
    # idade) sem atribuir voto de outro par ao pedido.
    for obj in reversed(linhas):
        if type(obj.get('symbol')) is str:
            ep = _ts_epoch(obj)
            base['ultimo_simbolo'] = obj['symbol']
            base['ultimo_ciclo_age_s'] = (
                max(0.0, now_epoch - ep) if ep is not None else None)
            # Bug 37: amostra de producao parada ha mais de 5 min e
            # alerta explicito no endpoint, mesmo durante migracao;
            # antes so live=false/idade denunciavam, sem estado de
            # alerta para painel/supervisor agirem.
            base['amostra_parada_maior_5min'] = bool(
                base['ultimo_ciclo_age_s'] is not None
                and base['ultimo_ciclo_age_s'] > 300.0)
            # Bug 29: tempos do ultimo ciclo real acompanham o
            # ultimo_simbolo mesmo sem linha do par pedido (campo:
            # continuo unavailable sem timing_etapas com motor
            # operando). So numeros finitos nao-negativos da MESMA
            # linha; nenhum voto de outro par e atribuido.
            _timing_ult = obj.get('timing_etapas_s')
            if type(_timing_ult) is dict and _timing_ult:
                base['timing_etapas_s'] = {
                    k: float(v) for k, v in _timing_ult.items()
                    if type(k) is str and type(v) in (int, float)
                    and not isinstance(v, bool)
                    and math.isfinite(v) and v >= 0}
            if type(obj.get('deadline_estourado')) is bool:
                base['deadline_estourado'] = obj['deadline_estourado']
            if type(obj.get('t_ciclo_s')) in (int, float) and \
                    not isinstance(obj.get('t_ciclo_s'), bool) and \
                    math.isfinite(obj['t_ciclo_s']):
                base['ultimo_t_ciclo_s'] = float(obj['t_ciclo_s'])
            # Bug 33: painel mostra corte do ciclo, quorum minimo
            # direcional e offset do relogio Deriv da MESMA linha
            # (so numeros finitos; ausente = nao inventa).
            for _k in ('corte_ciclo_s', 'quorum_limiar_dir',
                       'quorum_dir', 'relogio_deriv_offset_s'):
                _v = obj.get(_k)
                if type(_v) in (int, float) \
                        and not isinstance(_v, bool) \
                        and math.isfinite(_v):
                    base[_k] = float(_v)
            break
    if 'timing_etapas_s' not in base:
        for obj in reversed(linhas):
            _timing_ult = obj.get('timing_etapas_s')
            if type(_timing_ult) is dict and _timing_ult:
                base['timing_etapas_s'] = {
                    k: float(v) for k, v in _timing_ult.items()
                    if type(k) is str and type(v) in (int, float)
                    and not isinstance(v, bool)
                    and math.isfinite(v) and v >= 0}
                if type(obj.get('symbol')) is str:
                    base['ultimo_timing_simbolo'] = obj['symbol']
                if type(obj.get('deadline_estourado')) is bool:
                    base['deadline_estourado'] = \
                        obj['deadline_estourado']
                break
    if escolhida is None:
        # update1 (decisão registrada via parent): marca honesta de que NAO ha
        # linha do par pedido. Sem a marca, a base vazia (200) era
        # aceita pelo frontend estrito (v0.symbol===symbol) e escondia
        # o relay com os votos do par operado; a rota local do painel
        # devolve a base marcada com 200 (parcial bug 8: o 404 por
        # desenho virava spam no polling) e o painel a descarta,
        # caindo para o relay. Nada de voto de outro par atribuido.
        base['linha_simbolo'] = False
        return base
    base['linha_simbolo'] = True
    gate_mais_recente = escolhida.get('gate_reason')
    votos = escolhida.get('votes')
    if type(votos) is not dict or not votos:
        # Driver gate v22x11 item 1: borda recusada (collect_window,
        # reservation_refused) sai SEM votes no cycle-log; os votos
        # REAIS dessa MESMA borda estao no export votes-*.jsonl,
        # juntados pelo cycle_id (nunca pelo arquivo inteiro: a linha
        # do export nao carrega symbol).
        # Driver gate v22x14 (replay 06:45): a linha refused NAO tem
        # cycle_id; a linha anterior do MESMO symbol e MESMO run_id
        # (collect_window da mesma borda) tem. Vincula retroativamente
        # a mais recente com cycle_id; o gate final segue o da linha
        # refused. Sem cruzar par nem run, sem sintetizar voto.
        ciclo = escolhida.get('cycle_id')
        if ciclo is None:
            for obj in reversed(linhas):
                if obj is escolhida:
                    continue
                if obj.get('symbol') == symbol \
                        and obj.get('run_id') == escolhida.get('run_id') \
                        and obj.get('cycle_id') is not None:
                    ciclo = obj['cycle_id']
                    break
        exportada = _export_votos(work_root).get(ciclo)
        if exportada is not None:
            votos = exportada['votes']
            controles = exportada.get('controles')
            if type(controles) is dict:
                escolhida = dict(escolhida)
                escolhida.setdefault('tokei', controles.get('entry_timer'))
                escolhida.setdefault('atlas',
                                     controles.get('analyst_context_score'))
                escolhida['ts'] = exportada.get('ts')
    if type(votos) is not dict or not votos:
        # bug 9 (auditoria): a linha mais nova do par costuma ser de
        # dispatch/recusa/resumo SEM votes; devolver a base vazia com
        # linha_simbolo=True fazia o painel aceitar 11 indisponiveis e
        # nunca consultar o relay, com o motor operando. Votos reais
        # sao os da linha mais recente DO MESMO PAR que os carrega
        # (mesma regra do montar_status do relay); o gate_reason segue
        # o da linha mais nova. Sem nenhuma linha com votos, a marca
        # volta a False e o painel descarta a base, caindo p/ o relay.
        for obj in reversed(linhas):
            if obj.get('symbol') != symbol:
                continue
            v = obj.get('votes')
            if type(v) is dict and v:
                escolhida = obj
                votos = v
                break
    if type(votos) is not dict or not votos:
        base['linha_simbolo'] = False
        return base
    # Driver gate v22x11 item 2: a linha REAL do cycle-log nao tem ts
    # (so run_id/pid). Sem ts: idade honesta pelo mtime do arquivo,
    # MARCADO como tal (age_fonte); sem os dois, age_s fica None.
    epoch = _ts_epoch(escolhida)
    age_fonte = 'ts_linha' if epoch is not None else None
    if epoch is None:
        try:
            epoch = (Path(work_root) / 'cycle-log.jsonl').stat().st_mtime
            age_fonte = 'mtime_arquivo'
        except OSError:
            epoch = None
    age = (now_epoch - epoch) if epoch is not None else None
    if age is not None and age < 0:
        return base
    base['age_fonte'] = age_fonte
    # Tempos do ciclo/deadline da MESMA linha escolhida (so numeros
    # finitos nao-negativos): painel confere coleta/etapas contra o
    # cycle-log sem divergir nem inventar tempo.
    _timing = escolhida.get('timing_etapas_s')
    if type(_timing) is dict:
        base['timing_etapas_s'] = {
            k: float(v) for k, v in _timing.items()
            if type(k) is str and type(v) in (int, float)
            and not isinstance(v, bool) and math.isfinite(v) and v >= 0}
    if type(escolhida.get('deadline_estourado')) is bool:
        base['deadline_estourado'] = escolhida['deadline_estourado']
    # Bug 40: corte/quorum/offset publicados sao da MESMA linha dos
    # votos exibidos; valor de outra linha (ultimo ciclo geral) nao
    # pode acompanhar agente/consenso de um par diferente.
    for _k in ('corte_ciclo_s', 'quorum_limiar_dir',
               'quorum_dir', 'relogio_deriv_offset_s'):
        _v = escolhida.get(_k)
        if type(_v) in (int, float) and not isinstance(_v, bool) \
                and math.isfinite(_v):
            base[_k] = float(_v)
        else:
            base.pop(_k, None)
    # Bug 9: a linha mais nova do par pode ser resumo/dispatch com
    # votos vindos do export e sem quorum_dir; o numerador exibido
    # e o da linha de votos da MESMA borda/par (nunca recontagem
    # parcial do painel, que exclui gate/modificador direcionais).
    if 'quorum_dir' not in base and epoch is not None:
        for obj in reversed(linhas):
            if obj.get('symbol') != symbol:
                continue
            _v = obj.get('quorum_dir')
            _ep = _ts_epoch(obj)
            if type(_v) in (int, float) and not isinstance(_v, bool) \
                    and math.isfinite(_v) and _ep is not None \
                    and abs(_ep - epoch) <= 180.0 \
                    and type(obj.get('votes')) is dict and obj['votes']:
                base['quorum_dir'] = float(_v)
                break
    # Item 8: live e frescor real da linha observada, nao constante.
    # Duas bordas M15 sem renovacao (idade > 1800s), HALT, pausa ou
    # migracao em curso nao sao producao viva, mesmo com voto antigo.
    # Linha de ciclo fresca do par renova mesmo sem votos (ex.
    # analise_continua_sem_quorum nao carrega votes): sequencia sem
    # quorum com motor ciclando nao e motor morto. age_s segue sendo
    # a idade da linha de votos exibida.
    ciclo_age = None
    for obj in linhas:
        if obj.get('symbol') != symbol:
            continue
        ep = _ts_epoch(obj)
        if ep is not None and ep <= now_epoch:
            idade_ciclo = float(now_epoch) - ep
            if ciclo_age is None or idade_ciclo < ciclo_age:
                ciclo_age = idade_ciclo
    base['ciclo_age_s'] = ciclo_age
    frescor = min((a for a in (age, ciclo_age) if a is not None),
                  default=None)
    base.update(conta='DEMO', status='observed', age_s=age,
                live=(frescor is not None and frescor <= 1800.0
                      and base.get('estado_robo') not in (
                          'halt', 'pausado', 'migrando_evidencia',
                          'migracao_parada')),
                run_id=escolhida.get('run_id'),
                cycle_id=escolhida.get('cycle_id'),
                gate_reason=gate_mais_recente)
    for item in base['agents']:
        rec = votos.get(item['id'])
        if type(rec) is not dict:
            continue
        conf = rec.get('confidence')
        # export votes-*.jsonl grava 'direction'; cycle-log grava
        # 'action' - os dois sao a MESMA coleta (fonte real).
        acao = rec.get('action') if rec.get('action') is not None \
            else rec.get('direction')
        conf_ok = (type(conf) in (int, float) and math.isfinite(conf)
                   and 0 <= conf <= 1)
        if rec.get('status') == 'available' and acao in ('CALL', 'PUT'):
            # bug 9: direcao real sem confianca tambem e observado
            # (antes exigia os dois e o agente caia indisponivel);
            # filtro/gate/modificador com registro disponivel idem.
            item.update(status='observed', direction=acao,
                        confidence=conf if conf_ok else None)
        elif acao == 'ESPERAR' or rec.get('reason_code') == 'esperar':
            # bug 9 (reaberto em campo): ESPERAR e voto deliberado
            # com dados (status unavailable + reason_code 'esperar'
            # no motor, presenca no quorum, nunca direcional). Sem
            # este ramo o agente caia 'Indisponivel' no painel mesmo
            # tendo votado - em mercado lateral eram 10 de 11. So o
            # codigo canonico entra; outra ausencia segue indisponivel.
            item.update(status='observed', direction='ESPERAR',
                        confidence=conf if conf_ok else None)
        elif rec.get('status') == 'available' and item['role'] != 'vote':
            item.update(status='observed',
                        confidence=conf if conf_ok else None)
        # reason_code REAL do registro vai junto quando existe
        # (diagnostico; nunca sintetiza voto ausente).
        if type(rec.get('reason_code')) is str:
            item['reason_code'] = rec['reason_code']
    tokei = escolhida.get('tokei')
    if type(tokei) is dict:
        base['tokei'] = dict(
            status='observed',
            block_new_entries=bool(tokei.get('block_new_entries', True)),
            reason_code=(tokei.get('reason_code')
                         if type(tokei.get('reason_code')) is str
                         else 'unknown'))
        # Aviso DEMO de calendario (bug 27): painel mostra o aviso sem
        # fingir bloqueio nem limpar o motivo.
        if tokei.get('aviso_calendario') is True:
            base['tokei']['aviso_calendario'] = True
    atlas = escolhida.get('atlas')
    if type(atlas) is dict:
        ajuste = atlas.get('adjustment')
        # bug 9: confidence era sempre None neste caminho, entao o
        # CONSENSO do painel ficava 'aguardando' para sempre quando a
        # fonte era o continuo local. A confianca consolidada real e
        # adjusted_confidence (mesma chave que o relay publica).
        conf_atlas = atlas.get('adjusted_confidence')
        if conf_atlas is None:
            conf_atlas = atlas.get('confidence')
        base['atlas'] = dict(
            status='observed',
            adjustment=(ajuste if type(ajuste) in (int, float)
                        and math.isfinite(ajuste) else None),
            confidence=(conf_atlas if type(conf_atlas) in (int, float)
                        and math.isfinite(conf_atlas)
                        and 0 <= conf_atlas <= 1 else None),
            calibrated=atlas.get('calibrated') is True)
    return base


def read_continuo_ciclos(work_root, *, limit=50):
    """Ultimas linhas de ciclo REAIS (resumo; campos da allowlist do
    runner, sem prompt nem segredo - o runner ja grava sanitizado)."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('invalid_limit')
    ciclos = []
    for obj in reversed(_tail_linhas(Path(work_root) / 'cycle-log.jsonl')):
        if len(ciclos) >= limit:
            break
        if obj.get('symbol') not in _SYMBOLS and 'gate_reason' not in obj:
            continue
        ciclos.append(dict(
            ts=obj.get('ts'), run_id=obj.get('run_id'),
            cycle_id=obj.get('cycle_id'), symbol=obj.get('symbol'),
            direction=obj.get('direction'), approved=obj.get('approved'),
            gate_reason=obj.get('gate_reason'), result=obj.get('result'),
            payout=obj.get('payout'),
            payout_abaixo_piso=obj.get('payout_abaixo_piso'),
            quorum=obj.get('quorum'),
            par_trocado_de=obj.get('par_trocado_de'),
            par_trocado_para=obj.get('par_trocado_para')))
    return dict(schema_version=1, source='cycle_log', ciclos=ciclos)


_ESTADOS_BLOQUEIO_PAR = ('unknown', 'uncertain')
_MOTIVO_BLOQUEIO = {'unknown': 'manual_review_unknown',
                    'uncertain': 'manual_review_reconnect_diverged'}


def read_pares_bloqueados(db_path, *, work_root=None, now_epoch=None):
    """Pares FORA do universo por bloqueio manual_review (issue 70 fatia
    2b launcher, condicao do dono 20:32: a exclusao aparece no painel
    com motivo e hora). Fonte da verdade do CONJUNTO bloqueado = DB
    (order_intents em unknown/uncertain, a mesma leitura do spawn do
    launcher); motivo/hora do bloqueio = ultimo evento
    par_bloqueado_manual_review do launcher-continuo.jsonl (quando ha)
    e contagens do dia = launcher-continuo-estado.json. Falha de
    leitura = excecao (a rota devolve 503 honesto, nunca inventa)."""
    p = Path(db_path).absolute()
    if any(is_link(q) for q in (p, *p.parents)):
        raise ValueError('symlink_forbidden')
    if not p.is_file():
        raise ValueError('database_required')
    conn = sqlite3.connect('file:' + quote(str(p), safe='/') + '?mode=ro',
                           uri=True, timeout=2)
    try:
        conn.execute('PRAGMA busy_timeout=3000')
        rows = conn.execute(
            "SELECT scope,state,created_ms FROM order_intents"
            " WHERE state IN ('unknown','uncertain')"
            " ORDER BY created_ms").fetchall()
    finally:
        conn.close()
    eventos = {}
    contagens = {}
    dia = None
    if work_root:
        raiz = Path(work_root)
        for obj in _tail_linhas(raiz / 'launcher-continuo.jsonl'):
            if obj.get('evento') != 'par_bloqueado_manual_review':
                continue
            for sym in (obj.get('pares') or []):
                eventos[sym] = dict(ts=obj.get('ts'),
                                    episodio=obj.get('episodio'))
        try:
            est = json.loads(
                (raiz / 'launcher-continuo-estado.json')
                .read_text(encoding='utf-8'))
        except (OSError, ValueError):
            est = {}
        bd = est.get('bloqueios_dia')
        if type(bd) is dict:
            dia = bd.get('dia')
            if type(bd.get('pares')) is dict:
                contagens = bd['pares']
    pares = []
    for scope, state, created_ms in rows:
        sym = str(scope or '').rsplit(':', 1)[-1]
        if sym not in _SYMBOLS:
            # Escopo fora do universo nunca bloqueia (mesma regra do
            # launcher): nao entra no painel como par fora.
            continue
        ev = eventos.get(sym) or {}
        pares.append(dict(
            symbol=sym, estado=state,
            motivo=_MOTIVO_BLOQUEIO.get(state, state),
            intent_criada_ms=created_ms,
            bloqueado_em_ts=ev.get('ts'),
            bloqueios_no_dia=int(contagens.get(sym, 0) or 0)))
    return dict(schema_version=1,
                source='order_intents+launcher_continuo',
                dia=dia, now_epoch=now_epoch, pares=pares)


def read_continuo_decisoes(db_path, *, limit=50):
    """Decisoes REAIS gravadas pelo runner no run.sqlite (tabela
    decisions; reasons ex. abortada=reservation_refused). mode=ro,
    sem schema/migracao, busy_timeout para o runner escrevendo ao lado."""
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('invalid_limit')
    p = Path(db_path).absolute()
    if any(is_link(q) for q in (p, *p.parents)):
        raise ValueError('symlink_forbidden')
    if not p.is_file():
        raise ValueError('database_required')
    conn = sqlite3.connect('file:' + quote(str(p), safe='/') + '?mode=ro',
                           uri=True, timeout=2)
    try:
        conn.execute('PRAGMA query_only=ON')
        conn.execute('PRAGMA busy_timeout=3000')
        conn.execute('BEGIN')
        rows = conn.execute(
            'SELECT id, signal_id, direction, payout, duration_s,'
            ' approved, stake, reasons, conta FROM decisions'
            ' ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
    finally:
        conn.close()
    decisoes = []
    for rid, sid, direcao, payout, dur, aprovada, stake, reasons, conta in rows:
        try:
            motivos = json.loads(reasons) if type(reasons) is str else []
        except ValueError:
            motivos = []
        if type(motivos) is not list:
            motivos = []
        decisoes.append(dict(id=rid, signal_id=sid, direction=direcao,
                             payout=payout, duration_s=dur,
                             approved=bool(aprovada), stake=stake,
                             reasons=motivos, conta=conta))
    return dict(schema_version=1, source='decisions', decisoes=decisoes)
