"""v22x4 (decisão registrada aprovado (a); 02:20:42 projeto Supabase NOVO,
free sa-east-1, so para o Omni Day Trade): relay do painel Vercel.

PC OUTBOUND ONLY (nada de porta aberta no Windows): o runner empurra
status (resumo do ciclo, votos, erros/tracebacks REDIGIDOS) na tabela
odt_status e faz POLLING da tabela odt_commands; cada comando chega
ASSINADO (HMAC-SHA256 sobre ts.nonce.kind.payload canonico) e so e
executado com assinatura valida, janela de 300s e nonce inedito
(persistidos em relay-nonces.json do work_root). Comandos v1: 'stop'
(grava STOP_DONO persistente - a MESMA sentinela do botao PARAR
TUDO, so o dono remove) e 'resume' (remove STOP_DONO).

DEFAULT OFF: sem ODT_RELAY_ENABLED=1 o modulo nem abre socket.
Segredos NUNCA no Git: SUPABASE_URL, SUPABASE_RELAY_KEY (service
role) e ODT_RELAY_HMAC_SECRET vem de env/Credential Manager (o dono
provisiona de manha). Zero deps novas: REST puro via httpx.
Falha de rede/relay NUNCA derruba o ciclo: o loop absorve e segue.
"""
from __future__ import annotations

from contextlib import closing
import asyncio
import hashlib
import hmac
import json
import os
import re
import time
from pathlib import Path

from engine.ops.linkguard import is_link

from engine.storage.forex_operation_store import listar_json_ops
from engine.storage.forex_operation_json import (_FOREX_SYMBOLS,
                                                 normalize_operation)

JANELA_COMANDO_S = 300
# v22x37zd: ativar REAL por comando assinado vale so 120 s.
JANELA_REAL_S = 120
REAL_CONFIRMACAO = 'LIGAR REAL'
NONCES_MAX = 200
TEXTO_MAX = 500
TABELA_STATUS = 'odt_status'
_STATUS_ID = 1  # linha unica do status: UPSERT por PK (merge-duplicates)
TABELA_COMANDOS = 'odt_commands'

_RE_SEGREDO = re.compile(
    r'(sk-[A-Za-z0-9_\-]{8,}|eyJ[A-Za-z0-9_\-\.]{20,}|'
    r'Bearer\s+\S+|apikey["\s:=]+\S+)', re.IGNORECASE)


def sanitizar_erro(texto):
    """Redige padroes de chave/token e corta em TEXTO_MAX chars."""
    if type(texto) is not str:
        texto = repr(texto)
    limpo = _RE_SEGREDO.sub('***', texto).replace('\n', ' ').replace('\r', ' ')
    return limpo[:TEXTO_MAX]


def sanitizar_votos(votos):
    """v22x19 (Driver 08:06 achado 3): redige segredos nas STRINGS sem
    truncar a ESTRUTURA do JSON (o corte de 500c antes do json.loads
    quebrava o parse e derrubava a linha inteira de votos)."""
    if type(votos) is not dict:
        return {}
    limpo = {}
    for k, v in votos.items():
        chave = str(k)
        if type(v) is dict:
            limpo[chave] = sanitizar_votos(v)
        elif type(v) is str:
            limpo[chave] = _RE_SEGREDO.sub('***', v)[:TEXTO_MAX]
        elif type(v) in (int, float, bool) or v is None:
            limpo[chave] = v
        else:
            limpo[chave] = sanitizar_erro(repr(v))
    return limpo


def _canonico(payload):
    return json.dumps(payload if payload is not None else {},
                      ensure_ascii=True, allow_nan=False,
                      sort_keys=True, separators=(',', ':'))


def assinar_comando(segredo, ts, nonce, kind, payload):
    """HMAC-SHA256 hex sobre '<ts>.<nonce>.<kind>.<payload canonico>'."""
    if type(segredo) is not str or not segredo:
        raise ValueError('segredo do relay ausente')
    msg = (str(int(ts)) + '.' + str(nonce) + '.' + str(kind)
           + '.' + _canonico(payload))
    return hmac.new(segredo.encode('utf-8'), msg.encode('utf-8'),
                    hashlib.sha256).hexdigest()


def verificar_comando(segredo, row, *, agora=None, janela_s=JANELA_COMANDO_S,
                      nonces_vistos=()):
    """Valida assinatura + janela + nonce inedito. True = executavel."""
    if agora is None:
        agora = time.time
    if type(row) is not dict:
        return False
    try:
        ts = int(row.get('ts'))
        nonce = str(row.get('nonce'))
        kind = str(row.get('kind'))
        sig = str(row.get('sig'))
    except (TypeError, ValueError):
        return False
    # v22x36f (registroitem 1): set_stake = valor da entrada
    # pelo painel (DEMO muda direto; REAL segue so por clique humano).
    # v22x37zd: real_ativar / real_desativar (REAL pelo site).
    # v22x37ze: pause/unpause entram na lista (antes o site os enfileirava
    # mas o PC os descartava aqui; executar_comando ja os tratava).
    # item 9: set_limite_diario / set_limite_sessao = limites de perda
    # manuais pelo painel (mesma regra do stake: DEMO direto, REAL so
    # por clique humano, verificado em executar_comando).
    if kind not in ('stop', 'resume', 'pause', 'unpause', 'set_stake',
                    'set_limite_diario', 'set_limite_sessao',
                    'real_ativar', 'real_desativar',
                    'backtest') or not nonce or not sig:
        return False
    if kind == 'real_ativar':
        janela_s = min(float(janela_s), JANELA_REAL_S)
    if abs(float(agora()) - ts) > float(janela_s):
        return False
    if nonce in set(nonces_vistos):
        return False
    esperado = assinar_comando(segredo, ts, nonce, kind,
                               row.get('payload'))
    return hmac.compare_digest(sig, esperado)


def carregar_nonces(work_root):
    try:
        dados = json.loads((Path(work_root) / 'relay-nonces.json')
                           .read_text(encoding='utf-8'))
        if type(dados) is list:
            return [str(n) for n in dados][-NONCES_MAX:]
    except (OSError, ValueError):
        pass
    return []


def gravar_nonces(work_root, nonces):
    destino = Path(work_root) / 'relay-nonces.json'
    tmp = destino.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(list(nonces)[-NONCES_MAX:],
                              ensure_ascii=True), encoding='utf-8')
    tmp.replace(destino)


def _pin_do_cofre():
    """PIN (loginid da conta REAL) SO do cofre DPAPI do PC. Sem cofre,
    sem PIN ou erro = None (fail-closed). Nunca loga o valor."""
    try:
        import os
        from engine.ops.secret_store import SecretStore
        base = os.environ.get('OMNI_SECRET_DIR') or os.path.join(
            os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'),
            'OmniDayT', 'secrets')
        valor = SecretStore(base).load('real_pin')
        return valor.strip() if type(valor) is str and valor.strip() else None
    except Exception:
        return None


def _num_real(v):
    if type(v) is not str or re.fullmatch(
            r'[0-9]{1,6}(\.[0-9]{1,2})?', v) is None:
        return None
    n = float(v)
    return n if n > 0 else None


def _inicia_backtest(work_root, payload):
    """Botao 'Rodar backtest' (item 6). Processo separado e leve, so
    leitura do runner; escreve so em work/backtest/. payload:
    {'grafico': '0'|'1'} (string; grafico desligado por padrao)."""
    import subprocess
    import sys
    from engine.backtest import job
    g = payload.get('grafico') if type(payload) is dict else None
    if g not in ('0', '1', None):
        return 'backtest_recusado_formato'
    if job.rodando(work_root):
        return 'backtest_ja_rodando'
    kw = {}
    if os.name == 'nt':
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        kw = dict(creationflags=(subprocess.CREATE_NO_WINDOW
                                 | 0x00004000), startupinfo=si)
    cmd = [sys.executable, '-m', 'engine.backtest.job', str(work_root)]
    if g == '1':
        cmd.append('--grafico')
    job.grava_estado(work_root, {'estado': 'rodando', 'feito': 0,
                                 'total': len(job.PARES_25), 'par': None,
                                 'fase': 'inicio', 'grafico': g == '1',
                                 'iniciado': int(time.time()),
                                 'atualizado': int(time.time())})
    try:
        subprocess.Popen(cmd, cwd=str(Path(__file__).resolve().parents[2]),
                         stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **kw)
    except OSError:
        job.grava_estado(work_root, {'estado': 'erro', 'erro': 'spawn',
                                     'atualizado': int(time.time())})
        return 'backtest_falhou_spawn'
    return 'backtest_iniciado'


def _backtest_bloco(work_root):
    """Estado do backtest para o painel (progresso e, pronto, a tabela)."""
    try:
        from engine.backtest import job
        e = job.le_estado(work_root)
        if e is None:
            return None
        if e.get('estado') == 'rodando' and not job.rodando(work_root):
            e = dict(e, estado='erro', erro='travado')
        return json.loads(json.dumps(e, allow_nan=False))
    except Exception:
        return None


def _limite_valido(valor):
    """String de limite valida (item 9, mesmo formato do stake, nao
    vazio): 1-6 digitos, ate 2 casas, > 0. "" e lixo = False."""
    if type(valor) is not str or not valor:
        return False
    if re.fullmatch(r'[0-9]{1,6}(\.[0-9]{1,2})?', valor) is None:
        return False
    from decimal import Decimal, InvalidOperation
    try:
        numero = Decimal(valor)
    except InvalidOperation:
        return False
    return numero.is_finite() and numero > 0


def executar_comando(work_root, kind, payload=None, *, pin_loader=None):
    """stop grava STOP_DONO persistente. v22x19 (Driver 08:06 achado 5
    + sentinela sagrada): resume NUNCA remove STOP_DONO por fila
    externa - so o dono cria/remove. O ack registra a recusa."""
    from engine.application.forex_demo_stop_server import _gravar_stop_file
    stop_file = Path(work_root) / 'STOP_DONO'
    if kind == 'stop':
        _gravar_stop_file(stop_file)
        return 'stopped'
    if kind == 'resume':
        return 'resume_recusado_somente_dono'
    # v22x37zd (decisão registrada): REAL pelo site. O comando traz so
    # intencao + confirmacao dupla + stake + limite; o PIN NUNCA
    # trafega (vem do cofre do PC). Qualquer falha = nao ativa.
    if kind == 'real_desativar':
        from engine.ops import real_config
        real_config.desativar(work_root)
        return 'real_desativado'
    if kind == 'real_ativar':
        from engine.ops import real_config
        p = payload if type(payload) is dict else {}
        if (p.get('confirmacao_1') != REAL_CONFIRMACAO
                or p.get('confirmacao_2') != REAL_CONFIRMACAO
                or type(p.get('intencao_ts')) is not int):
            return 'real_recusado_sem_confirmacao_dupla'
        stake = _num_real(p.get('stake_usd'))
        limite = _num_real(p.get('limite_usd'))
        if stake is None or limite is None:
            return 'real_recusado_parametros'
        pin = (pin_loader or _pin_do_cofre)()
        if not pin:
            return 'real_recusado_sem_pin_no_cofre'
        try:
            real_config.ativar(stake, limite, pin, root=work_root)
            if not real_config.registrar_clique(work_root):
                real_config.desativar(work_root)
                return 'real_recusado_sem_sessao'
        except real_config.AtivacaoRecusada:
            return 'real_recusado_parametros'
        return 'real_ativado'
    if kind == 'backtest':
        return _inicia_backtest(work_root, payload)
    # v22x36d (decisão registrada): pausa NORMAL separada da emergencia.
    # STOP_DONO segue sagrado (so o dono cria/remove); PAUSA_NORMAL e
    # criada/removida pela fila assinada e so trava NOVAS entradas.
    if kind == 'pause':
        (Path(work_root) / 'PAUSA_NORMAL').write_text(
            'relay\n', encoding='utf-8')
        return 'paused'
    if kind == 'unpause':
        try:
            (Path(work_root) / 'PAUSA_NORMAL').unlink()
        except FileNotFoundError:
            pass
        return 'resumed'
    if kind == 'set_stake':
        # v22x36f: grava o stake PENDENTE (shape validado aqui; o
        # min/max real quem valida e a Deriv via proposal de leitura no
        # stake_watch do runner, que promove ou reverte). Comando
        # assinado (HMAC cobre o payload), entao o valor e autenticado.
        valor = None
        if type(payload) is dict:
            valor = payload.get('stake_usd')
        if type(valor) is not str or re.fullmatch(
                r'[0-9]{1,6}(\.[0-9]{1,2})?', valor) is None:
            return 'set_stake_recusado_formato'
        from decimal import Decimal, InvalidOperation
        try:
            numero = Decimal(valor)
        except InvalidOperation:
            return 'set_stake_recusado_formato'
        if not numero.is_finite() or numero <= 0:
            return 'set_stake_recusado_formato'
        cfg_path = Path(work_root) / 'odt-config.json'
        cfg = {}
        try:
            atual = json.loads(cfg_path.read_text(encoding='utf-8'))
            if type(atual) is dict:
                cfg = atual
        except (OSError, ValueError):
            pass
        cfg['stake_usd_pendente'] = valor
        tmp = cfg_path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(cfg, allow_nan=False, sort_keys=True),
                       encoding='utf-8')
        tmp.replace(cfg_path)
        return 'set_stake_pendente'
    if kind in ('set_limite_diario', 'set_limite_sessao'):
        # item 9: limite de perda manual (sessao ou diario) pelo painel.
        # Mesmo padrao do set_stake: grava o PENDENTE em odt-config.json
        # (atomico .json.tmp + replace); o runner (limit_watch) valida e
        # promove ou reverte. String vazia "" = limpar (desligar).
        # Fail-closed em 3 camadas: (1) formato; (2) REAL ativo exige
        # origem 'humano' (clique do dono no painel, nunca agente ou
        # automacao); (3) exclusividade — sessao e diario sao mutuamente
        # exclusivos (o motor recusa os dois juntos); o outro limite nao
        # pode estar ativo nem pendente (valor valido nao vazio).
        # Limpar ("") nunca e bloqueado pela exclusividade.
        diario = kind == 'set_limite_diario'
        chave = ('limite_perda_diaria_usd' if diario
                 else 'limite_perda_sessao_usd')
        chave_outro = ('limite_perda_sessao_usd' if diario
                       else 'limite_perda_diaria_usd')
        valor = None
        origem = None
        if type(payload) is dict:
            valor = payload.get(chave)
            origem = payload.get('origem')
        if type(valor) is not str or (valor != '' and not _limite_valido(valor)):
            return f'{kind}_recusado_formato'
        # (2) REAL ativo: so clique humano do dono no painel.
        from engine.ops import real_config
        real_ativo = real_config.ativo_e_valido(
            real_config.carregar(work_root))
        if real_ativo and origem != 'humano':
            return f'{kind}_recusado_real_sem_humano'
        cfg_path = Path(work_root) / 'odt-config.json'
        cfg = {}
        try:
            atual = json.loads(cfg_path.read_text(encoding='utf-8'))
            if type(atual) is dict:
                cfg = atual
        except (OSError, ValueError):
            pass
        # (3) exclusividade: o outro limite nao pode estar ativo nem
        # pendente (valor valido nao vazio). Limpar ("") nao conflita.
        if valor != '' and (_limite_valido(cfg.get(chave_outro))
                            or _limite_valido(cfg.get(chave_outro + '_pendente'))):
            return f'{kind}_recusado_exclusividade'
        cfg[chave + '_pendente'] = valor
        # issue 228: origem POR LIMITE (a global era ultima-escrita-ganha
        # e o runner nao sabia qual comando gravou o marcador). Sem
        # origem valida grava '' explicito: marcador velho do mesmo
        # limite nunca autoriza pendente novo. A global segue gravada
        # p/ runner antigo em atualizacao rolante.
        cfg[chave + '_origem'] = origem if type(origem) is str else ''
        if type(origem) is str:
            cfg['origem'] = origem
        tmp = cfg_path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(cfg, allow_nan=False, sort_keys=True),
                       encoding='utf-8')
        tmp.replace(cfg_path)
        return f'{kind}_pendente'
    raise ValueError('comando desconhecido')


