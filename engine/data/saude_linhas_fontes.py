"""Linhas de saude proprias por fonte (so leitura, nunca decide).

o dono/assistente 30/11: BLS, Eurostat, FRED (reserva), Myfxbook (contexto), Nasdaq,
DAX, BOC, SNB, BOJ, RBA e RBNZ, cada uma com linha propria e fail-closed:
sem registro = SEM_REGISTRO, nunca OK por omissao. Atras de ODT_SAUDE_LINHAS.

Fontes de noticias vem do status JSON do servico de noticias (por fonte);
as demais, do saude_fontes.json. Nenhuma chamada de rede, nenhuma escrita.
"""
import json
import os
import time
from pathlib import Path

FLAG = 'ODT_SAUDE_LINHAS'

# linha -> (id da fonte no status de noticias, rotulo)
NEWS_FONTES = (('boc', 'boc_press'), ('snb', 'snb_news'), ('boj', 'boj_whatsnew'),
               ('rba', 'rba_media'), ('rbnz', 'rbnz_news'))
# linha -> (chave no saude_fontes.json, rotulo, dias uteis maximos)
REGISTRO = (('bls', 'bls', 'coleta', 3), ('eurostat', 'eurostat', 'coleta', 3),
            ('nasdaq100', 'nasdaq100', 'indice', 2), ('dax', 'dax', 'indice', 2),
            ('myfxbook', 'myfxbook', 'contexto', 2))
NEWS_STATUS_REL = ('news-runtime', 'news', 'news_runtime_status.json')
LIMITE_NEWS_S = 3 * 3600.0


def ligada(env=None):
    env = os.environ if env is None else env
    return str(env.get(FLAG, '')).strip() == '1'


def _json(caminho):
    try:
        d = json.loads(Path(caminho).read_text(encoding='utf-8'))
        return d if type(d) is dict else None
    except Exception:
        return None


def _linha_news(nome, st, agora):
    if not st:
        return {'estado': 'SEM_REGISTRO', 'rotulo': 'noticia', 'texto': 'sem status do servico'}
    ult = st.get('last_success')
    idade = round(agora - ult, 1) if type(ult) in (int, float) else None
    status = str(st.get('status') or '')
    if st.get('indisponivel'):
        motivo = str(st.get('indisponivel_motivo') or status)
        cod = motivo.rsplit('_', 1)[-1]
        txt = 'indisponivel %s' % cod
        if st.get('cobertura_alternativa'):
            txt += ' + cobertura ff_calendar'
            n = st.get('cobertura_eventos_aud')
            if type(n) is int:
                txt += ' (%d eventos AUD)' % n
        return {'estado': 'INDISPONIVEL', 'rotulo': 'noticia', 'texto': txt,
                'idade_s': idade}
    if status.startswith('latched_'):
        return {'estado': 'FALHA', 'rotulo': 'noticia', 'texto': status, 'idade_s': idade}
    if idade is None:
        return {'estado': 'SEM_REGISTRO', 'rotulo': 'noticia', 'texto': 'nunca coletou',
                'idade_s': None}
    if idade > LIMITE_NEWS_S:
        return {'estado': 'FALHA', 'rotulo': 'noticia', 'texto': 'atrasado',
                'idade_s': idade}
    return {'estado': 'OK', 'rotulo': 'noticia', 'texto': 'ok', 'idade_s': idade}


