"""v22x36f Stooq (decisão registrada, fila; ordem assistente); F&G removido 27/11:
contexto INFORMATIVO externo para Fumi/Atlas - NUNCA voto, gate
nem direcao.

- Stooq: CSV diario publico (sem chave) por par forex; fechamentos
  recentes viram vies de tendencia diaria (-1/0/1 por media de 5
  fechamentos).

Tudo SOMENTE LEITURA HTTP (timeout curto), cache em disco no
work_root ('stooq-fng/'), fail-closed: qualquer falha = None/vazio
(contexto ausente, nunca erro). Ritmo conservador: 1 fetch por par
por dia (Stooq).
"""
from __future__ import annotations

import json
import math
import time
import urllib.request
from pathlib import Path

_STOOQ_URL = 'https://stooq.com/q/d/l/?s=%s&i=d'
_STOOQ_MAX_AGE_S = 86400
_UA = 'omni-day-trade/1.0 (read-only)'
_FALHA_AGE_S = 1800
_ORCAMENTO_COLETA_S = 8.0
_BREAKER_STOOQ = {}
_FALHAS_STOOQ = {}
_DEADLINE_COLETA = None
_UA_PADRAO_HOSTS = ('fred.stlouisfed.org',)


def _headers(url):
    """FRED bloqueia (reset/timeout) o UA customizado; confirmado no
    Windows e no Linux 27/11: com o UA padrao do urllib o mesmo CSV volta
    200. Nao e desafio JS: so usar o UA padrao do cliente para esse host."""
    if any(h in (url or '') for h in _UA_PADRAO_HOSTS):
        return {}
    return {'User-Agent': _UA}


def _get(url, *, timeout_s=5.0):
    """GET read-only -> bytes, ou None em qualquer falha.
    v22x36zz (decisão registrada): timeout de socket curto (5s) - contexto
    informativo; rede que pendura o connect NUNCA pode segurar a
    borda."""
    try:
        req = urllib.request.Request(url, headers=_headers(url))
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            corpo = resp.read(1048576)
        return corpo or None
    except Exception:
        return None


def _fetch_stooq(work_root, url, fetch, *, agora=None):
    """#239: circuit breaker por work_root + orcamento total da coleta.
    Duas falhas consecutivas fecham o Stooq por 30 min neste processo
    (uma so pode ser do simbolo, nao do host);
    cache em disco continua valendo. Fetch de producao recebe timeout
    limitado ao orcamento restante."""
    global _DEADLINE_COLETA
    agora_t = time.time() if agora is None else agora
    chave = str(Path(work_root).resolve()) if work_root else ''
    if agora_t < _BREAKER_STOOQ.get(chave, 0):
        return None
    restante = None
    if _DEADLINE_COLETA is not None:
        restante = _DEADLINE_COLETA - time.monotonic()
        if restante <= 0:
            return None
    try:
        if fetch is _get:
            try:
                corpo = fetch(url, timeout_s=min(5.0, restante)
                              if restante is not None else 5.0)
            except TypeError:
                corpo = fetch(url)
        else:
            corpo = fetch(url)
    except Exception:
        corpo = None
    if corpo is None:
        _FALHAS_STOOQ[chave] = _FALHAS_STOOQ.get(chave, 0) + 1
        if _FALHAS_STOOQ[chave] >= 2:
            _BREAKER_STOOQ[chave] = agora_t + _FALHA_AGE_S
    else:
        _FALHAS_STOOQ.pop(chave, None)
        _BREAKER_STOOQ.pop(chave, None)
    return corpo


def _le_cache(pasta, nome, max_age_s, *, agora=None):
    try:
        doc = json.loads((Path(pasta) / nome).read_text(encoding='utf-8'))
        if type(doc) is not dict:
            return None
        ts = doc.get('fetched_epoch')
        if type(ts) not in (int, float) or isinstance(ts, bool):
            return None
        agora = time.time() if agora is None else agora
        if not (ts <= agora <= ts + max_age_s):
            return None
        return doc
    except Exception:
        return None


def _grava_cache(pasta, nome, doc):
    try:
        p = Path(pasta)
        p.mkdir(parents=True, exist_ok=True)
        (p / nome).write_text(json.dumps(doc, allow_nan=False,
                                         sort_keys=True),
                              encoding='utf-8')
    except Exception:
        pass


