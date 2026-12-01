"""Coleta leve BLS + Eurostat (o dono/assistente 30/11): 1x por dia, cache local,
fail-closed, FORA DA DECISAO (nenhum voto, gate ou prompt le este cache).

BLS (https://www.bls.gov/developers/termsOfService.htm, lido 29/11/2026):
cita a data de acesso e o aviso de que o BLS nao garante o dado apos a
retirada; sem logo; dado nao modificado; 3 pedidos GET por dia (limite v1
sem chave: 25/dia). Eurostat (https://ec.europa.eu/eurostat/help/copyright-notice):
reuso livre com atribuicao da fonte.

Opt-in ODT_MACRO_OFICIAL_FETCH=1 (a chamada fica no servico de noticias).
Parada em 403/429 (cooldown 6 h), sem retry. Grava JSON atomico so se o
parser aceitar. Saude: fontes 'bls' e 'eurostat'. Nunca levanta."""
from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

BLS_URL = 'https://api.bls.gov/publicAPI/v1/timeseries/data/%s'
BLS_SERIES = (('CUUR0000SA0', 'CPI-U, todos os itens (indice)'),
              ('LNS14000000', 'Taxa de desemprego (%)'),
              ('CES0000000001', 'Folha nao agricola (mil)'))
BLS_AVISO = ('BLS.gov cannot vouch for the data or analyses derived from '
             'these data after the data have been retrieved from BLS.gov.')
EUROSTAT_URL = ('https://ec.europa.eu/eurostat/api/dissemination/statistics/'
                '1.0/data/prc_hicp_manr?format=JSON&lang=EN&geo=EA&coicop=CP00'
                '&lastTimePeriod=6')
EUROSTAT_ATRIBUICAO = 'Source: Eurostat (prc_hicp_manr), CC BY 4.0'
MIN_INTERVALO_S = 24 * 3600.0
COOLDOWN_S = 6 * 3600.0
MAX_BYTES = 262144
_ESTADO = 'macro-oficial-estado.json'
_ARQ_BLS = 'macro_bls.json'
_ARQ_EUROSTAT = 'macro_eurostat.json'


def _estado(pasta):
    try:
        d = json.loads((Path(pasta) / _ESTADO).read_text(encoding='utf-8'))
        return d if type(d) is dict else {}
    except Exception:
        return {}


def _grava_json(caminho, obj):
    tmp = Path(str(caminho) + '.tmp')
    tmp.write_text(json.dumps(obj, allow_nan=False, sort_keys=True), encoding='utf-8')
    os.replace(tmp, caminho)


