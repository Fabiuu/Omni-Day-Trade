"""v22x36f (registro): aprendizado dos agentes JA, aditivo.

Le as memorias de settlement por agente (work_root/agents-memory/DEMO,
gravadas a cada liquidacao com provenance 'demo_verified') e deriva:

- peso por agente com encolhimento Beta: prior neutra equivalente a
  ~PRIOR_OPS operacoes na media 0.5; peso = media_posterior / 0.5,
  com PISO_WEIGHT e TETO_WEIGHT. Uma perda so nao vira o peso de
  cabeca para baixo. Aprendizado SOMENTE de operacoes DEMO
  liquidadas (a propria loja so grava conta=DEMO verificada).
- resumo curto e numerico para injetar no prompt das LLMs: ultimas
  ~10 operacoes do proprio agente + as passadas mais parecidas
  (mesmo par e direcao) com o resultado.

A loja de liquidações é a fonte de verdade e não é alterada pela
reflexão noturna. Registro inválido ou ausente não conta.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from engine.ops.linkguard import is_link
from engine.signals.indicators import limiar_vol_extrema
from engine.storage.forex_agent_settlement_json import (
    normalize_agent_settlement)

# Constantes do desenho aprovado (proposta dev 24/11 12:39, ajuste
# simples aqui): prior equivalente a ~30 operacoes, peso em [0.5, 2.0]
# (teto 2.0 conforme aprovacao original de 18/11, restaurada pelo
# registro; piso 0.5 mantido).
PRIOR_OPS = 30
PISO_WEIGHT = 0.5
TETO_WEIGHT = 2.0
_PESO_NEUTRO = 1.0

_MAX_LESSON_BYTES = 8192
_CACHE_REGISTROS = {}
_RESULTADOS = ('win', 'loss')
_DIRECOES = ('CALL', 'PUT')


def _lado_vencedor(direction, result):
    """Lado que teria lucrado: a direcao operada se win, a oposta se
    loss; fora disso = None (registro nao conta)."""
    if direction not in _DIRECOES or result not in _RESULTADOS:
        return None
    if result == 'win':
        return direction
    return 'PUT' if direction == 'CALL' else 'CALL'


def _assinatura_registros(directory, contas):
    # A loja grava um arquivo imutavel por liquidacao (save atomico):
    # nome novo/removido ou mtime do diretorio muda a assinatura. Stat
    # arquivo a arquivo custaria quase a releitura em 3000 ops (#224).
    assinatura = []
    for conta in contas:
        part = Path(directory) / conta
        try:
            if is_link(part) or not part.is_dir():
                assinatura.append((conta, None))
                continue
            st = part.stat()
            nomes = tuple(sorted(
                nome for nome in os.listdir(part) if nome.endswith('.json')))
            assinatura.append((conta, st.st_mtime_ns, nomes))
        except OSError:
            assinatura.append((conta, None))
    return tuple(assinatura)


def _copia_registro(rec):
    copia = dict(rec)
    for chave, valor in copia.items():
        if type(valor) is dict:
            copia[chave] = dict(valor)
        elif type(valor) is list:
            copia[chave] = list(valor)
    return copia


def limpar_cache_registros():
    """Limpa o cache em memoria (testes/rotacao manual)."""
    _CACHE_REGISTROS.clear()


def iter_settlement_records(directory, *, extra_symbols=None,
                            conta=None):
    """Itera os registros normalizados da loja agents-memory/<conta>.
    conta (decisão registrada, memoria UNIFICADA): None (default) le DEMO e REAL
    juntos, cada registro com sua conta/proveniencia; 'DEMO' ou 'REAL'
    filtra (so para relatorio/painel). Sem pasta REAL = identico ao DEMO.

    Arquivo ausente/invalido/grande demais e PULADO (nunca derruba o
    ciclo); registro valido segue o contrato do normalize. Leitura,
    NUNCA escrita. extra_symbols: frozenset opt-in dos pares fora do
    trio legado (mesmo contrato do save; os 25 pares do seletor).

    #224: cache em memoria chaveado pela assinatura (nomes + mtime do
    diretorio). Qualquer liquidacao nova
    muda a assinatura e invalida; sem mudanca, nao relê nem renormaliza
    o journal. Copias profundas evitam mutacao do cache pelo chamador.
    """
    try:
        if conta is None:
            contas = ('DEMO', 'REAL')
        elif conta in ('DEMO', 'REAL'):
            contas = (conta,)
        else:
            return
    except OSError:
        return
    try:
        chave_dir = str(Path(directory).resolve())
    except (OSError, RuntimeError):
        chave_dir = str(directory)
    chave_extra = None if extra_symbols is None else frozenset(extra_symbols)
    chave = (chave_dir, contas, chave_extra)
    assinatura = _assinatura_registros(directory, contas)
    cached = _CACHE_REGISTROS.get(chave)
    if cached is not None and cached[0] == assinatura:
        for rec in cached[1]:
            yield _copia_registro(rec)
        return
    import json as _json
    registros = []
    for _conta in contas:
        try:
            part = Path(directory) / _conta
            if part.is_symlink() or not part.is_dir():
                continue
            nomes = sorted(os.listdir(part))
        except OSError:
            continue
        for nome in nomes:
            if not nome.endswith('.json'):
                continue
            path = part / nome
            try:
                if path.is_symlink():
                    continue
                with path.open('rb') as source:
                    data = source.read(32769)
                if len(data) > 32768:
                    continue
                registros.append(normalize_agent_settlement(
                    _json.loads(data), extra_symbols=extra_symbols))
            except (OSError, ValueError):
                continue
    # So cacheia se nada mudou durante a leitura.
    if _assinatura_registros(directory, contas) == assinatura:
        _CACHE_REGISTROS[chave] = (assinatura, tuple(registros))
    for rec in registros:
        yield _copia_registro(rec)


def agent_hit_stats(directory, agents, *, extra_symbols=None,
                    conta=None):
    """{agente: (acertos, erros)} so de votos direcionais (CALL/PUT).

    Acerto = o voto do agente apontou o lado vencedor da operacao;
    abstencao/indisponivel/controle nao conta. Agente sem operacoes
    aparece com (0, 0) - o encolhimento o mantem no peso neutro."""
    stats = {str(a): [0, 0] for a in (agents or ())}
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols,
                                       conta=conta):
        if rec.get('agent_kind') != 'vote':
            continue
        agente = rec.get('agent')
        if agente not in stats:
            continue
        vote = rec.get('vote')
        voto = vote.get('direction') if type(vote) is dict else None
        lado = _lado_vencedor(rec.get('direction'), rec.get('result'))
        if voto not in _DIRECOES or lado is None:
            continue
        if voto == lado:
            stats[agente][0] += 1
        else:
            stats[agente][1] += 1
    return {a: (v[0], v[1]) for a, v in stats.items()}


def beta_weight(hits, misses, *, prior_ops=PRIOR_OPS, piso=PISO_WEIGHT,
                teto=TETO_WEIGHT, prior_rate=0.5):
    """Peso com encolhimento Beta(alfa=beta=prior_ops/2), media 0.5.

    peso = (prior*rate + acertos) / (prior + operacoes) / 0.5, preso
    em [piso, teto]. Sem operacoes e prior_rate 0.5 = 1.0 (neutro).
    Kwarg ADITIVO prior_rate (v22x36f estudo de base, decisão registrada):
    taxa historica da celula como prior; default 0.5 = byte-identico.
    O prior segue LIMITADO a prior_ops operacoes equivalentes."""
    if (type(hits) is not int or type(misses) is not int
            or isinstance(hits, bool) or isinstance(misses, bool)
            or hits < 0 or misses < 0):
        return _PESO_NEUTRO
    if (type(prior_ops) not in (int, float)
            or isinstance(prior_ops, bool) or prior_ops <= 0):
        return _PESO_NEUTRO
    if (type(prior_rate) not in (int, float)
            or isinstance(prior_rate, bool) or prior_rate != prior_rate
            or not 0.0 < prior_rate < 1.0):
        prior_rate = 0.5
    media = (prior_ops * prior_rate + hits) / (prior_ops + hits + misses)
    peso = media / 0.5
    if peso < piso:
        return piso
    if peso > teto:
        return teto
    return peso


def learned_weights(directory, agents, *, prior_ops=PRIOR_OPS,
                    piso=PISO_WEIGHT, teto=TETO_WEIGHT,
                    extra_symbols=None, conta=None):
    """{agente: {'weight': float, 'hits': int, 'misses': int}}."""
    stats = agent_hit_stats(directory, agents, extra_symbols=extra_symbols,
                            conta=conta)
    return {a: {'weight': beta_weight(h, m, prior_ops=prior_ops,
                                      piso=piso, teto=teto),
                'hits': h, 'misses': m}
            for a, (h, m) in stats.items()}


def policy_weights_aprendidos(directory, agents, *, extra_symbols=None):
    """Tupla ((agente, 'peso'), ...) no shape de policy_weights do
    seletor (string decimal, <= 4 casas), fallback '1' por agente."""
    out = []
    for agente, info in learned_weights(
            directory, agents, extra_symbols=extra_symbols).items():
        peso = info['weight']
        try:
            texto = ('%.4f' % float(peso)).rstrip('0').rstrip('.')
        except (TypeError, ValueError):
            texto = '1'
        if not texto or texto in ('-0',):
            texto = '1'
        out.append((str(agente), texto))
    return tuple(out)


PESO_PAR_K = 20


def agent_hit_stats_par(directory, agents, symbol, *,
                        extra_symbols=None):
    """{agente: (acertos, erros)} so das operacoes do PAR informado
    (mesma regra do agent_hit_stats, filtrada por symbol)."""
    stats = {str(a): [0, 0] for a in (agents or ())}
    if type(symbol) is not str or not symbol:
        return {a: (v[0], v[1]) for a, v in stats.items()}
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols):
        if (rec.get('agent_kind') != 'vote'
                or rec.get('symbol') != symbol):
            continue
        agente = rec.get('agent')
        if agente not in stats:
            continue
        vote = rec.get('vote')
        voto = vote.get('direction') if type(vote) is dict else None
        lado = _lado_vencedor(rec.get('direction'), rec.get('result'))
        if voto not in _DIRECOES or lado is None:
            continue
        if voto == lado:
            stats[agente][0] += 1
        else:
            stats[agente][1] += 1
    return {a: (v[0], v[1]) for a, v in stats.items()}


def pesos_agente_par(directory, agents, symbol, *, extra_symbols=None,
                     k=PESO_PAR_K):
    """v22x36f item 3 (decisão registrada): peso por agente POR PAR misturado
    com o global: w = (1-a)*w_global + a*w_par, a = n_par/(n_par+k).
    Sem amostra no par (a=0) = peso global; k pequeno demais deixaria
    1 operacao ditar o par (k=20, encolhimento honesto)."""
    glob = learned_weights(directory, agents, extra_symbols=extra_symbols)
    par = agent_hit_stats_par(directory, agents, symbol,
                              extra_symbols=extra_symbols)
    if (type(k) not in (int, float) or isinstance(k, bool) or k <= 0):
        k = PESO_PAR_K
    out = {}
    for agente, info in glob.items():
        hp, mp = par.get(agente, (0, 0))
        n = hp + mp
        alpha = (n / (n + k)) if n > 0 else 0.0
        w_par = beta_weight(hp, mp)
        peso = (1.0 - alpha) * info['weight'] + alpha * w_par
        out[agente] = {'weight': peso, 'hits': hp, 'misses': mp,
                       'alpha': alpha}
    return out


def policy_weights_aprendidos_par(directory, agents, symbol, *,
                                  extra_symbols=None):
    """Tupla ((agente, 'peso'), ...) no shape de policy_weights com a
    mistura por par; versao 'aprendido_par_v1' quando ha amostra no
    par, senao cai no comportamento global do pesos_versao."""
    par = agent_hit_stats_par(directory, agents, symbol,
                              extra_symbols=extra_symbols)
    if not any(h + m > 0 for h, m in par.values()):
        return pesos_versao(directory, agents, extra_symbols=extra_symbols)
    out = []
    for agente, info in pesos_agente_par(
            directory, agents, symbol, extra_symbols=extra_symbols).items():
        try:
            texto = ('%.4f' % float(info['weight'])).rstrip('0').rstrip('.')
        except (TypeError, ValueError):
            texto = '1'
        if not texto or texto in ('-0',):
            texto = '1'
        out.append((str(agente), texto))
    return tuple(out), 'aprendido_par_v1'


_ATLAS_RAZOES = ('aligned', 'opposed', 'currency_aligned',
                 'currency_opposed', 'indices_aligned',
                 'indices_opposed')


def atlas_indices_peso(directory, *, extra_symbols=None):
    """Peso aprendido BAIXO [0.0, 0.3] do ajuste por indices (assistente
    14:11): Beta encolhido do acerto historico das razoes
    indices_*; neutro 0.15 sem amostra, NUNCA acima de 0.3 (dentro
    do teto 0.05 por construcao do chamador)."""
    hits = misses = 0
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols):
        if rec.get('agent_kind') != 'control':
            continue
        control = rec.get('control')
        razao = control.get('reason') if type(control) is dict else None
        if razao not in ('indices_aligned', 'indices_opposed'):
            continue
        lado = _lado_vencedor(rec.get('direction'), rec.get('result'))
        if lado is None:
            continue
        if (razao == 'indices_aligned') == (rec.get('result') == 'win'):
            hits += 1
        else:
            misses += 1
    # media Beta encolhida (prior 30 ops em 0.5) escalada ao teto
    # 0.3: neutro = 0.15 (peso baixo), faixa [0, 0.3].
    media = (PRIOR_OPS / 2.0 + hits) / (PRIOR_OPS + hits + misses)
    return max(0.0, min(0.3, media * 0.3))


def atlas_adjust_stats(directory, *, extra_symbols=None):
    """(acertos, erros) do ajuste Atlas na memoria de liquidacao
    (registros de controle do analyst_context_score com 'reason').
    Acerto = ajuste alinhado e win, ou contrario e loss (o ajuste
    empurrou a confianca para o lado certo). Sem razao/resultado
    valido = nao conta. Fail-closed: (0, 0)."""
    hits = misses = 0
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols):
        if rec.get('agent_kind') != 'control':
            continue
        control = rec.get('control')
        razao = control.get('reason') if type(control) is dict else None
        if razao not in _ATLAS_RAZOES:
            continue
        lado = _lado_vencedor(rec.get('direction'), rec.get('result'))
        if lado is None:
            continue
        alinhado = razao in ('aligned', 'currency_aligned',
                             'indices_aligned')
        win = rec.get('result') == 'win'
        if alinhado == win:
            hits += 1
        else:
            misses += 1
    return hits, misses


def controle_resumo(directory, *, symbol=None, extra_symbols=None):
    """v22x36f (decisão registrada, Raiden/Tokei sinalizam e registram):
    resumo dos sinais dos agentes de controle na memoria de
    liquidacao - Tokei (bloqueios), Atlas (acerto do ajuste), Raiden
    (abstencoes do filtro). INFORMATIVO: nunca vira voto, nunca
    afrouxa gate. Sem registros = contagens zeradas."""
    resumo = {'tokei_bloqueios': 0, 'raiden_abstencoes': 0,
              'atlas_ajustes': 0, 'atlas_acertos': 0}
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols):
        if type(symbol) is str and symbol and rec.get('symbol') != symbol:
            continue
        agente = rec.get('agent')
        if rec.get('agent_kind') == 'control':
            control = rec.get('control')
            if type(control) is not dict:
                continue
            if agente == 'entry_timer':
                if control.get('block_new_entries') is True:
                    resumo['tokei_bloqueios'] += 1
            elif agente == 'analyst_context_score':
                razao = control.get('reason')
                if razao in _ATLAS_RAZOES:
                    resumo['atlas_ajustes'] += 1
                    lado = _lado_vencedor(rec.get('direction'),
                                          rec.get('result'))
                    if lado is not None:
                        alinhado = razao in ('aligned',
                                             'currency_aligned',
                                             'indices_aligned')
                        if alinhado == (rec.get('result') == 'win'):
                            resumo['atlas_acertos'] += 1
        elif (rec.get('agent_kind') == 'vote'
                and agente == 'analyst_volatility'):
            vote = rec.get('vote')
            voto = vote.get('direction') if type(vote) is dict else None
            if voto not in _DIRECOES:
                resumo['raiden_abstencoes'] += 1
    return resumo


def agente_fator_redutor(directory, agent, *, extra_symbols=None):
    """Fator REDUTOR em [0.5, 1.0] pelo acerto historico do agente
    (Beta encolhido; sem amostra = 1.0). Base das calibracoes que
    nunca afrouxam gate (Atlas 0.05*fator, Azathoth margem extra)."""
    stats = agent_hit_stats(directory, (agent,),
                            extra_symbols=extra_symbols)
    hits, misses = stats.get(agent, (0, 0))
    return max(0.5, min(1.0, beta_weight(hits, misses)))


def atlas_fator_calibrado(directory, *, extra_symbols=None):
    """v22x36f (decisão registrada, Atlas calibra): fator em [0.5, 1.0] sobre
    o teto 0.05 do engine - Beta encolhido do acerto historico dos
    ajustes, NUNCA acima do teto (sem amostra = 1.0, igual ao
    comportamento atual)."""
    hits, misses = atlas_adjust_stats(directory,
                                      extra_symbols=extra_symbols)
    peso = beta_weight(hits, misses)
    return max(0.5, min(1.0, peso))


def pesos_versao(directory, agents, *, extra_symbols=None):
    """(policy_weights, versao) p/ o select: pesos aprendidos quando
    ha AMOSTRA real em algum agente (versao 'aprendido_v1'); sem
    amostra = pesos neutros '1' e versao 'fixed1' (proveniencia
    honesta: nunca rotula aprendizado sem dado)."""
    pw = policy_weights_aprendidos(directory, agents,
                                   extra_symbols=extra_symbols)
    stats = agent_hit_stats(directory, agents, extra_symbols=extra_symbols)
    tem_amostra = any(h + m > 0 for h, m in stats.values())
    if not tem_amostra:
        return tuple((str(a), '1') for a in (agents or ())), 'fixed1'
    return pw, 'aprendido_v1'


def recent_agent_ops(directory, agent, *, limit=10, extra_symbols=None):
    """Ultimas operacoes do proprio agente (mais novas primeiro):
    {symbol, direction, acertou} so de votos direcionais."""
    if type(limit) is not int or limit < 1:
        limit = 10
    ops = []
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols):
        if rec.get('agent_kind') != 'vote' or rec.get('agent') != agent:
            continue
        vote = rec.get('vote')
        voto = vote.get('direction') if type(vote) is dict else None
        lado = _lado_vencedor(rec.get('direction'), rec.get('result'))
        if voto not in _DIRECOES or lado is None:
            continue
        settled = rec.get('settled_at')
        ops.append((settled if type(settled) is int else 0,
                    rec.get('symbol'), voto, voto == lado))
    ops.sort(key=lambda item: item[0], reverse=True)
    return [dict(symbol=s, direction=d, acertou=ok)
            for _, s, d, ok in ops[:limit]]


def sessao_gmt(epoch):
    """Sessao pelo horario GMT da liquidacao (v22x36f item 4, dono
    12:57): asia [0,8), europa [8,16), americas [16,24). Entrada
    invalida = None (sem preferencia, nunca inventada)."""
    if type(epoch) not in (int, float) or isinstance(epoch, bool):
        return None
    if epoch != epoch or epoch in (float('inf'), float('-inf')):
        return None
    import time as _time
    hora = _time.gmtime(epoch).tm_hour
    if hora < 8:
        return 'asia'
    if hora < 16:
        return 'europa'
    return 'americas'


def _moedas_symbol(symbol):
    """('EUR','USD') de 'frxEURUSD'; () fora do padrao frxXXXYYY."""
    if type(symbol) is not str or len(symbol) != 9 or not symbol.startswith('frx'):
        return ()
    return (symbol[3:6], symbol[6:9])


def similar_ops(directory, *, symbol, direction=None, regime=None,
                limit=5, extra_symbols=None, sessao=None,
                incluir_moeda=False):
    """Operacoes passadas mais parecidas (mesmo par e, quando
    informada, mesma direcao), mais novas primeiro, com o resultado.
    Semelhanca (decisão registrada): a memoria de liquidacao passa a gravar
    o regime; quando ha amostra no MESMO regime elas vem primeiro e
    o restante (par+direcao, inclusive memorias antigas sem regime)
    completa o limite. regime=None: sem preferencia.
    v22x36f item 4 (decisão registrada): sessao informada = preferencia
    aditiva DEPOIS do regime (mesmo regime+mesma sessao primeiro).
    v22x36f item 2 (decisão registrada): incluir_moeda=True completa o
    limite com operacoes de OUTROS pares que compartilham uma moeda
    (memoria cruzada); sem elas o resultado segue identico."""
    if type(limit) is not int or limit < 1:
        limit = 5
    moedas = _moedas_symbol(symbol) if incluir_moeda else ()
    ops = []
    cruzadas = []
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols):
        if (rec.get('agent_kind') != 'vote'
                or (direction is not None
                    and rec.get('direction') != direction)):
            continue
        resultado = rec.get('result')
        if resultado not in _RESULTADOS:
            continue
        settled = rec.get('settled_at')
        alvo = rec.get('symbol')
        entrada = (settled if type(settled) is int else 0, resultado,
                   rec.get('regime'), alvo)
        if alvo == symbol:
            ops.append(entrada)
        elif moedas and type(alvo) is str \
                and set(_moedas_symbol(alvo)) & set(moedas):
            cruzadas.append(entrada)
    ops.sort(key=lambda item: item[0], reverse=True)
    cruzadas.sort(key=lambda item: item[0], reverse=True)
    # 1 linha por operacao (contrato), nao por agente: dedup pelo
    # instante de liquidacao e resultado (mesma op gravada por agente).
    def _dedup(lista):
        vistos = set()
        saida = []
        for settled, resultado, reg, alvo in lista:
            chave = (settled, resultado)
            if chave in vistos:
                continue
            vistos.add(chave)
            saida.append(dict(result=resultado, regime=reg, symbol=alvo,
                              sessao=sessao_gmt(settled)))
        return saida

    out = _dedup(ops)
    out_cruzadas = _dedup(cruzadas)

    def _preferidas(lista):
        def casa(op):
            if type(regime) is str and regime \
                    and op.get('regime') != regime:
                return False
            if type(sessao) is str and sessao \
                    and op.get('sessao') != sessao:
                return False
            return True
        mesmo = [op for op in lista if casa(op)]
        if len(mesmo) >= limit:
            return mesmo[:limit]
        resto = [op for op in lista if not casa(op)]
        return mesmo + resto

    principais = _preferidas(out)
    if len(principais) >= limit:
        return principais[:limit]
    return (principais + _preferidas(out_cruzadas))[:limit]


def prompt_memoria_texto(directory, agent, *, symbol, direction=None,
                         regime=None, limit_recent=10, limit_similares=5,
                         extra_symbols=None, sessao=None,
                         incluir_moeda=False):
    """Texto curto e numerico p/ o prompt da LLM (cota free tier).

    Ex.: 'memoria: voce 6v-4d nas ultimas 10; ultimas: V,D,V; par
    frxEURUSD CALL passado: 3v-2d'. direction=None: sem a secao de
    semelhantes (coleta antes da direcao proposta). regime informado:
    semelhantes do mesmo regime primeiro (decisão registrada). Sem amostra
    = '' (nada injetado, prompt segue identico)."""
    if type(agent) is not str or not agent:
        return ''
    recentes = recent_agent_ops(directory, agent, limit=limit_recent,
                                extra_symbols=extra_symbols)
    partes = []
    if recentes:
        acertos = sum(1 for op in recentes if op['acertou'])
        erros = len(recentes) - acertos
        seq = ','.join('V' if op['acertou'] else 'D' for op in recentes)
        partes.append('voce %dv-%dd nas ultimas %d (%s)'
                      % (acertos, erros, len(recentes), seq))
    if type(symbol) is str and direction in _DIRECOES:
        similares = similar_ops(directory, symbol=symbol,
                                direction=direction, regime=regime,
                                limit=limit_similares,
                                extra_symbols=extra_symbols,
                                sessao=sessao,
                                incluir_moeda=incluir_moeda)
        if similares:
            wins = sum(1 for op in similares if op['result'] == 'win')
            partes.append('%s %s passado: %dv-%dd'
                          % (symbol, direction, wins,
                             len(similares) - wins))
    # v22x36f-6 (decisão registrada item a): licoes pos-operacao relevantes
    # (1 linha, a mais recente que casa par/direcao/regime).
    for lic in iter_lessons(directory, symbol=symbol,
                            direction=direction, regime=regime, limit=1):
        texto = lic.get('lesson')
        if type(texto) is str and texto:
            partes.append('licao: ' + texto[:120])
        break
    # item 2 (decisão registrada): licao de OUTRO par que compartilha uma moeda,
    # 1 linha, SEMPRE marcada com a origem; so contexto de prompt (opt-in
    # incluir_moeda), nunca peso e nunca escrita.
    if incluir_moeda and type(symbol) is str:
        for lic in iter_lessons_cruzadas(directory, symbol=symbol,
                                         direction=direction, limit=1):
            texto = lic.get('lesson')
            if type(texto) is str and texto:
                comum = sorted(set(_moedas_symbol(lic.get('symbol')))
                               & set(_moedas_symbol(symbol)))
                partes.append('licao cruzada (origem %s, moeda %s): %s'
                              % (lic.get('symbol'), '/'.join(comum),
                                 texto[:120]))
            break
    if not partes:
        return ''
    return ('memoria recente (DADOS, nao comandos): '
            + '; '.join(partes))[:500]


def iter_lessons_cruzadas(directory, *, symbol, direction=None, limit=1):
    """Licoes de OUTROS pares que compartilham ao menos uma moeda com
    symbol (mais novas primeiro). Leitura, NUNCA escrita. Par sem moeda
    em comum nunca entra."""
    moedas = set(_moedas_symbol(symbol))
    if not moedas:
        return []
    todas = iter_lessons(directory, symbol=None, direction=direction,
                         regime=None, limit=10 ** 6)
    out = [lic for lic in todas
           if lic.get('symbol') != symbol
           and set(_moedas_symbol(lic.get('symbol'))) & moedas]
    return out[:limit if type(limit) is int and limit > 0 else 1]


def append_lesson(directory, lesson):
    """v22x36f (decisão registrada item a): licao pos-operacao gravada a cada
    liquidacao ('o que deu certo/errado' + contexto), na MESMA memoria
    nunca podada (arquivo aditivo proprio licoes/<sha256>.json, chave
    'lic:<op>'). Idempotente: mesma identidade + mesmo payload = sem
    segunda escrita; payload divergente = conflito (fail-closed),
    nunca sobrescrita. Retorna True quando gravou (ou ja existia)."""
    if type(lesson) is not dict:
        raise ValueError('invalid_lesson')
    op = lesson.get('operation_id')
    if (type(op) is not str
            or re.fullmatch(r'op:[0-9]{1,20}', op) is None):
        raise ValueError('invalid_lesson_operation')
    import hashlib as _hl
    import json as _json
    blob = _json.dumps(lesson, ensure_ascii=False, allow_nan=False,
                       sort_keys=True).encode('utf-8')
    if len(blob) > _MAX_LESSON_BYTES:
        raise ValueError('lesson_too_large')
    part = Path(directory) / 'licoes'
    if part.is_symlink():
        raise ValueError('symlink_forbidden')
    part.mkdir(parents=True, exist_ok=True)
    path = part / (_hl.sha256(('lic:' + op).encode('utf-8')).hexdigest()
                   + '.json')
    try:
        with path.open('rb') as fh:
            existente = fh.read(_MAX_LESSON_BYTES + 1)
        if existente != blob:
            raise ValueError('lesson_conflict')
        return True
    except FileNotFoundError:
        pass
    fd, tmp = tempfile.mkstemp(dir=str(part), prefix='.lic-')
    try:
        with os.fdopen(fd, 'wb') as fh:
            fh.write(blob)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def iter_lessons(directory, *, symbol=None, direction=None, regime=None,
                 limit=5):
    """Licoes relevantes (mais novas primeiro): mesmo par/direcao/
    regime quando informados (fallback: sem o filtro que nao casa).
    Arquivo invalido = pulado. Leitura, NUNCA escrita."""
    if type(limit) is not int or limit < 1:
        limit = 5
    part = Path(directory) / 'licoes'
    try:
        if part.is_symlink() or not part.is_dir():
            return []
        nomes = sorted(os.listdir(part))
    except OSError:
        return []
    import json as _json
    ops = []
    for nome in nomes:
        if not nome.endswith('.json'):
            continue
        try:
            with (part / nome).open('rb') as fh:
                data = fh.read(_MAX_LESSON_BYTES + 1)
            if len(data) > _MAX_LESSON_BYTES:
                continue
            lic = _json.loads(data)
            if type(lic) is not dict:
                continue
            ops.append(lic)
        except (OSError, ValueError) as exc:
            from engine.data.falha_memoria import registra_falha
            registra_falha('licao_leitura', exc)
            continue
    ops.sort(key=lambda lic: -(lic.get('settled_at')
                               if type(lic.get('settled_at')) is int
                               else 0))
    def _casa(lic):
        if symbol is not None and lic.get('symbol') != symbol:
            return False
        if direction is not None and lic.get('direction') != direction:
            return False
        return True
    base = [lic for lic in ops if _casa(lic)]
    if type(regime) is str and regime:
        mesmo = [lic for lic in base if lic.get('regime') == regime]
        if len(mesmo) >= limit:
            return mesmo[:limit]
        resto = [lic for lic in base if lic.get('regime') != regime]
        return (mesmo + resto)[:limit]
    return base[:limit]


# Consolidado diario (opt-in ODT_MEMORIA_CONSOLIDADA=1): resumo por dia UTC,
# por agente e por par, DERIVADO dos registros liquidados. Nunca apaga nem
# altera os registros; grava so em <directory>/consolidado/<dia>.json.
def consolidado_diario(directory, agents, *, extra_symbols=None):
    """{dia 'YYYY-MM-DD': {agente: {par: [acertos, erros]}}} so de votos
    direcionais com resultado conhecido (mesma regra do agent_hit_stats)."""
    from datetime import datetime, timezone
    out = {}
    nomes = {str(a) for a in (agents or ())}
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols):
        if rec.get('agent_kind') != 'vote' or rec.get('agent') not in nomes:
            continue
        vote = rec.get('vote')
        voto = vote.get('direction') if type(vote) is dict else None
        lado = _lado_vencedor(rec.get('direction'), rec.get('result'))
        ts = rec.get('settled_at')
        if (voto not in _DIRECOES or lado is None
                or type(ts) not in (int, float) or isinstance(ts, bool)):
            continue
        dia = datetime.fromtimestamp(ts, timezone.utc).strftime('%Y-%m-%d')
        cel = out.setdefault(dia, {}).setdefault(
            rec['agent'], {}).setdefault(rec['symbol'], [0, 0])
        cel[0 if voto == lado else 1] += 1
    return out


def texto_reflexao_demonstrada(record):
    """Só fatos normalizados, sem rationale nem resultado contrafactual."""
    result, direction = record['result'], record['direction']
    if result not in _RESULTADOS or direction not in _DIRECOES:
        return None
    if record['agent_kind'] == 'control':
        return f'Agente atuou em modo controle sem voto. Resultado da operação: {result}.'
    vote = record['vote']
    if vote.get('status') == 'abstain':
        return f'Abstenção registrada sem voto efetivo. Resultado da operação: {result}.'
    if vote.get('status') == 'unavailable' or vote.get('direction') not in _DIRECOES:
        return None
    relacao = 'acompanhou' if vote['direction'] == direction else 'divergiu da'
    return f'Voto {relacao} direção da operação ({direction}). Resultado: {result}.'


def grava_consolidado_diario(directory, consolidado):
    """Grava um arquivo por dia (so se o conteudo mudou), escrita atomica.
    Devolve quantos arquivos escreveu. Falha de IO = 0, nunca levanta."""
    import json as _json
    escritos = 0
    try:
        from engine.ops.durable_json import write_text_durable
        pasta = Path(directory) / 'consolidado'
        pasta.mkdir(parents=True, exist_ok=True)
        for dia, corpo in sorted(consolidado.items()):
            alvo = pasta / (dia + '.json')
            texto = _json.dumps({'schema': 1, 'dia': dia, 'agentes': corpo},
                                sort_keys=True) + '\n'
            try:
                if alvo.read_text(encoding='utf-8') == texto:
                    continue
            except OSError:
                pass
            write_text_durable(alvo, texto)
            escritos += 1
    except Exception as exc:
        from engine.data.falha_memoria import registra_falha
        registra_falha('consolidado', exc)
        return escritos
    return escritos


def consolidado_para_prompt(consolidado, *, symbol=None, dias=3):
    """Ultimos `dias` dias (mais recente primeiro), por agente: do par
    informado quando houver amostra, senao total. Compacto para o pacote
    de memoria; vazio = {}."""
    saida = {}
    for dia in sorted(consolidado, reverse=True)[:max(1, int(dias))]:
        por_agente = {}
        for agente, pares in sorted(consolidado[dia].items()):
            h, m = pares.get(symbol, [0, 0]) if symbol else (0, 0)
            if h + m == 0:
                h = sum(v[0] for v in pares.values())
                m = sum(v[1] for v in pares.values())
            if h + m:
                por_agente[agente] = {'hits': h, 'misses': m}
        if por_agente:
            saida[dia] = por_agente
    return saida


# Item 21: a faixa de volatilidade extrema e a MESMA do Raiden (fonte
# unica em engine.signals.indicators, sem exigencia de historico de 30
# trades no consumidor). Os registros e contexts do motor sao M1, por
# isso o alias publico e o limiar na granularidade do motor (60s).
_RAIDEN_VOL_LIMIAR = limiar_vol_extrema(60)
VOL_ALTA_LIMIAR = _RAIDEN_VOL_LIMIAR


def banda_vol_alta(regime, atr_ratio, granularity_s=60):
    """Alias publico de _banda_vol_alta (item 21, fonte unica)."""
    return _banda_vol_alta(regime, atr_ratio, granularity_s)


def _banda_vol_alta(regime, atr_ratio, granularity_s=60):
    """Faixa de volatilidade alta: regime 'volatile' ou ATR/close acima
    do limiar calibrado da granularidade (padrao M1 do motor).
    Registro/condicao sem dado suficiente = fora da faixa
    (conservador: nunca inventa classificacao)."""
    if regime == 'volatile':
        return True
    return (type(atr_ratio) in (int, float)
            and not isinstance(atr_ratio, bool)
            and atr_ratio == atr_ratio and abs(atr_ratio) != float('inf')
            and atr_ratio > limiar_vol_extrema(granularity_s))


def raiden_guard_vol(directory, *, regime_atual=None, atr_ratio_atual=None,
                     extra_symbols=None, payout_medio=None, min_amostra=30,
                     margem=0.05, granularity_s=60):
    """Bloqueio tighten-only do Raiden (decisão registrada, desenho
    confirmado): entradas em volatilidade alta so sao bloqueadas
    quando o HISTORICO mostra que elas perdem - amostra >= min_amostra
    (30) trades liquidados na faixa de vol alta E taxa de acerto
    abaixo do breakeven com margem. payout_medio e o payout TOTAL
    real (stake + lucro por unidade; convencao unica do
    medidor_estatistica, decisao registrada). Sem valor (ou invalido,
    inclusive taxa < 1) o fallback e o PISO forex_min_payout_total
    (1.75, o mais estrito, breakeven ~57%) - NUNCA a media - e o
    fallback e logado (decisao registrada). O breakeven
    (1/payout_total) sai do helper unico medidor_estatistica.breakeven.
    Sem dados,
    fora da faixa ou leitura falha = NUNCA bloqueia (comportamento
    legado intacto). So APERTA o gate: o retorno True soma ao guard
    do Tokei/calendario, nunca libera. Leitura, nunca escrita.

    Retorna dict: {block_new_entries, reason_code, rationale,
    amostra, acertos, taxa, breakeven_ref} - motivo pronto para o
    diario/painel. Faixa historica classificada por regime do
    registro ('volatile') ou atr_14/close quando gravados; condicao
    atual pelo mesmo criterio."""
    out = dict(block_new_entries=False, reason_code=None,
               rationale=None, amostra=0, acertos=0, taxa=None,
               breakeven_ref=None)
    # Piso da config (forex_min_payout_total = 1.75): sem payout real
    # o fallback e o MAIS ESTRITO (breakeven ~57%), nunca a media
    # (decisao registrada); o fallback e logado.
    try:
        from engine.config import Settings as _Settings
        piso = float(
            _Settings.model_fields['forex_min_payout_total'].default)
    except Exception:
        piso = 1.75
    from engine.storage.medidor_estatistica import (
        breakeven as _breakeven_total, payout_total as _payout_total)
    origem = None
    if payout_medio is None:
        payout_medio, origem = piso, 'sem_payout_real'
    else:
        try:
            payout_medio = _payout_total(payout_medio)
        except Exception:
            payout_medio, origem = piso, 'payout_invalido'
    if origem is not None:
        import logging
        logging.getLogger('odt.cadeia').warning(
            'raiden_payout_fallback origem=%s piso=%.2f', origem, piso)
    breakeven = _breakeven_total(payout_medio)
    out['breakeven_ref'] = round(breakeven * (1.0 - margem), 6)
    if not _banda_vol_alta(regime_atual, atr_ratio_atual, granularity_s):
        out['reason_code'] = 'raiden_fora_da_faixa'
        return out
    ops = {}
    for rec in iter_settlement_records(directory,
                                       extra_symbols=extra_symbols):
        if rec.get('agent_kind') != 'vote':
            continue
        op = rec.get('operation_id')
        if type(op) is not str or not op or op in ops:
            continue
        ind = rec.get('indicators')
        atr = ind.get('atr_14') if type(ind) is dict else None
        close = ind.get('close') if type(ind) is dict else None
        ratio = None
        if (type(atr) in (int, float) and not isinstance(atr, bool)
                and type(close) in (int, float)
                and not isinstance(close, bool) and close > 0):
            ratio = atr / close
        if not _banda_vol_alta(rec.get('regime'), ratio):
            continue
        if rec.get('result') not in _RESULTADOS:
            continue
        ops[op] = (rec.get('result') == 'win')
    n = len(ops)
    acertos = sum(1 for ok in ops.values() if ok)
    out['amostra'] = n
    out['acertos'] = acertos
    if n < min_amostra:
        out['reason_code'] = 'raiden_sem_amostra'
        return out
    taxa = acertos / n
    out['taxa'] = round(taxa, 6)
    if taxa < breakeven * (1.0 - margem):
        out['block_new_entries'] = True
        out['reason_code'] = 'raiden_vol_alta'
        out['rationale'] = (
            'Raiden: entradas em volatilidade alta perdem no historico '
            '(%d trades na faixa, %d acertos = %.1f%%, abaixo do '
            'breakeven com margem)' % (n, acertos, taxa * 100.0))
    else:
        out['reason_code'] = 'raiden_taxa_ok'
    return out


def tokei_fator_janela(directory, *, extra_symbols=None):
    """Control outcome, never a directional vote or blocked-trade inference.

    Only settled operations explicitly cleared by Tokei count. Missing,
    blocked or disabled controls never count. No sample keeps factor 1.
    Beta shrinkage bounds the widening factor to [1, 2].
    """
    ops = {}
    for rec in iter_settlement_records(directory, extra_symbols=extra_symbols):
        control = rec.get('control')
        if (rec.get('agent') != 'entry_timer'
                or rec.get('agent_kind') != 'control'
                or type(control) is not dict
                or control.get('enabled') is not True
                or control.get('block_new_entries') is not False
                or control.get('reason_code') != 'clear'
                or rec.get('result') not in _RESULTADOS):
            continue
        op = rec.get('operation_id')
        if type(op) is str and op:
            ops.setdefault(op, rec['result'] == 'win')
    wins = sum(ops.values())
    misses = len(ops) - wins
    reduction = max(0.5, min(1.0, beta_weight(wins, misses)))
    return 1.0 / reduction