def _linha_registro(it, rotulo, dias_max, agora):
    from engine.data.saude_fontes import dias_uteis_entre
    it = it if type(it) is dict else None
    ok = it.get('ultimo_ok') if it else None
    err = it.get('ultimo_erro') if it else None
    # Parcial bug 14: erro antigo nao sustenta FALHA/ATENCAO para
    # sempre (indices em ATENCAO por erro de dias atras, com o ultimo
    # OK dentro da janela). Erro so conta enquanto recente: ate 1 dia
    # util atras (a proxima coleta diaria e a prova nova).
    erro_recente = (type(err) in (int, float)
                    and 0 <= agora - err
                    and dias_uteis_entre(err, agora) <= 1)
    if type(ok) not in (int, float):
        if it and it.get('erro') and erro_recente:
            return {'estado': 'FALHA', 'rotulo': rotulo, 'texto': str(it['erro'])[:80]}
        return {'estado': 'SEM_REGISTRO', 'rotulo': rotulo, 'texto': 'sem dado (fail-closed)'}
    idade = round(agora - ok, 1)
    if dias_uteis_entre(ok, agora) > dias_max:
        return {'estado': 'FALHA', 'rotulo': rotulo, 'texto': 'atrasado', 'idade_s': idade}
    if erro_recente and err > ok:
        return {'estado': 'ATENCAO', 'rotulo': rotulo,
                'texto': str(it.get('erro') or 'erro')[:80], 'idade_s': idade}
    return {'estado': 'OK', 'rotulo': rotulo, 'texto': 'ok', 'idade_s': idade}


def _linha_fred(doc, agora):
    """FRED = reserva diaria de VIX e DXY (o dono): sem fonte
    propria, a linha mostra a saude das duas series que ela cobre."""
    partes = {}
    for chave in ('vix', 'dxy_diario'):
        partes[chave] = _linha_registro(doc.get(chave), 'reserva', 2, agora)['estado']
    pior = 'OK'
    for e in partes.values():
        if e == 'FALHA':
            pior = 'FALHA'
        elif e != 'OK' and pior != 'FALHA':
            pior = 'ATENCAO' if e == 'ATENCAO' else 'SEM_REGISTRO'
    return {'estado': pior, 'rotulo': 'reserva',
            'texto': 'reserva diaria VIX/DXY: ' + ', '.join(
                '%s=%s' % (k, v) for k, v in sorted(partes.items())),
            'fora_da_decisao': True}


def _linha_gdelt(it, agora):
    """429 do GDELT = 'limitado' (backoff, dado em cache), nunca 'erro'."""
    if type(it) is dict and str(it.get('erro') or '').startswith('limitado'):
        ue, ok = it.get('ultimo_erro'), it.get('ultimo_ok')
        # Parcial bug 14: 'limitado' antigo tambem expira (limiar do
        # gdelt_doc, 3 h); depois disso vale a linha normal.
        if type(ue) in (int, float) and 0 <= agora - ue <= 10800.0 \
                and (type(ok) not in (int, float) or ue > ok):
            return {'estado': 'LIMITADO', 'rotulo': 'noticia',
                    'texto': 'limitado (429): backoff, usando o ultimo dado bom',
                    'idade_s': round(agora - ok, 1) if type(ok) in (int, float) else None}
    return _linha_registro(it, 'noticia', 1, agora)


def linhas_fontes(work_root, *, agora=None):
    """{linha: {'estado','rotulo','texto',...}}; nunca levanta."""
    t = time.time() if agora is None else float(agora)
    out = {}
    try:
        from engine.data.saude_fontes import _le, raiz_saude
        base = raiz_saude(work_root)
        news = _json(base.joinpath(*NEWS_STATUS_REL)) or {}
        srcs = news.get('sources') if type(news.get('sources')) is dict else {}
        for nome, sid in NEWS_FONTES:
            st = srcs.get(sid)
            out[nome] = _linha_news(nome, st if type(st) is dict else None, t)
        doc = _le(work_root)
        for nome, chave, rot, dias in REGISTRO:
            out[nome] = _linha_registro(doc.get(chave), rot, dias, t)
        out['fred'] = _linha_fred(doc, t)
        out['gdelt_doc'] = _linha_gdelt(doc.get('gdelt_doc'), t)
    except Exception:
        out['erro'] = {'estado': 'FALHA', 'rotulo': 'saude', 'texto': 'linhas_ilegiveis'}
    return out
