"""Pure bounded forex feed. No transport, orders, scheduler, or auth."""
from dataclasses import dataclass,replace
from collections import deque
from datetime import datetime,timezone
import asyncio,json,math,os,re,time
from engine.data.current_public_contract import CurrentPublicConfig,candle_request,parse_candles
from engine.data.current_public_stream import StreamStopped
from engine.models import Candle
from engine.relay.public_api_diagnostic import PUBLIC_OPTIONS_WS
# #8 (decisao registrada): feed publico alinhado ao universo do motor.
from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112 as _UNI
PAIRS=tuple(sorted(_UNI))
SCHEDULE_TTL_S=600  # agenda verificada expira (Driver v15): stale = desconhecido


def _forma_candles(response,count_req):
    # v22x37g (decisão registrada, log-only): FORMA numerica da resposta de candles
    # que causou invalid_candles (so inteiros; NUNCA valores de preco nem
    # texto do servidor), para provar a causa sem adivinhar.
    out=dict(count_req=count_req if type(count_req) is int else None)
    try:
        rows=response.get('candles') if type(response) is dict else None
        if type(rows) is list:
            out['rows']=len(rows)
            ep=[r.get('epoch') for r in rows if type(r) is dict and type(r.get('epoch')) is int and not isinstance(r.get('epoch'),bool)]
            if ep:
                out['primeiro_epoch']=min(ep);out['ultimo_epoch']=max(ep)
                out['desalinhados']=sum(1 for e in ep if e%60)
        out['tem_erro']=bool(type(response) is dict and response.get('error') is not None)
        out['tem_subscription']=bool(type(response) is dict and 'subscription' in response)
    except Exception:
        pass
    return out


def _diag_revisao(old,new,count):
    # v22x37z (decisão registrada, log-only): QUAIS campos da barra revisada mudaram
    # e o tamanho da diferenca em pips arredondado. NUNCA preco bruto. A regra
    # fatal de candle_revised nao muda.
    out=dict(epoch=new.epoch if type(new.epoch) is int else None,
             count_resp=count if type(count) is int else None)
    try:
        pip=0.01 if 'JPY' in str(new.symbol) else 0.0001
        campos=[];maior=0.0
        for k in ('open','high','low','close'):
            a=getattr(old,k);b=getattr(new,k)
            if a!=b:
                campos.append(k);maior=max(maior,abs(b-a)/pip)
        out['campos']=campos
        out['dif_max_pips']=round(maior,1)
        out['velha_no_fim']=bool(old.epoch==new.epoch)
    except Exception:
        pass
    return out


def _resume_frame(r):
    # v22m2f3 (decisão registrada): RESUMO do ultimo frame da Deriv para o
    # diag de silencio/falha. So campos de protocolo; NUNCA corpo do
    # frame, valores de tick, token ou texto de erro do servidor.
    err = r.get('error')
    tick = r.get('tick')
    return dict(msg_type=r.get('msg_type'), req_id=r.get('req_id'),
                error_code=(err.get('code') if type(err) is dict else None),
                symbol=(tick.get('symbol') if type(tick) is dict else None))


def _valid_day(day):
    if type(day) is not str or len(day)!=10 or day[4]!='-' or day[7]!='-':return False
    try:
        datetime.strptime(day,'%Y-%m-%d')
    except ValueError:
        return False
    return True


def _parse_hms(value):
    """'HH:MM:SS' -> segundos do dia, com validacao de faixa; None se ruim."""
    if type(value) is not str:return None
    parts=value.split(':')
    if len(parts)!=3:return None
    try:
        h,m,s=(int(p) for p in parts)
    except ValueError:
        return None
    if not (0<=h<=23 and 0<=m<=59 and 0<=s<=59):return None
    return h*3600+m*60+s


def _parse_candles_tolerant(response,*,config,req_id,received_at):
    """Reclassificacao de linha apos falha do parse estrito (Driver, v15).

    O broker anexa um candle PARCIAL com epoch desalinhado no inicio da janela
    quando o mercado esta fechado (repro 20/11: primeira linha epoch%60!=0,
    demais alinhadas). Regra segura e explicita: SOMENTE a linha com epoch
    desalinhado e pulada (recusa documentada, contada no feed); qualquer
    outro defeito de envelope OU de linha segue FATAL (retorna batch None ->
    o chamador derruba o stream com invalid_candles). Epoch NUNCA e
    normalizado; nada e descartado silenciosamente.
    Retorna (batch|None, rejected) onde rejected e uma tupla de dicts
    sanitizados {reason, epoch}.
    """
    expected=candle_request(config,req_id=req_id)
    if not isinstance(received_at,datetime) or received_at.tzinfo is None or received_at.utcoffset() is None:
        return None,()
    now=received_at.astimezone(timezone.utc).timestamp()
    if not isinstance(response,dict) or response.get('error') is not None:return None,()
    if response.get('msg_type')!='candles' or type(response.get('req_id')) is not int or response['req_id']!=req_id:return None,()
    if 'subscription' in response:return None,()
    echo=response.get('echo_req')
    if not isinstance(echo,dict):return None,()
    for key,value in expected.items():
        if type(echo.get(key)) is not type(value) or echo.get(key)!=value:return None,()
    rows=response.get('candles')
    if not isinstance(rows,list) or not 0<len(rows)<=config.count:return None,()
    closed=[];excluded=0;last=-1;rejected=[];partials=0
    for i,row in enumerate(rows):
        if not isinstance(row,dict) or not all(k in row for k in ('epoch','open','high','low','close')):return None,()
        epoch=row['epoch']
        if type(epoch) is not int or epoch<0:return None,()
        prices=[row[k] for k in ('open','high','low','close')]
        if any(isinstance(p,bool) or not isinstance(p,(int,float)) or p<=0 or p>1e308 or not math.isfinite(p) for p in prices):return None,()
        o,h,l,c=prices
        if not l<=min(o,c)<=max(o,c)<=h:return None,()
        if epoch%config.granularity_s:
            # Unico desvio tolerado (Driver v15): UMA linha parcial, na PRIMEIRA
            # posicao, com OHLC/futuro/limites validos (tudo validado acima e
            # abaixo) e ANTERIOR a primeira barra alinhada (ordenacao via last).
            # Multiplas, fora da primeira posicao ou com qualquer outro
            # defeito = fatal.
            if i!=0 or partials:return None,()
            if epoch>now:return None,()
            partials+=1;last=epoch
            rejected.append(dict(reason='unaligned_epoch',epoch=epoch))
            continue
        if epoch<=last or epoch>now:return None,()
        last=epoch
        if epoch+config.granularity_s<=now:
            closed.append(Candle(config.symbol,config.granularity_s,epoch,o,h,l,c))
        else:
            excluded+=1
    return _TolerantBatch(tuple(closed),excluded,len(rows)),tuple(rejected)