def _ler_jsonl(root, nome, max_linhas, _chunk_bytes=262144):
    """Ultimas max_linhas linhas lendo so a cauda do arquivo.

    Item 31 (CPU do painel): o cycle-log cresce sem teto e o status
    e consultado em polling; ler o arquivo inteiro a cada chamada
    custava dezenas de MB de leitura e split por poll. A leitura
    comeca pela cauda e dobra o bloco ate reunir linhas bastantes
    ou chegar ao inicio; a primeira linha parcial do bloco e
    descartada. Arquivo ausente/ilegivel = [] (legado).
    """
    if not isinstance(max_linhas, int) or max_linhas <= 0:
        return []
    try:
        with open(Path(root) / nome, 'rb') as fh:
            fh.seek(0, 2)
            tamanho = fh.tell()
            bloco = max(1, int(_chunk_bytes))
            while True:
                inicio = max(0, tamanho - bloco)
                fh.seek(inicio)
                dados = fh.read()
                if inicio == 0 or dados.count(b'\n') > max_linhas:
                    break
                bloco *= 2
    except OSError:
        return []
    linhas = dados.decode('utf-8', errors='replace').splitlines()
    if inicio > 0 and linhas:
        linhas = linhas[1:]
    return linhas[-max_linhas:]


# Item 31 (CPU do painel): o polling de 5 s relia e reparseava a
# mesma cauda de 2000 linhas e varria todos os recibos de evidence
# a cada chamada, mesmo sem nada novo gravado. Cache por assinatura
# (mtime_ns + tamanho): arquivo mudou, rele; nao mudou, custo ~0.
# Nunca serve dado velho alem da assinatura conferida na chamada.
_CACHE_CAUDA = {}
_CACHE_ULTIMO_BUY = {}


def _assinatura(path):
    try:
        st = Path(path).stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _parseia_linhas(linhas):
    objetos = []
    for ln in linhas:
        try:
            d = json.loads(ln)
        except ValueError:
            d = None
        objetos.append(d if type(d) is dict else None)
    return objetos


def _cauda_parseada(root, nome, max_linhas):
    """(linhas cruas, objetos parseados alinhados) da cauda.

    Item 31: leitura incremental por offset. Arquivo parado = cache
    por assinatura; arquivo cresceu (append do runner) = le e
    parseia SO os bytes novos e apara para max_linhas; encolheu,
    rotacionou ou cresceu demais = relitura completa da cauda.
    Linha parcial no fim (escrita em curso) so entra quando o
    newline chega. Objeto invalido vira None na posicao, igual ao
    json.loads com continue dos chamadores."""
    path = Path(root) / nome
    chave = (str(path), max_linhas)
    sig = _assinatura(path)
    if sig is None:
        return [], []
    ant = _CACHE_CAUDA.get(chave)
    if ant is not None and ant[0] == sig:
        return ant[2], ant[3]
    tamanho = sig[1]
    if ant is not None:
        offset = ant[1]
        if offset <= tamanho <= offset + 8 * 1024 * 1024:
            # Continuidade provada por hash dos ultimos bytes antes
            # do offset: rewrite no mesmo inode (truncate+escreve)
            # nao passa por append.
            ini = max(0, offset - 4096)
            try:
                with open(path, 'rb') as fh:
                    fh.seek(ini)
                    bruto = fh.read()
            except OSError:
                bruto = None
            if bruto is not None and len(bruto) == tamanho - ini and \
                    hashlib.sha256(bruto[:offset - ini]).digest() == ant[4]:
                dados = bruto[offset - ini:]
                corte = dados.rfind(b'\n')
                if corte < 0:
                    # So linha parcial nova: nada completo ainda.
                    _CACHE_CAUDA[chave] = (sig, offset, ant[2], ant[3],
                                           ant[4])
                    return ant[2], ant[3]
                novas = dados[:corte].decode(
                    'utf-8', errors='replace').splitlines()
                linhas = (ant[2] + novas)[-max_linhas:]
                objetos = (ant[3] + _parseia_linhas(novas))[-max_linhas:]
                novo_offset = offset + corte + 1
                if _assinatura(path) == sig:
                    _CACHE_CAUDA.clear()
                    _CACHE_CAUDA[chave] = (
                        sig, novo_offset, linhas, objetos,
                        hashlib.sha256(
                            bruto[max(0, novo_offset - 4096) - ini:
                                  novo_offset - ini]).digest())
                return linhas, objetos
    linhas = _ler_jsonl(root, nome, max_linhas)
    # Offset incremental: fim da ultima linha completa do arquivo.
    # Linha parcial final (escrita em curso) fica fora ate completar,
    # senao entraria duas vezes quando o newline chegasse.
    offset = tamanho
    try:
        with open(path, 'rb') as fh:
            fh.seek(max(0, tamanho - 65536))
            dados = fh.read()
        corte = dados.rfind(b'\n')
        if corte >= 0:
            offset = max(0, tamanho - 65536) + corte + 1
        if dados and not dados.endswith(b'\n') and linhas:
            linhas = linhas[:-1]
    except OSError:
        offset = tamanho
    objetos = _parseia_linhas(linhas)
    if _assinatura(path) == sig:
        try:
            with open(path, 'rb') as fh:
                fh.seek(max(0, offset - 4096))
                prefixo = fh.read(offset - max(0, offset - 4096))
        except OSError:
            prefixo = b''
        _CACHE_CAUDA.clear()
        _CACHE_CAUDA[chave] = (sig, offset, linhas, objetos,
                               hashlib.sha256(prefixo).digest())
    return linhas, objetos


def _valida_decisao(d):
    """v22x36d (decisão registrada): uma entrada do Diario ao vivo a partir de
    uma linha de ciclo REAL (horario, par, acao CALL/PUT/recusa e
    motivo, recusas incluidas). ts_epoch int obrigatorio - linha sem
    horario gravado fica de fora, NUNCA estimado."""
    if type(d) is not dict:
        return None
    ts = d.get('ts_epoch')
    if type(ts) is not int or isinstance(ts, bool) or ts <= 0:
        return None
    symbol = d.get('symbol')
    if type(symbol) is not str or not symbol:
        return None
    approved = d.get('approved')
    direction = d.get('direction')
    if approved is True and direction in ('CALL', 'PUT'):
        acao = direction
    elif approved is False:
        acao = 'recusa'
    else:
        return None
    motivo = None
    for chave in ('gate_reason', 'result'):
        v = d.get(chave)
        if type(v) is str and v:
            motivo = sanitizar_erro(v)[:120]
            break
    # Rotulo do fallback (decisão registrada): o motivo mostra o
    # GATILHO (timer E-8s / fila esgotada); a marca de quorum forcado
    # segue como sufixo separado so quando o quorum foi forcado de
    # verdade. Sem gatilho registrado = texto legado 'FALLBACK_FORCADO'.
    gatilho = d.get('fallback_gatilho')
    if motivo == 'FALLBACK_FORCADO' and gatilho in (
            'timer_e8', 'fila_esgotada'):
        motivo = ('timer E-8s' if gatilho == 'timer_e8'
                  else 'fila esgotada') + ' (DEMO)'
    if approved is True:
        if d.get('quorum_forcado') == 'sim':
            motivo = ((motivo + ' ; ') if motivo else '') + \
                'quorum forcado (DEMO)'
        if d.get('payout_abaixo_piso') == 'sim':
            motivo = ((motivo + ' ; ') if motivo else '') + \
                'payout abaixo do piso (DEMO)'
    # bug 9 (auditoria): a decisao do Diario ia sem quorum - o painel
    # nao tinha como mostrar quantos agentes sustentaram a entrada.
    # quorum_dir (votos direcionais) tem precedencia sobre o quorum
    # legado (presencas); ausente/invalido = None, nunca estimado.
    quorum = None
    for chave in ('quorum_dir', 'quorum'):
        q = d.get(chave)
        if type(q) is int and not isinstance(q, bool) and 0 <= q <= 11:
            quorum = q
            break
    return {'ts': ts, 'symbol': symbol, 'acao': acao, 'motivo': motivo,
            'quorum': quorum,
            'quorum_forcado': d.get('quorum_forcado') == 'sim'}


_DESEMP_CACHE = {}


def _conta_fallback(componente, exc=None):
    """Conta um fallback silencioso em /saude (saude_fontes.fallback). Nunca levanta."""
    try:
        from engine.data import saude_fontes as _sf
        _sf.fallback(componente, exc)
    except Exception:
        return None


_ACERTO_CACHE = {}
_LAT_CACHE = {}
_CALIB_ESTAB_CACHE = {}

# Item 13 rev4 (fase A, ordem 03/12): medicao de latencia no status -
# SO MEDIR, sem mexer no runner: le timestamps ja gravados (signals/
# order_intents/orders) e agrega por engine.data.latencia_medicao.
LATENCIA_JANELA_OPS = 200        # ultimas ops DEMO compradas/liquidadas
LATENCIA_P95_TOTAL_ALERTA_S = 3.0  # p95 sinal->preenchimento: alerta
# Re-tenta a chave 'latencia' no upsert a cada ~1h enquanto a coluna nao
# existe na base: volta sozinho depois que a migration e aplicada (ordem
# registrada 03/12). offsets['latencia_sem_coluna'] guarda a epoch da
# ultima vez que a base recusou a chave (PGRST204).
LATENCIA_SEM_COLUNA_RETRY_S = 3600
# (valor INICIAL aprovado 03/12; recalibrar com o p95 real do soak DEMO)
# Chaves ADITIVAS do status (item 13 latencia, item 16 exposicao_moeda,
# item 12 calibracao_estabilidade, item 9 limites de perda + real_ativo):
# se a base ainda nao tem a coluna (PGRST204), o loop do relay refaz o
# upsert sem ela e lembra nos offsets; volta sozinha apos a migration.
_CHAVES_ADITIVAS_SEM_COLUNA = ('latencia', 'exposicao_moeda',
                                'calibracao_estabilidade',
                                'limite_perda_diaria_usd',
                                'limite_perda_diaria_usd_pendente',
                                'limite_perda_sessao_usd',
                                'limite_perda_sessao_usd_pendente',
                                'real_ativo', 'rede', 'rede_desde', 'halt_details',
                                'cerebro_versao', 'cerebro_prova',
                                'cerebro_troca', 'licoes', 'warming_up',
                                # bug 14 (auditoria): stop_dono estava no
                                # contrato (odt_status_colunas.json) sem
                                # migration que criasse a coluna; o
                                # PGRST204 derrubava o ciclo inteiro do
                                # relay (heartbeat + comandos) a cada 15 s.
                                'stop_dono',
                                # parcial bug 9: par da linha de votos;
                                # migration no repo, aplicacao pendente
                                # de go - sem a coluna, remove e segue.
                                'agentes_par',
                                # bug 9: quorum_dir da linha de votos;
                                # sem a coluna, remove e segue.
                                'agentes_quorum_dir')
