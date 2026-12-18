"""DEMO-only read-only adaptation of host Session, not a new auth protocol.

Reuses demo_common validators and the existing REST accounts -> OTP -> exact WS
flow. Original generic request is deliberately not exposed. No buy capability.
"""
import asyncio
import contextlib
from decimal import Decimal
import json
import logging
import hashlib
import hmac
import time
import re
import ssl
import threading
from collections import deque
from engine.data import deriv_demo_common as common
from engine.data.stake_json import stake_json

APP_ID = '34YSM5ltRRCowl5WA0J7w'
PAIRS = frozenset({'frxEURUSD','frxGBPUSD','frxUSDJPY'})

_ENVIOS = {}
_ENVIOS_LOCK = threading.Lock()
_JANELA_ENVIOS_S = 60.0

def _registra_envio(account_pin):
    try:
        with _ENVIOS_LOCK:
            agora = time.monotonic()
            balde = _ENVIOS.setdefault(account_pin, deque())
            balde.append(agora)
            while balde and balde[0] <= agora - _JANELA_ENVIOS_S:
                balde.popleft()
    except Exception:
        pass

def _envios_tamanho(account_pin) -> int:
    try:
        with _ENVIOS_LOCK:
            balde = _ENVIOS.get(account_pin)
            return len(balde) if balde is not None else 0
    except Exception:
        return 0


class DemoReadOnlyError(RuntimeError):
    def __init__(self, *, codigo=None, classe=None, ws_close=None,
                 requisito=None, janela_de=None, janela_ate=None,
                 campo=None, mensagem=None, req_id=None, ts=None,
                 ws_estado=None):
        # f9p (Driver 07:46 + decisão registrada): diagnostico ADITIVO e
        # mascarado - NUNCA texto livre do provedor nem str(exc).
        # codigo: codigo de erro Deriv sanitizado (ex.: InvalidToken);
        # classe: nome da excecao original; ws_close: codigo numerico
        # de fechamento; requisito: codigo do common.require.
        # v22x36g (decisão registrada): janela_de/janela_ate = horarios HH:MM:SS
        # GMT extraidos por regex da mensagem ContractBuyValidationError
        # (so os horarios; nunca o texto livre); campo = details.field
        # sanitizado (ex.: 'date_start', 'duration' - Driver 20:01).
        # str() INTACTO ('demo_readonly_failed').
        super().__init__('demo_readonly_failed')
        self.codigo = (codigo if type(codigo) is str and
                       re.fullmatch(r'[A-Za-z]{2,64}', codigo) else None)
        self.classe = (classe if type(classe) is str and
                       re.fullmatch(r'[A-Za-z_.0-9]{2,64}', classe) else None)
        self.ws_close = ws_close if type(ws_close) is int else None
        self.requisito = (requisito if type(requisito) is str and
                          re.fullmatch(r'[A-Z0-9_]{2,64}', requisito) else None)
        self.janela_de = (janela_de if type(janela_de) is str and
                          re.fullmatch(r'\d{2}:\d{2}:\d{2}', janela_de)
                          else None)
        self.janela_ate = (janela_ate if type(janela_ate) is str and
                           re.fullmatch(r'\d{2}:\d{2}:\d{2}', janela_ate)
                           else None)
        self.campo = (campo if type(campo) is str and
                      re.fullmatch(r'[a-z_]{2,64}', campo) else None)
        # v22x36u (decisão registrada + ): payload bruto
        # SANITIZADO do erro da sonda, para o cycle-log provar a causa.
        # mensagem: so frase ASCII imprimivel <=160 COM espaco (segredo
        # e token-like nao tem espaco), sem run hex >=32, sem 'pat_';
        # req_id: inteiro valido; ts: epoch da resposta. NADA disso
        # entra no str() ('demo_readonly_failed' intacto) nem carrega
        # token/app_id/segredo.
        self.mensagem = (mensagem if type(mensagem) is str
                         and ' ' in mensagem
                         and re.fullmatch(r'[ -~]{1,160}', mensagem)
                         and not re.search(r'[0-9a-fA-F]{32,}', mensagem)
                         and 'pat_' not in mensagem else None)
        self.req_id = (req_id if type(req_id) is int
                       and 0 < req_id <= 2**53 else None)
        self.ts = (int(ts) if type(ts) in (int, float)
                   and ts == ts and 0 < ts < 2**53 else None)
        # v22x36zf (Driver 23:32): snapshot do socket capturado ANTES
        # do abort/Stop (estado, ultimo trafego, pong, close_code e
        # idade da conexao) - gerado localmente, sem texto do
        # provedor; so chaves conhecidas com tipos primitivos.
        snap = {}
        if type(ws_estado) is dict:
            for chave in ('estado', 'ultimo_trafego_epoch',
                          'ws_close_codigo', 'ultimo_pong_latencia_s',
                          'conexao_idade_s', 'pings'):
                valor = ws_estado.get(chave)
                if valor is None or type(valor) in (str, int, float):
                    snap[chave] = valor
        self.ws_estado = snap or None


class _ErroApi(Exception):
    # f9p: resposta de ERRO da Deriv com o codigo sanitizado - a
    # classificacao transitorio/fatal da sonda depende dele.
    def __init__(self, codigo, janela=None, campo=None, mensagem=None,
                 req_id=None, ts=None):
        super().__init__('API_ERROR')
        self.codigo = codigo
        # v22x36g: janela (de, ate) HH:MM:SS sanitizada ou None;
        # campo = details.field sanitizado ou None.
        # v22x36u: mensagem/req_id/ts BRUTOS aqui; a sanitizacao e o
        # filtro anti-segredo acontecem no DemoReadOnlyError.
        self.mensagem = mensagem
        self.req_id = req_id
        self.ts = ts
        self.janela = (janela if (type(janela) is tuple and len(janela) == 2
                                  and all(type(x) is str and
                                          re.fullmatch(r'\d{2}:\d{2}:\d{2}',
                                                       x)
                                          for x in janela))
                       else None)
        self.campo = (campo if type(campo) is str and
                      re.fullmatch(r'[a-z_]{2,64}', campo) else None)