def _stooq_symbol(symbol):
    """frxEURUSD -> 'eurusd'; fora do padrao = None."""
    if type(symbol) is not str or len(symbol) != 9 or not symbol.startswith('frx'):
        return None
    return symbol[3:].lower()


# Indices globais do contexto risk-on/off: os SEIS juntos (S&P, Nasdaq,
# DAX, Nikkei, DXY e VIX), cada um fail-closed por fonte.
# DXY e VIX entram INVERTIDOS no score (dolar forte / VIX subindo =
# risk-off).
INDICES_SEIS = ('SP500', 'NASDAQ100', 'DAX', 'NIKKEI225', 'DXY', 'VIX')
INDICES_STOOQ = {'SP500': '^spx', 'NASDAQ100': '^ndq', 'DAX': '^dax',
                 'NIKKEI225': '^nkx', 'DXY': None, 'VIX': None}
# DXY: sem simbolo Stooq (dx.f morto, JS challenge). Primaria = fechamento
# diario do feed (dxy_fechamentos); fallback = FRED DTWEXBGS (< 3 dias).
# VIX: sem simbolo Stooq; serie diaria FRED VIXCLS (FONTES_DIARIAS).
_INDICES_INVERTIDOS = frozenset(('DXY', 'VIX'))


def _vies_de_closes(closes):
    """Vies diario -1/0/1 (fechamento vs media dos 5 anteriores,
    banda 0.02%); None sem dado."""
    if type(closes) is not list or len(closes) < 6:
        return None
    vals = [float(c) for c in closes
            if type(c) in (int, float) and not isinstance(c, bool)
            and math.isfinite(c)]
    if len(vals) < 6:
        return None
    media = sum(vals[-6:-1]) / 5.0
    if media <= 0:
        return None
    ultimo = vals[-1]
    if abs(ultimo / media - 1.0) < 0.0002:
        return 0
    return 1 if ultimo > media else -1


def _stooq_closes(work_root, stq, *, agora=None, fetch_fn=None,
                  saude_nome=None):
    """Fechamentos diarios de um simbolo Stooq qualquer (cache 24h)."""
    if type(stq) is not str or not stq:
        return None
    pasta = Path(work_root) / 'stooq-fng'
    nome = 'stooq-%s.json' % stq.replace('^', 'idx').replace('.', '_')
    doc = _le_cache(pasta, nome, _STOOQ_MAX_AGE_S, agora=agora)
    if type(doc) is dict and type(doc.get('closes')) is list:
        return doc['closes']
    fetch = fetch_fn or _get
    so_cache = bool(getattr(fetch, 'somente_cache', False))
    if _le_cache(pasta, nome[:-5] + '.falha', _FALHA_AGE_S, agora=agora):
        return None
    corpo = _fetch_stooq(work_root, _STOOQ_URL % stq, fetch, agora=agora)
    closes = _parse_csv_stooq(corpo) if corpo is not None else None
    if saude_nome and not so_cache:
        _saude(work_root, saude_nome, bool(closes),
               None if closes else 'sem dado da fonte',
               time.time() if agora is None else agora)
    if not closes:
        # cache negativo 30min: fonte morta (HTML/JS challenge, 403) nao
        # e re-buscada a cada passada; modo somente_cache nao grava.
        if not so_cache:
            _grava_cache(pasta, nome[:-5] + '.falha',
                         {'fetched_epoch': time.time() if agora is None
                          else agora})
        return None
    closes = closes[-30:]
    _grava_cache(pasta, nome,
                 {'fetched_epoch': time.time() if agora is None else agora,
                  'closes': closes})
    return closes


# Janela curta (cosd): o CSV historico inteiro e grande/lento e estoura
# o timeout; 40 dias bastam para os ultimos 10 fechamentos.
_FRED = 'https://fred.stlouisfed.org/graph/fredgraph.csv?id=%s&cosd={cosd}'
_NIKKEI_URL = ('https://indexes.nikkei.co.jp/nkave/historical/'
               'nikkei_stock_average_daily_en.csv')
