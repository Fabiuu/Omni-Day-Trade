"""Log de erros com solucao (assistente 30/11, painel 'Erros').

Reaproveita o canal que ja existe: invalid-responses.jsonl -> relay
(drenar_erros) -> tabela odt_erros -> /api/forex/relay/erros (Vercel). Aqui
so entra (1) o catalogo de solucoes por codigo, (2) errors.jsonl local com
contagem e (3) a escrita da linha no canal existente com a solucao no corpo.
Mensagem sempre sanitizada (padrao de chave/token vira ***). Nunca levanta.
Opt-in ODT_ERROS_LOG=1.
"""
import os
import re
import time
from pathlib import Path

from engine.ops.jsonl_seguro import append_linha

FALHAS = {'escrita': 0}
_CONTAGEM = {}

CATALOGO = {
    'TOKEN_DERIV_INVALIDO': 'Token da Deriv invalido ou expirado: abra Configuracao e cole o token DEMO de novo.',
    'FEED_403': 'Fonte bloqueada (403): o robo usa o cache e a cobertura alternativa; nada a fazer.',
    'FEED_429': 'Fonte limitou o ritmo (429): o robo espera e tenta de novo mais tarde; nada a fazer.',
    'GROQ_429': 'Limite de uso da Groq: o robo usa o provedor reserva; se persistir, confira o plano gratuito.',
    'LLM_429': 'Limite de uso de um provedor de IA: o robo troca para o provedor reserva; se persistir, confira os planos gratuitos.',
    'LLM_TIMEOUT': 'Modelo de IA demorou demais: o robo usa o reserva; se persistir, confira a internet.',
    'RAM_ALTA': 'Memoria do PC alta: feche programas pesados; o robo segue em modo leve.',
    'NET_DOWN': 'Sem internet: confira o cabo/Wi-Fi; o robo retoma sozinho quando voltar.',
    'DISCO_CHEIO': 'Pouco espaco em disco: libere espaco; backups e logs podem parar.',
    'BACKUP_FALHOU': 'Backup nao concluiu: confira a senha de backup em Configuracao e o Google Drive.',
    'CICLO_PRESO': 'O ciclo ficou sem progresso dentro da janela da borda: nada foi cancelado nem comprado; envie o arquivo ciclo-preso-pilhas.log ao suporte.',
    'LOOP_PRESO': 'O motor ficou sem responder por um tempo (chamada travada): envie o arquivo ciclo-preso-pilhas.log ao suporte; se repetir, reinicie o Omni.',
    'RELAY_OFF': 'Painel online sem conexao: confira a internet; o robo segue local.',
    'RELAY_FALHA': 'O painel online recusou o envio (HTTP 4xx/5xx). Se o codigo for PGRST204, a tabela do painel esta sem uma coluna que o motor envia: aplique a migration em supabase/migrations. Se for 401/403, confira a chave do painel em Configuracao. O robo segue local, nenhuma ordem foi afetada.',
}
SOLUCAO_GENERICA = ('Erro sem solucao catalogada: copie este codigo e a hora, '
                    'reinicie o Omni; se repetir, envie este registro ao suporte.')


def solucao(codigo):
    return CATALOGO.get(str(codigo), SOLUCAO_GENERICA)


def ativo(env=None):
    env = os.environ if env is None else env
    return str(env.get('ODT_ERROS_LOG', '')).strip() == '1'


# Copia do padrao do relay (sem importar o relay: fecho de fontes leve do
# instalador). Um teste garante que os dois padroes sao iguais.
_RE_SEGREDO = re.compile(
    r'(sk-[A-Za-z0-9_\-]{8,}|eyJ[A-Za-z0-9_\-\.]{20,}|'
    r'Bearer\s+\S+|apikey["\s:=]+\S+)', re.IGNORECASE)
TEXTO_MAX = 500


