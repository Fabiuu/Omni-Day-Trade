"""Painel de saude das fontes de dados (registro).

Registro por fonte (ultimo OK, ultimo erro) em work_root/saude-fontes/
saude_fontes.json e avaliacao pura contra limiares:
  ao vivo (feed, payout, dxy, llm): 15 min, SO com mercado aberto
  noticias e calendario:            3 h
  diarias (vix, indices):           2 dias uteis
So LEITURA/ESCRITA de um JSON local; nunca decide operacao, nunca rede.
Falha ao registrar nunca levanta."""
from __future__ import annotations

import datetime as _dt
import json
import math
import time
from pathlib import Path

LIMIAR_S = {'coletor': 900.0, 'feed': 900.0, 'payout': 900.0, 'dxy': 900.0, 'llm': 900.0,
            'news': 10800.0, 'calendario': 10800.0,
            'fxnewsbias': 14400.0, 'gdelt_doc': 10800.0,
            'gdelt_events': 10800.0, 'gdelt_gkg': 10800.0,
            'calendario_ecb': 10800.0, 'calendario_fomc': 10800.0,
            'calendario_bea': 10800.0,
            'cot': 11 * 86400.0,
            # ACK do espelho JSON (o dono): ultimo_ok = inicio do pendente mais
            # antigo; > 30 min = FALHA (ATENCAO > 5 min vem do erro novo)
            'ack_espelho': 1800.0,
            # backup diario (o dono): 26 h sem OK = FALHA; erro novo = ATENCAO
            'backup': 26 * 3600.0, 'backup_restauracao': 26 * 3600.0}  # CFTC: max(8d, feriado) ate a proxima liberacao + 1d
# ATENCAO antes do FALHA (so fontes listadas; as demais nao mudam): backup
# diario com mais de 25 h sem OK = ATENCAO, a partir do limite (26 h) = FALHA.
ATENCAO_S = {'backup': 25 * 3600.0}
# Fonte cujo erro novo (apos o ultimo OK) e FALHA imediata, sem esperar o
# limite (o dono: restauracao que falha = backup que nao vale nada).
FALHA_IMEDIATA = frozenset(('backup_restauracao',))
# Calendarios oficiais so sao lidos pelo runner com o mercado aberto.
AO_VIVO = frozenset(('feed', 'payout', 'dxy', 'llm', 'calendario_ecb',
                     'calendario_fomc', 'calendario_bea', 'ack_espelho'))
DIARIAS = frozenset(('vix', 'sp500', 'nasdaq100', 'dax', 'nikkei225',
                     'dxy_diario'))
DIARIA_DIAS_UTEIS = 2
# bug 14 (auditoria): fontes que so produzem com o mercado aberto.
# Com o mercado fechado, idade estourada NAO e FALHA (era a FALHA
# antiga de fim de semana/feriado grudada no painel). News/calendario
# rodam 24/7 e seguem FALHA apos o limiar mesmo com mercado fechado;
# backup, restauracao, ack_espelho e coletor tem regra propria.
DEPENDENTES_MERCADO = AO_VIVO | DIARIAS
_ARQ = 'saude_fontes.json'


PASTA_SAUDE = 'saude-fontes'
_SERVICO_NOTICIAS = 'news-runtime'


def raiz_saude(caminho):
    """Ponto unico do caminho de saude. Escritores do servico de noticias
    passam a pasta dele (work_root/news-runtime[/news]); o painel le
    work_root/saude-fontes. Qualquer caminho sob 'news-runtime' vira o
    work_root do motor, entao todo escritor cai onde o painel le."""
    p = Path(caminho)
    for pai in (p, *p.parents):
        if pai.name == _SERVICO_NOTICIAS:
            return pai.parent
    return p


def _pasta(work_root):
    return raiz_saude(work_root) / PASTA_SAUDE


def _le(work_root):
    try:
        doc = json.loads((_pasta(work_root) / _ARQ).read_text(encoding='utf-8'))
        return doc if type(doc) is dict else {}
    except Exception:
        return {}


