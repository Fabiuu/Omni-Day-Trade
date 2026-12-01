"""COT semanal (CFTC Legacy Futures Only, deafut.txt): posicao liquida dos
nao-comerciais em 8 contratos (EUR, JPY, GBP, CAD, CHF, AUD, NZD, DXY) e a
variacao semanal. INFORMATIVO: vies semanal no contexto do analista macro, peso
pequeno, NUNCA gate. Fail-closed: qualquer duvida = sem dado (nada inventado).

Desenho (decisão registrada): 1 fetch por dia depois da liberacao de sexta 15:30 ET,
so leitura; published_at vem do calendario oficial da CFTC (versionado aqui,
com os feriados) cruzado com o Last-Modified: divergencia > 1 dia = fail-closed;
validade 8 dias; saude 'cot' (limite 8 dias). Contrato ausente no arquivo fica
de fora."""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import math
import time
import urllib.request
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from engine.data.saude_fontes import registra

URL_DEAFUT = 'https://www.cftc.gov/dea/newcot/deafut.txt'
FONTE_CALENDARIO = ('https://www.cftc.gov/MarketReports/CommitmentsofTraders/'
                    'ReleaseSchedule/index.htm (lido em 28/11/2026)')
VALIDADE_S = 8 * 86400.0
# Validade = max(8 dias, proxima liberacao do CALENDARIO + 1 dia), teto 14 dias
# desde o published_at: com feriado (Thanksgiving: 20/11 -> 30/11) o dado nao
# some no fim de semana nem na segunda antes da liberacao das 15:30 ET.
VALIDADE_MAX_S = 14 * 86400.0
GRACA_S = 86400.0
# Regra anunciada pela CFTC (comunicado 9316-26, 27/10/2026): dado de segunda
# sai quarta, dado de quarta sai sexta, 15:30 ET. A CFTC NAO publicou as datas
# exatas nem o inicio; por isso nao ha datas inventadas: a regra so vale como
# candidata e sempre cruzada com o Last-Modified (divergencia > 1 dia = fecha).
SEMANAL_REGRA_DESDE = '2026-11-23'
MAX_BYTES = 4 * 1024 * 1024
DIVERGENCIA_MAX_S = 86400.0
_NY = ZoneInfo('America/New_York')
_ARQ = ('cot', 'cot_semanal.json')

# Datas de liberacao 2026 (15:30 ET), do calendario oficial; '*' da CFTC =
# adiada por feriado, aqui ja esta a data real. A CFTC anunciou (27/10/2026)
# publicacao 2x por semana ate o fim de 2026: se o calendario mudar, o
# cruzamento com o Last-Modified falha e o dado sai (fail-closed).
LIBERACOES_2026 = (
    '2026-01-05', '2026-01-09', '2026-01-16', '2026-01-23', '2026-01-30',
    '2026-02-06', '2026-02-13', '2026-02-20', '2026-02-27',
    '2026-03-06', '2026-03-13', '2026-03-20', '2026-03-27',
    '2026-04-03', '2026-04-10', '2026-04-17', '2026-04-24',
    '2026-05-01', '2026-05-08', '2026-05-15', '2026-05-22', '2026-05-29',
    '2026-06-05', '2026-06-12', '2026-06-22', '2026-06-26',
    '2026-07-06', '2026-07-10', '2026-07-17', '2026-07-24', '2026-07-31',
    '2026-08-07', '2026-08-14', '2026-08-21', '2026-08-28',
    '2026-09-04', '2026-09-11', '2026-09-18', '2026-09-25',
    '2026-10-02', '2026-10-09', '2026-10-16', '2026-10-23', '2026-10-30',
    '2026-11-06', '2026-11-16', '2026-11-20', '2026-11-30',
    '2026-12-04', '2026-12-11', '2026-12-18', '2026-12-28',
)

# codigo do contrato (campo 4) -> (rotulo, trecho esperado do nome, e_dolar)
CONTRATOS = {
    '099741': ('EUR', 'EURO FX', False),
    '097741': ('JPY', 'JAPANESE YEN', False),
    '096742': ('GBP', 'BRITISH POUND', False),
    '090741': ('CAD', 'CANADIAN DOLLAR', False),
    '092741': ('CHF', 'SWISS FRANC', False),
    '232741': ('AUD', 'AUSTRALIAN DOLLAR', False),
    '112741': ('NZD', 'NZ DOLLAR', False),
    '098662': ('DXY', 'USD INDEX', True),
}
_F_NOME, _F_DATA, _F_COD = 0, 2, 3
_F_LONG, _F_SHORT, _F_VAR_LONG, _F_VAR_SHORT = 8, 9, 38, 39
_CAMPOS = 129


def _data(s):
    try:
        return _dt.date.fromisoformat(s)
    except Exception:
        return None


