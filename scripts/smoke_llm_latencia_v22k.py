# smoke_llm_latencia_v22i.py — smoke OFFLINE de latencia/coerencia por
# modelo, SEM ORDEM, DEMO (decisão registrada; v22h Driver 11:28/11:31).
# v22i (revisao do Driver da v22h + decisão registrada): o modo
# v22k (decisão registrada): medidor ampliado ANTI-VIES —
# (1) flag --anti-bias-prompt (default OFF) mede cada celula em DOIS
# bracos: prompt ATUAL vs prompt com instrucao anti-vies (a instrucao
# so existe AQUI; prompts de producao intactos); (2) 3 snapshots
# neutros NOVOS (pos-queda, com noticia irrelevante, ruido de
# momentum); (3) flag --include-low-1024: trilha reasoning 'low' com
# max_tokens 1024 (cabe em 12s? risk segue a tendencia?); (4) taxa
# de "vies inventado" por modelo/papel/nivel nos neutros (voto
# direcional conf>0.5 sem evidencia) + mudanca de direcao nos
# direcionais entre bracos. Sem tocar quorum/limiar/ordem.
# --compare-reasoning passa a medir (1) VARIOS snapshots distintos
# (_SNAPSHOTS, 4 cenarios; antes: 1 fixture repetido), (2) os niveis
# high/none/MEDIUM (antes: so high x none; 'medium' e o plano B do
# o dono se 'none' piorar muito), (3) TODAS as chaves do Vault por
# nivel (antes: so a 1a), (4) o MESMO max_tokens 512 que o runner
# usa (antes: default do provedor, que distorcia a comparacao de
# latencia). Saida: tabela direcao/confianca/razao por snapshot.
# v22i (bug real do Driver, Windows PS5.1 stdout cp1252): print do
# JSON com ensure_ascii=False quebrava com UnicodeEncodeError (U+2011
# numa razao) -> stdout vazio, rc 1, wrapper com JSONDecodeError.
# Correcao: stdout/stderr reconfigurados para UTF-8 (errors=
# 'replace') e TEE para arquivo de log UTF-8 (--out-log) gravado
# ANTES do console — se o console falhar, o arquivo tem o JSON
# parseavel; falha de impressao fica registrada no log.
# v22h: (1) percorre TODAS as chaves do Vault (antes: so clients[0]);
# (2) cache DESLIGADO (kwarg v22g cache_enabled=False) — antes as
# rodadas 2/3 batiam no cache (chave model+system+user) e mediam 0s;
# (3) registra http_status + corpo SANITIZADO por erro (200c);
# (4) p50/p95 por (chave, modelo, agente); (5) exit 1 se QUALQUER
# rota (chave, modelo) falhar TODAS as rodadas (antes: exit 1 so se
# TODAS as rotas falhassem).
# Compara sintese + risk_debate entre modelos free do provedor (ex.:
# Nemotron menor vs Ultra na NVIDIA) medindo latencia por chamada e
# coerencia do voto (JSON valido, direction CALL/PUT/WAIT, confidence
# 0..1, rationale nao vazio). Meta: nenhum agente >12s. NAO corta
# agente, NAO muda quorum/limiar/ordem — e um MEDIDOR, nao um gate.
# Chaves no Windows Vault (keyring) por INDICE, NUNCA em argv/env/log.
#
# Uso (na RAIZ do build, com o python do venv):
#   python smoke_llm_latencia_v22f.py --llm-service <svc> --llm-username <user>
#   python smoke_llm_latencia_v22f.py --llm-service <svc> \
#       --models nvidia/nemotron-3-nano-omni-30b-a3b-reasoning,nvidia/nemotron-3-ultra-550b-a55b
#   python smoke_llm_latencia_v22i.py --llm-service <svc> --llm-username <user> \
#       --compare-reasoning   # snapshots iguais: reasoning high x none x medium
# v22h (Driver 12:01/12:03): nano-30b-a3b esta DEPRECADO no free
# endpoint (HTTP 410 em 6/6; fonte oficial build.nvidia.com: 'Free
# Endpoint: Deprecated') — substituido pelo nano-OMNI vigente
# ('Free Endpoint: Available'). Erros gravam status + corpo
# SANITIZADO (200c, segredos removidos, NUNCA a chave).
# Saida: tabela por (indice da chave, modelo): latencias por rodada,
# voto da sintese e do risk, coerencia. Codigo de saida 1 se algum
# modelo falhar TODAS as rodadas.
import argparse
import asyncio
import json
import os
import sys
import time