def _atualiza(work_root, mudancas):
    """Le-modifica-grava de saude_fontes.json SOB o lock do helper durable_json
    (reentrante) e com escrita atomica (tmp + fsync + os.replace): varios
    processos (runner, servico de noticias) escrevem o mesmo arquivo.
    mudancas = {fonte: {campo: valor}}. Nunca levanta."""
    try:
        from engine.ops.durable_json import lock_for, write_text_durable
        arq = _pasta(work_root) / _ARQ
        arq.parent.mkdir(parents=True, exist_ok=True)
        with lock_for(arq):
            doc = _le(work_root)
            for fonte, campos in mudancas.items():
                item = doc.get(fonte) if type(doc.get(fonte)) is dict else {}
                item.update(campos)
                doc[fonte] = item
            write_text_durable(arq, json.dumps(doc, allow_nan=False,
                                               sort_keys=True))
        return True
    except Exception:
        return False


def registra(work_root, fonte, ok, erro=None, *, agora=None, latencia_s=None):
    """Marca ultimo OK ou ultimo erro da fonte. Nunca levanta."""
    try:
        if type(fonte) is not str or not fonte:
            return False
        t = time.time() if agora is None else float(agora)
        if not math.isfinite(t):
            return False
        if ok:
            campos = {'ultimo_ok': t}
        else:
            campos = {'ultimo_erro': t, 'erro': str(erro or 'falha')[:120]}
        if latencia_s is not None and math.isfinite(float(latencia_s)):
            campos['latencia_ms'] = round(float(latencia_s) * 1000.0, 1)
        return _atualiza(work_root, {fonte: campos})
    except Exception:
        return False


# --- Caminho quente (feed, payout, llm): SO memoria, sem arquivo, sem lock. ---
# marca() e O(1) em dict; a gravacao (com lock) e feita por descarrega(), chamada
# de uma tarefa periodica FORA do ciclo de decisao, no maximo 1x/min por fonte.
_MARCAS = {}
_ULT_DESCARGA = {}
INTERVALO_DESCARGA_S = 60.0


def marca(fonte, ok, erro=None, *, latencia_s=None, agora=None):
    """Registra em MEMORIA o ultimo resultado da fonte. Nunca levanta, nunca
    toca disco."""
    try:
        t = time.time() if agora is None else float(agora)
        m = _MARCAS.setdefault(fonte, {})
        m['n_ok' if ok else 'n_erro'] = m.get('n_ok' if ok else 'n_erro', 0) + 1
        if ok:
            m['ok_t'] = t
        else:
            m['erro_t'] = t
            m['erro'] = str(erro or 'falha')[:120]
        if latencia_s is not None:
            m['lat_s'] = float(latencia_s)
        m['sujo'] = True
    except Exception:
        pass


class observa:
    """Context manager fino em volta da chamada de uma fonte: mede latencia e
    marca ok/erro em memoria. Re-levanta a excecao original; cancelamento nao
    conta como erro da fonte."""

    def __init__(self, fonte):
        self.fonte = fonte
        self.t0 = None

    def __enter__(self):
        self.t0 = time.monotonic()
        return self

    def __exit__(self, tipo, exc, tb):
        try:
            lat = time.monotonic() - self.t0
            if tipo is None:
                marca(self.fonte, True, latencia_s=lat)
            elif issubclass(tipo, Exception):
                marca(self.fonte, False, tipo.__name__, latencia_s=lat)
        except Exception:
            pass
        return False


PREFIXO_FALLBACK = 'fallback:'


def fallback(componente, exc=None, *, agora=None):
    """Conta UM fallback silencioso do componente (um try/except que cai para o
    legado em vez de falhar alto). So memoria (O(1), sem disco); a descarrega()
    grava no arquivo. Guarda so a CLASSE da excecao, nunca o texto. Nunca levanta."""
    try:
        if type(componente) is not str or not componente:
            return False
        classe = type(exc).__name__ if isinstance(exc, BaseException) else 'falha'
        marca(PREFIXO_FALLBACK + componente, False, classe, agora=agora)
        return True
    except Exception:
        return False