# serie -> ([(url, coluna do close, nome)], faixa valida). Mesma serie de
# 2 provedores conta UMA vez: o 1o que responde vale, o outro substitui.
# Sem coleta automatizada da Cboe (termos nao permitem): VIX e S&P vem
# do FRED publico sem chave. DAX nao tem serie diaria no FRED e o
# Stooq (^dax) responde desafio JS (provado no PC de teste): fallback
# gratuito sem chave e o chart publico do Yahoo (^GDAXI, mesmo indice
# DAX, fechamentos diarios); sem dado o DAX fica fora (fail-closed),
# nunca substituido por outro indice.
FONTES_DIARIAS = {
    'VIX': ([(_FRED % 'VIXCLS', 1, 'fred')], (3.0, 200.0)),
    'SP500': ([(_FRED % 'SP500', 1, 'fred')], (100.0, 100000.0)),
    'NASDAQ100': ([(_FRED % 'NASDAQ100', 1, 'fred')],
                  (100.0, 500000.0)),
    'NIKKEI225': ([(_NIKKEI_URL, 1, 'nikkei'),
                   (_FRED % 'NIKKEI225', 1, 'fred')],
                  (1000.0, 500000.0)),
    # Fallback do DXY: FRED DTWEXBGS e o dolar AMPLO (outro indice, nao o DXY
    # de 6 moedas) e defasa ~1 semana: so vale com dado < 3 dias (abaixo).
    'DXY': ([(_FRED % 'DTWEXBGS', 1, 'fred')], (60.0, 200.0)),
    'DAX': ([('https://query1.finance.yahoo.com/v8/finance/chart/'
              '%5EGDAXI?range=1mo&interval=1d', 1, 'yahoo_chart')],
            (1000.0, 200000.0)),
}
# Validade por serie (dias); o padrao e _DIARIA_STALE_DIAS.
_STALE_DIAS_SERIE = {'DXY': 3}
# Nome da fonte no painel de saude (DXY diario separado do DXY ao vivo).
_SAUDE_SERIE = {'DXY': 'dxy_diario'}
_DIARIA_MAX_AGE_S = 86400
_DIARIA_MAX_BYTES = 4 * 1048576
_DIARIA_STALE_DIAS = 10


def _get_diaria(url, *, timeout_s=20.0):
    """GET read-only (segue redirect) com teto de 4 MiB; None em qualquer
    falha (403, timeout, reset...). Timeout maior que o do Stooq: serie
    diaria so e buscada no refresh de fundo (cache 24h; a borda le so
    cache) e o FRED publico responde devagar."""
    try:
        req = urllib.request.Request(url, headers=_headers(url))
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            corpo = resp.read(_DIARIA_MAX_BYTES + 1)
        if not corpo or len(corpo) > _DIARIA_MAX_BYTES:
            return None
        return corpo
    except Exception:
        return None


def _data_iso(txt):
    """'2026-11-26', '11/26/2026' ou '2026/11/26' -> '2026-11-26'."""
    import datetime as _dt
    t = (txt or '').strip().strip('"')
    for fmt in ('%Y-%m-%d', '%m/%d/%Y', '%Y/%m/%d'):
        try:
            return _dt.datetime.strptime(t, fmt).strftime('%Y-%m-%d')
        except ValueError:
            continue
    return None


def _parse_diaria_csv(corpo, col_close, faixa):
    """CSV (cabecalho + linhas) -> ultimas 10 [data_iso, close] em ordem
    de data; '.', nao numerico, HTML, rodape e fora da faixa ignorados."""
    import csv
    try:
        texto = corpo.decode('utf-8-sig', errors='replace')
        linhas = list(csv.reader(texto.splitlines()))[1:]
    except Exception:
        return None
    out = {}
    for partes in linhas:
        if len(partes) <= col_close:
            continue
        d = _data_iso(partes[0])
        try:
            c = float(partes[col_close].replace(',', ''))
        except (TypeError, ValueError):
            continue
        if d and math.isfinite(c) and faixa[0] < c < faixa[1]:
            out[d] = c
    rows = [[d, out[d]] for d in sorted(out)]
    return rows[-10:] or None


def _saude(work_root, fonte, ok, erro, agora):
    """Painel de saude: so registra (nunca levanta, nunca decide)."""
    try:
        from engine.data.saude_fontes import registra
        registra(work_root, fonte, ok, erro, agora=agora)
    except Exception:
        pass