# bug 14: alem da lista acima, QUALQUER chave do status nomeada num
# PGRST204 (coluna ausente na base) e removida e o upsert refeito -
# uma coluna faltante nunca mais congela o heartbeat. So id/ts_epoch
# sao essenciais (sem eles nao ha upsert nem prova de heartbeat).
_CHAVES_ESSENCIAIS_STATUS = frozenset(('id', 'ts_epoch'))


def _coluna_pgrst204(detalhe, status):
    """Nome da coluna ausente citado no PGRST204, se for chave removivel
    do status. Formato PostgREST: Could not find the 'x' column of
    'odt_status' in the schema cache. None = nao tratar aqui."""
    m = re.search(r"Could not find the '([a-z][a-z0-9_]*)' column",
                  detalhe or '')
    if m is None:
        return None
    coluna = m.group(1)
    if coluna in _CHAVES_ESSENCIAIS_STATUS or coluna not in status:
        return None
    return coluna


def _exposicao_moeda(db_path):
    """Item 16 (fase 2): mapa {moeda: exposicao liquida} das ordens
    abertas DEMO (só leitura, via engine/storage/exposicao_moeda.py).
    db_path None/ausente ou falha = None (a UI nao mostra a secao),
    nunca derruba o status."""
    if not db_path:
        return None
    try:
        from engine.storage.exposicao_moeda import exposicao_atual
        return exposicao_atual(str(db_path), 'DEMO')
    except Exception:
        return None


def _latencia_cache(db_path, agora):
    """Item 13 rev4 (fase A): p50/p95 por etapa da compra (borda ->
    intencao -> preenchimento + slippage) nas ultimas LATENCIA_JANELA_OPS
    ops, SOMENTE LEITURA (sqlite mode=ro), cache 60 s como
    _acerto_cache. Origem separada (item A): so conta='DEMO' e estados
    bought/settled. Par intencao<->ordem por contract_id; contrato
    ausente de qualquer lado = op fora (fail-closed, nunca inventa).
    db_path None/ausente ou falha = None com fallback contado, nunca
    derruba o status.
    RESOLUCAO (condicao registrada 03/12): signals.epoch e epoch_open sao
    SEGUNDOS inteiros; created_ms e MILISSEGUNDOS (dividido por 1000 so
    dentro do modulo). borda_intencao_s e o total tem precisao de ~1 s
    (p50 abaixo de ~1 s e IMPRECISO - leitura de ordem, nao de
    fracasso); intencao_preenchimento_s herda a precisao de ms da
    intencao. LATENCIA_P95_TOTAL_ALERTA_S=3.0 e o valor INICIAL;
    recalibrar com o p95 real do soak DEMO."""
    chave = str(db_path)
    ant = _LAT_CACHE.get(chave)
    if ant is not None and 0 <= agora - ant[0] < 60:
        return ant[1]
    out = None
    try:
        if db_path:
            from engine.data.latencia_medicao import resumo
            from scripts.acerto_direcional import _ro
            conn = _ro(str(db_path))
            try:
                rows = conn.execute(
                    'SELECT s.epoch, i.created_ms, o.epoch_open,'
                    ' i.ask_price, o.buy_price'
                    ' FROM order_intents i'
                    ' JOIN decisions d ON d.id = i.decision_id'
                    ' JOIN signals s ON s.id = d.signal_id'
                    ' JOIN orders o ON o.decision_id = i.decision_id'
                    ' AND o.contract_id = i.contract_id'
                    " WHERE i.state IN ('bought','settled')"
                    " AND d.conta = 'DEMO'"
                    ' ORDER BY i.created_ms DESC LIMIT ?',
                    (LATENCIA_JANELA_OPS,)).fetchall()
            finally:
                conn.close()
            regs = [{'signal_epoch': r[0], 'intent_ms': r[1],
                     'fill_epoch': r[2], 'ask_price': r[3],
                     'buy_price': r[4]} for r in rows]
            por_etapa = resumo(regs)
            n_reg = por_etapa.pop('registros')
            # total sinal->preenchimento pela MESMA matematica pinada do
            # modulo: com intent_ms=0, intencao_preenchimento_s =
            # fill_epoch - 0 = total. Colunas NOT NULL: sem None aqui.
            tot = resumo([{'intent_ms': 0, 'fill_epoch': r[2] - r[0]}
                          for r in rows])['intencao_preenchimento_s']
            p95 = None if tot is None else tot.get('p95')
            out = {'janela_ops': n_reg, 'por_etapa': por_etapa,
                   'total': tot,
                   'alerta_p95_total_s': LATENCIA_P95_TOTAL_ALERTA_S,
                   'alerta': (None if p95 is None else
                              p95 > LATENCIA_P95_TOTAL_ALERTA_S),
                   'conta': 'DEMO'}
            out = json.loads(json.dumps(out, allow_nan=False))
    except Exception as _e:
        _conta_fallback('latencia_medicao', _e)
        out = None
    _LAT_CACHE[chave] = (agora, out)
    return out


def _acerto_cache(db_path, agora):
    # A5 (dono, 1o update): medidor de acerto direcional do painel,
    # SOMENTE LEITURA (sqlite mode=ro), cache de 60 s como _desempenho_cache.
    # Reusa scripts/acerto_direcional.py (pacote7) sem mover codigo (C5).
    # db_path None/ausente = None (a UI nao mostra); falha = None com
    # fallback contado, nunca derruba o status.
    # item 2 (recortes par/hora/direcao/agente na leitura final;
    # reuso analysis.medicao, C5).
    chave = str(db_path)
    ant = _ACERTO_CACHE.get(chave)
    if ant is not None and 0 <= agora - ant[0] < 60:
        return ant[1]
    out = None
    try:
        if db_path:
            from analysis.medicao import gerar_relatorio
            from scripts.acerto_direcional import (
                AVISO, _ro, avalia, carrega_sinais, relatorio,
                relatorio_sombras)
            conn = _ro(str(db_path))
            try:
                itens = avalia(conn, carrega_sinais(conn))
                sombras = relatorio_sombras(conn)
            finally:
                conn.close()
            rel = relatorio(itens)
            out = {'total': rel['total'], 'aviso': AVISO,
                   'por_motivo_sombra_3b': sombras,
                   'recortes': gerar_relatorio(str(db_path))}
            out = json.loads(json.dumps(out, allow_nan=False))
    except Exception as _e:
        _conta_fallback('acerto_direcional', _e)
        out = None
    _ACERTO_CACHE[chave] = (agora, out)
    return out


def _desempenho_cache(work_root, agora):
    chave = str(work_root)
    ant = _DESEMP_CACHE.get(chave)
    if ant is not None and 0 <= agora - ant[0] < 60:
        return ant[1]
    try:
        from engine import reporting_desempenho as rd
        leg = Path(work_root) / 'legado' / 'ops'
        r = rd.resumo(Path(work_root) / 'ops',
                      leg if leg.is_dir() else None)
        cu = r['curva']
        out = {'por_conta': r['por_conta'],
               'curva': {'janela': cu['janela'], 'total': cu['total'],
                         'breakeven': cu['breakeven'],
                         'pontos': [round(p['acerto'], 4)
                                    for p in cu['pontos'][-60:]]},
               'calibracao': [{'faixa': list(b['faixa']), 'n': b['n'],
                               'conf_media': b['conf_media'],
                               'acerto': b['acerto']}
                              for b in r['calibracao']],
               'placar_real': r['placar_real'],
               'alerta_queda': {'alerta': r['alerta_queda']['alerta'],
                                'motivo': r['alerta_queda']['motivo']}}
        out = json.loads(json.dumps(out, allow_nan=False))
    except Exception as _e:
        _conta_fallback('desempenho', _e)
        out = None
    _DESEMP_CACHE[chave] = (agora, out)
    return out


# Ciclo noturno (#342 motor / #349 painel): versao, prova e troca do
# cerebro no status do relay. Fonte: cerebro_nocturno.json no work_root,
# com os objetos internos do contrato (active/proof/switch); validado por
# memory_runtime.build_nightly_contract, a MESMA validacao estrita da
# #342 (datas UTC inteiras, ultima_troca omitida sem historico, metricas
# pareadas). Decisao do dono: enquanto NAO houver registro valido
# de versao (arquivo ausente, deformado, leitura falha ou sem active
# valido), as tres chaves sao OMITIDAS do odt_status - sem null solto e
# sem sem_dados - e o painel fica oculto (fail-closed; arquivo deformado
# conta fallback em /saude). A partir do primeiro registro valido,
# cerebro_troca e obrigatorio e nunca null, no contrato da #342
# (ultima_troca omitida sem historico). Nunca inventa versao nem prova.
# Cache de 60 s como os demais.
_CEREBRO_CACHE = {}
_LICOES_TETO = 20


def _cerebro_nocturno_cache(work_root, agora):
    chave = str(work_root)
    ant = _CEREBRO_CACHE.get(chave)
    if ant is not None and 0 <= agora - ant[0] < 60:
        return ant[1]
    pub = {}
    try:
        from engine.agents.memory_runtime import build_nightly_contract
        arq = Path(work_root) / 'cerebro_nocturno.json'
        if arq.is_file():
            estado = json.loads(arq.read_text(encoding='utf-8'))
            if (type(estado) is not dict
                    or not set(estado) <= {'active', 'proof', 'switch'}):
                raise ValueError('invalid_cerebro_estado_fields')
            out = build_nightly_contract(environment='demo',
                                         active=estado.get('active'),
                                         proof=estado.get('proof'),
                                         switch=estado.get('switch'))
            # Sem registro valido de versao: omite as tres chaves
            # (painel oculto ate o primeiro registro, decisao do dono).
            if 'cerebro_versao' in out:
                pub = {k: out[k] for k in ('cerebro_versao',
                                           'cerebro_prova',
                                           'cerebro_troca') if k in out}
    except Exception as _e:
        _conta_fallback('cerebro_nocturno', _e)
        pub = {}
    _CEREBRO_CACHE[chave] = (agora, pub)
    return pub


def _licoes(db_path):
    """Ciclo noturno (#340 motor / PR 3 do painel): licoes da reflexao
    noturna no status do relay. Fonte: tabela nightly_lessons do ledger
    (a MESMA base do motor), na operacao mais recente com licoes,
    exportada por memory_runtime._export_nightly_lessons — a MESMA
    validacao estrita da #340 (11 papeis, allowlist fixa de textos de
    reflexao, data de criacao UTC inteira). O relay NAO confia no
    painel para cortar: re-ordena por data desc com desempate
    deterministico, deduplica por agente+data+texto e corta em 20 aqui.
    O bloco e reescrito inteiro a cada ciclo: SEM cache — recomputado
    da base em todo montar_status — e publicado como null quando vazio,
    porque o upsert merge do PostgREST so atualiza as colunas enviadas:
    chave omitida deixaria o bloco ANTERIOR persistido (stale); o null
    apaga e o painel fica oculto (validarLicoes(null) = null).
    Falha de leitura = None com fallback contado em /saude. Nunca
    inventa licao."""
    out = None
    try:
        if db_path:
            from types import SimpleNamespace
            from engine.agents.memory_runtime import _export_nightly_lessons
            from scripts.acerto_direcional import _ro
            conn = _ro(str(db_path))
            try:
                row = conn.execute(
                    "SELECT trade_id FROM nightly_lessons "
                    "WHERE typeof(created_ts) = 'integer' "
                    "ORDER BY created_ts DESC, lesson_id ASC LIMIT 1"
                ).fetchone()
                if row is not None:
                    bruto = _export_nightly_lessons(
                        SimpleNamespace(conn=conn), row[0])
                    vistos = set()
                    dedup = []
                    for item in bruto:
                        chave_item = (item['agente'], item['data'],
                                      item['texto'])
                        if chave_item in vistos:
                            continue
                        vistos.add(chave_item)
                        dedup.append(item)
                    dedup.sort(key=lambda i: (-i['data'], i['agente'],
                                              i['texto']))
                    if dedup:
                        out = dedup[:_LICOES_TETO]
            finally:
                conn.close()
            if out is not None:
                out = json.loads(json.dumps(out, allow_nan=False))
    except Exception as _e:
        _conta_fallback('licoes_relay', _e)
        out = None
    return out