def _sanitiza(texto):
    if type(texto) is not str:
        texto = repr(texto)
    limpo = _RE_SEGREDO.sub('***', texto).replace('\n', ' ').replace('\r', ' ')
    return limpo[:TEXTO_MAX]


def registra_erro(work_root, modulo, codigo, classe='', mensagem='',
                  agora=None, env=None):
    """Grava errors.jsonl (hora, modulo, codigo, classe, mensagem, contagem,
    solucao) e a linha no canal do relay. Retorna o dict gravado ou None."""
    if not ativo(env):
        return None
    try:
        ts = int((agora or time.time)())
        chave = (str(modulo), str(codigo))
        _CONTAGEM[chave] = _CONTAGEM.get(chave, 0) + 1
        reg = dict(ts_epoch=ts, modulo=str(modulo)[:60],
                   codigo=str(codigo)[:60], classe=str(classe)[:80],
                   mensagem=_sanitiza(str(mensagem)),
                   contagem=_CONTAGEM[chave], solucao=solucao(codigo))
        raiz = Path(work_root)
        append_linha(raiz / 'errors.jsonl', reg)
        corpo = '%s: %s || SOLUCAO: %s' % (
            reg['classe'] or '-', reg['mensagem'][:150], reg['solucao'])
        append_linha(raiz / 'invalid-responses.jsonl', dict(
            ts=time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(ts)),
            role=reg['codigo'], model=reg['modulo'], body=corpo[:4096]))
        return reg
    except Exception:
        FALHAS['escrita'] += 1
        return None


# --- Pontos reais de emissao (assistente 30/11) -------------------------------
# Caminho quente (LLM): so memoria, sem disco. A tarefa de saude do runner
# (fora do ciclo) descarrega para o log. Nunca levanta.
_PENDENTES = []
_MAX_PENDENTES = 50
_ULT_EMISSAO = {}
_RELAY = {'falhas': 0}
LIMITE_RAM_PCT = 92.0
MIN_DISCO_MB = 500.0


def classifica_excecao(exc):
    """(codigo, classe) para erro de chamada de IA/rede, ou (None, '')."""
    nome = type(exc).__name__
    resp = getattr(exc, 'response', None)
    st = getattr(resp, 'status_code', None)
    if st == 429:
        return 'LLM_429', 'HTTP429'
    if 'Timeout' in nome:
        return 'LLM_TIMEOUT', nome
    if nome in ('ConnectError', 'gaierror', 'NetworkError'):
        return 'NET_DOWN', nome
    return None, ''


def pende_excecao(modulo, exc):
    """Hot path: classifica e guarda em memoria (limitado). True se guardou."""
    if not ativo():
        return False
    try:
        codigo, classe = classifica_excecao(exc)
        if codigo is None or len(_PENDENTES) >= _MAX_PENDENTES:
            return False
        _PENDENTES.append((str(modulo), codigo, classe))
        return True
    except Exception:
        FALHAS['escrita'] += 1
        return False


def drena_pendentes(work_root, agora=None, intervalo_s=300):
    """Grava no maximo 1 linha por (modulo, codigo) a cada intervalo_s;
    o resto so conta. Retorna quantas linhas gravou."""
    n = 0
    lote = list(_PENDENTES)
    del _PENDENTES[:len(lote)]
    t = int((agora or time.time)())
    for modulo, codigo, classe in lote:
        chave = (modulo, codigo)
        if t - _ULT_EMISSAO.get(chave, -10 ** 9) < intervalo_s:
            _CONTAGEM[chave] = _CONTAGEM.get(chave, 0) + 1
            continue
        _ULT_EMISSAO[chave] = t
        if registra_erro(work_root, modulo, codigo, classe,
                         'chamada falhou: ' + classe, agora=lambda: t):
            n += 1
    return n