def _parse_yahoo_chart(corpo, faixa):
    """JSON do chart publico (timestamp + close) -> ultimas 10
    [data_iso, close] em ordem; null/fora da faixa ignorados."""
    import datetime as _dt
    try:
        doc = json.loads(corpo.decode('utf-8-sig', errors='replace'))
        res = doc['chart']['result'][0]
        stamps = res['timestamp']
        closes = res['indicators']['quote'][0]['close']
    except Exception:
        return None
    out = {}
    for ep, c in zip(stamps or (), closes or ()):
        if type(ep) not in (int, float) or isinstance(ep, bool):
            continue
        if type(c) not in (int, float) or isinstance(c, bool):
            continue
        if math.isfinite(c) and faixa[0] < c < faixa[1]:
            dia = _dt.datetime.fromtimestamp(
                ep, _dt.timezone.utc).strftime('%Y-%m-%d')
            out[dia] = float(c)
    rows = [[d, out[d]] for d in sorted(out)]
    return rows[-10:] or None


def serie_diaria(work_root, chave, *, agora=None, fetch_fn=None,
                 stale_dias=None):
    """Ultimos fechamentos oficiais [[data_iso, close]] da serie (cache 24h;
    falha total = 30min sem nova busca; dado >10 dias omitido); None
    fail-closed. Modo somente_cache (fetch_fn nulo) nao grava falha.
    stale_dias (ordem registrada 03/12, item 18): override ADITIVO do
    limite de validade do dado; None = _STALE_DIAS_SERIE/_DIARIA_STALE_DIAS
    (comportamento dos chamadores existentes inalterado)."""
    try:
        import datetime as _dt
        if chave not in FONTES_DIARIAS:
            return None
        fontes, faixa = FONTES_DIARIAS[chave]
        pasta = Path(work_root) / 'stooq-fng'
        nome = chave.lower() + '-diario.json'
        agora_t = time.time() if agora is None else agora
        doc = _le_cache(pasta, nome, _DIARIA_MAX_AGE_S, agora=agora)
        rows = doc.get('rows') if type(doc) is dict else None
        buscou = False
        if not rows:
            fetch = fetch_fn or _get_diaria
            so_cache = bool(getattr(fetch, 'somente_cache', False))
            falha = chave.lower() + '-diario-falha.json'
            if _le_cache(pasta, falha, _FALHA_AGE_S, agora=agora):
                return None
            rows = None
            cosd = _dt.datetime.fromtimestamp(
                agora_t - 40 * 86400, _dt.timezone.utc).strftime('%Y-%m-%d')
            for url, col, _n in fontes:
                corpo = fetch(url.replace('{cosd}', cosd))
                if corpo is None:
                    continue
                rows = (_parse_yahoo_chart(corpo, faixa)
                        if _n == 'yahoo_chart'
                        else _parse_diaria_csv(corpo, col, faixa))
                if rows:
                    break
            if not rows:
                if not so_cache:
                    _grava_cache(pasta, falha, {'fetched_epoch': agora_t})
                    _saude(work_root, _SAUDE_SERIE.get(chave, chave.lower()), False,
                           'sem dado das fontes', agora_t)
                return None
            _grava_cache(pasta, nome, {'fetched_epoch': agora_t,
                                       'rows': rows})
            buscou = not so_cache
        ult = _dt.datetime.strptime(rows[-1][0], '%Y-%m-%d').replace(
            tzinfo=_dt.timezone.utc).timestamp()
        limite = (_STALE_DIAS_SERIE.get(chave, _DIARIA_STALE_DIAS)
                  if stale_dias is None else stale_dias)
        if agora_t - ult > limite * 86400:
            if buscou:
                _saude(work_root, _SAUDE_SERIE.get(chave, chave.lower()),
                       False, 'dado velho das fontes', agora_t)
            return None
        if buscou:
            _saude(work_root, _SAUDE_SERIE.get(chave, chave.lower()),
                   True, None, agora_t)
        return rows
    except Exception:
        return None


def vix_referencia(work_root, *, agora=None, fetch_fn=None):
    """{'nivel','data','vies'} do VIX (fechamento diario FRED VIXCLS);
    None sem dado. SO texto, nunca gate."""
    rows = serie_diaria(work_root, 'VIX', agora=agora, fetch_fn=fetch_fn)
    if not rows:
        return None
    return {'nivel': rows[-1][1], 'data': rows[-1][0],
            'vies': _vies_de_closes([c for _d, c in rows])}