def _calibracao_estabilidade_cache(work_root, agora):
    """Item 12: veredito da estabilidade da calibracao confianca x
    acerto (split-half fora da amostra + consistencia com o medidor),
    SOMENTE LEITURA dos espelhos JSON (a mesma fonte do medidor),
    cache de 60 s como _desempenho_cache. Populacao DEMO executada
    (a mesma do mapa de decisao 3B; REAL fora, legado fora).
    Sem amostra minima ou falha = None (a UI nao mostra a secao),
    nunca derruba o status."""
    chave = str(work_root)
    ant = _CALIB_ESTAB_CACHE.get(chave)
    if ant is not None and 0 <= agora - ant[0] < 60:
        return ant[1]
    out = None
    try:
        from engine import reporting_desempenho as rd
        from engine.data.calibracao_estabilidade import valida_calibracao
        leg = Path(work_root) / 'legado' / 'ops'
        ops = rd.carregar_ops(Path(work_root) / 'ops',
                              leg if leg.is_dir() else None)
        liq = [d for d in rd.liquidadas(ops)
               if d.get('origem') == 'DEMO']
        out = valida_calibracao(liq)
        if out is not None:
            out = json.loads(json.dumps(out, allow_nan=False))
    except Exception as _e:
        _conta_fallback('calibracao_estabilidade', _e)
        out = None
    _CALIB_ESTAB_CACHE[chave] = (agora, out)
    return out