def fallbacks(work_root=None):
    """{componente: {'n', 'ultimo_em', 'classe'}} dos fallbacks contados: arquivo
    (outros processos) e memoria deste processo, valendo o maior n. Nunca levanta."""
    out = {}
    try:
        doc = _le(work_root) if work_root is not None else {}
        for k, v in doc.items():
            if type(k) is str and k.startswith(PREFIXO_FALLBACK) and type(v) is dict:
                n = v.get('n_erro')
                if type(n) in (int, float) and n > 0:
                    out[k[len(PREFIXO_FALLBACK):]] = {
                        'n': int(n), 'ultimo_em': v.get('ultimo_erro'),
                        'classe': str(v.get('erro') or 'falha')[:40]}
        for k, m in list(_MARCAS.items()):
            if k.startswith(PREFIXO_FALLBACK) and m.get('n_erro', 0) > 0:
                c = k[len(PREFIXO_FALLBACK):]
                if m['n_erro'] >= out.get(c, {}).get('n', 0):
                    out[c] = {'n': int(m['n_erro']), 'ultimo_em': m.get('erro_t'),
                              'classe': str(m.get('erro') or 'falha')[:40]}
    except Exception:
        return out
    return out


def descarrega(work_root, *, agora=None, mono=None, intervalo_s=None):
    """Grava no arquivo as marcas em memoria, no maximo 1x por intervalo por
    fonte. Chamar FORA do ciclo de decisao (tarefa periodica, em thread).
    Nunca levanta. Devolve as fontes gravadas."""
    gravadas = []
    try:
        lim = INTERVALO_DESCARGA_S if intervalo_s is None else float(intervalo_s)
        m_now = time.monotonic() if mono is None else float(mono)
        mud = {}
        for fonte, m in list(_MARCAS.items()):
            if not m.get('sujo'):
                continue
            ult = _ULT_DESCARGA.get(fonte)
            if ult is not None and m_now - ult < lim:
                continue
            campos = {'n_ok': m.get('n_ok', 0), 'n_erro': m.get('n_erro', 0)}
            if 'ok_t' in m:
                campos['ultimo_ok'] = m['ok_t']
            if 'erro_t' in m:
                campos['ultimo_erro'] = m['erro_t']
                campos['erro'] = m.get('erro', 'falha')
            if 'lat_s' in m:
                campos['latencia_ms'] = round(m['lat_s'] * 1000.0, 1)
            mud[fonte] = campos
        if mud and _atualiza(work_root, mud):
            for fonte in mud:
                _ULT_DESCARGA[fonte] = m_now
                _MARCAS[fonte]['sujo'] = False
                gravadas.append(fonte)
    except Exception:
        pass
    return gravadas


def dias_uteis_entre(t0, t1):
    """Dias uteis (seg-sex, UTC) entre dois epochs, por data."""
    try:
        d0 = _dt.datetime.fromtimestamp(t0, _dt.timezone.utc).date()
        d1 = _dt.datetime.fromtimestamp(t1, _dt.timezone.utc).date()
        n = 0
        d = d0
        while d < d1:
            d += _dt.timedelta(days=1)
            if d.weekday() < 5:
                n += 1
        return n
    except Exception:
        return 0