# DXY (ICE): 50.14348112 x EURUSD^-0.576 x USDJPY^0.136 x GBPUSD^-0.119
# x USDCAD^0.091 x USDSEK^0.042 x USDCHF^0.036. Sem USDSEK (nao existe no
# feed) os expoentes sao renormalizados (soma 0.958): NIVEL aproximado,
# serve para DIRECAO/variacao; rotulado 'aprox, sem SEK'.
_DXY_EXP = {'frxEURUSD': -0.576, 'frxUSDJPY': 0.136, 'frxGBPUSD': -0.119,
            'frxUSDCAD': 0.091, 'frxUSDCHF': 0.036}
_DXY_SOMA = 0.958


def _dxy_de(precos):
    v = 50.14348112
    for sym, e in _DXY_EXP.items():
        v *= precos[sym] ** (e / _DXY_SOMA)
    return v


def dxy_aprox_live(series, now_epoch, offset_s=0.0, *, max_age_s=10.0,
                   janela_min_s=120.0):
    """DXY aproximado ao vivo pelos 5 pares do feed. series = {simbolo:
    [(epoch, quote), ...]}. Exige os 5 pares com tick mais novo que
    max_age_s e historico >= 2 min; senao None (fail-closed).
    {'nivel','var_pct','janela_s'}. So leitura; nunca gate."""
    try:
        if type(series) is not dict:
            return None
        ult, ini = {}, 0
        for sym in _DXY_EXP:
            ticks = list(series.get(sym) or [])
            if not ticks:
                return None
            ep, q = ticks[-1]
            idade = now_epoch + (offset_s or 0.0) - ep
            if (not -2.0 <= idade <= max_age_s
                    or type(q) not in (int, float)
                    or not math.isfinite(q) or q <= 0):
                return None
            ult[sym] = q
            ini = max(ini, ticks[0][0])
        fim = min(series[x][-1][0] for x in _DXY_EXP)
        if fim - ini < janela_min_s:
            return None
        ref = {}
        for sym in _DXY_EXP:
            q0 = [t for t in series[sym] if t[0] >= ini][0][1]
            if (type(q0) not in (int, float) or not math.isfinite(q0)
                    or q0 <= 0):
                return None
            ref[sym] = q0
        n1, n0 = _dxy_de(ult), _dxy_de(ref)
        if not (math.isfinite(n1) and math.isfinite(n0) and n0 > 0):
            return None
        return {'nivel': round(n1, 2),
                'var_pct': round((n1 / n0 - 1.0) * 100.0, 3),
                'janela_s': int(fim - ini)}
    except Exception:
        return None


_DXY_CORTE_UTC_H = 24   # fim do dia UTC (mesma base do candle diario da Deriv, fecha 00:00 GMT)
_DXY_FECH_MAX = 10
_DXY_FECH_ARQ = ('dxy-diario', 'dxy_fechamento.json')


def _dxy_fech_path(work_root):
    return Path(work_root) / _DXY_FECH_ARQ[0] / _DXY_FECH_ARQ[1]


def dxy_fechamentos(work_root):
    """Fechamentos diarios do DXY aprox do feed, em ordem de data (lista de
    closes). Sem arquivo/invalido = []."""
    try:
        doc = json.loads(_dxy_fech_path(work_root).read_text(encoding='utf-8'))
        d = doc.get('closes') if type(doc) is dict else None
        if type(d) is not dict:
            d = {}
        sem = doc.get('seed_deriv') if type(doc) is dict else None
        if type(sem) is dict:
            # 'seed historico Deriv': dias passados; fechamento REAL do mesmo
            # dia (amostra do runner) sempre vence a semente.
            d = {**sem, **d}
        itens = sorted((k, v) for k, v in d.items()
                       if type(k) is str and type(v) in (int, float)
                       and not isinstance(v, bool) and math.isfinite(v)
                       and v > 0)
        return [v for _k, v in itens]
    except Exception:
        return []