def _janela_da_mensagem(msg):
    # v22x36g (decisão registrada): extrai APENAS os horarios HH:MM:SS da
    # mensagem de erro da Deriv (ex.: 'Trading is not available from
    # 21:50:00 to 23:00:00.') - nunca o texto livre do provedor.
    if type(msg) is not str:
        return None
    m = re.search(r'from (\d{2}:\d{2}:\d{2}) to (\d{2}:\d{2}:\d{2})', msg)
    if m is None:
        return None
    return (m.group(1), m.group(2))


def _diagnostico_de(exc):
    # f9p (Driver 07:46): cadeia de causa mascarada - tipo + campos
    # estruturados, NUNCA str(exc) do provedor.
    if isinstance(exc, _ErroApi):
        out = dict(codigo=exc.codigo, classe='ErroApi')
        # v22x36g: janela de indisponibilidade quando o provedor manda.
        if getattr(exc, 'janela', None) is not None:
            out['janela_de'], out['janela_ate'] = exc.janela
        if getattr(exc, 'campo', None) is not None:
            out['campo'] = exc.campo
        # v22x36u: payload bruto sanitizado (mensagem/req_id/ts) segue
        # para o DemoReadOnlyError - a prova da causa no cycle-log.
        out['mensagem'] = getattr(exc, 'mensagem', None)
        out['req_id'] = getattr(exc, 'req_id', None)
        out['ts'] = getattr(exc, 'ts', None)
        return out
    if isinstance(exc, common.Stop):
        cod = exc.args[0] if exc.args and type(exc.args[0]) is str else None
        return dict(classe='Stop', requisito=cod)
    if isinstance(exc, asyncio.TimeoutError):
        return dict(classe='TimeoutError')
    try:
        from websockets.exceptions import ConnectionClosed
    except Exception:
        ConnectionClosed = ()
    if ConnectionClosed and isinstance(exc, ConnectionClosed):
        cod = getattr(getattr(exc, 'rcvd', None), 'code', None)
        return dict(classe=type(exc).__name__,
                    ws_close=cod if type(cod) is int else None)
    return dict(classe=type(exc).__name__)


def _http():
    import httpx
    return httpx.AsyncClient(verify=ssl.create_default_context(),trust_env=False,
        follow_redirects=False,timeout=10,
        transport=httpx.AsyncHTTPTransport(retries=0,trust_env=False))


def _socket(url):
    from websockets.asyncio.client import connect
    from websockets.exceptions import SecurityError
    class NoRedirect(connect):
        def process_redirect(self,exc):
            return SecurityError('REDIRECT_REFUSED')
    return NoRedirect(url,open_timeout=10,close_timeout=5,max_size=262144,
        ping_interval=30,compression=None,proxy=None,
        logger=logging.Logger('private_demo_readonly',level=100))



# FONTE UNICA da duracao do contrato (o dono/assistente): a proposta
# Deriv pinada abaixo (15 minutos, duration_unit='m') deriva desta
# constante e o runner deriva DURATION_S dela - divergencia quebra o
# teste tests/test_duracao_fonte_unica.py. Contrato do 1o update: M15.
CONTRATO_DURACAO_S = 15 * 60