def parse_trading_times_day(data,*,expected):
    """Extrai {underlying_symbol: (day, intervals)} de UMA resposta
    trading_times (Driver v15). expected: {req_id: data_pedida} — o envelope
    precisa casar msg_type, req_id de topo, echo.req_id e a DATA pedida para
    aquele req_id. Qualquer inconsistencia de envelope/formato -> {} (sem
    agenda = fail-closed). Dia fechado ('--' em TODOS os pares) vira
    intervals=(); mistura '--'/horario, horario fora de faixa, lista vazia
    ou intervalo invertido rejeitam o simbolo."""
    if type(data) is not dict or data.get('error') is not None:return {}
    if type(expected) is not dict:return {}
    if data.get('msg_type')!='trading_times':return {}
    rid=data.get('req_id')
    if type(rid) is not int or rid not in expected:return {}
    echo=data.get('echo_req')
    if type(echo) is not dict or echo.get('req_id')!=rid:return {}
    day=echo.get('trading_times')
    if day!=expected[rid] or not _valid_day(day):return {}
    tt=data.get('trading_times')
    if type(tt) is not dict or type(tt.get('markets')) is not list:return {}
    out={};dupes=set()
    try:
        for m in tt['markets']:
            for sm in (m.get('submarkets') or []):
                for s in (sm.get('symbols') or []):
                    sym=s.get('underlying_symbol')
                    if type(sym) is not str:continue
                    if sym in out or sym in dupes:
                        # Simbolo DUPLICADO (mesmo contraditorio) = malformado:
                        # o simbolo inteiro e rejeitado, nunca 'a primeira vence'
                        # (Driver v15, repro com duas entradas EURUSD conflitantes).
                        dupes.add(sym);out.pop(sym,None);continue
                    times=s.get('times')
                    if type(times) is not dict:continue
                    opens=times.get('open');closes=times.get('close')
                    if type(opens) is not list or type(closes) is not list or len(opens)!=len(closes) or not opens:continue
                    dashes=[x=='--' for x in opens+closes]
                    if all(dashes):
                        out[sym]=(day,())  # dia fechado
                        continue
                    if any(dashes):continue  # mistura '--'/horario = malformado
                    iv=[];ok=True
                    for o,c in zip(opens,closes):
                        op=_parse_hms(o);cp=_parse_hms(c)
                        if op is None or cp is None or not op<cp:ok=False;break
                        iv.append((op,cp))
                    if ok and all(0<=a<b<=86400 for a,b in iv):out[sym]=(day,tuple(iv))
    except (AttributeError,TypeError):return {}
    return out


def parse_active_symbols(data,*,req_id):
    """{underlying_symbol: negociavel_agora} de active_symbols brief (Driver
    v15). Suspenso conta como fechado (conservador); envelope ruim -> {}."""
    if type(data) is not dict or data.get('error') is not None:return {}
    if data.get('msg_type')!='active_symbols':return {}
    if type(data.get('req_id')) is not int or data['req_id']!=req_id:return {}
    echo=data.get('echo_req')
    if type(echo) is not dict or echo.get('req_id')!=req_id or echo.get('active_symbols')!='brief':return {}
    rows=data.get('active_symbols')
    if type(rows) is not list:return {}
    out={}
    for s in rows:
        if type(s) is not dict:continue
        sym=s.get('underlying_symbol')
        if type(sym) is not str:continue
        out[sym]=(s.get('exchange_is_open')==1 and s.get('is_trading_suspended')==0)
    return out


@dataclass(frozen=True)
class _TolerantBatch:
    """Mesma forma de PublicCandleBatch, montada fora do modulo pinado."""
    closed:tuple
    excluded_open_count:int
    received_count:int
    symbol_identity:str='request_and_echo'
    source_endpoint:str=PUBLIC_OPTIONS_WS
    broker_settlement_verified:bool=False
@dataclass(frozen=True)
class ForexPublicConfig(CurrentPublicConfig):
    symbol:str='frxEURUSD'
    extra_symbols:frozenset|None=None
    def __post_init__(self):
        # Opt-in Driver v15 (ensaios tecnicos em sintetico 24/7): extra_symbols
        # ADITIVO amplia a allowlist; default None mantem R_100 e cia recusados
        # exatamente como antes (fail-closed, PAIRS pinada intacta).
        extra=self.extra_symbols
        if not (extra is None or (type(extra) is frozenset
                and all(type(s) is str and s not in PAIRS
                        and re.fullmatch(r'[A-Za-z0-9_]{1,32}',s) is not None
                        for s in extra))):raise ValueError('forex config')
        if (self.endpoint!=PUBLIC_OPTIONS_WS
                or (self.symbol not in PAIRS
                    and not (type(extra) is frozenset and self.symbol in extra))
                or type(self.granularity_s) is not int
                or self.granularity_s!=60 or type(self.count) is not int or not 1<=self.count<=100):raise ValueError('forex config')