def liberacao_esperada(as_of, calendario=LIBERACOES_2026):
    """Instante UTC (epoch) da 1a liberacao do calendario depois do as_of
    (15:30 ET); None se o calendario nao cobre."""
    d0 = _data(as_of)
    if d0 is None:
        return None
    for s in calendario:
        d = _data(s)
        if d is not None and d > d0:
            return _dt.datetime(d.year, d.month, d.day, 15, 30,
                                tzinfo=_NY).timestamp()
    return None


def liberacao_regra_2x(as_of):
    """Candidata pela regra anunciada (as_of segunda ou quarta -> +2 dias,
    15:30 ET); None fora disso ou antes de SEMANAL_REGRA_DESDE."""
    d0 = _data(as_of)
    if d0 is None or as_of < SEMANAL_REGRA_DESDE or d0.weekday() not in (0, 2):
        return None
    d = d0 + _dt.timedelta(days=2)
    return _dt.datetime(d.year, d.month, d.day, 15, 30, tzinfo=_NY).timestamp()


def published_at(as_of, last_modified, calendario=LIBERACOES_2026):
    """published_at (epoch UTC) = candidata (calendario ou regra 2x) cruzada
    com o Last-Modified; None (fail-closed) se faltar um deles ou nenhuma
    candidata ficar a menos de 1 dia do Last-Modified."""
    cands = [c for c in (liberacao_esperada(as_of, calendario),
                         liberacao_regra_2x(as_of)) if c is not None]
    if not cands or not isinstance(last_modified, str):
        return None
    try:
        lm = parsedate_to_datetime(last_modified).timestamp()
    except Exception:
        return None
    melhor = min(cands, key=lambda c: abs(lm - c))
    if abs(lm - melhor) > DIVERGENCIA_MAX_S:
        return None
    return melhor


def validade_ate(pub, calendario=LIBERACOES_2026):
    """Epoch ate quando o dado publicado em pub vale."""
    lim = pub + VALIDADE_S
    for s in calendario:
        d = _data(s)
        if d is None:
            continue
        t = _dt.datetime(d.year, d.month, d.day, 15, 30,
                         tzinfo=_NY).timestamp()
        if t > pub + 3600.0:
            lim = max(lim, t + GRACA_S)
            break
    return min(lim, pub + VALIDADE_MAX_S)


def _int(v):
    try:
        x = int(str(v).strip())
    except Exception:
        return None
    return x


def parse_deafut(corpo):
    """bytes/str do deafut.txt -> {as_of, contratos:{rotulo:{...}}} ou None.
    Contrato ausente, linha malformada ou nome que nao confere = de fora."""
    if isinstance(corpo, bytes):
        try:
            corpo = corpo.decode('utf-8')
        except Exception:
            return None
    if type(corpo) is not str or not corpo.strip():
        return None
    contratos = {}
    datas = set()
    try:
        for f in csv.reader(io.StringIO(corpo)):
            if len(f) != _CAMPOS:
                continue
            cod = f[_F_COD].strip()
            info = CONTRATOS.get(cod)
            if info is None or info[1] not in f[_F_NOME].upper():
                continue
            lg, st = _int(f[_F_LONG]), _int(f[_F_SHORT])
            vl, vs = _int(f[_F_VAR_LONG]), _int(f[_F_VAR_SHORT])
            d = _data(f[_F_DATA].strip())
            if None in (lg, st, vl, vs) or d is None or lg < 0 or st < 0:
                continue
            net = lg - st
            var = vl - vs
            contratos[info[0]] = {'codigo': cod, 'as_of': d.isoformat(),
                                  'long': lg, 'short': st, 'net': net,
                                  'var_semanal': var, 'net_anterior': net - var}
            datas.add(d.isoformat())
    except Exception:
        return None
    if not contratos or len(datas) != 1:
        return None
    return {'as_of': next(iter(datas)), 'contratos': contratos}


def _arq(work_root):
    return Path(work_root) / _ARQ[0] / _ARQ[1]


def monta(corpo, last_modified, agora, calendario=LIBERACOES_2026):
    """Documento validado ou None."""
    dados = parse_deafut(corpo)
    if dados is None:
        return None
    pub = published_at(dados['as_of'], last_modified, calendario)
    if pub is None or pub > agora + 3600.0:
        return None
    return {'as_of': dados['as_of'], 'published_at': pub,
            'fetched_at': float(agora), 'last_modified': last_modified,
            'fonte': URL_DEAFUT, 'contratos': dados['contratos']}