class DemoReadOnlySession:
    def __init__(self, *, token_provider, account_pin, log=None,
                 http_factory=_http, socket_factory=_socket, extra_symbols=None,
                 forex_extra=None,
                 reserve_universe=None, stake=None, expected_environment='demo'):
        if (not callable(token_provider) or type(account_pin) is not str
                or re.fullmatch(r'[A-Za-z0-9_-]{1,128}',account_pin) is None
                or not callable(http_factory) or not callable(socket_factory)
                or (log is not None and not callable(log))):
            raise DemoReadOnlyError()
        # Opt-in ADITIVO (Driver v15, ensaios em indice sintetico 24/7):
        # simbolos alem da allowlist forex pinada (PAIRS continua intocada;
        # default None = comportamento legado identico). Apenas
        # identificadores Deriv simples (ex.: R_100); escopo de reserva
        # ':synthetic_index:' em vez de ':forex:'.
        if extra_symbols is None:
            extra_symbols = frozenset()
        if (type(extra_symbols) is not frozenset
                or any(type(s) is not str
                       or re.fullmatch(r'[A-Za-z0-9_]{1,32}',s) is None
                       or s in PAIRS for s in extra_symbols)):
            raise DemoReadOnlyError()
        # v22x36x (Driver 22:46, dry do 9744d6e8): opt-in ADITIVO do
        # universo forex autorizado de 12/11 (22 pares alem do trio) -
        # o dry 22:45 morreu em PROPOSAL_SCOPE porque a sessao ficava so
        # com PAIRS. Mesmo shape do extra_symbols: frozenset de
        # identificadores simples, disjunto de PAIRS e de extra_symbols;
        # escopo de reserva ':forex:' (NUNCA ':synthetic_index:').
        # Default None = legado byte-identico; NAO relaxa validacao.
        if forex_extra is None:
            forex_extra = frozenset()
        if (type(forex_extra) is not frozenset
                or any(type(s) is not str
                       or re.fullmatch(r'[A-Za-z0-9_]{1,32}',s) is None
                       or s in PAIRS or s in extra_symbols
                       for s in forex_extra)):
            raise DemoReadOnlyError()
        self.__symbols = PAIRS | forex_extra | extra_symbols
        self.__forex = forex_extra
        self.__extra = extra_symbols
        # Opt-in Driver v15 (ensaio sintetico-ONLY): o universo de escopos da
        # reserva precisa ser EXATAMENTE o universo do runner (R_100 puro);
        # default None = PAIRS | extras (comportamento legado identico).
        # Subconjunto validado de PAIRS|extras, namespace por simbolo.
        if reserve_universe is None:
            reserve_universe = self.__symbols
        if (type(reserve_universe) is not frozenset or not reserve_universe
                or not reserve_universe <= self.__symbols):
            raise DemoReadOnlyError()
        self.__universe = reserve_universe
        # v22x36f (registroitem 1): stake configuravel, default
        # 1 (None = legado byte-identico). Shape aqui; min/max reais quem
        # valida e a DERIV via proposal de leitura (validar_stake no
        # runner) - nenhum limite inventado no cliente.
        self.__stake = self.__valida_stake(stake)
        # v22x36g (assistente): ambiente esperado da conta pinada
        # ('demo' = legado byte-identico; 'real' = conta real USD ativa).
        # Qualquer outro valor e recusado (fail-closed).
        if expected_environment not in ('demo','real'):
            raise DemoReadOnlyError()
        self.__expected_env=expected_environment
        self.__provider=token_provider
        self.__pin=account_pin
        self.__account_pin=account_pin
        self.__http=http_factory
        self.__socket=socket_factory
        self.__log=log
        self.__owner=None
        self.__ws=None
        self.__generation=0
        self.__verified=None
        self.__stopped=False
        self.__rid=0
        self.__ultimo_trafego=None
        self.__conectado_em=None
        self.__receipt=None
        self.__receipts_multi={}
        self.__lock=asyncio.Lock()
        self.__release_lock=asyncio.Lock()
        # Issue 241: roteamento por req_id. Um leitor dedicado por
        # geracao despacha cada frame para o pendente dono do req_id
        # (mapa req_id -> pendente); operacoes de leitura podem ficar
        # em voo ao mesmo tempo (pipelining) e respostas fora de ordem
        # chegam ao dono certo. Frame sem pendente (duplicado, atrasado
        # ou desconhecido) e fail-closed: derruba todos os pendentes e
        # a sessao aborta, nunca e entregue a outra operacao.
        self.__pending={}
        self.__pending_wildcard=None
        self.__pending_event=asyncio.Event()
        self.__reader_task=None
        self.__reader_ws=None
        self.__reader_generation=None
        self.__send_lock=asyncio.Lock()
        # Item 8 / issue 240 (mantido): a transacao de compra segue
        # exclusiva contra as leituras - o req_id do buy nasce fora da
        # sessao e o pendente do recibo so e registrado depois do
        # envio, entao nenhuma leitura entra entre buy-send e
        # receipt-recv. Leituras entre si sao compartilhadas (issue
        # 241); connect/close sao escritores exclusivos e esperam as
        # operacoes em voo drenarem, como o lock legado fazia.
        self.__gate=asyncio.Condition()
        self.__gate_readers=0
        self.__gate_buy_active=False
        self.__gate_buy_waiting=0
        self.__gate_writer_active=False
        self.__gate_writer_waiting=0

    async def __gate_acquire(self,kind):
        async with self.__gate:
            if kind=='read':
                while (self.__gate_buy_active or self.__gate_buy_waiting
                        or self.__gate_writer_active
                        or self.__gate_writer_waiting):
                    await self.__gate.wait()
                self.__gate_readers+=1
            elif kind=='buy':
                self.__gate_buy_waiting+=1
                try:
                    while (self.__gate_buy_active or self.__gate_readers
                            or self.__gate_writer_active
                            or self.__gate_writer_waiting):
                        await self.__gate.wait()
                    self.__gate_buy_active=True
                finally:
                    self.__gate_buy_waiting-=1
                    self.__gate.notify_all()
            else:  # writer: connect/close
                self.__gate_writer_waiting+=1
                try:
                    while (self.__gate_writer_active
                            or self.__gate_buy_active
                            or self.__gate_readers):
                        await self.__gate.wait()
                    self.__gate_writer_active=True
                finally:
                    self.__gate_writer_waiting-=1
                    self.__gate.notify_all()

    async def __gate_release(self,kind):
        async with self.__gate:
            if kind=='read':
                self.__gate_readers-=1
            elif kind=='buy':
                self.__gate_buy_active=False
            else:
                self.__gate_writer_active=False
            self.__gate.notify_all()

    @contextlib.asynccontextmanager
    async def __leitura(self):
        await self.__gate_acquire('read')
        try:
            yield
        finally:
            await asyncio.shield(self.__gate_release('read'))

    @contextlib.asynccontextmanager
    async def transacao_compra(self):
        """Segura a transacao da sessao durante buy-send + receipt-recv
        (issue 240): exclusiva contra leituras e contra outra compra;
        leituras entre si nao se excluem mais (issue 241)."""
        await self.__gate_acquire('buy')
        try:
            yield
        finally:
            await asyncio.shield(self.__gate_release('buy'))

    def envios_recentes(self, janela_s=60.0) -> int:
        try:
            limite = time.monotonic() - janela_s
            with _ENVIOS_LOCK:
                balde = _ENVIOS.get(self.__account_pin)
                return sum(1 for t in balde if t > limite) if balde else 0
        except Exception:
            return 0

    @staticmethod
    def __valida_stake(stake):
        if stake is None:
            return Decimal('1')
        try:
            valor = Decimal(str(stake))
        except Exception:
            raise DemoReadOnlyError() from None
        if (not valor.is_finite() or valor <= 0
                or valor != valor.quantize(Decimal('0.01'))):
            raise DemoReadOnlyError()
        return valor

    def __stake_json(self):
        # JSON canonico do stake: int quando inteiro (1, nao 1.0) -
        # mesmo shape do pin legado amount=1.
        return stake_json(self.__stake)

    @property
    def stake(self):
        return self.__stake

    def set_stake(self, stake):
        # Shape-validado e atomico; a VALIDACAO DE VERDADE (min/max) e a
        # proposal de leitura que o runner faz em seguida (fail-closed:
        # rejeicao da Deriv reverte para o stake anterior, sem compra).
        self.__stake = self.__valida_stake(stake)
        return self.__stake

    def __event(self, code):
        if self.__log is not None:
            try:
                self.__log(code)
            except Exception:
                pass  # A diagnostic callback cannot prevent socket cleanup.

    # --- issue 241: pendentes + leitor dedicado ---------------------
    def __refresh_pending_event(self):
        pendentes=list(self.__pending.values())
        if self.__pending_wildcard is not None:
            pendentes.append(self.__pending_wildcard)
        if any(p['sent'] and not p['future'].done() for p in pendentes):
            self.__pending_event.set()
        else:
            self.__pending_event.clear()

    def __fail_pendentes(self,exc):
        pendentes=list(self.__pending.values())
        self.__pending.clear()
        if self.__pending_wildcard is not None:
            pendentes.append(self.__pending_wildcard)
            self.__pending_wildcard=None
        for pendente in pendentes:
            futuro=pendente['future']
            if not futuro.done():
                # Stop novo por pendente: mesma causa, sem compartilhar
                # traceback entre operacoes concorrentes.
                futuro.set_exception(
                    type(exc)(*exc.args) if isinstance(exc,common.Stop)
                    else exc)
        self.__refresh_pending_event()

    def __cancel_reader(self):
        task=self.__reader_task
        self.__reader_task=None
        self.__reader_ws=None
        self.__reader_generation=None
        if task is not None and not task.done():
            task.cancel()
        return task

    def __ensure_reader(self,generation,ws):
        task=self.__reader_task
        if (task is not None and not task.done()
                and self.__reader_ws is ws
                and self.__reader_generation==generation):
            return
        self.__cancel_reader()
        self.__reader_ws=ws
        self.__reader_generation=generation
        self.__reader_task=asyncio.ensure_future(
            self.__reader_loop(generation,ws))

    async def __reader_loop(self,generation,ws):
        # Leitor dedicado da geracao (issue 241): so chama recv com
        # pendente enviado aguardando resposta - socket ocioso nao e
        # drenado e frame nao solicitado fica no buffer ate a proxima
        # operacao, onde cai na politica fail-closed de frame sem
        # pendente. Cada frame vai para o dono do req_id; o recibo do
        # buy sem req_id conhecido (chamada legada) usa o pendente
        # wildcard unico, validado pelo parser do chamador.
        try:
            while True:
                await self.__pending_event.wait()
                if (generation!=self.__generation or self.__ws is not ws
                        or self.__stopped):
                    return
                raw=await ws.recv()
                self.__ultimo_trafego=time.time()
                common.require(type(raw) in (str,bytes)
                               and len(raw)<=262144,'WS_SIZE')
                obj=json.loads(
                    raw,object_pairs_hook=common.pairs,
                    parse_constant=lambda _:(_ for _ in ()).throw(
                        common.Stop('NONFINITE')))
                req_id=obj.get('req_id') if type(obj) is dict else None
                pendente=None
                if type(req_id) is int and not isinstance(req_id,bool):
                    pendente=self.__pending.pop(req_id,None)
                if pendente is None and self.__pending_wildcard is not None:
                    pendente=self.__pending_wildcard
                    self.__pending_wildcard=None
                if pendente is None:
                    # Frame sem pendente: duplicado, atrasado ou
                    # desconhecido. Fail-closed: nenhum pendente recebe
                    # frame alheio e a sessao aborta pelas operacoes.
                    self.__fail_pendentes(common.Stop('WS_CORRELATION'))
                    return
                self.__refresh_pending_event()
                futuro=pendente['future']
                if futuro.done():
                    self.__fail_pendentes(common.Stop('WS_CORRELATION'))
                    return
                futuro.set_result((raw,obj))
        except asyncio.CancelledError as exc:
            if asyncio.current_task().cancelling():
                raise
            # recv levantou CancelledError sem cancelamento do leitor:
            # e falha do socket, nao parada do leitor - pendentes
            # falham fechados e a operacao propaga o cancelamento.
            self.__fail_pendentes(exc)
        except Exception as exc:
            # Socket morto, frame malformado ou oversize: todos os
            # pendentes em voo falham fechados com a mesma causa
            # mascarada de sempre; a operacao dona aborta a sessao.
            self.__fail_pendentes(exc)

    def __register_pending(self,req_id,generation,ws,sent):
        pendente={'future':asyncio.get_running_loop().create_future(),
                  'generation':generation,'ws':ws,'sent':sent,
                  'req_id':req_id}
        if req_id is None:
            common.require(self.__pending_wildcard is None,
                           'WS_CORRELATION')
            self.__pending_wildcard=pendente
        else:
            common.require(req_id not in self.__pending,'WS_CORRELATION')
            self.__pending[req_id]=pendente
        self.__ensure_reader(generation,ws)
        self.__refresh_pending_event()
        return pendente

    def __drop_pending(self,pendente):
        if pendente['req_id'] is None:
            if self.__pending_wildcard is pendente:
                self.__pending_wildcard=None
        elif self.__pending.get(pendente['req_id']) is pendente:
            del self.__pending[pendente['req_id']]
        futuro=pendente['future']
        if futuro.done() and not futuro.cancelled():
            # Recolhe excecao de pendente ja derrubado (stop/abort) para
            # nao vazar 'exception never retrieved'; o erro da operacao
            # ja subiu pelo caminho dela.
            futuro.exception()
        self.__refresh_pending_event()

    async def __roundtrip(self,payload):
        """Envia payload allowlisted com req_id novo e aguarda SO a
        resposta desse req_id (issue 241). Retorna (raw,obj,req)."""
        ws=self.__ws
        generation=self.__generation
        self.__guard(generation,ws)
        common.require(ws is not None and self.__verified==generation,
                       'NOT_VERIFIED')
        self.__rid+=1
        req=dict(payload,req_id=self.__rid)
        pendente=self.__register_pending(req['req_id'],generation,ws,
                                         sent=False)
        try:
            _registra_envio(self.__account_pin)
            async def _send():
                async with self.__send_lock:
                    await ws.send(json.dumps(req,allow_nan=False,
                                             separators=(',',':')))
            await asyncio.wait_for(_send(),5)
            self.__ultimo_trafego=time.time()
            pendente['sent']=True
            self.__refresh_pending_event()
            self.__guard(generation,ws)
            raw,obj=await asyncio.wait_for(pendente['future'],15)
            self.__guard(generation,ws)
            return raw,obj,req
        finally:
            self.__drop_pending(pendente)

    def stop(self):
        self.__stopped=True
        self.__verified=None
        self.__receipt=None
        self.__receipts_multi={}
        self.__generation+=1
        # Issue 241: pendentes em voo falham fechados na hora; o leitor
        # da geracao morta e cancelado e nunca entrega frame dela.
        self.__fail_pendentes(common.Stop('GENERATION_INVALID'))
        self.__cancel_reader()
        self.__event('demo_readonly_stopped')

    def __guard(self, generation, ws=None):
        common.require(not self.__stopped and generation==self.__generation,'GENERATION_INVALID')
        if ws is not None:
            common.require(self.__ws is ws and self.__verified==generation
                and getattr(getattr(ws,'state',None),'name',None)=='OPEN','SOCKET_INVALID')

    def _diagnostico_socket(self):
        # f9p (Driver 07:49): snapshot ADITIVO do socket autenticado
        # para a sonda: estado, epoch do ultimo trafego, codigo de
        # fechamento. f9p liga o keepalive a cada 30s (decisão registrada).
        ws = self.__ws
        estado = getattr(getattr(ws, 'state', None), 'name', None)
        # f9q (Driver 08:20): ClientConnection (websockets 17.x) NAO
        # tem .rcvd - o codigo de fechamento esta em ws.close_code
        # (fallback: protocol.close_rcvd.code).
        codigo = getattr(ws, 'close_code', None) if ws is not None else None
        if codigo is None and ws is not None:
            proto = getattr(ws, 'protocol', None)
            close_rcvd = getattr(proto, 'close_rcvd', None)
            codigo = getattr(close_rcvd, 'code', None)
        # keepalive: latencia do ultimo pong quando a biblioteca expoe
        # (None quando indisponivel - 'a_cada_30s' prova configuracao)
        latencia = getattr(ws, 'latency', None) if ws is not None else None
        return dict(
            estado=estado if type(estado) is str else None,
            ultimo_trafego_epoch=(self.__ultimo_trafego
                                  if type(self.__ultimo_trafego) is float
                                  else None),
            ws_close_codigo=codigo if type(codigo) is int else None,
            ultimo_pong_latencia_s=(latencia
                                    if type(latencia) in (int, float)
                                    else None),
            conexao_idade_s=(round(time.time()-self.__conectado_em,3)
                             if type(self.__conectado_em) is float
                             else None),
            pings='a_cada_30s')

    async def __release(self,ws=None):
        # Issue 241: liberar derruba pendentes em voo e o leitor da
        # geracao antes de fechar o socket - reconexao nunca herda
        # pendente nem frame da conexao anterior. Com ws dado, so
        # libera se ele ainda e o socket corrente: abort de operacao
        # da geracao antiga nao fecha o socket novo da reconexao.
        async with self.__release_lock:
            if ws is not None and self.__ws is not ws:
                return
            self.__fail_pendentes(common.Stop('SESSION_ABORTED'))
            reader=self.__cancel_reader()
            owner=self.__owner
            self.__ws=None
            self.__conectado_em=None
            self.__verified=None
            self.__receipt=None
            self.__receipts_multi={}
            if reader is not None and reader is not asyncio.current_task():
                try:
                    await asyncio.wait_for(asyncio.shield(reader),2)
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        raise
                except Exception:
                    pass
            if owner is not None:
                try:
                    await asyncio.wait_for(owner.__aexit__(None,None,None),6)
                    self.__owner=None
                except Exception:
                    self.__event('demo_readonly_cleanup_failed')
                    raise DemoReadOnlyError() from None

    async def __falhar(self, exc, ws=None):
        # v22x36zf (Driver 23:32): snapshot do socket ANTES do abort -
        # o estado pre-abort (nao-OPEN, close_code, ultimo trafego,
        # pong e idade da conexao) segue no erro como prova da causa
        # no cycle-log. Regra fail-closed INTACTA: o abort e a falha
        # acontecem exatamente como antes.
        # Issue 241: operacao de geracao ja substituida (socket trocado
        # pela reconexao ou ja liberado por outro abort) so reporta a
        # causa mascarada - nunca aborta a sessao nova.
        snap = self._diagnostico_socket()
        if ws is None or self.__ws is ws:
            await self.__abort(ws)
        diag = _diagnostico_de(exc)
        diag['ws_estado'] = snap
        raise DemoReadOnlyError(**diag) from None

    async def __abort(self,ws=None):
        if ws is not None and self.__ws is not ws:
            return
        self.__generation+=1
        self.__verified=None
        self.__event('demo_readonly_failed')
        # Pendentes em voo falham fechados ja, antes do release: com
        # leituras em paralelo, nenhuma fica esperando frame de uma
        # sessao morta nem recebe resposta de outra operacao.
        self.__fail_pendentes(common.Stop('SESSION_ABORTED'))
        self.__cancel_reader()
        try:
            await self.__release(ws)
        except Exception:
            pass

    async def connect_and_verify(self):
        # Issue 241: escritor exclusivo - espera leituras/compra em voo
        # drenarem (pendentes da geracao antiga terminam ou falham
        # fechados antes da reconexao) e bloqueia operacoes novas ate
        # a sessao nova estar verificada, como o lock legado fazia.
        await self.__gate_acquire('writer')
        try:
            return await self.__connect_and_verify_locked()
        finally:
            await asyncio.shield(self.__gate_release('writer'))

    async def __connect_and_verify_locked(self):
        async with self.__lock:
            self.__generation+=1
            generation=self.__generation
            self.__verified=None
            auth={}
            token=None
            url=None
            try:
                self.__guard(generation)
                await self.__release()
                self.__guard(generation)
                token=await asyncio.wait_for(self.__provider(),10)
                self.__guard(generation)
                common.require(type(token) is str and re.fullmatch(r'pat_[0-9a-f]{64}',token) is not None,'TOKEN_FORMAT')
                auth={'Authorization':'Bearer '+token,'Deriv-App-ID':APP_ID,
                      'Accept':'application/json','Accept-Encoding':'identity'}
                token=None
                async with self.__http() as client:
                    self.__guard(generation)
                    async def rest(method,path):
                        self.__guard(generation)
                        async with client.stream(method,common.HOST+path,headers=auth) as res:
                            self.__guard(generation)
                            common.require(res.status_code==200,'HTTP_NON200')
                            body=bytearray()
                            async for chunk in res.aiter_bytes():
                                self.__guard(generation)
                                body.extend(chunk)
                                common.require(len(body)<=65536,'BODY_LIMIT')
                            result=common.decode(bytes(body))
                        self.__guard(generation)
                        return result
                    accounts=await asyncio.wait_for(rest('GET',common.ACCOUNTS),12)
                    self.__guard(generation)
                    aid=common.choose(accounts,self.__pin,self.__expected_env)
                    # All records for the pinned ID must agree with the expected env/USD/active classification.
                    common.require(all(type(r) is not dict or r.get('account_id')!=aid or
                        (r.get('account_type')==self.__expected_env and r.get('currency')=='USD' and r.get('status')=='active')
                        for r in accounts['data']),'ACCOUNT_CONFLICT')
                    otp=await asyncio.wait_for(rest('POST',common.ACCOUNTS+'/'+aid+'/otp'),12)
                    self.__guard(generation)
                    url=common.demo_url(otp) if self.__expected_env=='demo' else common.real_url(otp)
                self.__guard(generation)
                auth.clear()
                self.__owner=self.__socket(url)
                url=None
                self.__ws=await asyncio.wait_for(self.__owner.__aenter__(),12)
                self.__conectado_em=time.time()
                self.__guard(generation)
                common.require(getattr(getattr(self.__ws,'state',None),'name',None)=='OPEN','SOCKET_INVALID')
                self.__verified=generation
                self.__rid=0
                self.__ensure_reader(generation,self.__ws)
                self.__event('demo_readonly_verified')
                return dict(environment=self.__expected_env,currency='USD',verified=True,can_buy=False,account_type=self.__expected_env)
            except asyncio.CancelledError:
                await self.__abort(self.__ws)
                raise
            except Exception as exc:
                await self.__falhar(exc,self.__ws)
            finally:
                auth.clear()
                token=None
                url=None

    async def __request(self,payload,kind):
        # Private hard allowlist, not a public generic request transport.
        allowed=(payload=={'balance':1} and kind=='balance') or (
            kind=='proposal' and set(payload)=={'proposal','amount','basis','contract_type','currency',
                'duration','duration_unit','underlying_symbol'} and payload.get('proposal')==1
            and payload.get('amount')==self.__stake_json() and payload.get('basis')=='stake' and payload.get('currency')=='USD'
            and payload.get('duration')==CONTRATO_DURACAO_S//60 and payload.get('duration_unit')=='m'
            and payload.get('contract_type') in {'CALL','PUT'} and payload.get('underlying_symbol') in self.__symbols)
        common.require(allowed,'READONLY_ALLOWLIST')
        raw,obj,req=await self.__roundtrip(payload)
        if type(obj) is not dict or 'error' in obj or 'errors' in obj:
            erro = obj.get('error') if type(obj) is dict else None
            cod = erro.get('code') if type(erro) is dict else None
            _det = (erro.get('details')
                    if type(erro) is dict else None)
            raise _ErroApi(cod if type(cod) is str and
                           re.fullmatch(r'[A-Za-z]{2,64}', cod) else None,
                           _janela_da_mensagem(
                               erro.get('message')
                               if type(erro) is dict else None),
                           campo=(_det.get('field')
                                  if type(_det) is dict else None),
                           mensagem=(erro.get('message')
                                     if type(erro) is dict else None),
                           req_id=(obj.get('req_id')
                                   if type(obj.get('req_id')) is int
                                   else None),
                           ts=self.__ultimo_trafego)
        common.require(type(obj.get('req_id')) is int and obj['req_id']==req['req_id']
            and obj.get('msg_type')==kind,'WS_CORRELATION')
        common.require('echo_req' not in obj or obj['echo_req']==req,'WS_ECHO')
        common.require(type(obj.get(kind)) is dict,'WS_RESULT')
        return obj[kind]

    async def balance(self):
        async with self.__leitura():
            ws=self.__ws
            try:
                value=await self.__request({'balance':1},'balance')
                amount=common.number(value.get('balance'))
                common.require(value.get('currency')=='USD','BALANCE_CURRENCY')
                common.require('account_id' not in value or value['account_id']==self.__pin,'BALANCE_ACCOUNT')
                return dict(environment=self.__expected_env,currency='USD',balance=str(amount),can_buy=False,
                    response_schema={k:type(value[k]).__name__ for k in ('balance','currency','loginid','account_id') if k in value})
            except asyncio.CancelledError:
                await self.__abort(ws);raise
            except Exception as exc:
                await self.__falhar(exc,ws)

    async def __quote(self, *, symbol, direction, receipt, multi=False):
        async with self.__leitura():
            ws=self.__ws
            try:
                common.require(type(symbol) is str and symbol in self.__symbols and type(direction) is str
                    and direction in {'CALL','PUT'},'PROPOSAL_SCOPE')
                value=await self.__request(dict(proposal=1,amount=self.__stake_json(),basis='stake',contract_type=direction,
                    currency='USD',duration=CONTRATO_DURACAO_S//60,duration_unit='m',underlying_symbol=symbol),'proposal')
                ask=common.number(value.get('ask_price'));payout=common.number(value.get('payout'))
                common.require(ask==self.__stake and payout>ask and type(value.get('id')) is str
                    and bool(value['id']),'PROPOSAL_VALUE')
                result=dict(environment=self.__expected_env,symbol=symbol,direction=direction,ask_price=str(ask),
                    payout=str(payout),duration_s=CONTRATO_DURACAO_S,can_buy=False,
                    response_schema={k:type(value[k]).__name__ for k in ('id','ask_price','payout') if k in value})
                self.__receipt=None
                if not receipt:
                    return result
                common.require(value['id']==value['id'].strip() and len(value['id'])<=128,'PROPOSAL_ID_FORMAT')
                handle=object()
                item=(handle,self.__generation,self.__ws,symbol,direction,value['id'],time.monotonic(),result)
                if multi:
                    agora=time.monotonic()
                    self.__receipts_multi={h:i for h,i in self.__receipts_multi.items() if 0<=agora-i[6]<=30}
                    self.__receipts_multi[handle]=item
                else:
                    self.__receipt=item
                return handle
            except asyncio.CancelledError:
                await self.__abort(ws);raise
            except Exception as exc:
                await self.__falhar(exc,ws)

    async def proposal(self, *, symbol, direction):
        return await self.__quote(symbol=symbol,direction=direction,receipt=False)

    async def _prepare_reservation_quote(self, *, symbol, direction):
        """Internal opaque handle, not a buy or a reportable proposal identifier."""
        return await self.__quote(symbol=symbol,direction=direction,receipt=True)

    async def _prepare_reservation_quote_multi(self, *, symbol, direction):
        """Aditivo (item 8): como _prepare_reservation_quote, mas guarda o recibo
        num dicionario por handle (varios pendentes ao mesmo tempo, o consume de
        um nao apaga o outro). Devolve (handle, recebido_mono). Nunca compra."""
        handle=await self.__quote(symbol=symbol,direction=direction,receipt=True,multi=True)
        item=self.__receipts_multi.get(handle)
        common.require(item is not None and item[0] is handle,'QUOTE_RECEIPT_INVALID')
        return handle,item[6]

    def _consume_reservation_quote_multi(self, handle, *, symbol, direction, local_key, reserve, min_payout_total=None):
        """Aditivo (item 8): consome SO o recibo deste handle (single-use, local,
        sincrono, NUNCA rede/buy). Mesmas checagens do consume legado."""
        item=self.__receipts_multi.pop(handle,None)
        common.require(item is not None and item[0] is handle,'QUOTE_RECEIPT_INVALID')
        _,generation,ws,pair,side,pid,received,summary=item
        self.__guard(generation,ws)
        age=time.monotonic()-received
        common.require(0<=age<=30 and pair==symbol and side==direction,'QUOTE_RECEIPT_STALE_OR_SCOPE')
        common.require(type(local_key) is bytes and len(local_key)>=16 and callable(reserve),'RESERVATION_BOUNDARY')
        if min_payout_total is not None:
            minimum=common.number(min_payout_total)
            common.require(1<=minimum<=100 and common.number(summary['payout'])/common.number(summary['ask_price'])>=minimum,'PAYOUT_BELOW_MIN')
        ref='dot-'+hmac.new(local_key,('deriv:'+self.__expected_env+':'+self.__pin).encode(),hashlib.sha256).hexdigest()[:32]
        scopes={p:ref+':forex:'+p for p in (PAIRS | self.__forex)
                if p in self.__universe}
        scopes.update({s:ref+':synthetic_index:'+s for s in self.__extra
                       if s in self.__universe})
        result=reserve(pid,scopes)
        common.require(not hasattr(result,'__await__'),'ASYNC_RESERVATION_FORBIDDEN')
        self.__guard(generation,ws)
        return result

    def _consume_reservation_quote(self, handle, *, symbol, direction, local_key, reserve, min_payout_total=None):
        """Synchronous single-use handoff to local reservation, NEVER network/buy.

        No broker expiry field is known. This checks local30s receipt freshness
        only; a future dispatcher must still prove quote eligibility itself.
        """
        item=self.__receipt
        self.__receipt=None
        common.require(item is not None and item[0] is handle,'QUOTE_RECEIPT_INVALID')
        _,generation,ws,pair,side,pid,received,summary=item
        self.__guard(generation,ws)
        age=time.monotonic()-received
        common.require(0<=age<=30 and pair==symbol and side==direction,'QUOTE_RECEIPT_STALE_OR_SCOPE')
        common.require(type(local_key) is bytes and len(local_key)>=16 and callable(reserve),'RESERVATION_BOUNDARY')
        if min_payout_total is not None:
            minimum=common.number(min_payout_total)
            common.require(1<=minimum<=100 and common.number(summary['payout'])/common.number(summary['ask_price'])>=minimum,'PAYOUT_BELOW_MIN')
        ref='dot-'+hmac.new(local_key,('deriv:'+self.__expected_env+':'+self.__pin).encode(),hashlib.sha256).hexdigest()[:32]
        # v22x37zf: namespace do ref segue o ambiente (demo = byte-identico; REAL = proprio, como o runner)
        # This is local synchronous work only. Session cannot gain a buy method through it.
        scopes={p:ref+':forex:'+p for p in (PAIRS | self.__forex)
                if p in self.__universe}
        scopes.update({s:ref+':synthetic_index:'+s for s in self.__extra
                       if s in self.__universe})
        result=reserve(pid,scopes)
        common.require(not hasattr(result,'__await__'),'ASYNC_RESERVATION_FORBIDDEN')
        self.__guard(generation,ws)
        return result

    def _verified_transport(self):
        """Additive read-only snapshot: (ws, guard) of the CURRENT verified generation.

        NOT buy authority. The guard is synchronous and returns True only while
        this exact session, generation and socket remain verified and OPEN.
        """
        generation=self.__generation
        ws=self.__ws
        if (self.__stopped or self.__verified is None or self.__verified!=generation
                or ws is None or getattr(getattr(ws,'state',None),'name',None)!='OPEN'):
            raise DemoReadOnlyError()
        def guard(account_ref,sock=None):
            if type(account_ref) is not str or not account_ref.startswith('dot-'):
                return False
            target=ws if sock is None else sock
            return bool(not self.__stopped and self.__verified==generation
                and self.__generation==generation and self.__ws is target
                and getattr(getattr(target,'state',None),'name',None)=='OPEN')
        return ws,guard

    async def _await_incoming_message(self,*,timeout_s,req_id=None):
        """Recibo do buy roteado por req_id (issue 241): registra o
        pendente do req_id exato do buy e recebe SO o frame dele, mesmo
        com leituras em voo; frame de outra operacao vai para o dono e
        frame sem pendente derruba a sessao fail-closed. Sem req_id
        (chamada legada), pendente wildcard unico recebe o proximo
        frame sem dono e o parser do chamador valida a correlacao.
        Nunca envia."""
        if type(timeout_s) not in (int,float) or isinstance(timeout_s,bool) or not 0<timeout_s<=60:
            raise DemoReadOnlyError()
        if req_id is not None and (type(req_id) is not int
                or isinstance(req_id,bool) or not 0<req_id<=2**53):
            raise DemoReadOnlyError()
        ws=self.__ws;generation=self.__generation
        if ws is None:
            raise DemoReadOnlyError()
        try:
            self.__guard(generation,ws)
            common.require(self.__verified==generation,'NOT_VERIFIED')
            pendente=self.__register_pending(req_id,generation,ws,sent=True)
            try:
                raw,obj=await asyncio.wait_for(pendente['future'],timeout_s)
            finally:
                self.__drop_pending(pendente)
            self.__guard(generation,ws)
            if type(obj) is not dict or 'error' in obj or 'errors' in obj:
                erro = obj.get('error') if type(obj) is dict else None
                cod = erro.get('code') if type(erro) is dict else None
                raise _ErroApi(cod if type(cod) is str and
                               re.fullmatch(r'[A-Za-z]{2,64}', cod) else None)
            return raw if type(raw) is str else raw.decode('utf-8')
        except asyncio.CancelledError:
            await self.__abort(ws);raise
        except Exception as exc:
            await self.__falhar(exc,ws)

    async def _proposal_open_contract_message(self, contract_id):
        """v22m (decisão registrada): leitura ADITIVA allowlisted
        {'proposal_open_contract':1,'contract_id':N} — estado autoritativo
        de UM contrato em voo no gate pos-reconnect (so chamada com
        ordem/proposta em voo). Read-only; nunca canal de buy/ordem.
        Retorna (raw_text, req_id), mesmo contrato de _profit_table_message."""
        if type(contract_id) is not int or isinstance(contract_id, bool) \
                or contract_id <= 0:
            raise DemoReadOnlyError()
        async with self.__leitura():
            ws=self.__ws
            try:
                raw,obj,req=await self.__roundtrip(
                    {'proposal_open_contract':1,'contract_id':contract_id})
                rid=req['req_id']
                if type(obj) is not dict or 'error' in obj or 'errors' in obj:
                    erro = obj.get('error') if type(obj) is dict else None
                    cod = erro.get('code') if type(erro) is dict else None
                    raise _ErroApi(cod if type(cod) is str and
                                   re.fullmatch(r'[A-Za-z]{2,64}', cod) else None)
                common.require(type(obj.get('req_id')) is int and obj['req_id']==rid
                    and obj.get('msg_type')=='proposal_open_contract','WS_CORRELATION')
                common.require('echo_req' not in obj or obj['echo_req']==req,'WS_ECHO')
                common.require(type(obj.get('proposal_open_contract')) is dict,'WS_RESULT')
                return (raw if type(raw) is str else raw.decode('utf-8')),rid
            except asyncio.CancelledError:
                await self.__abort(ws);raise
            except Exception as exc:
                await self.__falhar(exc,ws)

    async def _portfolio_message(self):
        """v22m (decisão registrada): leitura ADITIVA allowlisted {'portfolio':1}
        para o gate de reconciliacao pos-reconnect — 1 chamada barata em
        TODA reconexao, pega contrato aberto que a memoria nao conhece.
        Read-only; nunca canal de buy/ordem. Retorna (raw_text, req_id),
        mesmo contrato de _profit_table_message."""
        async with self.__leitura():
            ws=self.__ws
            try:
                raw,obj,req=await self.__roundtrip({'portfolio':1})
                rid=req['req_id']
                if type(obj) is not dict or 'error' in obj or 'errors' in obj:
                    erro = obj.get('error') if type(obj) is dict else None
                    cod = erro.get('code') if type(erro) is dict else None
                    raise _ErroApi(cod if type(cod) is str and
                                   re.fullmatch(r'[A-Za-z]{2,64}', cod) else None)
                common.require(type(obj.get('req_id')) is int and obj['req_id']==rid
                    and obj.get('msg_type')=='portfolio','WS_CORRELATION')
                common.require('echo_req' not in obj or obj['echo_req']==req,'WS_ECHO')
                common.require(type(obj.get('portfolio')) is dict,'WS_RESULT')
                return (raw if type(raw) is str else raw.decode('utf-8')),rid
            except asyncio.CancelledError:
                await self.__abort(ws);raise
            except Exception as exc:
                await self.__falhar(exc,ws)

    async def _time_message(self):
        """v22n (decisão registrada): leitura ADITIVA allowlisted {'time':1}
        para o sync de relogio — a hora do SERVIDOR Deriv ancora o
        offset local (janela de 5s e bordas do ciclo corrigidas).
        Read-only; retorna (raw_text, req_id), mesmo contrato de
        _portfolio_message."""
        async with self.__leitura():
            ws=self.__ws
            try:
                raw,obj,req=await self.__roundtrip({'time':1})
                rid=req['req_id']
                if type(obj) is not dict or 'error' in obj or 'errors' in obj:
                    erro = obj.get('error') if type(obj) is dict else None
                    cod = erro.get('code') if type(erro) is dict else None
                    raise _ErroApi(cod if type(cod) is str and
                                   re.fullmatch(r'[A-Za-z]{2,64}', cod) else None)
                common.require(type(obj.get('req_id')) is int and obj['req_id']==rid
                    and obj.get('msg_type')=='time','WS_CORRELATION')
                common.require('echo_req' not in obj or obj['echo_req']==req,'WS_ECHO')
                common.require(type(obj.get('time')) is int,'WS_RESULT')
                return (raw if type(raw) is str else raw.decode('utf-8')),rid
            except asyncio.CancelledError:
                await self.__abort(ws);raise
            except Exception as exc:
                await self.__falhar(exc,ws)

    async def _profit_table_message(self, date_from=None):
        """Additive allowlisted {'profit_table':1} read for caller-side reconciliation.

        Read-only; never a buy/order channel. Returns (raw_text, req_id).
        With date_from (reserved_ms//1000-60 do chamador), envia o request
        canonico completo: o echo_req do broker bate com a reconstrucao do
        parser (response_correlation); sem ele, o echo minimo diverge e TODA
        reconciliacao falharia fechada contra o broker real."""
        async with self.__leitura():
            ws=self.__ws
            try:
                if type(date_from) is int and not isinstance(date_from, bool):
                    payload={'profit_table':1,'date_from':date_from,
                             'limit':500,'offset':0,'sort':'DESC'}
                else:
                    payload={'profit_table':1}
                raw,obj,req=await self.__roundtrip(payload)
                rid=req['req_id']
                if type(obj) is not dict or 'error' in obj or 'errors' in obj:
                    erro = obj.get('error') if type(obj) is dict else None
                    cod = erro.get('code') if type(erro) is dict else None
                    raise _ErroApi(cod if type(cod) is str and
                                   re.fullmatch(r'[A-Za-z]{2,64}', cod) else None)
                common.require(type(obj.get('req_id')) is int and obj['req_id']==rid
                    and obj.get('msg_type')=='profit_table','WS_CORRELATION')
                common.require('echo_req' not in obj or obj['echo_req']==req,'WS_ECHO')
                common.require(type(obj.get('profit_table')) is dict,'WS_RESULT')
                return (raw if type(raw) is str else raw.decode('utf-8')),rid
            except asyncio.CancelledError:
                await self.__abort(ws);raise
            except Exception as exc:
                await self.__falhar(exc,ws)

    def socket_aberto(self):
        # v22x36zt (decisão registrada): leitura LOCAL do estado do
        # socket (zero chamada de API) - a checagem pre-sonda do runner
        # reconecta ANTES da sonda em vez de deixar a sonda bater no
        # morto. Aditivo: nenhum comportamento existente muda.
        ws=self.__ws
        return (ws is not None
                and getattr(getattr(ws,'state',None),'name',None)=='OPEN')

    async def close(self):
        self.__generation+=1
        self.__verified=None
        # Issue 241: pendentes em voo falham fechados e o leitor para
        # antes do release; o gate de escritor espera as operacoes
        # drenarem para nao liberar socket com leitura em andamento.
        self.__fail_pendentes(common.Stop('SESSION_ABORTED'))
        self.__cancel_reader()
        await self.__gate_acquire('writer')
        try:
            async with self.__lock:
                await self.__release()
        finally:
            await asyncio.shield(self.__gate_release('writer'))