def avalia(work_root, fontes, *, agora=None, mercado_aberto=True):
    """{fonte: {'estado': 'OK'|'ATENCAO'|'FALHA'|'SEM_REGISTRO', 'idade_s',
    'erro'}} para as fontes pedidas. Ao vivo com mercado fechado = OK
    ('mercado_fechado'), nunca alerta falso. Diaria: > 2 dias uteis."""
    t = time.time() if agora is None else float(agora)
    doc = _le(work_root)
    out = {}
    for f in fontes:
        it = doc.get(f) if type(doc.get(f)) is dict else None
        if not it or type(it.get('ultimo_ok')) not in (int, float):
            est = 'SEM_REGISTRO'
            # bug 14: erro SEM ultimo_ok so e FALHA enquanto recente
            # (dentro do limiar da fonte). Erro antigo de fonte que
            # nunca mais rodou nao prova falha atual - volta a
            # SEM_REGISTRO sem o texto do erro grudado. Excecao:
            # 'limitado' (429/backoff) recente segue visivel em
            # SEM_REGISTRO - e o estado esperado da fonte, nao falha.
            erro_t = (it or {}).get('ultimo_erro')
            recente = (type(erro_t) in (int, float)
                       and 0 <= t - erro_t <= LIMIAR_S.get(f, 10800.0))
            if (it and it.get('erro')
                    and not str(it['erro']).startswith('limitado')
                    and recente):
                est = 'FALHA'
            if (f in DEPENDENTES_MERCADO or f == 'coletor') \
                    and not mercado_aberto:
                est = 'OK'
            erro = (it or {}).get('erro')
            if est != 'FALHA' and not (
                    recente and str(erro or '').startswith('limitado')):
                erro = None
            out[f] = {'estado': est, 'idade_s': None, 'erro': erro}
            continue
        idade = t - it['ultimo_ok']
        if f in DIARIAS:
            estourou = dias_uteis_entre(it['ultimo_ok'], t) > DIARIA_DIAS_UTEIS
        else:
            estourou = idade > LIMIAR_S.get(f, 10800.0)
        # bug 14: mercado fechado perdoa a idade de toda fonte que so
        # produz com mercado aberto (antes so AO_VIVO; news/calendario/
        # diarias viravam FALHA antiga no fim de semana).
        if f in DEPENDENTES_MERCADO and not mercado_aberto:
            estourou = False
        # Coletor publico: mercado fechado so perdoa o estado PARADO
        # (saida limpa). Em CALENDAR_WAIT ele bate coracao a cada 5 min;
        # silencio > limiar = processo morto = FALHA, aberto ou fechado.
        if (f == 'coletor' and not mercado_aberto
                and it.get('estado_coletor') == 'PARADO'):
            estourou = False
        # bug 14: erro apos o ultimo OK so sustenta ATENCAO/FALHA
        # enquanto recente; erro antigo (ex.: sexta, mercado fechado
        # no fim de semana) nao fica grudado como estado atual.
        # piso com tolerancia de relogio: erro gravado 1 s a frente
        # do OK do mesmo ciclo (ordenacao) segue novo; erro muito no
        # futuro nao sustenta estado nem perdoa idade.
        erro_novo = (type(it.get('ultimo_erro')) in (int, float)
                     and it['ultimo_erro'] > it['ultimo_ok']
                     and -60.0 <= t - it['ultimo_erro']
                     <= LIMIAR_S.get(f, 10800.0))
        # bug 14: 'limitado' recente zera o estourou por idade e vira
        # ATENCAO; quando envelhece, erro_novo cai e a idade volta a
        # sustentar FALHA (fail-closed).
        if erro_novo and str(it.get('erro') or '').startswith('limitado'):
            estourou = False
        atrasado = (not estourou and f in ATENCAO_S and idade > ATENCAO_S[f])
        if estourou or (erro_novo and f in FALHA_IMEDIATA):
            est = 'FALHA'
        else:
            est = 'ATENCAO' if (erro_novo or atrasado) else 'OK'
        erro_out = it.get('erro') if erro_novo else ('atrasado' if atrasado else None)
        if (f == 'coletor' and est == 'OK' and not mercado_aberto
                and it.get('estado_coletor') in ('CALENDAR_WAIT', 'PARADO')):
            erro_out = 'mercado_fechado'
        out[f] = {'estado': est, 'idade_s': round(idade, 1), 'erro': erro_out}
        if type(it.get('flags')) is dict:
            out[f]['flags'] = it['flags']
    return out