def time_request():
    # Referencia publica de relogio do servidor Deriv na MESMA conexao
    # publica (campo `time`, sem dependencia nova). req_id=4: 1=candles,
    # 2=ticks, 3=forget, agenda do runner usa 16+ — sem colisao.
    return dict(time=1,req_id=4)

class ForexPublicFeed:
    MAX_FRAMES=15000;MAX_BYTES=20*1024*1024;MAX_FRAME_BYTES=65536
    def __init__(self,symbol,*,duration_s=1200,history_count=3,extra_symbols=None):
        self.config=ForexPublicConfig(symbol=symbol,count=history_count,
                                      extra_symbols=extra_symbols)
        if type(duration_s) is not int or not 900<=duration_s<=2100:raise ValueError('duration')
        self.duration_s=duration_s;self.ticks=deque(maxlen=512);self.batch=None;self.subscription_id=None
        self.stopped_reason=None;self.start=None;self.last_mono=None;self.frames=0;self.bytes=0
        self.last_candles_rx=None;self.last_frame=None
        # v22x36k diag (assistente): requisicao de subscribe e resposta crua
        # do Stop, para o log da causa provada.
        self.last_subscribe_requests=None;self.last_stop_response=None
        # v22x 9e (Driver 05:02/decisão registrada): reconnect refaz o
        # SNAPSHOT COMPLETO de candles (ticks_history style=candles,
        # count total) em vez do incremental de 2 - o incremental nao
        # preenchia a lacuna da queda e o merge parava em candle_gap.
        # O merge segue validando continuidade contra o batch mantido:
        # gap nao preenchido DE VERDADE = stop (fail-closed intacto).
        self._snapshot_pendente=False;self._count_em_curso=None
        self._snapshot_retry_usado=False;self.snapshot_retry_total=0
        # v22x37z (decisão registrada): contagens de candles ENVIADAS e ainda sem
        # resposta (multiconjunto). Cada resposta valida consome UMA; limpa
        # na reconexao. Evita validar o snapshot de 100 contra o count=2 de
        # um poll posterior (mesmo req_id=1).
        self._contagens_pendentes=[]
        self._rastreia_contagens=False
        # v22m2f4 (decisão registrada item 2): conn_seq marca a GERACAO da
        # conexao (0 = primeira); resubscribe so e reconhecido depois
        # de um reset_para_reconnect (reconexao disparada por nos).
        self.conn_seq=0;self.last_resubscribe=None
        # v22m2f6 (decisão registrada): integridade do ciclo cortado —
        # gap de tick marcado por geracao e duplicados contados.
        self.last_gap=None;self.dups_blocked=0;self.replays_identicos=0
        self.server_offset_s=None
        # v15 : recusa documentada de linhas de candle puladas e agenda
        # de pregão (trading_times) para market_closed e gaps legítimos.
        self.rejected_candle_rows=0;self.last_candle_rejection=None
        self.candle_revisoes_ok=0;self.last_candle_revisao_ok=None;self.candles_suspeitos=()
        self._market_schedules={};self._market_verified=False;self._market_divergent=False
        self._market_verified_at=None
        # Bug 25: evento do ultimo candle FECHADO do feed assinado.
        # ingest_candles (refresh sincronizado no fechamento) e a
        # unica fonte; quem espera o fechamento aguarda o EVENTO com
        # os timestamps de recebimento, sem poll de snapshot nem
        # fetch novo dentro do ciclo. Aditivo: snapshot legado igual.
        self.ultimo_fechado_epoch=None
        self.ultimo_fechado_rx_utc=None
        self.ultimo_fechado_rx_mono=None
        self._evento_fechado=None
        self._evento_fechado_loop=None

    def set_market_schedule(self,*,day_utc,intervals):
        """Registra a agenda UTC de um dia: tupla de pares (open_s, close_s) em
        segundos do dia; () = fechado o dia todo. Dia inexistente, duplicado
        ou intervalo invalido = erro de programacao (ValueError); o chamador
        de rede trata defensivamente."""
        if not _valid_day(day_utc):
            raise ValueError('market schedule day')
        if type(intervals) is not tuple or any(
                type(i) is not tuple or len(i)!=2 or type(i[0]) is not int or type(i[1]) is not int
                or not 0<=i[0]<i[1]<=86400 for i in intervals):
            raise ValueError('market schedule intervals')
        self._market_schedules[day_utc]=intervals

    def apply_market_schedule(self,*,days,active_open,now_epoch):
        """Cruzamento agenda x active_symbols (Driver v15): a agenda so fica
        VERIFICADA quando as duas fontes existem e CONCORDAM no instante da
        aplicacao. Divergencia = fail-closed: agenda descartada e feed marcado
        divergente (sem tolerancia de linha, sem gap legitimo, sem estado
        limpo). Fonte ausente = nao verificado (mesmo efeito fail-closed)."""
        seen=set();fresh={}
        for day,iv in days:
            if day in seen:
                raise ValueError('market schedule duplicate day')
            seen.add(day)
            if not _valid_day(day):
                raise ValueError('market schedule day')
            if (type(iv) is not tuple or any(
                    type(i) is not tuple or len(i)!=2 or type(i[0]) is not int
                    or type(i[1]) is not int or not 0<=i[0]<i[1]<=86400
                    for i in iv)):
                raise ValueError('market schedule intervals')
            fresh[day]=iv
        if active_open is None:return
        dt=datetime.fromtimestamp(now_epoch,timezone.utc)
        iv=fresh.get(dt.strftime('%Y-%m-%d'))
        if iv is None:return
        secs=dt.hour*3600+dt.minute*60+dt.second
        open_now=any(o<=secs<c for o,c in iv)
        if open_now!=bool(active_open):
            self._market_schedules={};self._market_verified=False
            self._market_verified_at=None
            self._market_divergent=True
            return
        # Aplicacao ATOMICA da geracao (Driver v15): a agenda anterior e
        # SUBSTITUIDA pelas datas desta geracao — nada de prova velha misturada
        # com prova nova. Aplicacao concordante limpa divergencia anterior.
        self._market_schedules=fresh
        self._market_verified=True
        self._market_divergent=False
        self._market_verified_at=now_epoch  # frescor da prova MAIS VELHA (TTL)

    def invalidate_market_schedule(self):
        """Uma nova geracao de verificacao comecou (Driver v15): a prova
        anterior NAO vale para a nova — agenda e frescor caem ate a aplicacao
        atomica de agenda-do-dia + active_symbols da MESMA geracao. A trava de
        divergencia permanece ate uma aplicacao concordante."""
        self._market_schedules={};self._market_verified=False
        self._market_verified_at=None

    def market_status(self,now_epoch):
        """'open'/'closed' com agenda VERIFICADA e FRESCA (TTL); 'divergent'
        quando as fontes divergiram; None sem verificacao ou vencida
        (fail-closed para quem consome)."""
        if self._market_divergent:return 'divergent'
        if not self._market_verified:return None
        if type(now_epoch) not in (int,float) or not math.isfinite(now_epoch):return None
        if (type(self._market_verified_at) not in (int,float)
                or now_epoch-self._market_verified_at>SCHEDULE_TTL_S):
            return None  # agenda vencida = desconhecido (Driver v15)
        dt=datetime.fromtimestamp(now_epoch,timezone.utc)
        iv=self._market_schedules.get(dt.strftime('%Y-%m-%d'))
        if iv is None:return None
        secs=dt.hour*3600+dt.minute*60+dt.second
        return 'open' if any(o<=secs<c for o,c in iv) else 'closed'

    def _bar_market_closed(self,bar_open_epoch,now_epoch):
        """True so quando a barra [t, t+60) esta INTEIRA fora de qualquer janela
        aberta da agenda VERIFICADA do seu dia; None sem verificacao — inclusive
        com a prova VENCIDA (TTL): gap nunca se classifica com agenda velha
        (Driver v15)."""
        if self._market_divergent or not self._market_verified:return None
        if (type(now_epoch) not in (int,float) or not math.isfinite(now_epoch)
                or type(self._market_verified_at) not in (int,float)
                or now_epoch-self._market_verified_at>SCHEDULE_TTL_S):
            return None
        dt=datetime.fromtimestamp(bar_open_epoch,timezone.utc)
        iv=self._market_schedules.get(dt.strftime('%Y-%m-%d'))
        if iv is None:return None
        secs=dt.hour*3600+dt.minute*60+dt.second
        for o,c in iv:
            if o<=secs<c or o<secs+60<=c or (secs<o and secs+60>c):return False
        return True

    def _gap_within_closed_schedule(self,a_epoch,b_epoch,now_epoch):
        """Gap legitimo (Driver v15): TODA barra ausente entre a e b precisa
        estar inteira em janela fechada da agenda verificada E FRESCA; agenda
        ausente/nao verificada/vencida ou qualquer barra em janela aberta =
        False (fatal)."""
        t=a_epoch+60
        while t<b_epoch:
            if self._bar_market_closed(t,now_epoch) is not True:return False
            t+=60
        return True
    def requests(self):
        if self.config.count==100 and self.batch and not self._snapshot_pendente:
            cfg=replace(self.config,count=2)
        else:
            cfg=self.config
        self._snapshot_pendente=False
        # Count efetivamente ENVIADO: o parse da resposta valida o echo
        # contra este mesmo count (snapshot cheio ou incremental de 2).
        self._count_em_curso=cfg.count
        self._registra_contagem(cfg.count)
        _reqs=(candle_request(cfg,req_id=1),
               dict(ticks=self.config.symbol,subscribe=1,req_id=2))
        self.last_subscribe_requests=_reqs
        return _reqs
    def stop(self,reason):self.stopped_reason=reason;raise StreamStopped(reason)
    def active(self):
        if self.stopped_reason:self.stop(self.stopped_reason)
    def clock(self,value):
        if type(value) not in (int,float) or not math.isfinite(value):self.stop('invalid_clock')
        return value
    def reset_para_reconnect(self):
        # v22m2f3 (decisão registrada): conexao NOVA recebe subscription id
        # NOVA; o estado de CONEXAO da tentativa anterior nao pode
        # derrubar a proxima (subscription_changed / active() fail-closed
        # ja no schedule). Limpa APENAS estado de conexao; ticks/candles
        # (dados de mercado com epoch proprio) e agenda ficam.
        self.subscription_id=None;self.stopped_reason=None
        # v22m2f6 (decisão registrada): batch (candles fechados) FICA —
        # o merge do ingest_candles valida continuidade contra ele
        # (candle_regressed/revised/gap); zerar aqui escondia lacuna.
        self.frames=0;self.bytes=0;self.last_candles_rx=None
        self.start=None;self.last_mono=None;self.last_frame=None
        self.conn_seq+=1;self.last_resubscribe=None;self.last_gap=None
        # 9e: a proxima assinatura desta conexao NOVA pede o snapshot
        # completo (backfill da lacuna via o proprio merge validado).
        self._snapshot_pendente=True
        self._snapshot_retry_usado=False
        self._contagens_pendentes=[]
    def _registra_contagem(self,count):
        # Limite pequeno: polls sem resposta nao crescem sem fim.
        self._rastreia_contagens=True
        self._contagens_pendentes.append(count)
        del self._contagens_pendentes[:-8]
    def _count_da_resposta(self,response):
        # Resposta so e validada contra uma contagem realmente ENVIADA e
        # ainda pendente. Eco presente tem que bater (o parse estrito
        # segue conferindo o echo inteiro). Retorna (count|None).
        echo=response.get('echo_req') if type(response) is dict else None
        ec=echo.get('count') if type(echo) is dict else None
        if type(ec) is int and ec in self._contagens_pendentes:return ec
        return None
    def retry_snapshot_unico(self):
        # v22x37h (decisão registrada): UM retry por conexao do snapshot completo
        # (count=100, rebusca o historico do gap) apos invalid_candles. Mesmo
        # parse estrito e merge fail-closed: se a nova resposta tambem for
        # invalida, o stop acontece igual a antes. Devolve o request ou None.
        if (self._snapshot_retry_usado or self.config.count!=100
                or self.stopped_reason!='invalid_candles'):
            return None
        self._snapshot_retry_usado=True
        self.snapshot_retry_total+=1
        self.stopped_reason=None
        self._snapshot_pendente=False
        self._count_em_curso=self.config.count
        self._registra_contagem(self.config.count)
        return candle_request(self.config,req_id=1)
    def timecheck(self,mono):
        self.clock(mono)
        if self.last_mono is not None and mono<self.last_mono:self.stop('clock_reversed')
        if self.start is not None and mono-self.start>=self.duration_s:self.stop('duration_limit')
    def ingest_candles(self,response,received_at):
        if type(response) is dict:self.last_frame=_resume_frame(response)
        self.active()
        _cc=self._count_em_curso
        _pend=None
        if self.config.count==100 and self._rastreia_contagens:
            _pend=self._count_da_resposta(response)
            if _pend is None:
                # Duplicada, fora de ordem ou de contagem nao pedida/ja
                # consumida: nunca passa (fail-closed igual ao parse estrito).
                self.last_stop_response=_resume_frame(response) if type(response) is dict else {}
                self.last_stop_response['forma']=_forma_candles(response,_cc)
                self.stop('invalid_candles')
            cfg=replace(self.config,count=_pend)
        elif self.config.count==100 and type(_cc) is int and _cc!=self.config.count:
            cfg=replace(self.config,count=_cc)
        elif self.config.count==100 and _cc is None and self.batch:
            cfg=replace(self.config,count=2)
        else:
            cfg=self.config
        rejected=()
        try:batch=parse_candles(response,config=cfg,req_id=1,received_at=received_at)
        except ValueError:
            # Tolerancia SOMENTE em contexto de mercado fechado VERIFICADO
            # (agenda cruzada com active_symbols; Driver v15): a linha parcial
            # desalinhada que o broker anexa com o mercado fechado e pulada e
            # contada. Em mercado aberto ou sem verificacao segue FATAL.
            _ms=self.market_status(received_at.timestamp())
            # v22x37zz28p (decisão registrada): opt-in ODT_PARCIAL_PRIMEIRA_MERCADO_ABERTO=1
            # tolera tambem com mercado open (ou sem agenda); divergent segue fatal.
            _abre=(os.environ.get('ODT_PARCIAL_PRIMEIRA_MERCADO_ABERTO')=='1'
                   and _ms in ('open',None))
            if _ms!='closed' and not _abre:
                self.last_stop_response=_resume_frame(response)
                self.last_stop_response['forma']=_forma_candles(response,cfg.count)
                self.stop('invalid_candles')
            batch,rejected=_parse_candles_tolerant(response,config=cfg,req_id=1,received_at=received_at)
            if batch is None:
                self.last_stop_response=_resume_frame(response)
                self.last_stop_response['forma']=_forma_candles(response,cfg.count)
                self.stop('invalid_candles')
            if rejected:
                self.rejected_candle_rows+=len(rejected)
                self.last_candle_rejection=dict(rejected[-1],count=len(rejected))
                if _ms!='closed':self.last_candle_rejection['mercado']=_ms or 'desconhecido'
        if _pend is not None:self._contagens_pendentes.remove(_pend)
        if rejected and not batch.closed and not batch.excluded_open_count:
            # Nenhuma linha valida: sem batch novo e SEM carimbo de recebimento
            # (o canal nao se provou); a recusa ja ficou registrada.
            return self.batch
        if self.batch and batch.closed and self.batch.closed and batch.closed[-1].epoch<self.batch.closed[-1].epoch:self.stop('candle_regressed')
        if self.config.count==100:
            old=self.batch.closed if self.batch else ()
            rows={c.epoch:c for c in old}
            # v22x 9e: snapshot COMPLETO pos-reconnect (cfg.count==config.count
            # com batch vivo) traz barras mais velhas que a cauda por desenho;
            # elas validam por IDENTIDADE (revised segue fatal) e a regressao
            # regressao de CAUDA segue pega pelo cheque pre-merge
            # (batch.closed[-1] nao pode recuar). Incremental (count=2):
            # guarda por linha byte-identica.
            snapshot=old and cfg.count==self.config.count
            for c in batch.closed:
                if old and not snapshot and c.epoch<old[-1].epoch:self.stop('candle_regressed')
                _ab=self._revisao_absorve(rows[c.epoch],c) if (c.epoch in rows and rows[c.epoch]!=c) else None
                if _ab is not None:
                    # registro(relay do parent): NUNCA derruba o feed
                    # por revisao de candle: atualiza no lugar e loga (par,
                    # epoch, delta em pips); delta > limiar de suspeita so
                    # marca o candle como suspeito e segue.
                    self.candle_revisoes_ok+=1
                    _d=_diag_revisao(rows[c.epoch],c,cfg.count)
                    _d['par']=str(c.symbol);_d['suspeita']=bool(_ab)
                    _d['recebido_epoch']=int(received_at.timestamp())
                    self.last_candle_revisao_ok=_d
                    if _ab:self.candles_suspeitos=(self.candles_suspeitos+(c.epoch,))[-50:]
                elif c.epoch in rows and rows[c.epoch]!=c and self._revisao_pequena(rows[c.epoch],c,old):
                    # registro(relay do parent): revisao pequena da
                    # barra da cauda atualiza no lugar (o merge abaixo usa o
                    # candle novo para votos/indicadores) e loga; sem stop.
                    self.candle_revisoes_ok+=1
                    self.last_candle_revisao_ok=_diag_revisao(rows[c.epoch],c,cfg.count)
                elif c.epoch in rows and rows[c.epoch]!=c:
                    self.last_stop_response=_resume_frame(response)
                    self.last_stop_response['revisao']=_diag_revisao(rows[c.epoch],c,cfg.count)
                    self.stop('candle_revised')
                rows[c.epoch]=c
            merged=tuple(rows[k] for k in sorted(rows))
            for a,b in zip(merged,merged[1:]):
                # Gap so e legitimo quando TODAS as barras ausentes estao em
                # janela fechada comprovada pela agenda verificada (fim de
                # semana); qualquer outro gap segue fatal (Driver v15).
                if b.epoch-a.epoch!=60 and not self._gap_within_closed_schedule(
                        a.epoch,b.epoch,received_at.timestamp()):
                    self.stop('candle_gap')
            batch=replace(batch,closed=merged[-100:])  # Wire counts remain last-response metadata.
        self.batch=batch
        # Canal de candles e pollado (refresh a cada CANDLE_REFRESH_S): registra o
        # recebimento da ultima resposta VALIDA. parse_candles ja validou received_at.
        self.last_candles_rx=received_at.timestamp()
        # Bug 25: avanco do ultimo fechado = evento (ancora do ciclo
        # sai do recebimento real, nao do poll seguinte).
        if batch.closed:
            _ep=int(batch.closed[-1].epoch)+int(batch.closed[-1].granularity_s)
            if self.ultimo_fechado_epoch is None or _ep>self.ultimo_fechado_epoch:
                self.ultimo_fechado_epoch=_ep
                self.ultimo_fechado_rx_utc=self.last_candles_rx
                try:
                    self.ultimo_fechado_rx_mono=asyncio.get_running_loop().time()
                except RuntimeError:
                    self.ultimo_fechado_rx_mono=None
                _ev=self._evento_fechado
                if _ev is not None:
                    try:
                        _loop=asyncio.get_running_loop()
                    except RuntimeError:
                        _loop=None
                    if _loop is not None and _loop is self._evento_fechado_loop:
                        _ev.set()
                    elif self._evento_fechado_loop is not None:
                        try:
                            self._evento_fechado_loop.call_soon_threadsafe(_ev.set)
                        except RuntimeError:
                            pass
        return batch
    def ultimo_candle_fechado(self):
        # (close_epoch, rx_utc, rx_mono) do ultimo fechado provado
        # pelo feed assinado, ou None. Sem fetch, sem snapshot.
        if self.ultimo_fechado_epoch is None:
            # Batch legado (fake/replay) sem evento: deriva do batch.
            if self.batch and self.batch.closed:
                _c=self.batch.closed[-1]
                return (int(_c.epoch)+int(_c.granularity_s),
                        self.last_candles_rx, None)
            return None
        return (self.ultimo_fechado_epoch,self.ultimo_fechado_rx_utc,
                self.ultimo_fechado_rx_mono)
    async def aguarda_candle_fechado(self,fecha_alvo,*,timeout_s):
        # Espera o EVENTO do fechamento >= fecha_alvo ate timeout_s.
        # Devolve ultimo_candle_fechado() ou None no estouro. Nao faz
        # fetch nem poll: o refresh pos-fechamento do pump alimenta.
        if type(fecha_alvo) not in (int,float) or isinstance(fecha_alvo,bool):
            raise ValueError('invalid_fecha_alvo')
        if type(timeout_s) not in (int,float) or isinstance(timeout_s,bool) or timeout_s<0:
            raise ValueError('invalid_timeout_s')
        atual=self.ultimo_candle_fechado()
        if atual is not None and atual[0]>=fecha_alvo:
            return atual
        loop=asyncio.get_running_loop()
        if self._evento_fechado is None or self._evento_fechado_loop is not loop:
            self._evento_fechado=asyncio.Event()
            self._evento_fechado_loop=loop
        ev=self._evento_fechado
        ev.clear()
        # Reconfere apos armar (corrida ingest entre o cheque e o clear).
        atual=self.ultimo_candle_fechado()
        if atual is not None and atual[0]>=fecha_alvo:
            return atual
        limite=loop.time()+float(timeout_s)
        while True:
            restante=limite-loop.time()
            if restante<=0:
                return None
            ev.clear()
            atual=self.ultimo_candle_fechado()
            if atual is not None and atual[0]>=fecha_alvo:
                return atual
            try:
                await asyncio.wait_for(ev.wait(),timeout=restante)
            except asyncio.TimeoutError:
                return None
            atual=self.ultimo_candle_fechado()
            if atual is not None and atual[0]>=fecha_alvo:
                return atual
            # Evento de fechamento anterior ao alvo: segue esperando
            # o proximo dentro do mesmo teto.
    def _revisao_absorve(self,old_bar,new_bar):
        """Opt-in ODT_CANDLE_REVISAO_SEM_STOP=1 (default ausente = legado:
        toda revisao e fatal). Devolve None (nao absorve), False (absorve)
        ou True (absorve e marca suspeito: delta max em pips acima de
        ODT_CANDLE_REVISAO_SUSPEITA_PIPS, default 2.0). So a mesma barra
        (epoch) com valores finitos."""
        if os.environ.get('ODT_CANDLE_REVISAO_SEM_STOP')!='1':return None
        try:
            lim=float(os.environ.get('ODT_CANDLE_REVISAO_SUSPEITA_PIPS') or 2.0)
            if not math.isfinite(lim) or lim<=0:lim=2.0
            if new_bar.epoch!=old_bar.epoch:return None
            pip=0.01 if 'JPY' in str(new_bar.symbol) else 0.0001
            maior=0.0
            for k in ('open','high','low','close'):
                a=getattr(old_bar,k);b=getattr(new_bar,k)
                if not(math.isfinite(a) and math.isfinite(b)):return None
                maior=max(maior,abs(b-a)/pip)
            return maior>lim
        except Exception:
            return None
    def _revisao_pequena(self,old_bar,new_bar,old):
        """Opt-in ODT_CANDLE_REVISAO_TOL_PIPS (default ausente = legado:
        toda revisao e fatal). Pequena = mesma barra (epoch) do batch atual
        com diferenca maxima em pips <= limiar, em QUALQUER posicao: o
        snapshot pos-reconnect rebusca barras antigas e uma revisao
        historica ja vista nao pode virar falha nova em loop (soak 08:44,
        17 reconnects pela mesma barra de 0,1 pip)."""
        raw=os.environ.get('ODT_CANDLE_REVISAO_TOL_PIPS')
        if not raw:return False
        try:
            tol=float(raw)
            if not math.isfinite(tol) or tol<=0:return False
            if not old:return False
            pip=0.01 if 'JPY' in str(new_bar.symbol) else 0.0001
            if new_bar.epoch!=old_bar.epoch:return False
            for k in ('open','high','low','close'):
                a=getattr(old_bar,k);b=getattr(new_bar,k)
                if not(math.isfinite(a) and math.isfinite(b)):return False
                if abs(b-a)/pip>tol:return False
            return True
        except Exception:
            return False
    FUTURE_TICK_TOLERANCE_S=2   # tolerancia de FUTURO do tick vs relogio do servidor (Driver/decisão registrada)
    MAX_CLOCK_OFFSET_S=5        # offset servidor-local absorvido; alem disso = relogio quebrado (fail-closed)
    def ingest_time(self,raw,*,received_epoch):
        # Resposta publica de horario do servidor: mede o offset relogio-local
        # vs servidor para o guardrail de tick_age. Validacao no mesmo padrao
        # dos demais canais (msg_type/req_id/echo/identidade); offset fora de
        # +-MAX_CLOCK_OFFSET_S = relogio local quebrado = stop (fail-closed).
        self.active();self.clock(received_epoch)
        if type(raw) not in (str,bytes) or len(raw)>self.MAX_FRAME_BYTES:self.stop('frame_limit')
        try:r=json.loads(raw)
        except (ValueError,UnicodeError,RecursionError):self.stop('invalid_json')
        if type(r) is dict:self.last_frame=_resume_frame(r)
        if type(r) is not dict or r.get('error') is not None or r.get('msg_type')!='time' or type(r.get('req_id')) is not int or r['req_id']!=4:self.stop('response_correlation')
        echo=r.get('echo_req');expected=time_request()
        if type(echo) is not dict or any(type(echo.get(k)) is not type(v) or echo[k]!=v for k,v in expected.items()):self.stop('echo_mismatch')
        server=r.get('time')
        if type(server) is not int or server<0:self.stop('server_time_identity')
        offset=server-received_epoch
        if not -self.MAX_CLOCK_OFFSET_S<=offset<=self.MAX_CLOCK_OFFSET_S:self.stop('clock_offset')
        self.server_offset_s=offset
    def ingest_tick(self,raw,*,received_epoch,monotonic_now):
        self.active();self.timecheck(monotonic_now);self.clock(received_epoch)
        if type(raw) not in (str,bytes) or len(raw)>self.MAX_FRAME_BYTES:self.stop('frame_limit')
        size=len(raw.encode() if isinstance(raw,str) else raw)
        if size>self.MAX_FRAME_BYTES or self.bytes+size>self.MAX_BYTES or self.frames>=self.MAX_FRAMES:self.stop('frame_limit')
        try:r=json.loads(raw)
        except (ValueError,UnicodeError,RecursionError):self.stop('invalid_json')
        if type(r) is dict:self.last_frame=_resume_frame(r)
        if type(r) is not dict or r.get('error') is not None or r.get('msg_type')!='tick' or type(r.get('req_id')) is not int or r['req_id']!=2:self.stop('response_correlation')
        echo=r.get('echo_req');expected=dict(ticks=self.config.symbol,subscribe=1,req_id=2)  # v22x37z: sem efeito colateral (requests() trocava a contagem de candles a cada tick)
        if type(echo) is not dict or any(type(echo.get(k)) is not type(v) or echo[k]!=v for k,v in expected.items()):self.stop('echo_mismatch')
        sub=r.get('subscription',{}).get('id');tick=r.get('tick',{})
        if type(sub) is not str or not 1<=len(sub)<=256 or self.subscription_id is not None and sub!=self.subscription_id:self.stop('subscription_changed')
        epoch=tick.get('epoch');quote=tick.get('quote')
        if tick.get('symbol')!=self.config.symbol or type(epoch) is not int or epoch<0:self.stop('tick_identity')
        if type(quote) not in (int,float) or not math.isfinite(quote) or not 0<quote<=1e308:self.stop('tick_quote')
        offset=self.server_offset_s
        if offset is None:
            if not 0<=received_epoch-epoch<=60:self.stop('tick_age')
        else:
            # Referencia = relogio do SERVIDOR (offset medido via `time`):
            # futuro <=FUTURE_TICK_TOLERANCE_S aceito; alem disso, e ticks
            # mais velhos que 60s, seguem recusados (sem afrouxar o resto).
            if not -self.FUTURE_TICK_TOLERANCE_S<=received_epoch+offset-epoch<=60:self.stop('tick_age')
        # v22x37f (decisão registrada): na 1a frame de uma conexao NOVA o servidor
        # reenvia o ultimo tick conhecido. Tick IDENTICO (mesmo epoch E mesma
        # cotacao do ultimo aceito) e idempotente: ignorado, sem virar tick
        # novo (last_mono nao muda). Epoch menor, ou igual com cotacao
        # diferente, ou fora da 1a frame, continua duplicate_or_out_of_order.
        if self.conn_seq and self.frames==0 and self.ticks and epoch==self.ticks[-1][0] and quote==self.ticks[-1][1]:
            self.start=monotonic_now if self.start is None else self.start
            self.last_resubscribe=dict(event='resubscribe',conn_seq=self.conn_seq,frame=self.frames+1)
            self.subscription_id=sub;self.frames+=1;self.bytes+=size;self.replays_identicos+=1
            return
        if self.ticks and epoch<=self.ticks[-1][0]:self.dups_blocked+=1;self.stop('duplicate_or_out_of_order')
        self.start=monotonic_now if self.start is None else self.start;self.last_mono=monotonic_now
        # v22m2f4 (decisão registrada item 2): id NOVO aceito aqui so vem de
        # resubscribe da NOSSA reconexao (o reset limpou o id); marca o
        # evento com a geracao da conexao. Mudanca de id SEM reconexao
        # continua fail-closed acima (subscription_changed).
        if self.conn_seq:self.last_resubscribe=dict(event='resubscribe',conn_seq=self.conn_seq,frame=self.frames+1)
        # v22m2f6 (decisão registrada): marca o GAP de tick da reconexao
        # (ultimo tick pre-corte -> primeiro tick da conexao nova).
        if self.conn_seq and self.ticks and self.last_gap is None:self.last_gap=dict(conn_seq=self.conn_seq,from_epoch=self.ticks[-1][0],to_epoch=epoch,gap_s=epoch-self.ticks[-1][0])
        self.subscription_id=sub;self.ticks.append((epoch,quote));self.frames+=1;self.bytes+=size
    def snapshot(self,now_epoch,monotonic_now):
        self.active();self.timecheck(monotonic_now);self.clock(now_epoch)
        candle=self.batch.closed[-1] if self.batch and self.batch.closed else None
        tick=self.ticks[-1] if self.ticks else None
        ta=now_epoch+(self.server_offset_s or 0)-tick[0] if tick else None;ca=now_epoch-candle.epoch-60 if candle else None
        # candle_channel_age_s: idade do RECEBIMENTO da ultima resposta valida de
        # candles. O canal e pollado (refresh periodico), entao a idade da barra
        # fechada (candle_age_s) faz serra de 60-90s por fase de poll sem falha
        # real; o consumidor que precisa de frescor de canal usa a chave nova.
        # snapshot_status MANTEM a semantica legada (close_age<=60): contrato
        # travado por consumidores e testes existentes.
        channel_age=now_epoch-self.last_candles_rx if self.last_candles_rx is not None else None
        idle=monotonic_now-self.last_mono if self.last_mono is not None else None
        # Piso de tick_age = -FUTURE_TICK_TOLERANCE_S SOMENTE com offset do
        # servidor medido: coerente com o ingest (tick ate 2s "no futuro" na
        # referencia do servidor e dado valido, NAO escondido). Sem offset o
        # piso segue 0 (tick futuro = replay/relogio adulterado = recusa).
        ta_floor=-self.FUTURE_TICK_TOLERANCE_S if self.server_offset_s is not None else 0
        ok=ta is not None and ca is not None and idle is not None and ta_floor<=ta<=60 and 0<=ca<=60 and 0<=idle<=60
        return dict(symbol=self.config.symbol,last_tick=tick,candle_batch=self.batch,snapshot_status='available' if ok else 'unavailable',tick_age_s=ta,server_offset_s=self.server_offset_s,candle_age_s=ca,candle_channel_age_s=channel_age,rejected_candle_rows=self.rejected_candle_rows,last_candle_rejection=self.last_candle_rejection,candle_revisoes_ok=self.candle_revisoes_ok,last_candle_revisao_ok=self.last_candle_revisao_ok,candles_suspeitos=self.candles_suspeitos,market_status=self.market_status(now_epoch),ultimo_fechado_epoch=self.ultimo_fechado_epoch,ultimo_fechado_rx_utc=self.ultimo_fechado_rx_utc,ultimo_fechado_rx_mono=self.ultimo_fechado_rx_mono)
    def forget_request(self):
        return dict(forget=self.subscription_id,req_id=3) if self.subscription_id else None