def dxy_fechamento_registra(work_root, series, now_epoch, offset_s=0.0):
    """Amostra o DXY aprox (5 pares frescos) e grava como fechamento do dia
    UTC (corte = fim do dia UTC); a ultima amostra valida do dia vence. Dia sem
    par fresco nao ganha fechamento (nunca inventa). Persistente em
    reinicio (durable_json, sob lock), guarda os ultimos 10 dias. Chamar
    FORA do ciclo de decisao. Nunca levanta; True se gravou."""
    try:
        import datetime as _dt
        ref = dxy_aprox_live(series, now_epoch, offset_s)
        if not ref:
            return False
        dt = _dt.datetime.fromtimestamp(now_epoch, _dt.timezone.utc)
        if dt.hour >= _DXY_CORTE_UTC_H:
            return False
        from engine.ops.durable_json import lock_for, write_text_durable
        arq = _dxy_fech_path(work_root)
        arq.parent.mkdir(parents=True, exist_ok=True)
        with lock_for(arq):
            try:
                doc = json.loads(arq.read_text(encoding='utf-8'))
                doc = doc if type(doc) is dict else {}
            except Exception:
                doc = {}
            closes = doc.get('closes')
            closes = closes if type(closes) is dict else {}
            dia = dt.strftime('%Y-%m-%d')
            novo_dia = dia not in closes
            closes[dia] = ref['nivel']
            for k in sorted(closes)[:-_DXY_FECH_MAX]:
                closes.pop(k, None)
            doc['closes'] = closes   # preserva seed_deriv e demais chaves
            write_text_durable(arq, json.dumps(doc, allow_nan=False,
                                               sort_keys=True))
        if novo_dia:
            _saude(work_root, 'dxy_diario', True, None, now_epoch)
        return True
    except Exception:
        return False


def dxy_seed_deriv(work_root, candles_por_par, now_epoch):
    """Semente 'seed historico Deriv' (uma vez): fechamentos DIARIOS passados do
    DXY aprox, mesma formula (5 pares) sobre o close dos candles diarios da
    propria Deriv (granularity 86400, fecha 00:00 GMT = mesmo corte do
    fechamento ao vivo: fim do dia UTC). candles_por_par = {simbolo: [(epoch,
    close), ...]}. So entra se os 5 pares tem candle; descarta o dia
    corrente (candle aberto) e dias sem os 5 pares; nao sobrescreve semente
    existente nem fechamento real; gravada UMA vez (historica e fixa).
    Nunca levanta; devolve o numero de dias semeados."""
    try:
        import datetime as _dt
        if type(candles_por_par) is not dict:
            return 0
        hoje = _dt.datetime.fromtimestamp(
            now_epoch, _dt.timezone.utc).strftime('%Y-%m-%d')
        por_dia = {}
        for sym in _DXY_EXP:
            for ep, c in (candles_por_par.get(sym) or []):
                if (type(c) not in (int, float) or isinstance(c, bool)
                        or not math.isfinite(c) or c <= 0):
                    continue
                dia = _dt.datetime.fromtimestamp(
                    ep, _dt.timezone.utc).strftime('%Y-%m-%d')
                if dia < hoje:
                    por_dia.setdefault(dia, {})[sym] = float(c)
        seed = {d: round(_dxy_de(v), 4) for d, v in por_dia.items()
                if len(v) == len(_DXY_EXP)}
        if not seed:
            return 0
        from engine.ops.durable_json import lock_for, write_text_durable
        arq = _dxy_fech_path(work_root)
        arq.parent.mkdir(parents=True, exist_ok=True)
        with lock_for(arq):
            try:
                doc = json.loads(arq.read_text(encoding='utf-8'))
                doc = doc if type(doc) is dict else {}
            except Exception:
                doc = {}
            if type(doc.get('seed_deriv')) is dict and doc['seed_deriv']:
                return 0
            doc['seed_deriv'] = dict(sorted(seed.items())[-_DXY_FECH_MAX:])
            doc['seed_rotulo'] = 'seed historico Deriv'
            _saude(work_root, 'dxy_diario', True, None, now_epoch)
            doc.setdefault('closes', {})
            write_text_durable(arq, json.dumps(doc, allow_nan=False,
                                               sort_keys=True))
        return len(doc['seed_deriv'])
    except Exception:
        return 0