def deve_buscar(agora, work_root, calendario=LIBERACOES_2026):
    """1x por dia, so depois da liberacao mais recente do calendario. True se
    a liberacao mais recente ainda nao foi coberta por um fetch OK, e o ultimo
    fetch (OK ou nao) tem >= 20 h."""
    ult = None
    datas = list(calendario)
    d = _data(SEMANAL_REGRA_DESDE)
    while d is not None and d <= _dt.date(2026, 12, 31):
        if d.weekday() == 2:           # quartas candidatas pela regra 2x
            datas.append(d.isoformat())
        d += _dt.timedelta(days=1)
    for s in sorted(set(datas)):
        d = _data(s)
        if d is None:
            continue
        t = _dt.datetime(d.year, d.month, d.day, 15, 30, tzinfo=_NY).timestamp()
        if t <= agora:
            ult = t
    if ult is None:
        return False
    doc = carrega(work_root, agora=agora, valida=False)
    if doc and doc['published_at'] >= ult - 1.0:
        return False
    try:
        tentativa = json.loads(_arq(work_root).with_name('tentativa.json')
                               .read_text(encoding='utf-8')).get('ts')
    except Exception:
        tentativa = None
    if type(tentativa) in (int, float) and agora - tentativa < 20 * 3600.0:
        return False
    return True


def _marca_tentativa(work_root, agora):
    try:
        from engine.ops.durable_json import write_text_durable
        p = _arq(work_root).with_name('tentativa.json')
        p.parent.mkdir(parents=True, exist_ok=True)
        write_text_durable(p, json.dumps({'ts': float(agora)}))
    except Exception:
        pass


def _get_deafut(timeout_s=20.0):
    """(bytes, Last-Modified) ou None. Read-only, teto de tamanho."""
    try:
        req = urllib.request.Request(URL_DEAFUT, headers={
            'User-Agent': 'Mozilla/5.0 (OmniDayT COT read-only)'})
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            corpo = r.read(MAX_BYTES + 1)
            lm = r.headers.get('Last-Modified')
        if not corpo or len(corpo) > MAX_BYTES:
            return None
        return corpo, lm
    except Exception:
        return None


def atualiza(work_root, *, agora=None, fetch_fn=None, calendario=LIBERACOES_2026,
             forca=False):
    """Busca (se devido), valida e grava work_root/cot/cot_semanal.json de forma
    atomica. Registra a saude 'cot'. Devolve o documento gravado ou None. Nunca
    levanta; falha preserva o arquivo anterior."""
    t = time.time() if agora is None else float(agora)
    try:
        if not forca and not deve_buscar(t, work_root, calendario):
            return None
        _marca_tentativa(work_root, t)
        r = (fetch_fn or _get_deafut)()
        if not r:
            registra(work_root, 'cot', False, 'sem_resposta', agora=t)
            return None
        doc = monta(r[0], r[1], t, calendario)
        if doc is None:
            registra(work_root, 'cot', False, 'invalido_ou_divergente', agora=t)
            return None
        from engine.ops.durable_json import write_text_durable
        p = _arq(work_root)
        p.parent.mkdir(parents=True, exist_ok=True)
        write_text_durable(p, json.dumps(doc, allow_nan=False, sort_keys=True))
        registra(work_root, 'cot', True, None, agora=t)
        return doc
    except Exception:
        return None


def carrega(work_root, *, agora=None, valida=True):
    """Documento do disco; com valida=True so se tem <= 8 dias desde o
    published_at (senao None). Sem arquivo/invalido = None."""
    t = time.time() if agora is None else float(agora)
    try:
        doc = json.loads(_arq(work_root).read_text(encoding='utf-8'))
        pub = doc.get('published_at')
        if (type(doc) is not dict or type(doc.get('contratos')) is not dict
                or type(pub) not in (int, float) or not math.isfinite(pub)):
            return None
        if valida and (t > validade_ate(pub) or pub > t + 3600.0):
            return None
        return doc
    except Exception:
        return None


def cot_texto(doc):
    """Texto curto para o contexto do analista macro; '' sem dado. Posicao dos
    nao-comerciais (especuladores) em futuros CME/ICE contra o USD; informativo."""
    if type(doc) is not dict or type(doc.get('contratos')) is not dict:
        return ''
    itens = []
    for rot in ('EUR', 'JPY', 'GBP', 'CAD', 'CHF', 'AUD', 'NZD', 'DXY'):
        c = doc['contratos'].get(rot)
        if type(c) is not dict:
            continue
        lado = 'comprado' if c['net'] > 0 else ('vendido' if c['net'] < 0 else 'zerado')
        mov = 'aumentou' if c['var_semanal'] > 0 else (
            'reduziu' if c['var_semanal'] < 0 else 'estavel')
        itens.append('%s %s liq %+d (%s %+d na semana)'
                     % (rot, lado, c['net'], mov, c['var_semanal']))
    if not itens:
        return ''
    return ('COT CFTC nao-comerciais, dados de %s (publicado com 3 dias de atraso, '
            'INFORMATIVO, peso pequeno, nao e gatilho): %s'
            % (doc.get('as_of'), '; '.join(itens)))