def ultimo_ok_de(work_root, fontes):
    """{fonte: epoch do ultimo OK ou None} para as fontes pedidas. So
    leitura do documento de saude; falha/ausencia = None (nunca inventa).
    Telemetria para o relay (Quadro 30/11 linha 25: publicar
    timestamp/estado por fonte)."""
    out = {}
    try:
        doc = _le(work_root)
    except Exception:
        doc = {}
    for f in fontes:
        ts = None
        try:
            it = doc.get(f) if type(doc) is dict else None
            v = it.get('ultimo_ok') if type(it) is dict else None
            if type(v) in (int, float) and not isinstance(v, bool) and v > 0:
                ts = int(v)
        except Exception:
            ts = None
        out[f] = ts
    return out


ACESSO_LIMIAR_S = 900.0   # watchdog sem escrever ha 15 min = FALHA
ACESSO_MAX_BYTES = 4096


ACESSO_SCHEMAS = (1, 2, 3)
_VIA_POR_SCHEMA = {1: ('direct', 'derp'), 2: ('direct', 'derp', 'unreachable'),
                   3: ('direct', 'derp', 'unreachable')}


def avalia_acesso_host(caminho, *, agora=None):
    """Fonte 'acesso_host' (UNICO leitor; o de schema 1 saiu, o dono
    registro). Aceita schema 1, 2 e 3. O watchdog instalado escreve schema 2 (via pode ser
    'unreachable'); o novo escreve schema 3. Schema desconhecido, via fora da
    lista do schema, tipos errados = FALHA formato_invalido. Mesmos limites de
    leitura; nunca levanta, nunca rede."""
    t = time.time() if agora is None else float(agora)
    base = {'estado': 'FALHA', 'idade_s': None, 'erro': 'sem_registro',
            'via': None, 'quedas': None, 'ultima_queda_ts': None}
    try:
        with open(caminho, 'rb') as fh:
            raw = fh.read(ACESSO_MAX_BYTES + 1)
        if len(raw) > ACESSO_MAX_BYTES:
            return dict(base, erro='arquivo_grande')
        d = json.loads(raw.decode('utf-8'))
    except Exception:
        return base
    num = (int, float)
    sch = d.get('schema') if type(d) is dict else None
    if (type(sch) is not int or sch not in ACESSO_SCHEMAS
            or type(d.get('ts')) not in num or not math.isfinite(d['ts'])
            or d.get('via') not in _VIA_POR_SCHEMA[sch]
            or type(d.get('ok')) is not bool
            or type(d.get('quedas')) is not int or d['quedas'] < 0):
        return dict(base, erro='formato_invalido')
    ult = d.get('ultima_queda_ts')
    if ult is not None and (type(ult) not in num or isinstance(ult, bool)
                            or not math.isfinite(ult)):
        return dict(base, erro='formato_invalido')
    idade = t - d['ts']
    if idade > ACESSO_LIMIAR_S:
        estado, erro = 'FALHA', 'watchdog_parado'
    elif not d['ok']:
        estado, erro = 'ATENCAO', 'sem_acesso'
    else:
        estado, erro = 'OK', None
    return {'estado': estado, 'idade_s': round(idade, 1), 'erro': erro,
            'via': d['via'], 'quedas': d['quedas'], 'ultima_queda_ts': ult}


# bug 14: 'calendario' agregado nao tem escritor (substituido por
# calendario_ecb/fomc/bea): fora do painel, nao vira SEM_REGISTRO eterno.
FONTES_PAINEL = ('feed', 'payout', 'dxy', 'llm', 'news',
                 'vix', 'sp500', 'nasdaq100', 'dax', 'nikkei225', 'dxy_diario',
                 'fxnewsbias', 'gdelt_doc',
                 'calendario_ecb', 'calendario_fomc', 'calendario_bea',
                 'gdelt_events', 'gdelt_gkg', 'cot', 'backup', 'backup_restauracao', 'ack_espelho', 'coletor',
                 'trading_times', 'news_servico')