async def dxy_semente_deriv(work_root, *, client_factory=None,
                            timeout_s=60.0, now=None):
    """Busca os candles DIARIOS (86400) dos 5 pares na API publica da Deriv
    (sem token, conexao propria, fora da sessao de compra) e semeia o DXY
    historico. Nao busca se o arquivo ja tem >= 6 fechamentos validos (so
    primeira instalacao ou buraco). Timeout total; NUNCA levanta (falha =
    nada muda, DXY entra no 6o dia). Devolve 'ja_tem'|'ok'|'vazio'|'falha'.
    Chamar em tarefa de FUNDO apos o boot."""
    import asyncio
    try:
        if len(dxy_fechamentos(work_root)) >= 6:
            return 'ja_tem'

        async def _busca():
            if client_factory is not None:
                cli = client_factory()
            else:
                from engine.data.deriv_client import PublicDerivClient
                cli = PublicDerivClient()
            ser = {}
            try:
                await cli.connect()
                for sym in _DXY_EXP:
                    cs = await cli.get_ticks_history(sym, 86400, 8)
                    ser[sym] = [(c.epoch, c.close) for c in cs]
            finally:
                try:
                    await asyncio.wait_for(cli.close(), 5.0)
                except Exception:
                    pass
            return ser
        ser = await asyncio.wait_for(_busca(), timeout_s)
        t = time.time() if now is None else now
        n = await asyncio.to_thread(dxy_seed_deriv, work_root, ser, t)
        return 'ok' if n else 'vazio'
    except asyncio.CancelledError:
        raise
    except Exception:
        return 'falha'