def _http(url, timeout_s=10.0):
    """(status, bytes|None); status 0 em falha de rede."""
    try:
        req = urllib.request.Request(url, headers={
            'User-Agent': 'OmniDayT/1.0 (personal demo project)',
            'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout_s) as r:
            return r.status, r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        return e.code, None
    except Exception:
        return 0, None


def _num(v):
    if isinstance(v, bool):
        raise ValueError('bool')
    x = float(v)
    if not math.isfinite(x):
        raise ValueError('nao_finito')
    return x


def parse_bls(corpo, serie):
    """[{'ano','periodo','valor'}] mais recentes primeiro; ValueError se invalido."""
    d = json.loads(corpo)
    if d.get('status') != 'REQUEST_SUCCEEDED':
        raise ValueError('status')
    sers = d['Results']['series']
    if type(sers) is not list or not sers or sers[0].get('seriesID') != serie:
        raise ValueError('serie')
    out = []
    for p in sers[0].get('data') or []:
        if str(p.get('value')).strip() == '-':
            continue   # BLS marca mes sem dado com '-' (ex.: paralisacao)
        out.append({'ano': int(p['year']), 'periodo': str(p['period']),
                    'valor': _num(p['value'])})
    if not out:
        raise ValueError('vazio')
    return out[:24]


def parse_eurostat(corpo):
    """[{'periodo','valor'}] em ordem de tempo; ValueError se invalido."""
    d = json.loads(corpo)
    if d.get('class') != 'dataset' or d.get('id', [None])[-1] != 'time':
        raise ValueError('formato')
    idx = d['dimension']['time']['category']['index']
    vals = d['value']
    out = []
    for per, pos in sorted(idx.items(), key=lambda kv: kv[1]):
        v = vals.get(str(pos))
        if v is not None:
            out.append({'periodo': per, 'valor': _num(v)})
    if not out:
        raise ValueError('vazio')
    return out


def _iso(t):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(t))


def busca_e_grava(pasta, *, agora=None, http=None, work_root=None):
    """{'bls': estado, 'eurostat': estado}; estados: ok | cedo | cooldown |
    erro_http | invalido. Cada fonte e independente (falha de uma nao tira a outra)."""
    t = time.time() if agora is None else float(agora)
    pasta = Path(pasta)
    res = {}
    try:
        pasta.mkdir(parents=True, exist_ok=True)
        est = _estado(pasta)
        h = http or _http
        try:
            from engine.data.saude_fontes import registra as saude
        except Exception:
            saude = None

        def _s(fonte, ok, erro=None):
            if not ok and work_root is not None and '403' in str(erro):
                from engine.ops.erros_log import registra_erro
                registra_erro(work_root, 'macro_' + fonte, 'FEED_403',
                              'HTTP403', 'fonte ' + fonte + ' bloqueou (403)',
                              agora=lambda: t)
            if saude and work_root is not None:
                saude(work_root, fonte, ok, erro, agora=t)

        for fonte in ('bls', 'eurostat'):
            e = est.setdefault(fonte, {})
            if t < float(e.get('cooldown_ate', 0) or 0):
                res[fonte] = 'cooldown'
                continue
            if t - float(e.get('ultima_busca', 0) or 0) < MIN_INTERVALO_S:
                res[fonte] = 'cedo'
                continue
            e['ultima_busca'] = t
            if fonte == 'bls':
                dados, falha = {}, None
                for serie, _rot in BLS_SERIES:
                    st, corpo = h(BLS_URL % serie)
                    if st in (403, 429):
                        e['cooldown_ate'] = t + COOLDOWN_S
                        falha = ('erro_http', 'http %s' % st)
                        break
                    if st != 200 or not corpo or len(corpo) > MAX_BYTES:
                        falha = ('erro_http', 'http %s' % st)
                        break
                    try:
                        dados[serie] = parse_bls(corpo.decode('utf-8'), serie)
                    except Exception:
                        falha = ('invalido', 'json invalido')
                        break
                if falha:
                    res[fonte] = falha[0]
                    _s(fonte, False, falha[1])
                    continue
                _grava_json(pasta / _ARQ_BLS, {
                    'fonte': 'BLS.gov Public Data API v1', 'acessado_em': _iso(t),
                    'aviso': BLS_AVISO, 'series': dados,
                    'fora_da_decisao': True})
            else:
                st, corpo = h(EUROSTAT_URL)
                if st in (403, 429):
                    e['cooldown_ate'] = t + COOLDOWN_S
                if st != 200 or not corpo or len(corpo) > MAX_BYTES:
                    res[fonte] = 'erro_http'
                    _s(fonte, False, 'http %s' % st)
                    continue
                try:
                    pontos = parse_eurostat(corpo.decode('utf-8'))
                except Exception:
                    res[fonte] = 'invalido'
                    _s(fonte, False, 'json invalido')
                    continue
                _grava_json(pasta / _ARQ_EUROSTAT, {
                    'fonte': EUROSTAT_ATRIBUICAO, 'acessado_em': _iso(t),
                    'hicp_ea_anual': pontos, 'fora_da_decisao': True})
            e.pop('cooldown_ate', None)
            res[fonte] = 'ok'
            _s(fonte, True)
        for f, v in res.items():
            if v in ('erro_http', 'invalido'):
                est[f]['cooldown_ate'] = t + COOLDOWN_S   # sem retry por 6 h
        _grava_json(pasta / _ESTADO, est)
    except Exception:
        for f in ('bls', 'eurostat'):
            res.setdefault(f, 'erro_http')
    return res


def ciclo(pasta, work_root, *, agora=None, http=None):
    return busca_e_grava(pasta, agora=agora, http=http, work_root=work_root)