VALIDADE_VEREDITO_TT_S = 5400.0


# Flags ODT_* cujo VALOR pode ser logado (0/1 e afins, nao sensiveis). As demais
# ODT_* aparecem so pelo nome ("definida"): nunca valor de caminho/segredo.
FLAGS_ODT_LOGAVEIS = (
    'ODT_TRADING_TIMES_CHECK',   # task de noticias
    'ODT_ANTI_OVERFIT',          # task do motor
    'ODT_APRENDIZADO_NUMERICO',  # perfil fixo do launcher
    'ODT_BACKUP_LOGS', 'ODT_RELAY_ENABLED', 'ODT_FXNEWSBIAS_ENABLED')


def odt_efetivas(env=None):
    """ODT_* efetivas do processo (boot seco): nome -> valor so se a flag esta em
    FLAGS_ODT_LOGAVEIS (e curta), senao 'definida'. As 3 primeiras logaveis ficam
    sempre listadas ('ausente') para nao ficarem esquecidas OFF."""
    import os
    env = os.environ if env is None else env
    out = {}
    for k in sorted(env):
        if type(k) is str and k.startswith('ODT_'):
            out[k] = (str(env[k])[:16] if k in FLAGS_ODT_LOGAVEIS else 'definida')
    for k in FLAGS_ODT_LOGAVEIS[:3]:
        out.setdefault(k, 'ausente')
    return out


def _tt_diz_fechado(work_root, t):
    """True se o ultimo veredito do trading_times (fonte 'trading_times') diz FECHADO
    com a tabela aberta e e recente (< 1,5 h). So esse sentido (o seguro) muda algo."""
    try:
        it = _le(work_root).get('trading_times')
        return (type(it) is dict and it.get('veredito') == 'tt_fechado'
                and type(it.get('veredito_em')) in (int, float)
                and 0 <= t - it['veredito_em'] < VALIDADE_VEREDITO_TT_S)
    except Exception:
        return False


def mercado_aberto_agora(agora=None, work_root=None):
    """Painel 24/7 (o dono): com o runner parado no fim de semana as
    fontes AO_VIVO nao podem aparecer como FALHA falsa. Usa a MESMA janela
    do motor (forex_pair_ranking.janela_bloqueada, trading_times GMT). Qualquer
    erro = True (mercado aberto): nunca esconde uma queda por duvida."""
    try:
        from engine.data.forex_pair_ranking import janela_bloqueada
        t = time.time() if agora is None else float(agora)
        if work_root is not None and _tt_diz_fechado(work_root, t):
            return False
        return not janela_bloqueada(t, tm_gmt=time.gmtime(t))
    except Exception:
        return True


HEARTBEAT_INTERVALO_S_LEITOR = 30.0  # igual a HEARTBEAT_INTERVALO_S do servico
STATUS_NOTICIAS_LIMIAR_S = 900.0   # status.json do servico de noticias parado > 15 min