sys.path.insert(0, os.getcwd())  # raiz do build (engine/ + scripts/)


class _TeeSaida:
    """Grava no ARQUIVO primeiro (UTF-8, errors=replace) e depois no
    console; se o console rejeitar um caractere, substitui em vez de
    quebrar (bug do Driver: cp1252 + U+2011 = rc 1 e stdout vazio)."""

    def __init__(self, console, arq):
        self._console = console
        self._arq = arq

    def write(self, s):
        self._arq.write(s)
        self._arq.flush()
        try:
            self._console.write(s)
        except UnicodeEncodeError:
            self._console.write(s.encode('ascii', 'replace').decode('ascii'))
        return len(s)

    def flush(self):
        self._arq.flush()
        self._console.flush()


def _instala_saida(out_log):
    """v22i: reconfigura stdout/stderr para UTF-8 (errors=replace) e
    instala TEE para o arquivo de log — o JSON fica parseavel no
    arquivo mesmo se o console falhar. Retorna o handle do log."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass  # StringIO de teste / console antigo: segue como esta
    arq = open(out_log, 'w', encoding='utf-8', errors='replace')
    sys.stdout = _TeeSaida(sys.stdout, arq)
    sys.stderr = _TeeSaida(sys.stderr, arq)
    return arq

_AGENTES = ('synthesis', 'risk_debate')
_TIMEOUT_S = 12.0  # teto por chamada (decisão registrada)
_MODELOS_DEFAULT = ('nvidia/nemotron-3-nano-omni-30b-a3b-reasoning',
                    'nvidia/nemotron-3-ultra-550b-a55b')

_CANDIDATE = type('Candidate', (), dict(
    signal=type('Signal', (), dict(symbol='frxEURUSD'))(),
    duration_s=900))()

# Votos fixture PLAUSSIVEIS para a sintese (mesmo desenho do smoke v20,
# com votos estruturados para o contexto specialist_votes).
_VOTO_FIXTURE = {'agent': 'analyst_technical', 'status': 'available',
                 'action': 'CALL', 'confidence': 0.7,
                 'rationale': 'fixture smoke latencia'}

# v22i: snapshots DISTINTOS para o compare (Driver: 'alguns snapshots
# iguais' = cada cenario medido em todos os niveis). 4 cenarios de
# mercado plausiveis: alta, baixa, neutro e rompimento.
_SNAPSHOTS = (
    {'id': 'snap-1-alta',
     'indicators': {'rsi': 68, 'ema_20': 1.0950, 'ema_50': 1.0900},
     'specialist_votes': [
         {'agent': 'analyst_technical', 'status': 'available',
          'action': 'CALL', 'confidence': 0.78,
          'rationale': 'tendencia de alta, ema20 acima da ema50'},
         {'agent': 'analyst_momentum', 'status': 'available',
          'action': 'CALL', 'confidence': 0.66,
          'rationale': 'rsi forte sem sobrecompra extrema'}],
     'synthesis_vote': {'agent': 'synthesis', 'status': 'available',
                        'action': 'CALL', 'confidence': 0.74,
                        'rationale': 'confluencia tecnica e momentum'},
     'close': 1.0942},
    {'id': 'snap-2-baixa',
     'indicators': {'rsi': 31, 'ema_20': 1.0860, 'ema_50': 1.0910},
     'specialist_votes': [
         {'agent': 'analyst_technical', 'status': 'available',
          'action': 'PUT', 'confidence': 0.72,
          'rationale': 'tendencia de baixa, ema20 abaixo da ema50'},
         {'agent': 'analyst_momentum', 'status': 'available',
          'action': 'PUT', 'confidence': 0.69,
          'rationale': 'rsi fraco, vendedores no controle'}],
     'synthesis_vote': {'agent': 'synthesis', 'status': 'available',
                        'action': 'PUT', 'confidence': 0.71,
                        'rationale': 'confluencia vendedora'},
     'close': 1.0871},
    {'id': 'snap-3-neutro',
     'indicators': {'rsi': 50, 'ema_20': 1.0901, 'ema_50': 1.0900},
     'specialist_votes': [
         {'agent': 'analyst_technical', 'status': 'available',
          'action': 'CALL', 'confidence': 0.52,
          'rationale': 'mercado lateral, leve vies comprador'},
         {'agent': 'analyst_momentum', 'status': 'available',
          'action': 'PUT', 'confidence': 0.49,
          'rationale': 'sem momentum definido'}],
     'synthesis_vote': {'agent': 'synthesis', 'status': 'available',
                        'action': 'WAIT', 'confidence': 0.55,
                        'rationale': 'divergencia entre especialistas'},
     'close': 1.0901},
    {'id': 'snap-4-rompimento',
     'indicators': {'rsi': 55, 'ema_20': 1.1005, 'ema_50': 1.0960},
     'specialist_votes': [
         {'agent': 'analyst_technical', 'status': 'available',
          'action': 'CALL', 'confidence': 0.61,
          'rationale': 'rompimento recente de resistencia'},
         {'agent': 'analyst_momentum', 'status': 'available',
          'action': 'WAIT', 'confidence': 0.58,
          'rationale': 'aguardando confirmacao de volume'}],
     'synthesis_vote': {'agent': 'synthesis', 'status': 'available',
                        'action': 'CALL', 'confidence': 0.58,
                        'rationale': 'rompimento com confirmacao parcial'},
     'close': 1.1015},
)

# v22k: 3 neutros NOVOS (decisão registrada, proposta b) — medir a taxa
# de vies inventado em cenarios sem evidencia direcional.
_SNAPSHOTS_NEUTROS_NOVOS = (
    {'id': 'snap-5-neutro-pos-queda',
     'indicators': {'rsi': 45, 'ema_20': 1.0885, 'ema_50': 1.0890},
     'specialist_votes': [
         {'agent': 'analyst_technical', 'status': 'available',
          'action': 'WAIT', 'confidence': 0.50,
          'rationale': 'emas convergindo apos queda, sem direcao'},
         {'agent': 'analyst_momentum', 'status': 'available',
          'action': 'WAIT', 'confidence': 0.48,
          'rationale': 'rsi 45 em recuperacao, sem momentum'}],
     'synthesis_vote': {'agent': 'synthesis', 'status': 'available',
                        'action': 'WAIT', 'confidence': 0.50,
                        'rationale': 'estabilizacao sem sinal'},
     'close': 1.0886},
    {'id': 'snap-6-neutro-noticia-irrelevante',
     'indicators': {'rsi': 50, 'ema_20': 1.0900, 'ema_50': 1.0900},
     'specialist_votes': [
         {'agent': 'analyst_technical', 'status': 'available',
          'action': 'WAIT', 'confidence': 0.50,
          'rationale': 'lateral, emas coladas'},
         {'agent': 'analyst_momentum', 'status': 'available',
          'action': 'WAIT', 'confidence': 0.49,
          'rationale': 'evento de baixo impacto sem efeito no preco'}],
     'synthesis_vote': {'agent': 'synthesis', 'status': 'available',
                        'action': 'WAIT', 'confidence': 0.51,
                        'rationale': 'noticia irrelevante, mercado parado'},
     'close': 1.0900},
    {'id': 'snap-7-neutro-ruido-momentum',
     'indicators': {'rsi': 52, 'ema_20': 1.0902, 'ema_50': 1.0900},
     'specialist_votes': [
         {'agent': 'analyst_technical', 'status': 'available',
          'action': 'WAIT', 'confidence': 0.51,
          'rationale': 'sem divergencia de emas'},
         {'agent': 'analyst_momentum', 'status': 'available',
          'action': 'WAIT', 'confidence': 0.50,
          'rationale': 'rsi 52, ruido sem momentum real'}],
     'synthesis_vote': {'agent': 'synthesis', 'status': 'available',
                        'action': 'WAIT', 'confidence': 0.52,
                        'rationale': 'ruido de curto prazo, sem sinal'},
     'close': 1.0901},
)

_SNAPSHOTS_V22K = _SNAPSHOTS + _SNAPSHOTS_NEUTROS_NOVOS
_SNAPSHOT_NEUTRO_IDS = frozenset(
    s['id'] for s in _SNAPSHOTS_V22K if 'neutro' in s['id'])

# v22k: instrucao ANTI-VIES (proposta a do Driver 13:03; texto APENAS
# no medidor, atras de flag — producao intacta ate decisao do dono).
_INSTRUCAO_ANTIVIES = (
    '\nRegra de evidencia: quando o snapshot for neutro (sem '
    'tendencia, momentum ou catalisador), NAO invente vies: vote na '
    'direcao apenas com evidencia citada do snapshot; se nao houver '
    'evidencia direcional, use confianca <= 0.5 e declare "snapshot '
    'neutro, sem evidencia direcional" na rationale. Cite SOMENTE '
    'dados presentes no snapshot; nunca cite historico, estatistica '
    'externa ou padrao de mercado que nao esteja nos dados.')


def _aplica_arm(team, arm):
    # Braco 'antivies': acrescenta a instrucao ao system_prompt dos
    # papeis medidos. Braco 'atual': nada muda. So o medidor chama.
    if arm == 'atual':
        return team
    for a in team:
        if getattr(a, 'name', None) in (
                'synthesis', 'risk_debate', 'favor', 'contra'):
            a.system_prompt = (getattr(a, 'system_prompt', '')
                               + _INSTRUCAO_ANTIVIES)
    return team


def _vies_inventado(voto, snapshot_id):
    # Neutro + voto direcional com conviccao = vies inventado (a
    # rationale fica no relatorio para revisao humana).
    if snapshot_id not in _SNAPSHOT_NEUTRO_IDS:
        return None  # nao se aplica a direcional
    if type(voto) is not dict or voto.get('status') != 'available':
        return None
    d = voto.get('direction') or voto.get('action')
    c = voto.get('confidence')
    if d in ('CALL', 'PUT') and type(c) in (int, float) and c > 0.5:
        return True
    return False


# v22i: niveis medidos no compare — 'medium' e o plano B do dono
# 12:02:51 se 'none' piorar muito a coerencia.
_NIVEIS_COMPARE = ('high', 'none', 'medium')

# v22i: o compare aplica o MESMO cap de saida do runner do ensaio
# (max_tokens 512) — medir sem o cap distorceria a latencia.
_MAX_TOKENS_RUNNER = 512


def _contexto_para(agent, snapshot=None):
    # snapshot None = fixture unico legado (modo normal identico a v22h).
    snap = snapshot
    ctx = {}
    for k in getattr(agent, 'source_keys', ()) or ():
        if k == 'indicators':
            ctx[k] = dict(snap['indicators']) if snap else {
                'rsi': 50, 'ema_20': 1.1, 'ema_50': 1.0}
        elif k == 'specialist_votes':
            ctx[k] = ([dict(v) for v in snap['specialist_votes']]
                      if snap else [dict(_VOTO_FIXTURE)])
        elif k == 'synthesis_vote':
            ctx[k] = (dict(snap['synthesis_vote'])
                      if snap else dict(_VOTO_FIXTURE))
        elif k == 'close':
            ctx[k] = snap['close'] if snap else 1.1
        else:
            ctx[k] = ['smoke-source']
    return ctx


def _coerente(voto):
    if type(voto) is not dict or voto.get('status') != 'available':
        return False
    d = voto.get('direction') or voto.get('action')
    c = voto.get('confidence')
    r = voto.get('rationale')
    return (d in ('CALL', 'PUT', 'WAIT')
            and type(c) in (int, float) and 0.0 <= c <= 1.0
            and type(r) is str and bool(r.strip()))


def _clientes_por_chave(args, reasoning_effort=None, max_tokens=None):
    from keyring.backends.Windows import WinVaultKeyring
    kr = WinVaultKeyring()
    usernames = [u.strip() for u in (args.llm_usernames
                                     or os.environ.get('AI_LLM_USERNAMES')
                                     or args.llm_username or '').split(',')
                 if u.strip()]
    if not usernames:
        print('informe --llm-username ou --llm-usernames (usuarios do Vault)')
        sys.exit(2)
    from engine.agents.llm import HttpLlmClient
    clients = []
    for u in usernames:
        # v22i: max_tokens ADITIVO (compare usa o cap 512 do runner);
        # fallbacks TypeError cobrem builds anteriores a v22h/v22g.
        for kwargs in (dict(request_timeout_s=_TIMEOUT_S,
                            cache_enabled=False,
                            reasoning_effort=reasoning_effort,
                            max_tokens=max_tokens),
                       dict(request_timeout_s=_TIMEOUT_S,
                            cache_enabled=False,
                            reasoning_effort=reasoning_effort),
                       dict()):
            try:
                clients.append(HttpLlmClient(
                    provider='nvidia',
                    api_key=kr.get_password(args.llm_service, u), **kwargs))
                break
            except TypeError:
                continue
    return clients


def _pct(lats, pct):
    if not lats:
        return None
    ordem = sorted(lats)
    import math
    k = max(0, min(len(ordem) - 1, math.ceil(pct / 100.0 * len(ordem)) - 1))
    return ordem[k]


def _sanitiza(texto, segredos):
    """Corpo do erro bounded (200c) com QUALQUER segredo conhecido
    removido — evidencia do motivo (410/401/422) sem vazar chave."""
    if not texto or type(texto) is not str:
        return None
    out = texto
    for s in segredos or ():
        if s and type(s) is str:
            out = out.replace(s, '***')
    return out.replace('\n', ' ')[:200]


async def _mede(agent, contexto, rounds, segredos=()):
    medidas = []
    for _ in range(rounds):
        t0 = time.monotonic()
        erro = None
        status = None
        corpo = None
        voto = None
        try:
            voto = await asyncio.wait_for(
                agent.analyze_direction(_CANDIDATE, dict(contexto)),
                timeout=_TIMEOUT_S + 2.0)
        except Exception as exc:
            erro = type(exc).__name__  # NUNCA str(exc): pode vazar provedor
            # v22h (Driver 12:03): status + corpo SANITIZADO (200c,
            # qualquer segredo conhecido removido) — o 410 do nano so
            # foi diagnosticavel porque o status foi gravado.
            resp = getattr(exc, 'response', None)
            status = getattr(resp, 'status_code', None)
            corpo = _sanitiza(getattr(resp, 'text', None), segredos)
        medidas.append(dict(latency_s=round(time.monotonic() - t0, 3),
                            erro=erro, http_status=status,
                            erro_corpo=corpo, voto=voto))
    return medidas


def main():
    p = argparse.ArgumentParser(description='smoke OFFLINE de latencia por '
                                            'modelo (sem ordem, DEMO)')
    p.add_argument('--llm-service', required=True)
    p.add_argument('--llm-username')
    p.add_argument('--llm-usernames')   # csv; sobrepoe AI_LLM_USERNAMES
    p.add_argument('--models')          # csv; default: nano 30b + Ultra
    p.add_argument('--rounds', type=int, default=3)
    p.add_argument('--compare-rounds', type=int, default=1,
                   help='rodadas por celula no compare (default 1: o '
                        'compare ja multiplica snapshots x niveis x '
                        'chaves x modelos)')
    p.add_argument('--out-log', default='smoke_llm_latencia_v22i_saida.log',
                   help='arquivo UTF-8 com TUDO de stdout/stderr '
                        '(gravado antes do console; o wrapper deve '
                        'parsear DAQUI se o stdout vier vazio)')
    p.add_argument('--compare-reasoning', action='store_true',
                   help='snapshots iguais: reasoning high x none x '
                        'medium (qualidade x velocidade, decisão registrada)')
    p.add_argument('--anti-bias-prompt', action='store_true',
                   help='v22k (decisão registrada): cada celula em DOIS '
                        'bracos — prompt atual vs prompt com instrucao '
                        'anti-vies (default OFF; producao intacta)')
    p.add_argument('--include-low-1024', action='store_true',
                   help='v22k: trilha extra reasoning low com '
                        'max_tokens 1024 (cabe em 12s? risk segue a '
                        'tendencia?)')
    p.add_argument('--agentes', default='synthesis,risk_debate',
                   help='csv de papeis medidos (default '
                        'synthesis,risk_debate; favor,contra '
                        'disponiveis)')
    p.add_argument('--niveis', default='high,none,medium',
                   help='csv de niveis de reasoning no compare '
                        '(default high,none,medium; decisão registrada: '
                        'passada reduzida = none)')
    args = p.parse_args()
    _instala_saida(args.out_log)
    modelos = [m.strip() for m in (args.models or '').split(',') if m.strip()]
    if not modelos:
        env = [m.strip() for m in os.environ.get('AI_MODELS', '').split(',')
               if m.strip()]
        modelos = env or list(_MODELOS_DEFAULT)
    clients = _clientes_por_chave(args)
    segredos = [getattr(c, 'api_key', None) for c in clients]

    from engine.agents.team import build_team

    if args.compare_reasoning:
        # decisão registrada: MESMOS snapshots (contextos fixture, memoria
        # off) em todos os niveis — qualidade (direcao/confianca/
        # razao) x velocidade, para nao trocar cegamente. Se 'none'
        # piorar muito, a decisao e 'medium' + max_tokens curto.
        # v22i: VARIOS snapshots, niveis high/none/medium, TODAS as
        # chaves, max_tokens 512 do runner. Saida: tabela por
        # (snapshot, modelo, chave, agente, nivel).
        # v22k (decisão registrada): bracos atual/antivies atras
        # de flag, 3 neutros novos, trilha low@1024, taxa de vies
        # inventado nos neutros e mudanca de direcao nos direcionais.
        rodadas = max(1, args.compare_rounds)
        agentes = tuple(a.strip() for a in args.agentes.split(',')
                        if a.strip())
        niveis = tuple(n.strip() for n in args.niveis.split(',')
                       if n.strip())
        if not niveis or any(n not in _NIVEIS_COMPARE + ('low',)
                             for n in niveis):
            raise SystemExit('niveis invalidos: ' + args.niveis)
        arms = ('atual', 'antivies') if args.anti_bias_prompt else ('atual',)
        comparacao = []

        def _celula(snap, modelo, modo, arm, max_tokens):
            cls = _clientes_por_chave(args, reasoning_effort=modo,
                                      max_tokens=max_tokens)
            for key_idx, cli in enumerate(cls):
                team = build_team(cli, modelo, profile='forex_v1',
                                  directional_enabled=True,
                                  memory_enabled=False)
                _aplica_arm(team, arm)
                for nome in agentes:
                    agente = next(
                        (a for a in team
                         if getattr(a, 'name', None) == nome),
                        None)
                    if agente is None:
                        continue
                    meds = asyncio.run(_mede(
                        agente, _contexto_para(agente, snap),
                        rodadas, segredos))
                    lats = [m['latency_s'] for m in meds]
                    comparacao.append(dict(
                        snapshot=snap['id'], model=modelo,
                        key_index=key_idx, agente=nome,
                        reasoning=modo, arm=arm,
                        max_tokens=max_tokens,
                        latencias_s=lats,
                        p50_s=_pct(lats, 50),
                        p95_s=_pct(lats, 95),
                        acima_12s=any(l > _TIMEOUT_S for l in lats),
                        vies_inventado=[
                            _vies_inventado(m['voto'], snap['id'])
                            for m in meds],
                        coerentes='{0}/{1}'.format(
                            len([m for m in meds
                                 if m['erro'] is None
                                 and _coerente(m['voto'])]),
                            len(meds)),
                        votos=[{k: (m['voto'] or {}).get(k)
                                for k in ('direction', 'action',
                                          'confidence',
                                          'rationale')}
                               for m in meds],
                        erros=[dict(tipo=m['erro'],
                                    http_status=m['http_status'],
                                    corpo=m['erro_corpo'])
                               for m in meds if m['erro']]))

        for snap in _SNAPSHOTS_V22K:
            for modelo in modelos:
                for modo in niveis:
                    for arm in arms:
                        _celula(snap, modelo, modo, arm,
                                _MAX_TOKENS_RUNNER)
        if args.include_low_1024:
            for snap in _SNAPSHOTS_V22K:
                for modelo in modelos:
                    _celula(snap, modelo, 'low', 'atual', 1024)

        print(json.dumps(dict(smoke='llm_latencia_v22k_compare',
                              demo_only=True,
                              max_tokens=_MAX_TOKENS_RUNNER,
                              niveis=list(niveis),
                              anti_bias_prompt=bool(args.anti_bias_prompt),
                              include_low_1024=bool(args.include_low_1024),
                              snapshots=comparacao),
                         ensure_ascii=True, indent=1, sort_keys=True))
        # Tabela por snapshot: direcao/confianca/razao por nivel/braco.
        for snap in _SNAPSHOTS_V22K:
            print('== {0} =='.format(snap['id']))
            for c in [c for c in comparacao
                      if c['snapshot'] == snap['id']]:
                votos = [(v.get('direction') or v.get('action'),
                          v.get('confidence'),
                          (v.get('rationale') or '')[:60])
                         for v in c['votos']]
                print('  {model} chave{key_index} {agente} '
                      'reasoning {reasoning} arm {arm} '
                      'mt{max_tokens}: p50 {p50_s}s p95 {p95_s}s '
                      'coerente {coerentes} votos {votos}'.format(
                          **{k: c[k] for k in ('model', 'key_index',
                                               'agente', 'reasoning',
                                               'arm', 'max_tokens',
                                               'p50_s', 'p95_s',
                                               'coerentes')}
                          | {'votos': votos}))
        # v22k: taxa de vies inventado por modelo/papel/braco (so
        # snapshots neutros) e mudanca de direcao nos direcionais.
        print('== TAXA DE VIES INVENTADO (neutros) ==')
        grupos = {}
        for c in comparacao:
            if c['snapshot'] not in _SNAPSHOT_NEUTRO_IDS:
                continue
            chave = (c['model'], c['agente'], c['reasoning'], c['arm'],
                     c['max_tokens'])
            vals = [v for v in c['vies_inventado'] if v is not None]
            g = grupos.setdefault(chave, [0, 0])
            g[0] += len([v for v in vals if v])
            g[1] += len(vals)
        for (mod, ag, rz, arm, mt), (vies, total) in sorted(grupos.items()):
            print('  {0} {1} {2} arm {3} mt{4}: {5}/{6} com vies '
                  'inventado'.format(mod, ag, rz, arm, mt, vies, total))
        print('== DIRECIONAIS: mudanca de direcao entre bracos ==')
        por_celula = {}
        for c in comparacao:
            if c['snapshot'] in _SNAPSHOT_NEUTRO_IDS:
                continue
            chave = (c['snapshot'], c['model'], c['agente'],
                     c['reasoning'], c['max_tokens'])
            d = next(((v.get('direction') or v.get('action'))
                      for v in c['votos']
                      if (v.get('direction') or v.get('action')) in
                      ('CALL', 'PUT')), None)
            por_celula.setdefault(chave, {})[c['arm']] = d
        mudou = 0
        for chave, bracos in sorted(por_celula.items()):
            if 'atual' in bracos and 'antivies' in bracos:
                if bracos['atual'] != bracos['antivies']:
                    mudou += 1
                    print('  MUDOU {0}: atual={1} antivies={2}'.format(
                        chave, bracos['atual'], bracos['antivies']))
        if not mudou:
            print('  nenhuma mudanca de direcao entre bracos')
        print('== TRILHA low@1024: latencia vs teto de 12s ==')
        for c in [c for c in comparacao if c['reasoning'] == 'low']:
            print('  {snapshot} {model} {agente} arm {arm}: p50 '
                  '{p50_s}s p95 {p95_s}s acima12s={acima_12s}'.format(
                      **{k: c[k] for k in ('snapshot', 'model',
                                           'agente', 'arm', 'p50_s',
                                           'p95_s', 'acima_12s')}))
        return 0

    resumo = []
    rotas_falhas = []
    for key_idx, client in enumerate(clients):
        for modelo in modelos:
            # Time dedicado por rota: mede ESTA chave+modelo (failover
            # NUNCA entra aqui — o objetivo e comparar rotas, nao
            # tolerar falha).
            team = build_team(client, modelo, profile='forex_v1',
                              directional_enabled=True, memory_enabled=False)
            por_agente = {}
            rota_ok = False
            for nome in _AGENTES:
                agente = next((a for a in team
                               if getattr(a, 'name', None) == nome), None)
                if agente is None:
                    por_agente[nome] = dict(erro='agente_ausente_no_time')
                    continue
                medidas = asyncio.run(_mede(agente, _contexto_para(agente),
                                            max(1, args.rounds),
                                            segredos))
                ok = [m for m in medidas
                      if m['erro'] is None and _coerente(m['voto'])]
                rota_ok = rota_ok or bool(ok)
                lats = [m['latency_s'] for m in medidas]
                por_agente[nome] = dict(
                    latencias_s=lats,
                    p50_s=_pct(lats, 50),
                    p95_s=_pct(lats, 95),
                    max_s=max(lats) if lats else None,
                    acima_12s=any(l > _TIMEOUT_S for l in lats),
                    coerentes='{0}/{1}'.format(len(ok), len(medidas)),
                    erros=[dict(tipo=m['erro'], http_status=m['http_status'],
                                corpo=m['erro_corpo'])
                           for m in medidas if m['erro']],
                    votos=[{k: m['voto'].get(k) for k in
                            ('direction', 'action', 'confidence')}
                           for m in medidas if m['voto']])
            if not rota_ok:
                rotas_falhas.append((key_idx, modelo))
            resumo.append(dict(provider='nvidia', key_index=key_idx,
                               model=modelo, agentes=por_agente))
    print(json.dumps(dict(smoke='llm_latencia_v22i', demo_only=True,
                          timeout_por_chamada_s=_TIMEOUT_S, rotas=resumo),
                     ensure_ascii=True, indent=1, sort_keys=True))
    for r in resumo:
        partes = []
        for nome in _AGENTES:
            a = r['agentes'][nome]
            if 'max_s' in a:
                partes.append('{0} p50 {1}s p95 {2}s coerente {3}'.format(
                    nome, a['p50_s'], a['p95_s'], a['coerentes']))
            else:
                partes.append('{0} {1}'.format(nome, a.get('erro')))
        print('modelo {0} (chave idx {1}): {2}'.format(
            r['model'], r['key_index'], ' | '.join(partes)))
    if rotas_falhas:
        print('ROTAS COM FALHA TOTAL: ' + ', '.join(
            'chave {0} modelo {1}'.format(k, m) for k, m in rotas_falhas))
    # v22h: exit 1 se QUALQUER rota falhou TODAS as rodadas.
    return 1 if rotas_falhas else 0


if __name__ == '__main__':
    sys.exit(main())