def _ram_pct():
    try:
        info = {}
        with open('/proc/meminfo') as fh:
            for ln in fh:
                k, _, v = ln.partition(':')
                info[k] = float(v.split()[0])
        return 100.0 * (1.0 - info['MemAvailable'] / info['MemTotal'])
    except Exception:
        FALHAS['ram_proc'] = FALHAS.get('ram_proc', 0) + 1
    try:
        import ctypes

        class _MS(ctypes.Structure):
            _fields_ = [('l', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
                (n, ctypes.c_ulonglong) for n in
                ('tp', 'ap', 'tpf', 'apf', 'tv', 'av', 'ev')]
        ms = _MS()
        ms.l = ctypes.sizeof(ms)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
        return float(ms.load)
    except Exception:
        return None


def verifica_sistema(work_root, agora=None, ram_pct=None, disco_livre_mb=None,
                     intervalo_s=1800):
    """RAM_ALTA e DISCO_CHEIO. Medidas injetaveis p/ teste. Retorna lista
    de codigos gravados."""
    if not ativo():
        return []
    out = []
    t = int((agora or time.time)())
    if ram_pct is None:
        ram_pct = _ram_pct()
    if disco_livre_mb is None:
        try:
            import shutil
            disco_livre_mb = shutil.disk_usage(str(work_root)).free / 1048576.0
        except Exception:
            disco_livre_mb = None
    for cond, codigo, msg in (
            (ram_pct is not None and ram_pct >= LIMITE_RAM_PCT, 'RAM_ALTA',
             'RAM em uso: %s%%' % (round(ram_pct) if ram_pct is not None else '?')),
            (disco_livre_mb is not None and disco_livre_mb < MIN_DISCO_MB,
             'DISCO_CHEIO',
             'Livre: %s MB' % (round(disco_livre_mb) if disco_livre_mb is not None else '?'))):
        if not cond:
            continue
        chave = ('sistema', codigo)
        if t - _ULT_EMISSAO.get(chave, -10 ** 9) < intervalo_s:
            continue
        _ULT_EMISSAO[chave] = t
        if registra_erro(work_root, 'sistema', codigo, 'recurso', msg,
                         agora=lambda: t):
            out.append(codigo)
    return out


def relay_falhou(work_root, exc, agora=None, limite=3, intervalo_s=3600):
    """RELAY_OFF so apos `limite` falhas seguidas; no maximo 1x/intervalo."""
    if not ativo():
        return False
    _RELAY['falhas'] += 1
    t = int((agora or time.time)())
    # pacote7: recusa HTTP do relay (4xx/5xx) e erro de configuracao do
    # painel, nao de rede: registra na hora (1x por status/tabela/codigo
    # por intervalo), com codigo PostgREST e coluna. Sem payload.
    st = getattr(exc, 'relay_status', None)
    if type(st) is int and not isinstance(st, bool):
        chave_f = ('relay', 'RELAY_FALHA', st, getattr(exc, 'relay_tabela', ''),
                   getattr(exc, 'relay_codigo', ''))
        if t - _ULT_EMISSAO.get(chave_f, -10 ** 9) < intervalo_s:
            return False
        _ULT_EMISSAO[chave_f] = t
        txt = 'HTTP %d %s %s %s' % (
            st, str(getattr(exc, 'relay_tabela', ''))[:40],
            str(getattr(exc, 'relay_codigo', ''))[:20],
            str(getattr(exc, 'relay_detalhe', ''))[:160])
        return bool(registra_erro(work_root, 'relay', 'RELAY_FALHA',
                                  type(exc).__name__, txt.strip(),
                                  agora=lambda: t))
    if _RELAY['falhas'] < limite:
        return False
    chave = ('relay', 'RELAY_OFF')
    if t - _ULT_EMISSAO.get(chave, -10 ** 9) < intervalo_s:
        return False
    _ULT_EMISSAO[chave] = t
    cod, _cl = classifica_excecao(exc)
    return bool(registra_erro(work_root, 'relay', 'RELAY_OFF',
                              type(exc).__name__,
                              'falhas seguidas: %d' % _RELAY['falhas'],
                              agora=lambda: t))


def relay_ok():
    _RELAY['falhas'] = 0