def dxy_texto(ref):
    if type(ref) is not dict:
        return ''
    return ('DXY aprox 5 pares (feed ao vivo, sem SEK, so direcao, nao comparar com o DXY oficial): '
            '%.2f, %+.3f%% em %d min (dolar forte = risk-off)'
            % (ref['nivel'], ref['var_pct'], max(1, ref['janela_s'] // 60)))


def vix_texto(ref):
    if type(ref) is not dict:
        return ''
    t = 'VIX %.2f (fechamento %s' % (ref['nivel'], ref['data'])
    if ref.get('vies') in (-1, 0, 1):
        t += ', vies %+d vs media 5d' % ref['vies']
    return t + ')'


def stooq_indices_vies(work_root, *, agora=None, fetch_fn=None):
    """{indice: vies -1/0/1} dos SEIS indices globais juntos (1
    fetch/dia cada); indice sem dado fica de fora e registra falha na
    saude da fonte (fail-closed por fonte, nunca inventa). Modo
    somente_cache nao registra saude (leitura da borda)."""
    global _DEADLINE_COLETA
    anterior = _DEADLINE_COLETA
    _DEADLINE_COLETA = time.monotonic() + _ORCAMENTO_COLETA_S
    try:
        return _stooq_indices_vies(work_root, agora=agora, fetch_fn=fetch_fn)
    finally:
        _DEADLINE_COLETA = anterior


def _stooq_indices_vies(work_root, *, agora=None, fetch_fn=None):
    out = {}
    for nome in INDICES_SEIS:
        stq = INDICES_STOOQ[nome]
        if nome == 'DXY':
            # Primaria: fechamentos diarios do DXY aprox do feed (fresco, sem
            # rede, >= 6 fechamentos). Sem eles segue direto o FRED
            # DTWEXBGS (< 3 dias); o Stooq do DXY foi removido.
            v_p = _vies_de_closes(dxy_fechamentos(work_root))
            if v_p in (-1, 0, 1):
                out[nome] = v_p
                continue
        # bug 14: a saude do indice e o RESULTADO final (primario ou
        # fallback/cache), nunca a falha isolada do Stooq: com o
        # fallback valido em cache, o erro do primario envenenava o
        # painel (ATENCAO com dado bom). Registro unico no fim.
        vies = (None if stq is None else _vies_de_closes(_stooq_closes(
            work_root, stq, agora=agora, fetch_fn=fetch_fn)))
        if vies not in (-1, 0, 1) and nome in FONTES_DIARIAS:
            # Stooq morto (JS challenge): serie diaria gratuita sem
            # chave (FRED / oficial Nikkei). Sem dado = fora.
            rows = serie_diaria(work_root, nome, agora=agora,
                                fetch_fn=fetch_fn)
            vies = _vies_de_closes([c for _d, c in rows]) if rows else None
        if vies in (-1, 0, 1):
            out[nome] = vies
    fetch = fetch_fn
    if not bool(getattr(fetch, 'somente_cache', False)):
        agora_t = time.time() if agora is None else agora
        for nome in INDICES_SEIS:
            if nome in out:
                _saude(work_root, _SAUDE_SERIE.get(nome, nome.lower()),
                       True, None, agora_t)
            else:
                _saude(work_root, _SAUDE_SERIE.get(nome, nome.lower()),
                       False, 'sem dado das fontes', agora_t)
    return out


def risk_on_score(work_root, *, agora=None, fetch_fn=None):
    """Score risk-on/off em [-1,1]: media dos vies dos seis indices
    (DXY e VIX invertidos); None sem nenhum indice. INFORMATIVO."""
    vies = stooq_indices_vies(work_root, agora=agora, fetch_fn=fetch_fn)
    if not vies:
        return None
    soma = sum((-v if nome in _INDICES_INVERTIDOS else v)
               for nome, v in vies.items())
    return max(-1.0, min(1.0, soma / float(len(vies))))


def _parse_csv_stooq(corpo):
    """CSV 'Date,Open,High,Low,Close,Volume' -> [closes float] ou None."""
    try:
        texto = corpo.decode('utf-8', errors='replace')
    except Exception:
        return None
    closes = []
    for linha in texto.splitlines()[1:]:
        partes = linha.split(',')
        if len(partes) < 5:
            continue
        try:
            c = float(partes[4])
        except (TypeError, ValueError):
            continue
        if math.isfinite(c) and c > 0:
            closes.append(c)
    return closes or None


def stooq_fechamentos(work_root, symbol, *, agora=None, fetch_fn=None):
    """Ultimos fechamentos diarios do par (cache 24h, 1 fetch/dia);
    fail-closed None."""
    stq = _stooq_symbol(symbol)
    if stq is None:
        return None
    pasta = Path(work_root) / 'stooq-fng'
    doc = _le_cache(pasta, 'stooq-%s.json' % stq, _STOOQ_MAX_AGE_S,
                    agora=agora)
    if type(doc) is dict and type(doc.get('closes')) is list:
        return doc['closes']
    fetch = fetch_fn or _get
    if _le_cache(pasta, 'stooq-%s.falha' % stq, _FALHA_AGE_S, agora=agora):
        return None
    corpo = _fetch_stooq(work_root, _STOOQ_URL % stq, fetch, agora=agora)
    closes = _parse_csv_stooq(corpo) if corpo is not None else None
    if not closes:
        if not bool(getattr(fetch, 'somente_cache', False)):
            _grava_cache(pasta, 'stooq-%s.falha' % stq,
                         {'fetched_epoch': time.time() if agora is None
                          else agora})
        return None
    closes = closes[-30:]
    _grava_cache(pasta, 'stooq-%s.json' % stq,
                 {'fetched_epoch': time.time() if agora is None else agora,
                  'closes': closes})
    return closes


def stooq_vies_diario(work_root, symbol, *, agora=None, fetch_fn=None):
    """Vies informativo da tendencia diaria: 1 (fechamento acima da
    media dos 5 anteriores), -1 (abaixo), 0 (sem distancia > 0.02%) ou
    None (sem dado). NUNCA direcao de voto."""
    closes = stooq_fechamentos(work_root, symbol, agora=agora,
                               fetch_fn=fetch_fn)
    if type(closes) is not list or len(closes) < 6:
        return None
    vals = [float(c) for c in closes
            if type(c) in (int, float) and not isinstance(c, bool)
            and math.isfinite(c)]
    if len(vals) < 6:
        return None
    media = sum(vals[-6:-1]) / 5.0
    if media <= 0:
        return None
    ultimo = vals[-1]
    if abs(ultimo / media - 1.0) < 0.0002:
        return 0
    return 1 if ultimo > media else -1


def contexto_stooq_fng(work_root, symbol, *, agora=None, fetch_fn=None):
    """Contexto INFORMATIVO para o pacote do Fumi/Atlas:
    {'stooq_vies_diario': -1/0/1, 'vix_*'};
    None sem nenhum dado (fail-closed)."""
    try:
        out = {}
        vies = stooq_vies_diario(work_root, symbol, agora=agora,
                                 fetch_fn=fetch_fn)
        if vies in (-1, 0, 1):
            out['stooq_vies_diario'] = vies
        vix = vix_referencia(work_root, agora=agora, fetch_fn=fetch_fn)
        if type(vix) is dict:
            out['vix_nivel'] = vix['nivel']
            out['vix_data'] = vix['data']
            if vix.get('vies') in (-1, 0, 1):
                out['vix_vies'] = vix['vies']
        return out or None
    except Exception:
        return None