def avalia_status_noticias(work_root, *, agora=None):
    """Alerta de /saude (so informa, nunca decide): o heartbeat do servico de
    noticias (news_service_heartbeat.json, escrito a cada 30 s, inclusive
    dormindo entre rodadas de 45 min) mais velho que 15 min = servico
    parado. active=false do status.json entre rodadas NAO alerta.
    Heartbeat ausente = None (servico antigo ou nao configurado)."""
    try:
        import json
        arq = (Path(work_root) / _SERVICO_NOTICIAS / 'news'
               / 'news_service_heartbeat.json')
        if not arq.is_file():
            return None
        doc = json.loads(arq.read_text(encoding='utf-8'))
        hb = doc.get('heartbeat_at')
        if type(hb) not in (int, float):
            return {'estado': 'FALHA', 'idade_s': None,
                    'erro': 'heartbeat_invalido'}
        t = time.time() if agora is None else float(agora)
        idade = t - hb
        # Parada limpa gravada pelo servico (state=parado, service_active
        # false): informa, nao e falha, e nunca vira service_active efetivo.
        if doc.get('state') == 'parado' and doc.get('service_active') is False:
            return {'estado': 'PARADO', 'idade_s': round(idade, 1),
                    'erro': None, 'state': 'parado',
                    'next_round_at': None, 'stale': False,
                    'service_active_efetivo': False,
                    'stop_reason': doc.get('stop_reason')}
        estado = 'FALHA' if idade > STATUS_NOTICIAS_LIMIAR_S else 'OK'
        # Aditivo: durante 'dormindo' o servico escreve a cada 30 s; mais de
        # 2x esse intervalo sem batida = stale, mesmo sem arquivo-stop.
        # Em 'coletando' so ha batida no inicio da rodada: vale so o limiar
        # de 15 min.
        limite_stale = (2 * HEARTBEAT_INTERVALO_S_LEITOR
                        if doc.get('state') == 'dormindo'
                        else STATUS_NOTICIAS_LIMIAR_S)
        stale = idade > limite_stale
        return {'estado': estado, 'idade_s': round(idade, 1),
                'erro': 'servico_parado' if estado == 'FALHA' else None,
                'state': doc.get('state'),
                'next_round_at': doc.get('next_round_at'),
                'stale': stale,
                'service_active_efetivo': bool(doc.get('service_active')) and not stale}
    except Exception:
        return {'estado': 'FALHA', 'idade_s': None,
                'erro': 'heartbeat_ilegivel'}


def painel_saude(work_root, acesso_json=None, *, agora=None, mercado_aberto=True):
    """Resumo unico para o painel de saude (etapa 2): fontes de dados, fonte
    'acesso_host' (watchdog de rede, JSON do Driver), contador de retries
    de escrita (durable_json) e a lista de alertas. So leitura; nunca levanta."""
    try:
        fontes = avalia(work_root, FONTES_PAINEL, agora=agora,
                        mercado_aberto=mercado_aberto)
    except Exception:
        fontes = {}
    if acesso_json:
        acesso = avalia_acesso_host(acesso_json, agora=agora)
    else:
        acesso = {'estado': 'SEM_REGISTRO', 'idade_s': None, 'erro': 'nao_configurado',
                  'via': None, 'quedas': None, 'ultima_queda_ts': None}
    try:
        from engine.ops.durable_json import retry_stats
        escrita = retry_stats()
    except Exception:
        escrita = {}
    try:
        from engine.ops.filelock import lock_wait_stats
        espera_lock = lock_wait_stats()
    except Exception:
        espera_lock = {}
    textos = alertas(fontes)
    if acesso['estado'] in ('FALHA', 'ATENCAO'):
        textos.append('acesso_host %s (%s)' % (acesso['estado'], acesso.get('erro')))
    try:
        from engine.agents.medidor_cota import avalia_estado_arquivo
        med = avalia_estado_arquivo(_pasta(work_root) / 'medidor_cota.json')
    except Exception:
        med = None
    if med and med['estado'] == 'ATENCAO':
        textos.append('medidor_cota ATENCAO (%s)' % med.get('erro'))
    if escrita.get('esgotados'):
        textos.append('escrita_travada: %d retries esgotados' % escrita['esgotados'])
    if espera_lock.get('acima_15s'):
        textos.append('lock_lento: %d esperas acima de 15 s' % espera_lock['acima_15s'])
    fb = fallbacks(work_root)
    t_ref = time.time() if agora is None else float(agora)
    for comp in sorted(fb):
        ult = fb[comp].get('ultimo_em')
        if type(ult) in (int, float) and 0 <= t_ref - ult < 3600:
            textos.append('fallback %s: %d (ultimo %s)' % (
                comp, fb[comp]['n'], fb[comp]['classe']))
    st_news = avalia_status_noticias(work_root, agora=agora)
    if st_news and st_news['estado'] == 'FALHA':
        textos.append('news_status FALHA (heartbeat do servico de noticias parado ha %s s)'
                      % st_news['idade_s'])
    agentes = avalia_agentes(work_root, agora=agora)
    for f in sorted(agentes):
        if agentes[f]['estado'] == 'ATENCAO':
            textos.append('%s ATENCAO (%s)' % (f, agentes[f].get('erro')))
    res = {'fontes': fontes, 'acesso_host': acesso,
           'escrita_retry': escrita, 'espera_lock': espera_lock, 'alertas': textos}
    if st_news:
        res['news_status'] = st_news
    if agentes:
        res['agentes'] = agentes
    if fb:
        res['fallbacks'] = fb
    if med:
        res['medidor_cota'] = med
    try:
        from engine.data import saude_linhas_fontes as _lf
        if _lf.ligada():
            res['linhas_fontes'] = _lf.linhas_fontes(work_root, agora=agora)
    except Exception:
        res['linhas_fontes'] = {'erro': {'estado': 'FALHA', 'texto': 'linhas_ilegiveis'}}
    return res