def montar_status(work_root, *, utc=None, max_linhas=5, db_path=None):
    """Resumo do estado p/ o painel (decisão registrada): heartbeat
    (ts_epoch), par e agentes (votos) da ultima borda, saldo DEMO
    (quando o runner grava saldo.json), STOP_DONO e as caudas
    redigidas. NUNCA chave, prompt nem corpo cru."""
    if utc is None:
        utc = time.time
    # work_root pode chegar como str (env do painel); os blocos abaixo usam
    # work_root / 'x' e falhavam em silencio (aprendizado/pesos = None).
    work_root = Path(work_root)
    root = Path(work_root)
    # Parcial bug 9 (campo build 603): 200 linhas nao bastavam no
    # universo de 25 pares - uma borda grava dispatch/recusa/resumo
    # por par e empurra a linha de votos para fora da janela, entao
    # agentes oscilava {} <-> votos entre polls. Uma leitura so da
    # cauda (2000 linhas) alimenta resumo, votos e decisoes.
    cauda, objetos = _cauda_parseada(root, 'cycle-log.jsonl', 2000)
    linhas = [sanitizar_erro(ln) for ln in cauda[-max_linhas:]] \
        if max_linhas else []
    erros = [sanitizar_erro(ln)
             for ln in _ler_jsonl(root, 'invalid-responses.jsonl',
                                  max_linhas)]
    par = None
    agentes = {}
    agentes_par = None
    agentes_quorum_dir = None
    motivos = {}
    warming_up = {}
    tokei = None
    atlas = None
    # v22x23 (Driver 09:29): sem break precoce - a ultima linha de
    # dispatch nao carrega votes e zerava agentes={}. agentes da
    # mais nova COM votos reais; agentes_par e o par DESSA linha
    # (voto de outro par nunca e atribuido ao par exibido) e par
    # acompanha os votos quando eles existem.
    for d in reversed(objetos):
        if d is None or 'symbol' not in d:
            continue
        if par is None:
            par = d.get('symbol')
        v = d.get('votes')
        if type(v) is dict and v:
            agentes_par = d.get('symbol') \
                if type(d.get('symbol')) is str else None
            if agentes_par:
                par = agentes_par
            # Bug 9: numerador do quorum e o quorum_dir do backend na
            # MESMA linha dos votos. O painel nao reconta agentes por
            # papel (gate/modificador direcionais contam no backend).
            _qd = d.get('quorum_dir')
            agentes_quorum_dir = _qd if type(_qd) is int and \
                not isinstance(_qd, bool) and 0 <= _qd <= 11 else None
            # bug 9 (auditoria): a confianca do voto era descartada aqui
            # (so a action viajava) e a bolha do agente nunca mostrava o
            # numero no caminho relay. Com confianca valida o valor vira
            # {action, confidence} (o adapter do painel ja le os dois
            # formatos); sem confianca segue a string legada.
            agentes = {}
            for k, vv in v.items():
                acao = vv.get('action') if type(vv) is dict else None
                if acao is None and type(vv) is dict:
                    acao = vv.get('direction')
                conf = vv.get('confidence') if type(vv) is dict else None
                if (type(conf) in (int, float)
                        and not isinstance(conf, bool)
                        and 0 <= conf <= 1):
                    agentes[str(k)] = {'action': acao,
                                       'confidence': float(conf)}
                else:
                    agentes[str(k)] = acao
            # v22x36f (fila Driver item 3): motivo (reason_code) por
            # voto, chave ADITIVA - o mapa 'agentes' legado segue
            # byte-identico; so entram codigos curtos sanitizados
            # (NUNCA rationale/texto cru do modelo).
            motivos = {}
            for k, vv in v.items():
                if type(vv) is not dict:
                    continue
                rc = vv.get('reason_code')
                if type(rc) is str and rc:
                    motivos[str(k)] = sanitizar_erro(rc)[:64]
            # v22x36b (decisão registrada item 6): a leitura do gate Tokei
            # vem da MESMA linha dos votos (campo proprio, nao voto).
            tokei = _valida_tokei(d.get('tokei'))
            # update1 (passo 3, Quadro 30/11): telemetria Atlas da
            # MESMA linha dos votos (ajuste pos-direcao registrado
            # pelo journal); ausente/invalida = None (aguardando).
            atlas = _valida_atlas(d.get('atlas'), d.get('ts_epoch'))
            # Pacote 6: campo ADITIVO warming_up {par: 'n/50'} (so existe na
            # linha com ODT_WARMING_UP_ESTADO=1); so formato curto valido.
            _wu = d.get('warming_up')
            if type(_wu) is dict:
                warming_up = {str(k)[:32]: v for k, v in _wu.items()
                              if type(v) is str
                              and re.fullmatch(r'\d{1,3}/\d{1,3}', v)}
            break
    saldo = None
    saldo_json = None
    if os.environ.get('ODT_SALDO_JSON') == '1':
        # pacote 7: saldo.json do runner com ts_epoch; velho (> 10 min)
        # = sem dado. A precedencia contra o recibo do BUY e abaixo.
        from engine.ops.saldo_json import le_saldo
        saldo_json = le_saldo(root, agora=utc())
        if saldo_json is None and os.environ.get('ODT_SALDO_ULTIMO') == '1':
            # pacote 7 (decisao do usuario 30/11): velho = mostra o ULTIMO
            # saldo conhecido COM o horario; sem dado so se nunca houve
            from engine.ops.saldo_json import ultimo_saldo
            saldo_json = ultimo_saldo(root)
    else:
        try:
            d = json.loads((root / 'saldo.json').read_text(encoding='utf-8'))
            if type(d) is dict and type(d.get('saldo_demo')) in (int, float):
                saldo = d['saldo_demo']
        except (OSError, ValueError):
            pass
    # v22x24 (decisão registrada): o estado observavel vem do
    # state.json que o LAUNCHER grava (atomico, a cada poucos
    # segundos); o runner fica INTOCADO. Arquivo ausente/velho =
    # sem_dado; as sentinelas tem prioridade e NUNCA sao lidas do
    # arquivo (STOP_DONO so o dono cria/remove).
    from engine.storage.halt_status import halt_diagnostics
    halt = (root / 'HALT_SISTEMA').exists()
    stop = (root / 'STOP_DONO').exists()
    arq = _estado_runner_json(work_root, utc=utc)
    _conta_launcher = arq.get('conta') if arq is not None else None
    if halt:
        estado_robo = 'halt'
    elif stop:
        estado_robo = 'pausado'
    elif arq is not None and arq.get('status') in ('operando', 'pausado'):
        estado_robo = arq['status']
    else:
        estado_robo = 'sem_dado'
    conta = (arq.get('conta') if (arq is not None
                                  and arq.get('conta') == 'DEMO') else None)
    candles = _valida_candles(arq.get('candles') if arq else None)
    stats_dia = _valida_stats_dia(arq.get('stats_dia') if arq else None)
    stats_dia_real = _valida_stats_dia(
        arq.get('stats_dia_real') if arq else None)
    aberto_real = None
    if arq is not None and type(arq.get('contrato_aberto_real')) is dict:
        _cr = arq['contrato_aberto_real']
        if (type(_cr.get('contract_id')) is int
                and _cr.get('direction') in ('CALL', 'PUT')):
            aberto_real = _cr
    aberto = None
    if arq is not None and type(arq.get('contrato_aberto')) is dict:
        cand = arq['contrato_aberto']
        if (type(cand.get('contract_id')) is int
                and cand.get('direction') in ('CALL', 'PUT')):
            aberto = cand
    # v22x36d (decisão registrada): Diario ao vivo - ultimas 8 decisoes reais
    # (entradas CALL/PUT e recusas) com horario gravado na linha.
    decisoes = []
    for d in reversed(objetos):
        if d is None:
            continue
        dec = _valida_decisao(d)
        if dec is not None:
            decisoes.append(dec)
        if len(decisoes) >= 8:
            break
    # v22x36f (registroitem 1): valor da entrada configurado
    # (ativo + pendente de validacao pela Deriv), lido do odt-config.json
    # que o runner grava; ausente = '1' (default legado).
    # item 9: limites de perda (sessao + diario), ativo + pendente;
    # ausente = None (desligado). 'real_ativo' = REAL ativo na sessao
    # atual (mesma fonte que o runner usa); ausente/erro = False.
    stake_usd = '1'
    stake_pendente = None
    limite_diario = None
    limite_diario_pendente = None
    limite_sessao = None
    limite_sessao_pendente = None
    real_ativo = False
    try:
        cfg = json.loads((root / 'odt-config.json').read_text(
            encoding='utf-8'))
        if type(cfg) is dict:
            if (type(cfg.get('stake_usd')) is str and re.fullmatch(
                    r'[0-9]{1,6}(\.[0-9]{1,2})?', cfg['stake_usd'])):
                stake_usd = cfg['stake_usd']
            if (type(cfg.get('stake_usd_pendente')) is str and re.fullmatch(
                    r'[0-9]{1,6}(\.[0-9]{1,2})?', cfg['stake_usd_pendente'])):
                stake_pendente = cfg['stake_usd_pendente']
            if _limite_valido(cfg.get('limite_perda_diaria_usd')):
                limite_diario = cfg['limite_perda_diaria_usd']
            if _limite_valido(cfg.get('limite_perda_diaria_usd_pendente')):
                limite_diario_pendente = cfg['limite_perda_diaria_usd_pendente']
            if _limite_valido(cfg.get('limite_perda_sessao_usd')):
                limite_sessao = cfg['limite_perda_sessao_usd']
            if _limite_valido(cfg.get('limite_perda_sessao_usd_pendente')):
                limite_sessao_pendente = cfg['limite_perda_sessao_usd_pendente']
    except (OSError, ValueError):
        pass
    try:
        from engine.ops import real_config
        real_ativo = bool(real_config.ativo_e_valido(
            real_config.carregar(work_root)))
    except Exception:
        real_ativo = False
    ultimo = _ultimo_buy(work_root)
    # v22x29 (decisão registrada): sem saldo.json, o saldo DEMO vem do
    # balance_after do recibo do ultimo BUY (fonte real, mesma leitura).
    if saldo_json is not None:
        _pt = (ultimo or {}).get('purchase_time') if type(ultimo) is dict else None
        if type(_pt) is not int or saldo_json[1] >= _pt:
            saldo = saldo_json[0]
    saldo_ts = saldo_json[1] if (saldo_json is not None
                                 and saldo == saldo_json[0]) else None
    if saldo is None and type(ultimo) is dict:
        v = ultimo.get('balance_after')
        if type(v) in (int, float) and not isinstance(v, bool):
            saldo = float(v)
    # v22x36f (decisão registrada, aprovado 12:40): peso aprendido por agente
    # (Beta encolhido, piso 0.5/teto 1.5) mostrado no painel; so com
    # aprendizado LIGADO (mesma flag do runner). Ausente = None (a UI
    # nao mostra peso, nunca inventa).
    agentes_pesos = None
    if os.environ.get('ODT_APRENDIZADO_LLM') == '1':
        try:
            from engine.data.agent_learning import learned_weights
            from engine.agents.directional_contract import AGENT_IDS
            pesos = learned_weights(work_root / 'agents-memory', AGENT_IDS)
            agentes_pesos = {
                a: round(info['weight'], 4)
                for a, info in pesos.items()
                if info['hits'] + info['misses'] > 0} or None
        except Exception:
            agentes_pesos = None
    # v22x36f painel 'o que aprendeu' (decisão registrada, fila 13:48):
    # bloco SOMENTE LEITURA com os pesos aprendidos por indicador
    # (Beta encolhido), os priors do estudo de base M15 na hora GMT
    # atual por par e os fatores de vol do ranking por par. So com
    # ODT_APRENDIZADO_NUMERICO=1; qualquer falha = None (chave some,
    # a UI nunca inventa). So numeros; NUNCA texto de modelo.
    aprendizado = None
    if os.environ.get('ODT_APRENDIZADO_NUMERICO') == '1':
        try:
            from engine.data.numeric_learning import (
                pesos_features_tecnicas)
            from engine.data.base_study import priors_da_base
            from engine.data.forex_pair_ranking import fator_vol_ranking
            feats = {f: round(info['weight'], 4)
                     for f, info in pesos_features_tecnicas(
                         work_root / 'agents-memory').items()
                     if info['hits'] + info['misses'] > 0}
            hora = (int(utc()) // 3600) % 24
            priors = {}
            pasta_b = Path(work_root) / 'base-study'
            if pasta_b.is_dir():
                for arq in sorted(pasta_b.glob('*.json')):
                    try:
                        doc = json.loads(arq.read_text(encoding='utf-8'))
                        estudo = {}
                        for chave, cel in (doc.get('study') or {}).items():
                            h_s, nome = str(chave).split('|', 1)
                            if (type(cel) is dict
                                    and type(cel.get('rate')) is float):
                                estudo[(int(h_s), nome)] = cel
                        p = priors_da_base(estudo, hora)
                        if p:
                            priors[arq.stem] = {
                                k: round(v, 4) for k, v in p.items()}
                    except Exception:
                        continue
            vols = {}
            pasta_h = Path(work_root) / 'azathoth-hist'
            if pasta_h.is_dir():
                for arq in sorted(pasta_h.glob('*.json')):
                    try:
                        doc = json.loads(arq.read_text(encoding='utf-8'))
                        closes = [float(pr[1])
                                  for pr in (doc.get('candles') or [])
                                  if type(pr) is list and len(pr) == 2
                                  and type(pr[1]) in (int, float)
                                  and not isinstance(pr[1], bool)
                                  and pr[1] > 0]
                        if len(closes) >= 31:
                            r = [c / q - 1.0 for c, q in
                                 zip(closes[1:], closes[:-1])]
                            f = fator_vol_ranking(r)
                            if f < 1.0:
                                vols[arq.stem] = round(f, 4)
                    except Exception:
                        continue
            bloco = {}
            if feats:
                bloco['features'] = feats
            if priors:
                bloco['priors_base'] = priors
            if vols:
                bloco['vol_fatores'] = vols
            if os.environ.get('ODT_ANTI_OVERFIT') == '1':
                # registro somente leitura de cada encolhimento do
                # anti_overfit (feature, w antes/depois, z); lista vazia
                # = agiu em nada (visivel no soak).
                try:
                    from engine.application.forex_demo_anti_overfitting import (
                        encolhimentos)
                    from engine.data.numeric_learning import feature_hit_stats
                    _pw = pesos_features_tecnicas(work_root / 'agents-memory')
                    bloco['anti_overfit'] = {'encolhidos': encolhimentos(
                        _pw, feature_hit_stats(
                            work_root / 'agents-memory', ultimas_n=50))}
                except Exception as _e:
                    _conta_fallback('anti_overfit', _e)
            aprendizado = bloco or None
        except Exception as _e:
            _conta_fallback('aprendizado', _e)
            aprendizado = None
    # item 5 (decisão registrada): desempenho DEMO+REAL (curva 50 ops, calibracao,
    # placar X/200, alerta de queda). SOMENTE LEITURA, so numeros, com cache
    # de 60 s (le os espelhos JSON); falha = None (a UI nao mostra).
    desempenho = _desempenho_cache(work_root, int(utc()))
    _rl = False
    try:
        _d = json.loads((root / 'real-leitura.json').read_text(
            encoding='utf-8'))
        _rl = type(_d) is dict and _d.get('real_somente_leitura') is True
    except (OSError, ValueError):
        _rl = False
    _demo_halt = not (_rl or _conta_launcher == 'REAL')
    halt_code, halt_details = halt_diagnostics(root, demo_details=_demo_halt)
    _cerebro = _cerebro_nocturno_cache(work_root, int(utc()))
    _status = {'ts_epoch': int(utc()),
            'real_somente_leitura': _rl,
            'aprendizado': aprendizado,
            'desempenho': desempenho,
            'backtest': _backtest_bloco(root),
            'par': par,
            'saldo_demo': saldo,
            'stop_dono': stop,
            'estado_robo': estado_robo,
            'halt_reason': halt_code,
            'halt_details': halt_details if halt and _demo_halt else None,
            'conta': conta,
            'conta_demo_autenticada': True if ultimo else None,
            'contrato_aberto': aberto,
            'candles': candles,
            'stats_dia': stats_dia,
            'stats_dia_real': stats_dia_real,
            'contrato_aberto_real': aberto_real,
            'ultimo_buy': ultimo,
            'agentes': agentes,
            # Parcial bug 9: par da linha de votos (aditivo; sem a
            # coluna na base o PGRST204 remove a chave e o painel
            # usa 'par', que acompanha os votos).
            'agentes_par': agentes_par,
            'agentes_quorum_dir': agentes_quorum_dir,
            'agentes_motivos': motivos,
            'agentes_pesos': agentes_pesos,
            'tokei': tokei,
            # update1 (passo 3): chave ADITIVA; None = a UI mostra
            # 'aguardando', NUNCA inventa ajuste.
            'atlas': atlas,
            # update1 (passo 3, Quadro 30/11 linha 25): chave ADITIVA;
            # None = a UI mostra 'aguardando', NUNCA inventa estado.
            'saude_fontes': _valida_saude_fontes(work_root),
            'decisoes': decisoes,
            'stake_usd': stake_usd,
            'stake_usd_pendente': stake_pendente,
            # item 9: limites de perda (ativo + pendente) e REAL ativo;
            # chaves ADITIVAS, None = desligado / sem dado (a UI nao inventa).
            'limite_perda_diaria_usd': limite_diario,
            'limite_perda_diaria_usd_pendente': limite_diario_pendente,
            'limite_perda_sessao_usd': limite_sessao,
            'limite_perda_sessao_usd_pendente': limite_sessao_pendente,
            'real_ativo': real_ativo,
            'cycle_log_tail': linhas,
            'erros_recentes': erros,
            # A5 (dono, 1o update): chave ADITIVA; None quando o relay
            # nao recebe db_path (instalado antigo) ou a leitura falha -
            # a UI nao mostra a secao, nunca inventa numero.
            'acerto_direcional': _acerto_cache(db_path, int(utc())),
            # Item 13 rev4 (fase A): chave ADITIVA; None quando o relay
            # nao recebe db_path ou a leitura falha - a UI nao mostra a
            # secao, nunca inventa numero.
            'latencia': _latencia_cache(db_path, int(utc())),
            # Item 16 (fase 2): chave ADITIVA; mapa {moeda: exposicao
            # liquida} das abertas DEMO, {} sem exposicao, None quando
            # o relay nao recebe db_path ou a leitura falha - a UI nao
            # mostra a secao, nunca inventa numero.
            'exposicao_moeda': _exposicao_moeda(db_path),
            # Item 12: chave ADITIVA; veredito da estabilidade da
            # calibracao (split-half + medidor), None sem amostra
            # minima ou se a leitura falha - a UI nao mostra a secao,
            # nunca inventa numero. Telemetria: nao muda decisao.
            'calibracao_estabilidade': _calibracao_estabilidade_cache(
                work_root, int(utc())),
            # rede (follow-up da #295): estado de rede do launcher,
            # lido do state.json; string exata ou epoch > 0, ausente/
            # invalido = None, NUNCA inventado (o painel ativa o
            # banner sozinho quando a chave chega).
            'rede': _rede_estado(arq)[0],
            'rede_desde': _rede_estado(arq)[1]}
    # Ciclo noturno (#342/#349): chaves ADITIVAS versao/prova/troca do
    # cerebro, OMITIDAS ate o primeiro registro valido de versao (painel
    # oculto, decisao do dono); depois seguem o contrato da #342
    # (ultima_troca omitida sem historico, troca nunca null). Nunca
    # inventa numero.
    _status.update(_cerebro)
    # Ciclo noturno (#340 motor / PR 3 do painel): chave ADITIVA
    # licoes, SEMPRE presente: lista valida ou null. O null apaga o
    # bloco do ciclo anterior no upsert merge (chave omitida deixaria
    # stale persistido) e o painel fica oculto — fail-closed sem
    # inventar licao. Bloco reescrito inteiro a cada ciclo, ordenado
    # por data desc, dedupado por agente+data+texto e cortado em 20
    # AQUI no relay — nao confia no painel para cortar.
    _status['licoes'] = _licoes(db_path)
    if warming_up:
        _status['warming_up'] = warming_up
    if os.environ.get('ODT_SALDO_ULTIMO') == '1' and saldo_ts is not None:
        _status['saldo_demo_ts'] = int(saldo_ts)
    return _status


def _rede_estado(arq):
    """rede (follow-up da #295): extrai rede/rede_desde do state.json
    do launcher. rede so passa a string exata do backoff (#214);
    rede_desde so epoch numerico > 0 (floor). Ausente/invalido =
    (None, None), NUNCA inventado."""
    if type(arq) is not dict:
        return None, None
    rede = arq.get('rede')
    rede = rede if rede == 'sem rede, tentando de novo' else None
    desde = arq.get('rede_desde')
    desde = (int(desde)
             if type(desde) in (int, float) and not isinstance(
                 desde, bool) and desde > 0 else None)
    return rede, desde


def _valida_saude_fontes(work_root):
    """update1 (passo 3, Quadro 30/11 linha 25): estado + timestamp por
    fonte de dados, sanitizado. Le saude_fontes.avalia (estado/idade/erro)
    + ultimo_ok_de (epoch do ultimo OK). Chave ADITIVA; None = a UI mostra
    'aguardando', NUNCA inventa estado. Fonte sem registro fica
    SEM_REGISTRO com ultimo_ok None - ausencia de campo NUNCA vira
    viva/caida. Nunca levanta."""
    try:
        from engine.data import saude_fontes as _sf
        # bug 14: sem mercado_aberto o avalia assumia mercado aberto
        # sempre e o fim de semana virava FALHA antiga no relay.
        est = _sf.avalia(
            work_root, _sf.FONTES_PAINEL,
            mercado_aberto=_sf.mercado_aberto_agora(work_root=work_root))
        if type(est) is not dict or not est:
            return None
        ts_ok = _sf.ultimo_ok_de(work_root, _sf.FONTES_PAINEL)
        # Documento de saude inexistente/vazio (tudo SEM_REGISTRO e sem
        # timestamp) = sem telemetria: None ('aguardando'), NUNCA um
        # quadro inteiro de SEM_REGISTRO fingindo leitura real.
        if all((type(it) is not dict or it.get('estado') == 'SEM_REGISTRO')
               for it in est.values()) and not any(ts_ok.values()):
            return None
    except Exception:
        return None
    estados = ('OK', 'ATENCAO', 'FALHA', 'SEM_REGISTRO')
    out = {}
    for f in _sf.FONTES_PAINEL:
        it = est.get(f)
        if type(it) is not dict:
            continue
        e = it.get('estado')
        if e not in estados:
            continue
        idade = it.get('idade_s')
        erro = it.get('erro')
        ts = (ts_ok or {}).get(f)
        out[str(f)] = {
            'estado': e,
            'idade_s': (round(float(idade), 1)
                        if type(idade) in (int, float)
                        and not isinstance(idade, bool) else None),
            'erro': (sanitizar_erro(erro)[:64]
                     if type(erro) is str and erro else None),
            'ultimo_ok': (int(ts)
                          if type(ts) in (int, float)
                          and not isinstance(ts, bool) and ts > 0 else None),
        }
    return out or None


def _valida_atlas(valor, ts_linha=None):
    """update1 (passo 3, Quadro 30/11): telemetria Atlas do ciclo,
    sanitizada (so os campos do painel + ts_epoch da linha do
    cycle-log). Ausente/invalida = None (a UI mostra 'aguardando',
    NUNCA inventa estado). NUNCA rationale/texto cru do modelo."""
    if type(valor) is not dict:
        return None
    adj = valor.get('adjustment')
    conf = valor.get('adjusted_confidence')
    motivo = valor.get('reason')
    return {
        'available': valor.get('available') is True,
        'adjustment': (adj if type(adj) in (int, float)
                       and not isinstance(adj, bool) else None),
        'adjusted_confidence': (conf if type(conf) in (int, float)
                                and not isinstance(conf, bool) else None),
        'reason': (sanitizar_erro(motivo)[:64]
                   if type(motivo) is str and motivo else None),
        'calibrated': valor.get('calibrated') is True,
        'ts_epoch': (int(ts_linha)
                     if type(ts_linha) in (int, float)
                     and not isinstance(ts_linha, bool) else None),
    }


def _valida_tokei(valor):
    """v22x36b (decisão registrada item 6): leitura do gate Tokei do ciclo,
    sanitizada (so os campos do painel). Ausente/invalida = None (a UI
    mostra 'aguardando leitura', NUNCA inventa estado)."""
    if type(valor) is not dict:
        return None
    block = valor.get('block_new_entries')
    if type(block) is not bool:
        return None
    out = {'block_new_entries': block,
           'reason_code': (valor.get('reason_code')
                           if type(valor.get('reason_code')) is str
                           else None),
           'enabled': (valor.get('enabled')
                       if type(valor.get('enabled')) is bool else None)}
    # v22x36d (decisão registrada): previsao de retorno do bloqueio quando o
    # ciclo publica (ausente = painel mostra so o motivo, nunca chuta).
    until = valor.get('until_epoch')
    if type(until) is int and not isinstance(until, bool) and until > 0:
        out['until_epoch'] = until
    # Aviso DEMO de calendario (bug 27) atravessa sanitizado pro painel.
    if valor.get('aviso_calendario') is True:
        out['aviso_calendario'] = True
    return out


def _estado_runner_json(work_root, *, utc, frescor_s=90):
    """v22x24 (decisão registrada): le o state.json do launcher. Frescor
    obrigatorio: ts_epoch fora da janela (ou leitura/schema invalido)
    = None -> sem_dado, NUNCA estado inventado."""
    try:
        d = json.loads((Path(work_root) / 'state.json').read_text(
            encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if type(d) is not dict or d.get('schema_version') != 1:
        return None
    ts = d.get('ts_epoch')
    agora = int(utc())
    if (type(ts) is not int or ts <= 0 or agora - ts > frescor_s
            or ts - agora > 30):
        return None
    return d


def _valida_candles(valor, *, max_linhas=120, max_simbolos=25):
    """v22x26: shape estrito do estado do launcher; qualquer desvio =
    None (o painel mostra 'sem dado', NUNCA desenha dado invalido)."""
    import math as _m
    if type(valor) is not dict or len(valor) > max_simbolos:
        return None
    out = {}
    for symbol, linhas in valor.items():
        if type(symbol) is not str or not 1 <= len(symbol) <= 32:
            return None
        if type(linhas) is not list or len(linhas) > max_linhas:
            return None
        ok = []
        for ln in linhas:
            if type(ln) is not list or len(ln) != 5:
                return None
            e, o, h, l, c = ln
            if type(e) is not int or e <= 0:
                return None
            if any(type(v) is not float or not _m.isfinite(v)
                   for v in (o, h, l, c)):
                return None
            ok.append([e, o, h, l, c])
        # bug 10: state.json antigo pode trazer serie descontinua
        # (gap de horas/dias); publica so o ultimo trecho contiguo
        # M15, nunca velas velhas misturadas as novas no grafico.
        inicio = len(ok)
        while inicio > 1 and ok[inicio - 1][0] - ok[inicio - 2][0] == 900:
            inicio -= 1
        out[symbol] = ok[inicio - 1:] if ok else []
    return out


def _valida_stats_dia(valor):
    """v22x26: stats do dia; campos numericos reais, limites None enquanto
    nao houver fonte real."""
    import math as _m
    if type(valor) is not dict:
        return None
    resultado = valor.get('resultado_dia')
    trades = valor.get('trades_dia')
    if (type(resultado) not in (int, float) or isinstance(resultado, bool)
            or not _m.isfinite(resultado)):
        return None
    if type(trades) is not int or trades < 0:
        return None
    out = {'resultado_dia': float(resultado), 'trades_dia': trades}
    for chave in ('limite_diario', 'parada_automatica'):
        v = valor.get(chave)
        out[chave] = (float(v) if (type(v) in (int, float)
                                   and not isinstance(v, bool)
                                   and _m.isfinite(v)) else None)
    # v22x36b (decisão registrada): placar WIN/LOSS - ADITIVO; so entra
    # quando o launcher publica (state.json antigo segue intacto)
    for chave in ('wins_dia', 'losses_dia', 'wins_total', 'losses_total'):
        v = valor.get(chave)
        if type(v) is int and not isinstance(v, bool) and v >= 0:
            out[chave] = v
    return out


def _contratos_abertos(work_root, *, db_path=None, limite=2, filtrar_conta=True):
    """v22x36zj (decisão registrada): ate `limite` contratos DEMO abertos
    (bought/bought_unrecorded), mais recentes primeiro - o painel
    mostra os 2 em voo do perfil 96/dia em vez de omitir o mais
    antigo. ADITIVO: _contrato_aberto segue intacto. Mesma leitura
    ro do ledger + recibo real; contrato sem recibo valido e
    omitido da lista (NUNCA inventado). Falha de leitura = []."""
    import sqlite3
    from urllib.parse import quote
    if db_path is None:
        return []
    db = Path(db_path).absolute()
    if not db.is_file() or is_link(db):
        return []
    try:
        with closing(sqlite3.connect('file:' + quote(str(db), safe='/') + '?mode=ro',
                             uri=True, timeout=0.5)) as conn:
            conn.execute('PRAGMA query_only=ON')
            rows = conn.execute(
                "SELECT i.contract_id,s.symbol,d.direction,s.epoch "
                "FROM order_intents i JOIN decisions d ON d.id=i.decision_id "
                "JOIN signals s ON s.id=d.signal_id "
                "WHERE i.state IN ('bought_unrecorded','bought') "
                + ("AND d.conta='DEMO' AND s.conta='DEMO' "
                   if filtrar_conta else "")
                + "ORDER BY i.created_ms DESC LIMIT ?",
                (int(limite),)).fetchall()
    except sqlite3.Error:
        return []
    saida = []
    for cid, symbol, direction, epoch in rows:
        if type(cid) is not int or direction not in ('CALL', 'PUT'):
            continue
        buy = _buy_por_contrato(work_root, cid)
        if not buy:
            continue
        saida.append(dict(contract_id=cid, symbol=symbol,
                          direction=direction, decided_at=epoch, **buy))
    return saida


def _contrato_aberto(work_root, *, db_path=None, filtrar_conta=True):
    """Receipt + read-only execution ledger, never a hypothetical pending row."""
    import sqlite3
    from urllib.parse import quote
    if db_path is None:
        return None
    db = Path(db_path).absolute()
    if not db.is_file() or is_link(db):
        return None
    try:
        with closing(sqlite3.connect('file:' + quote(str(db), safe='/') + '?mode=ro',
                             uri=True, timeout=0.5)) as conn:
            conn.execute('PRAGMA query_only=ON')
            rows = conn.execute(
                "SELECT i.contract_id,s.symbol,d.direction,s.epoch "
                "FROM order_intents i JOIN decisions d ON d.id=i.decision_id "
                "JOIN signals s ON s.id=d.signal_id "
                "WHERE i.state IN ('bought_unrecorded','bought') "
                + ("AND d.conta='DEMO' AND s.conta='DEMO' "
                   if filtrar_conta else "")
                + "ORDER BY i.created_ms DESC LIMIT 1").fetchall()
    except sqlite3.Error:
        return None
    if not rows:
        return None
    cid, symbol, direction, epoch = rows[0]
    if type(cid) is not int or direction not in ('CALL', 'PUT'):
        return None
    buy = _buy_por_contrato(work_root, cid)
    if not buy:
        return None
    return dict(contract_id=cid, symbol=symbol, direction=direction,
                decided_at=epoch, **buy)


def _buy_por_contrato(work_root, cid):
    """v22x23: recibo REAL do buy para o heartbeat (stake, payout e,
    quando o recibo traz, vencimento). Mesma fonte de
    _recibo_por_contrato; chaves ausentes NUNCA sao inventadas."""
    import math as _m
    root = Path(work_root) / 'evidence'
    try:
        arquivos = sorted(root.glob('evidence-*.json'))
    except OSError:
        return None
    for arq in arquivos:
        try:
            if is_link(root) or is_link(arq):
                continue
            data = arq.read_bytes()
            if len(data) > 1048576:
                continue
            d = json.loads(data)
        except (OSError, ValueError):
            continue
        if type(d) is not dict:
            continue
        buy = (d.get('receipt') or {}).get('buy') if type(d.get('receipt')) is dict else None
        if type(buy) is not dict or buy.get('contract_id') != cid:
            continue
        out = {}
        # v22x29 (decisão registrada): balance_after = saldo DEMO real do
        # recibo (fonte aprovada do Saldo Atual do painel).
        for chave, rotulo in (('buy_price', 'stake'), ('payout', 'payout'),
                              ('balance_after', 'balance_after')):
            v = buy.get(chave)
            if (type(v) in (int, float) and not isinstance(v, bool)
                    and _m.isfinite(v)):
                out[rotulo] = float(v)
        for chave in ('expiry_time', 'date_expiry'):
            v = buy.get(chave)
            if type(v) is int and v > 0:
                out['vencimento'] = v
                break
        if 'vencimento' not in out:
            code = buy.get('shortcode')
            if type(code) is str:
                m = re.fullmatch(r'(CALL|PUT)_([A-Z0-9]+)_[0-9.]+_(\d+)_(\d+)_S[^_]+_\d+', code)
                if m and int(m.group(4)) > int(m.group(3)):
                    out['vencimento'] = int(m.group(4))
        return out or None
    return None


def _ultimo_buy_sem_cache(work_root):
    """v22x23 (decisão registrada): ultimo BUY real = recibo com maior
    purchase_time em evidence/evidence-*.json. Sem recibo = None."""
    root = Path(work_root) / 'evidence'
    try:
        arquivos = sorted(root.glob('evidence-*.json'))
    except OSError:
        return None
    melhor = None
    for arq in arquivos:
        try:
            if is_link(root) or is_link(arq):
                continue
            data = arq.read_bytes()
            if len(data) > 1048576:
                continue
            d = json.loads(data)
        except (OSError, ValueError):
            continue
        if type(d) is not dict:
            continue
        buy = (d.get('receipt') or {}).get('buy') if type(d.get('receipt')) is dict else None
        if type(buy) is not dict or type(buy.get('contract_id')) is not int:
            continue
        ts = buy.get('purchase_time')
        ts = ts if type(ts) is int else 0
        if melhor is None or ts > melhor[0]:
            melhor = (ts, int(buy['contract_id']))
    if melhor is None:
        return None
    ts, cid = melhor
    out = {'contract_id': cid}
    if ts:
        out['purchase_time'] = ts
    buy = _buy_por_contrato(work_root, cid)
    if buy:
        out.update(buy)
    return out


def _ultimo_buy(work_root):
    """_ultimo_buy_sem_cache com cache por assinatura dos recibos
    (item 31): a varredura lia e parseava TODOS os evidence-*.json
    duas vezes por poll. Assinatura = (nome, mtime_ns, tamanho) de
    cada recibo; recibo novo/alterado invalida na chamada seguinte."""
    root = Path(work_root) / 'evidence'
    try:
        sig = tuple(sorted(
            (arq.name, st.st_mtime_ns, st.st_size)
            for arq in root.glob('evidence-*.json')
            for st in (arq.stat(),)))
    except OSError:
        return _ultimo_buy_sem_cache(work_root)
    chave = str(root)
    ant = _CACHE_ULTIMO_BUY.get(chave)
    if ant is not None and ant[0] == sig:
        return dict(ant[1]) if ant[1] is not None else None
    out = _ultimo_buy_sem_cache(work_root)
    _CACHE_ULTIMO_BUY.clear()
    _CACHE_ULTIMO_BUY[chave] = (sig, dict(out) if out is not None else None)
    return out


def _estado_path(work_root):
    return Path(work_root) / 'relay-state.json'


def carregar_offsets(work_root):
    try:
        d = json.loads(_estado_path(work_root).read_text(
            encoding='utf-8'))
        if type(d) is dict:
            out = {'cycle': int(d.get('cycle', 0)),
                   'erros': int(d.get('erros', 0))}
            for chave in ('trades_keys', 'resultados_keys', 'financeiro_keys'):
                if type(d.get(chave)) is list:
                    out[chave] = [str(x) for x in d[chave]]
            if type(d.get('trades_pendentes')) is dict:
                out['trades_pendentes'] = {
                    str(k): v for k, v in d['trades_pendentes'].items()
                    if type(v) is dict}
            # bug 14: a memoria de coluna ausente (*_sem_coluna) era
            # gravada mas descartada na leitura - a cada restart o
            # relay retentava a chave e tomava PGRST204 de novo.
            for chave, valor in d.items():
                if (type(chave) is str
                        and chave.endswith('_sem_coluna')
                        and type(valor) in (int, float)
                        and not isinstance(valor, bool)):
                    out[chave] = int(valor)
            return out
    except (OSError, ValueError, TypeError):
        pass
    return {'cycle': 0, 'erros': 0}


def gravar_offsets(work_root, offsets):
    destino = _estado_path(work_root)
    tmp = destino.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(offsets, ensure_ascii=True),
                   encoding='utf-8')
    tmp.replace(destino)


def _novas_linhas(root, nome, offset):
    try:
        linhas = (Path(root) / nome).read_text(
            encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return [], offset
    if offset > len(linhas):
        offset = 0  # arquivo rotacionado/truncado: recomeca
    return linhas[offset:], len(linhas)


def drenar_trades(work_root, offsets, *, agora=None):
    """UMA linha odt_trades por ENTRADA real (gate dispatch_validated).
    v22x19 (Driver 08:06 achado 2): antes TODA linha approved=true
    virava trade (decisao repetida em log de payout/resumo/dispatch).
    Agora: so gate_reason='dispatch_validated' com cycle_id; dedup por
    chave persistida (offsets['trades_keys']); votos da linha de votos
    IMEDIATAMENTE anterior do MESMO run_id+symbol (ordem real do log,
    nunca sintetizados); contract_id/resultado chegam via
    drenar_resultados."""
    if agora is None:
        agora = time.time
    linhas, novo = _novas_linhas(Path(work_root), 'cycle-log.jsonl',
                                 offsets['cycle'])
    enviados = set(offsets.get('trades_keys') or [])
    pendentes = dict(offsets.get('trades_pendentes') or {})
    votos_por_par = {}
    out = []
    for ln in linhas:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if type(d) is not dict or d.get('approved') is not True:
            continue
        par = (str(d.get('run_id') or ''), str(d.get('symbol') or ''))
        votos = d.get('votes')
        if type(votos) is dict and votos:
            votos_por_par[par] = votos
            sig = d.get('signal')
            if type(sig) is dict and type(sig.get('epoch')) in (int, float):
                pendentes[str(d.get('cycle_id') or
                               ('pend:' + par[0] + ':' + par[1]))] = {
                    'signal_epoch': sig.get('epoch'), 'symbol': par[1]}
        if d.get('gate_reason') != 'dispatch_validated':
            continue
        ciclo = str(d.get('cycle_id') or '')
        if not ciclo:
            continue
        chave = 'cycle:' + ciclo
        if chave in enviados:
            continue
        enviados.add(chave)
        info = pendentes.setdefault(ciclo, {'signal_epoch': None,
                                            'symbol': par[1]})
        if info.get('signal_epoch') is None:
            # v22x20 (paridade com o log REAL 08:10): a linha de votos
            # nao carrega cycle_id - o epoch do sinal vem da entrada
            # pend: do MESMO run_id+symbol (ordem real do log), que e
            # absorvida pelo ciclo despachado.
            anterior = pendentes.pop('pend:' + par[0] + ':' + par[1], None)
            if type(anterior) is dict:
                info['signal_epoch'] = anterior.get('signal_epoch')
        out.append({'ts_epoch': int(agora()),
                    'cycle_id': ciclo,
                    'contract_id': None,
                    'symbol': par[1] or '?',
                    'direction': str(d.get('direction') or '?'),
                    'payout': (float(d['payout'])
                               if type(d.get('payout')) in (int, float)
                               else None),
                    'quorum': ('nao'
                               if d.get('quorum_forcado') == 'sim'
                               else 'sim'),
                    'desempate': d.get('desempate'),
                    'payout_abaixo_piso': d.get('payout_abaixo_piso'),
                    'votos': sanitizar_votos(votos_por_par.get(par) or {}),
                    'resultado': None})
    offsets['cycle'] = novo
    offsets['trades_keys'] = sorted(enviados)[-500:]
    offsets['trades_pendentes'] = dict(list(pendentes.items())[-500:])
    return out


def drenar_resultados(work_root, offsets, *, agora=None):
    """v22x20 (Driver: paridade com o runner real; o v22x19 procurava
    ops/op:*.json com campo contract_id, forma que o runner NUNCA
    gravou): o espelho mora em ops/DEMO/<sha256('op:<cid>')>.json
    (save_operation), com operation_id 'op:<cid>' e SEM contract_id
    explicito. Validacao = a MESMA do escritor (normalize_operation);
    cid sai do operation_id; resultado real so quando LIQUIDADO
    (result win/loss/neutral com profit); casado com a entrada
    pendente por (symbol, signal_epoch == decided_at). NUNCA
    inventado: so PATCH quando o arquivo prova o resultado.
    Retorna patches para o loop aplicar em odt_trades
    (cycle_id=eq.<ciclo>)."""
    if agora is None:
        agora = time.time
    pendentes = dict(offsets.get('trades_pendentes') or {})
    if not pendentes:
        return []
    enviados = set(offsets.get('resultados_keys') or [])
    root = Path(work_root) / 'ops' / 'DEMO'
    try:
        arquivos = sorted(listar_json_ops(root))
    except OSError:
        return []
    extras = frozenset(s for s in
                       (info.get('symbol') for info in pendentes.values())
                       if type(s) is str and s not in _FOREX_SYMBOLS)
    patches = []
    for arq in arquivos:
        chave = arq.stem
        if (chave in enviados
                or re.fullmatch(r'[0-9a-f]{64}', chave) is None):
            continue
        try:
            if is_link(root) or is_link(arq):
                continue
            data = arq.read_bytes()
            if len(data) > 32768:
                continue
            d = normalize_operation(json.loads(data), extra_symbols=extras)
        except (OSError, ValueError):
            continue
        m = re.fullmatch(r'op:(\d{1,19})', str(d.get('operation_id')))
        if (m is None or d.get('conta') != 'DEMO'
                or d.get('result') not in ('win', 'loss', 'neutral')
                or d.get('profit') is None
                or type(d.get('decided_at')) not in (int, float)):
            continue
        cid = int(m.group(1))
        for ciclo, info in list(pendentes.items()):
            sig = info.get('signal_epoch')
            if (info.get('symbol') == d.get('symbol')
                    and type(sig) in (int, float)
                    and int(sig) == int(d.get('decided_at'))):
                patch = {'cycle_id': ciclo,
                         'contract_id': cid,
                         'resultado': str(d['result'])}
                # v22x36d (decisão registrada): lucro REAL da liquidacao (do
                # espelho normalizado) p/ a curva do saldo do painel.
                prof = d.get('profit')
                if (type(prof) in (int, float)
                        and not isinstance(prof, bool)):
                    patch['profit'] = float(prof)
                patches.append(patch)
                enviados.add(chave)
                pendentes.pop(ciclo, None)
                break
    offsets['resultados_keys'] = sorted(enviados)[-500:]
    offsets['trades_pendentes'] = dict(list(pendentes.items())[-500:])
    return patches


def _recibo_por_contrato(work_root, cid):
    """v22x22 (decisão registrada): stake/payout REAIS do recibo do buy
    (evidence/evidence-*.json gravado pelo runner no dispatch).
    NUNCA inventa: recibo ausente, campo ausente ou nao numerico =
    None (a linha segue sem o campo)."""
    import math as _m
    root = Path(work_root) / 'evidence'
    try:
        arquivos = sorted(root.glob('evidence-*.json'))
    except OSError:
        return None
    for arq in arquivos:
        try:
            if is_link(root) or is_link(arq):
                continue
            data = arq.read_bytes()
            if len(data) > 1048576:
                continue
            d = json.loads(data)
        except (OSError, ValueError):
            continue
        if type(d) is not dict:
            continue
        buy = (d.get('receipt') or {}).get('buy') if type(d.get('receipt')) is dict else None
        if type(buy) is not dict or buy.get('contract_id') != cid:
            continue
        out = {}
        stake = buy.get('buy_price')
        payout = buy.get('payout')
        if type(stake) in (int, float) and not isinstance(stake, bool) and _m.isfinite(stake):
            out['stake'] = float(stake)
        if type(payout) in (int, float) and not isinstance(payout, bool) and _m.isfinite(payout):
            out['payout'] = float(payout)
        return out or None
    return None


def drenar_financeiro_trades(work_root, offsets):
    """v22x22 (decisão registrada): preenche stake/payout em odt_trades
    com os valores REAIS do recibo do buy, para contratos LIQUIDADOS
    do espelho ops/ (contract_id ja patchado pelo drenar_resultados).
    Idempotente por contract_id (offsets['financeiro_keys']); PATCH
    por contract_id=eq cobre linhas antigas ja enviadas sem os campos
    (ex.: o primeiro trade, 21551855399)."""
    enviados = set(offsets.get('financeiro_keys') or [])
    root = Path(work_root) / 'ops' / 'DEMO'
    try:
        arquivos = sorted(listar_json_ops(root))
    except OSError:
        return []
    extras = frozenset()
    patches = []
    for arq in arquivos:
        chave = arq.stem
        if re.fullmatch(r'[0-9a-f]{64}', chave) is None:
            continue
        try:
            if is_link(root) or is_link(arq):
                continue
            data = arq.read_bytes()
            if len(data) > 32768:
                continue
            d = normalize_operation(json.loads(data), extra_symbols=extras or None)
        except (OSError, ValueError):
            continue
        m = re.fullmatch(r'op:(\d{1,19})', str(d.get('operation_id')))
        if (m is None or d.get('conta') != 'DEMO'
                or d.get('result') not in ('win', 'loss', 'neutral')):
            continue
        cid = int(m.group(1))
        if str(cid) in enviados:
            continue
        rec = _recibo_por_contrato(work_root, cid)
        if not rec:
            continue
        patch = {'contract_id': cid}
        patch.update(rec)
        patches.append(patch)
        enviados.add(str(cid))
    offsets['financeiro_keys'] = sorted(enviados)[-500:]
    return patches



def ler_trades_espelho(work_root, *, limit=50):
    """v22x36b (Driver 15:35, bloco 2): leitura LOCAL do espelho real
    ops/DEMO/ para a rota /api/forex/relay/trades da FastAPI estatica
    - o painel do PC le o que o PC ja tem, sem Supabase e SEM tocar o
    engine em execucao. Mesma disciplina do drenar_financeiro_trades:
    sem symlink, cap de tamanho, normalize_operation, conta DEMO e
    resultado real. Shape = linha odt_trades (contract_id, cycle_id,
    symbol, direction, resultado, stake, payout, ts_epoch); lucro NAO
    sai daqui (regra do relay). Ordenado do mais novo p/ o mais antigo.
    Espelho ausente/ilegivel = [] (a rota devolve lista vazia, nunca
    trade inventado)."""
    if type(limit) is not int or isinstance(limit, bool) or limit < 1:
        limit = 50
    limit = min(limit, 200)
    root = Path(work_root) / 'ops' / 'DEMO'
    try:
        if is_link(root):
            return []
        arquivos = sorted(listar_json_ops(root))
    except OSError:
        return []
    extras = frozenset()
    rows = []
    for arq in arquivos:
        if re.fullmatch(r'[0-9a-f]{64}', arq.stem) is None:
            continue
        try:
            if is_link(arq):
                continue
            data = arq.read_bytes()
            if len(data) > 32768:
                continue
            d = normalize_operation(json.loads(data),
                                    extra_symbols=extras or None)
        except (OSError, ValueError):
            continue
        m = re.fullmatch(r'op:(\d{1,19})', str(d.get('operation_id')))
        if (m is None or d.get('conta') != 'DEMO'
                or d.get('result') not in ('win', 'loss', 'neutral')):
            continue
        cid = int(m.group(1))
        row = {'contract_id': cid,
               'cycle_id': '',
               'symbol': d.get('symbol'),
               'direction': d.get('direction'),
               'resultado': d.get('result'),
               'ts_epoch': d.get('decided_at')}
        rec = _recibo_por_contrato(work_root, cid)
        if rec:
            row.update(rec)
        rows.append(row)
    rows.sort(key=lambda r: (r['ts_epoch'] or 0, r['contract_id']),
              reverse=True)
    return rows[:limit]


def ler_historico_espelho(work_root, *, limit=50):
    """v22x351 (Driver 23/11, prova em 3102): historico local a partir
    do ESPELHO real ops/DEMO/ - usado quando o work_root nao tem o
    forex_demo.sqlite legado (host_database_required). Mesmo shape de
    read_forex_demo_state (schema_version/conta/pending/operations/
    limit/truncated), mas source='local_mirror_history' e restored=
    False: o painel mostra o historico real das operacoes DEMO do PC
    e a origem fica honesta. Operacoes = os dicts normalizados
    (normalize_operation), do mais novo p/ o mais antigo, ate limit
    (<=100 como o leitor do DB). Espelho ausente = lista vazia (a UI
    mostra 'sem operacoes', nunca 503 falso)."""
    if type(limit) is not int or isinstance(limit, bool) \
            or not 1 <= limit <= 100:
        limit = 50
    root = Path(work_root) / 'ops' / 'DEMO'
    try:
        if is_link(root):
            arquivos = []
        else:
            arquivos = sorted(listar_json_ops(root))
    except OSError:
        arquivos = []
    ops = []
    total = 0
    for arq in arquivos:
        if re.fullmatch(r'[0-9a-f]{64}', arq.stem) is None:
            continue
        try:
            if is_link(arq):
                continue
            data = arq.read_bytes()
            if len(data) > 32768:
                continue
            d = normalize_operation(json.loads(data))
        except (OSError, ValueError):
            continue
        if d.get('conta') != 'DEMO':
            continue
        total += 1
        ops.append(d)
    ops.sort(key=lambda d: (d.get('decided_at') or 0,
                            str(d.get('operation_id'))), reverse=True)
    return dict(schema_version=1, conta='DEMO', restored=False,
                live=False, read_only=True, execution_allowed=False,
                source='local_mirror_history',
                pending_count=0, settlement_event_count=total,
                pending=[], operations=ops[:limit], limit=limit,
                truncated=total > limit)


def drenar_erros(work_root, offsets, *, agora=None):
    """Linhas NOVAS de invalid-responses -> odt_erros (corpo ja
    sanitizado pelo sink v22j; REDIGIMOS de novo na borda)."""
    if agora is None:
        agora = time.time
    linhas, novo = _novas_linhas(Path(work_root),
                                 'invalid-responses.jsonl',
                                 offsets['erros'])
    out = []
    for ln in linhas:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if type(d) is not dict:
            continue
        ts = d.get('ts')
        try:
            from datetime import datetime
            epoch = int(datetime.fromisoformat(str(ts)).timestamp())
        except (ValueError, OverflowError):
            epoch = int(agora())
        out.append({'ts_epoch': epoch,
                    'papel': str(d.get('role') or ''),
                    'modelo': str(d.get('model') or ''),
                    'corpo': sanitizar_erro(str(d.get('body') or ''))})
    offsets['erros'] = novo
    return out


def _vault_getter():
    """Leitura do Credential Manager do Windows (servico ODT_CFG_RELAY,
    usuarios supabase_url/supabase_key/hmac_secret - mesma convencao do
    runner). Fora do Windows/sem keyring: None. NUNCA loga segredo."""
    try:
        from keyring.backends.Windows import WinVaultKeyring
        kr = WinVaultKeyring()
    except Exception:
        return None

    def ler(usuario):
        try:
            segredo = kr.get_password('ODT_CFG_RELAY', usuario)
            return segredo.strip() if type(segredo) is str else None
        except Exception:
            return None
    return ler


def relay_configurado(env=None, vault=None):
    """Default OFF: so com ODT_RELAY_ENABLED=1 E as 3 envs presentes.
    v22x19 (Driver 08:06 achado 1 + decisão registrada): env ausente e
    completada do Credential Manager (ODT_CFG_RELAY); segredos nunca
    em log/Git."""
    if env is None:
        import os
        env = os.environ
    if env.get('ODT_RELAY_ENABLED') != '1':
        return None
    url = (env.get('SUPABASE_URL') or '').strip().rstrip('/')
    key = (env.get('SUPABASE_RELAY_KEY') or '').strip()
    segredo = (env.get('ODT_RELAY_HMAC_SECRET') or '').strip()
    if not (url and key and segredo):
        if vault is None:
            vault = _vault_getter()
        if vault is not None:
            url = url or (vault('supabase_url') or '').rstrip('/')
            key = key or (vault('supabase_key') or '')
            segredo = segredo or (vault('hmac_secret') or '')
    if not (url and key and segredo):
        return None
    return {'url': url, 'key': key, 'segredo': segredo}


_FALHAS_RELAY = {'http_corpo': 0}


class RelayHttpError(RuntimeError):
    """HTTP 4xx/5xx do relay (pacote7): mantem a mensagem legada
    'relay_http_<N>' e carrega status, tabela e o codigo/mensagem do
    PostgREST (ex.: PGRST204 + coluna). So code e message: NUNCA o payload,
    os details nem os headers."""

    def __init__(self, texto, status, tabela, codigo='', detalhe=''):
        super().__init__(texto)
        self.relay_status = status
        self.relay_tabela = tabela
        self.relay_codigo = codigo
        self.relay_detalhe = detalhe


def _http_erro(resp, tabela, texto):
    codigo = ''
    detalhe = ''
    try:
        corpo = resp.json()
        if type(corpo) is dict:
            if type(corpo.get('code')) is str:
                codigo = corpo['code'][:20]
            if type(corpo.get('message')) is str:
                detalhe = corpo['message'][:160]
    except Exception:
        _FALHAS_RELAY['http_corpo'] += 1
    return RelayHttpError(texto + str(resp.status_code), resp.status_code,
                          str(tabela)[:40], codigo, detalhe)


async def relay_loop(work_root, stop_flag, *, env=None, interval_s=15.0,
                     sleep=None, agora=None, http_factory=None,
                     db_path=None):
    """Loop do relay: empurra status e processa comandos assinados.
    Qualquer falha vira no-op (o ciclo de trading NUNCA depende do
    relay). http_factory injetavel p/ testes (sem rede)."""
    if sleep is None:
        sleep = asyncio.sleep
    if agora is None:
        agora = time.time
    cfg = relay_configurado(env)
    if cfg is None:
        return 'disabled'
    if http_factory is None:
        import httpx
        http_factory = httpx.AsyncClient
    headers = {'apikey': cfg['key'],
               'Authorization': 'Bearer ' + cfg['key'],
               'Content-Type': 'application/json',
               'Prefer': 'return=minimal'}
    nonces = carregar_nonces(work_root)
    offsets = carregar_offsets(work_root)
    base = cfg['url'] + '/rest/v1/'
    async def _post_ok(url, row, *, upsert=False):
        # v22x19 (Driver 08:06 achado 4): push so conta como aceito com
        # HTTP 2xx - sem verificacao o painel exibia estado nao gravado.
        hdrs = headers
        if upsert:
            hdrs = dict(headers)
            hdrs['Prefer'] = 'return=minimal,resolution=merge-duplicates'
        resp = await client.post(url, headers=hdrs, json=row)
        if resp.status_code not in (200, 201):
            raise _http_erro(resp, url.rsplit('/', 1)[-1].split('?')[0],
                             'relay_http_')
        return resp

    async with http_factory(timeout=10.0) as client:
        while not stop_flag.get('stop'):
            try:
                status = montar_status(work_root, utc=agora,
                                       db_path=db_path)
                # Chaves ADITIVAS (item 13 latencia, item 16
                # exposicao_moeda, item 12 calibracao_estabilidade):
                # se a base ainda nao tem a coluna (PGRST204), refaz o
                # upsert sem ela e lembra a epoch nos offsets - o
                # status NUNCA para de fluir por isso (padrao da
                # coluna profit). Passada ~1h
                # (LATENCIA_SEM_COLUNA_RETRY_S) tenta de novo com a
                # chave: volta sozinho apos a migration.
                # bug 14: chaves ja recusadas antes (offsets) entram no
                # mesmo regime mesmo fora da lista fixa - a memoria e
                # por nome de coluna, nao por lista fechada.
                _conhecidas = list(_CHAVES_ADITIVAS_SEM_COLUNA) + [
                    k[:-len('_sem_coluna')] for k in offsets
                    if k.endswith('_sem_coluna')
                    and k[:-len('_sem_coluna')]
                    not in _CHAVES_ADITIVAS_SEM_COLUNA
                    and k[:-len('_sem_coluna')]
                    not in _CHAVES_ESSENCIAIS_STATUS]
                retentar = {}
                for _chave in _conhecidas:
                    _ts = offsets.get(_chave + '_sem_coluna') or 0
                    retentar[_chave] = (
                        not _ts or agora() - _ts
                        >= LATENCIA_SEM_COLUNA_RETRY_S)
                    if not retentar[_chave]:
                        status.pop(_chave, None)
                _teve_pgrst204 = False
                for _tentativa in range(len(status) + 1):
                    try:
                        await _post_ok(base + TABELA_STATUS,
                                       dict(status, id=_STATUS_ID),
                                       upsert=True)
                        break
                    except RelayHttpError as e:
                        _coluna = None
                        if (e.relay_status == 400
                                and e.relay_codigo == 'PGRST204'):
                            _coluna = _coluna_pgrst204(
                                e.relay_detalhe, status)
                        if _coluna is None:
                            raise
                        _teve_pgrst204 = True
                        offsets[_coluna + '_sem_coluna'] = int(agora())
                        _conta_fallback(_coluna + '_sem_coluna', e)
                        status.pop(_coluna)
                else:
                    # Inatingivel: cada PGRST204 tira uma chave do
                    # payload; sem chaves removiveis nao ha o que tratar.
                    raise RuntimeError('relay_upsert_sem_coluna')
                if not _teve_pgrst204:
                    for _chave in _conhecidas:
                        if (offsets.get(_chave + '_sem_coluna')
                                and retentar[_chave]):
                            # migration aplicada: a chave voltou a entrar.
                            offsets.pop(_chave + '_sem_coluna', None)
                # Heartbeat VERIFICAVEL: rele a linha mais nova e
                # confere o ts_epoch enviado (prova de push aceito).
                # linhas antigas podem ter id maior; a prova e o ts_epoch
                # mais novo.
                hb = await client.get(
                    base + TABELA_STATUS
                    + '?select=ts_epoch&order=ts_epoch.desc&limit=1',
                    headers=headers)
                if hb.status_code != 200:
                    raise _http_erro(hb, TABELA_STATUS,
                                     'relay_heartbeat_http_')
                corpo = hb.json()
                if (type(corpo) is not list or not corpo
                        or corpo[0].get('ts_epoch')
                        != status['ts_epoch']):
                    raise RuntimeError('relay_heartbeat_nao_confirmado')
                # decisão registrada: trades e erros REDIGIDOS em tabelas
                # proprias. v22x19: offsets so avancam/gravam com TODOS
                # os posts 2xx (falha no meio = reenvio do lote, nunca
                # perda); dedup por chave persistida nos trades.
                for tabela, linhas in (('odt_trades',
                                        drenar_trades(work_root,
                                                      offsets,
                                                      agora=agora)),
                                       ('odt_erros',
                                        drenar_erros(work_root,
                                                     offsets,
                                                     agora=agora))):
                    for row in linhas:
                        await _post_ok(base + tabela, row)
                    if linhas:
                        gravar_offsets(work_root, offsets)
                # v22x19: contract_id + resultado REAL pos-liquidacao.
                for patch in drenar_resultados(work_root, offsets,
                                               agora=agora):
                    corpo = {'contract_id': patch['contract_id'],
                             'resultado': patch['resultado']}
                    # v22x36d: coluna profit e ADITIVA na base; se ainda
                    # nao existe (PGRST204), refaz sem ela e lembra nos
                    # offsets - o heartbeat NUNCA quebra por isso.
                    if ('profit' in patch
                            and not offsets.get('profit_sem_coluna')):
                        corpo['profit'] = patch['profit']
                    resp = await client.patch(
                        base + 'odt_trades?cycle_id=eq.'
                        + str(patch['cycle_id']),
                        headers=headers,
                        json=corpo)
                    if (resp.status_code == 400 and 'profit' in corpo
                            and 'PGRST204' in resp.text):
                        offsets['profit_sem_coluna'] = True
                        corpo.pop('profit')
                        resp = await client.patch(
                            base + 'odt_trades?cycle_id=eq.'
                            + str(patch['cycle_id']),
                            headers=headers,
                            json=corpo)
                    if resp.status_code not in (200, 204):
                        raise _http_erro(resp, 'odt_trades', 'relay_http_')
                # v22x22 (decisão registrada): stake/payout REAIS do
                # recibo do buy (upsert logico por contract_id;
                # cobre a linha ja enviada sem os campos).
                for patch in drenar_financeiro_trades(work_root, offsets):
                    corpo = {k: v for k, v in patch.items()
                             if k != 'contract_id'}
                    if not corpo:
                        continue
                    resp = await client.patch(
                        base + 'odt_trades?contract_id=eq.'
                        + str(patch['contract_id']),
                        headers=headers, json=corpo)
                    if resp.status_code not in (200, 204):
                        raise _http_erro(resp, 'odt_trades', 'relay_http_')
                else:
                    gravar_offsets(work_root, offsets)
                resp = await client.get(
                    base + TABELA_COMANDOS + '?ack=eq.false&order=ts.asc',
                    headers=headers)
                if resp.status_code != 200:
                    raise _http_erro(resp, TABELA_COMANDOS, 'relay_http_')
                linhas = resp.json()
                if type(linhas) is list:
                    for row in linhas:
                        if not verificar_comando(
                                cfg['segredo'], row, agora=agora,
                                nonces_vistos=nonces):
                            continue
                        resultado = executar_comando(
                            work_root, row['kind'], row.get('payload'))
                        nonces.append(str(row['nonce']))
                        gravar_nonces(work_root, nonces)
                        await client.patch(
                            base + TABELA_COMANDOS + '?id=eq.'
                            + str(row.get('id')),
                            headers=headers,
                            json={'ack': True,
                                  'ack_result': resultado})
            except Exception as exc:
                # NUNCA derruba o ciclo; so registra o tipo (sem segredo).
                print(json.dumps({'relay_erro': type(exc).__name__},
                                 allow_nan=False, sort_keys=True))
                from engine.ops.erros_log import relay_falhou
                relay_falhou(work_root, exc, agora=agora)
            else:
                from engine.ops.erros_log import relay_ok
                relay_ok()
            await sleep(interval_s)
    return 'stopped'


__all__ = ['assinar_comando', 'verificar_comando', 'sanitizar_erro',
           'drenar_financeiro_trades', '_recibo_por_contrato',
           'montar_status', 'executar_comando', 'relay_configurado',
           'relay_loop', 'carregar_nonces', 'gravar_nonces',
           'carregar_offsets', 'gravar_offsets', 'drenar_trades',
           'drenar_erros', 'JANELA_COMANDO_S']