PREFIXO_AGENTE = 'agente_'


def registra_agentes_llm(work_root, rotas, *, agora=None):
    """Saude por agente LLM: UMA marca por tentativa (rota), em ordem
    cronologica, sem agregar por lote. Cada tentativa atualiza o
    timestamp de ok OU o de falha do agente (motivo curto: status HTTP
    ou classe do erro), e a avaliacao compara os dois: falha depois do
    ultimo ok = ATENCAO; ok depois da falha (fallback que salvou) = OK.
    So MEMORIA (marca, O(1), sem disco nem lock); a gravacao e da
    descarrega() periodica, que escreve todas as fontes de uma vez, fora
    do ciclo. Com agora fixo, cada tentativa soma 1 microssegundo para
    manter a ordem. So nomes e codigos. work_root so por compatibilidade.
    Nunca levanta."""
    try:
        n = 0
        for i, e in enumerate(rotas or ()):
            nome = e.get('agent')
            if not isinstance(nome, str) or not nome:
                continue
            t = None if agora is None else float(agora) + i * 1e-6
            if e.get('outcome') == 'ok':
                marca(PREFIXO_AGENTE + nome, True, agora=t)
            else:
                st = e.get('status')
                marca(PREFIXO_AGENTE + nome, False,
                      'http_%s' % st if type(st) is int
                      else str(e.get('error') or 'falha')[:40], agora=t)
            n += 1
        return n
    except Exception:
        return 0


def avalia_agentes(work_root, *, agora=None):
    """{agente_<nome>: estado} para os agentes ja registrados. ATENCAO
    quando a ultima tentativa falhou depois do ultimo ok; sem limiar de
    idade (agente parado nao e falha: o gate de ciclo decide). Vazio se
    nenhum agente foi registrado."""
    t = time.time() if agora is None else float(agora)
    out = {}
    try:
        doc = _le(work_root)
    except Exception:
        return out
    for f in sorted(doc):
        it = doc[f]
        if not (f.startswith(PREFIXO_AGENTE) and type(it) is dict):
            continue
        ok_t = it.get('ultimo_ok')
        er_t = it.get('ultimo_erro')
        erro_novo = (type(er_t) in (int, float)
                     and (type(ok_t) not in (int, float) or er_t > ok_t))
        ref = ok_t if type(ok_t) in (int, float) else er_t
        out[f] = {'estado': 'ATENCAO' if erro_novo else 'OK',
                  'idade_s': (round(t - ref, 1)
                              if type(ref) in (int, float) else None),
                  'erro': it.get('erro') if erro_novo else None}
    return out


def alertas(avaliacao):
    """Lista de textos de alerta (FALHA/ATENCAO) em ordem estavel."""
    out = []
    for f in sorted(avaliacao):
        a = avaliacao[f]
        if a['estado'] in ('FALHA', 'ATENCAO'):
            out.append('fonte %s %s (idade %s s%s)' % (
                f, a['estado'], a['idade_s'],
                ', ' + a['erro'] if a.get('erro') else ''))
    return out
