"""Cliente único para provedores de chat compatíveis com OpenAI."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import os
import time
from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Protocol, Callable, Awaitable

import httpx


# The runner supplies decision context during collection in either account mode.
# Task-local so concurrent agents, retries and role clones cannot mix candles.
OPENROUTER_TRADE_CONTEXT = ContextVar('openrouter_trade_context', default=None)
_OPENROUTER_SYSTEM = (
    'Sintetize apenas os votos direcionais disponíveis; não presuma dados '
    'de mercado nem invente fontes. Sem evidência suficiente ou em empate, '
    'use direction null. Retorne apenas JSON com direction CALL, PUT ou null, '
    'confidence numérica de 0 a 1 e rationale curta e não vazia.'
)


class OpenRouterContextUnavailable(RuntimeError):
    """No authorized, meaningful trade context for this attempt."""


def _openrouter_trade_context(raw: dict) -> dict:
    from engine.agents.directional_contract import AGENT_IDS
    from engine.data.forex_universe_20261112 import FOREX_UNIVERSE_20261112

    par, hora = raw.get('par'), raw.get('hora')
    if callable(hora):
        hora = hora()  # trusted decision clock; only evaluated on this route
    par = par if type(par) is str else ''
    frx = par if par.startswith('frx') else 'frx' + par
    if (frx not in FOREX_UNIVERSE_20261112 or type(hora) is not int
            or not 946684800000 <= hora < 4102444800000):  # UTC ms, 2000..2099
        raise OpenRouterContextUnavailable('contexto de trade inválido')
    direcao, resultado = raw.get('direcao'), raw.get('resultado')
    votos = []
    rows = raw.get('votos')
    if type(rows) in (list, tuple) and len(rows) <= len(AGENT_IDS):
        for row in rows:
            if type(row) is not dict:
                continue
            papel, status, lado = (row.get(k) for k in ('agent', 'status', 'action'))
            if type(papel) is not str or papel not in AGENT_IDS or papel in (
                    voto['agente'] for voto in votos):
                continue
            lado = lado if (status == 'available' and type(lado) is str
                            and lado in ('CALL', 'PUT')) else None
            votos.append({'agente': papel, 'direcao': lado})
    if not any(voto['direcao'] for voto in votos):
        raise OpenRouterContextUnavailable('síntese sem votos direcionais')
    return dict(par=frx[3:], hora=hora,
                direcao=direcao if type(direcao) is str and direcao in ('CALL', 'PUT') else 'ESPERAR',
                resultado=resultado if type(resultado) is str and resultado in (
                    'GANHOU', 'PERDEU', 'EMPATE') else None,
                votos=votos)


def _openrouter_zdr_refused(response) -> bool:
    """Only explicit provider-policy incompatibility permits one downgrade."""
    if response.status_code not in (400, 404):
        return False
    try:
        err = response.json().get('error', {})
        msg = err.get('message', '').lower()
        field = err.get('param')
        return (field in ('provider.zdr', 'zdr')
                or ('no endpoints' in msg and any(term in msg for term in (
                    'data policy', 'data collection', 'retention', 'zdr')))
                or ('zdr' in msg and any(term in msg for term in (
                    'unsupported', 'not supported', 'not available'))))
    except (AttributeError, TypeError, ValueError):
        return False


class QuotaExceeded(RuntimeError):
    """Limite diário local de chamadas à IA atingido."""


class BudgetExceeded(RuntimeError):
    """Orçamento finito de chamadas de IA (por candidato/decisão) esgotado."""


def _saude_marca_llm(ok, erro, t0):
    """Saude da fonte llm em MEMORIA (sem disco/lock); nunca levanta."""
    try:
        from engine.data.saude_fontes import marca
        marca('llm', ok, erro, latencia_s=time.monotonic() - t0)
    except Exception:
        pass


def _erro_pende(exc):
    """Log de erros (ODT_ERROS_LOG): so memoria, nunca levanta."""
    try:
        from engine.ops.erros_log import pende_excecao
        pende_excecao('llm', exc)
    except Exception:
        _FALHAS_ERRO['n'] += 1


_FALHAS_ERRO = {'n': 0}


class BudgetedLlmClient:
    """Envolve um LlmClient com um teto finito de chamadas.

    Uso: debates multi-rodada e reflexões de memória, para que uma decisão
    nunca consuma a cota diária inteira. O limite diário e o RPM do cliente
    interno continuam valendo; este teto é por candidato/decisão.
    """

    def __init__(self, inner: LlmClient, max_calls: int) -> None:
        if type(max_calls) is not int or not 1<=max_calls<=20:
            raise ValueError("max_calls deve ser >= 1")
        self.inner = inner
        self.remaining = int(max_calls)

    @property
    def uso_por_agente(self):
        return getattr(self.inner, 'uso_por_agente', None)

    @property
    def last_uso(self):
        # v22x37zz28d: o agente le o uso da ultima chamada via este
        # cliente; o orcamento so repassa o do cliente interno.
        return getattr(self.inner, 'last_uso', None)

    async def complete(self, system: str, user: str, model: str,
                       *, agent=None) -> str:
        if self.remaining <= 0:
            raise BudgetExceeded("orçamento de chamadas de IA esgotado")
        self.remaining -= 1
        # v22x36h (decisão registrada): rotulo do agente propagado quando
        # o cliente interno o aceita (diagnostico rota<->agente).
        inner = self.inner.complete
        if 'agent' in (getattr(inner, '__kwdefaults__', None) or {}):
            return await inner(system, user, model, agent=agent)
        return await inner(system, user, model)

    async def complete_after_invalid(self, system: str, user: str,
                                     model: str, *, agent=None) -> str:
        # v22l (Driver 17:27; decisão registrada): encaminha o fallback de
        # modelo ao cliente interno com o MESMO teto por decisao; sem
        # isso, DirectionalAgent via budget NUNCA alcancava o
        # _FailoverLlmClient (getattr devolvia None). Sem rota interna:
        # ValueError, e o voto cai em invalid_response como antes.
        # v22x36zd (decisão registrada): o parametro agent faltava aqui
        # (o complete ja tinha) - com interno que aceita agent= (o
        # _FailoverLlmClient do runner aceita) o ramo abaixo quebrava
        # com NameError, que NAO e capturado pelo base.py e escapava
        # do agente. Agora o rotulo chega como no complete.
        nxt = getattr(self.inner, 'complete_after_invalid', None)
        if not callable(nxt):
            raise ValueError('fallback de modelo indisponivel')
        if self.remaining <= 0:
            raise BudgetExceeded("orçamento de chamadas de IA esgotado")
        self.remaining -= 1
        if 'agent' in (getattr(nxt, '__kwdefaults__', None) or {}):
            return await nxt(system, user, model, agent=agent)
        return await nxt(system, user, model)


class LlmClient(Protocol):
    async def complete(self, system: str, user: str, model: str) -> str: ...


class _RateLimiter:
    """One rolling window per account/endpoint and event loop, not cross-process."""
    def __init__(self,rpm,daily_limit,clock,sleep):
        self.rpm=rpm;self.daily_limit=daily_limit;self.clock=clock;self.sleep=sleep
        self.timestamps=deque();self.lock=asyncio.Lock();self.day=None;self.count=0

    async def acquire(self):
        async with self.lock:
            while True:
                today=datetime.now(timezone.utc).date()
                if self.day!=today:self.day=today;self.count=0
                if self.count>=self.daily_limit:raise QuotaExceeded("limite diário de chamadas à IA atingido")
                now=self.clock()
                while self.timestamps and self.timestamps[0]<=now-60:self.timestamps.popleft()
                if len(self.timestamps)<self.rpm:
                    self.timestamps.append(now);self.count+=1;return
                await self.sleep(max(.001,self.timestamps[0]+60-now))


from weakref import WeakKeyDictionary
_LOOP_LIMITERS=WeakKeyDictionary()


class HttpLlmClient:
    """Cliente HTTP com cache por prompt, limite diário e limite de taxa (RPM).

    Provedores compatíveis com OpenAI podem ser escolhidos via AI_PROVIDER;
    AI_API_BASE_URL permite configurar a URL quando necessária.

    O limite de taxa (40 RPM por padrão) é compartilhado entre todas as
    instâncias com o mesmo provedor, base_url e api_key (hash interno).
    """

    _PROVIDER_URLS = {
        "openai": "https://api.openai.com/v1/chat/completions",
        "openrouter": "https://openrouter.ai/api/v1/chat/completions",
        "groq": "https://api.groq.com/openai/v1/chat/completions",
        "together": "https://api.together.xyz/v1/chat/completions",
    }

    def __init__(
        self,
        provider: str | None = None,
        api_key: str | None = None,
        daily_call_limit: int | None = None,
        base_url: str | None = None,
        rpm_limit: int | None = None,
        *,
        request_timeout_s: float | None = None,
        cache_enabled: bool = True,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        json_response_format: bool | None = None,
        openrouter_trade_fallback: bool = False,
        _clock: Callable[[], float] | None = None,
        _sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        # v22h (decisão registrada): o voto e um JSON curto — o default do
        # provedor (NIM: max_tokens 16384, reasoning_effort high) gasta
        # 10-13s por chamada em raciocinio desnecessario. Kwargs
        # ADITIVOS: default None = os campos NAO vao no payload
        # (legado byte-identico); o runner do ensaio opta por cap
        # baixo e thinking OFF.
        if max_tokens is not None:
            if type(max_tokens) is not int or not 1 <= max_tokens <= 32768:
                raise ValueError("max_tokens fora de 1..32768")
            self._max_tokens = max_tokens
        else:
            self._max_tokens = None
        if reasoning_effort is not None:
            if reasoning_effort not in ('none', 'low', 'medium', 'high'):
                raise ValueError("reasoning_effort invalido")
            self._reasoning_effort = reasoning_effort
        else:
            self._reasoning_effort = None
        # v22x4 (decisão registrada): response_format json_object (Groq
        # suporta) forca a resposta a ser JSON puro - o raciocinio dos
        # modelos gpt-oss fica fora do content e o parser tolerante
        # deixa de receber texto/cerca de codigo em volta do voto.
        # Kwarg ADITIVO: default None = campo fora do payload
        # (legado byte-identico).
        if json_response_format is not None:
            if type(json_response_format) is not bool:
                raise ValueError("json_response_format must be bool")
            self._json_response_format = json_response_format
        else:
            self._json_response_format = None
        # v22f (decisão registrada): timeout por chamada parametrizavel
        # (kwarg ADITIVO; default None = 30s legado intacto). O runner
        # do ensaio opta por 12s: ReadTimeout de 30s numa janela de 60s
        # mata o ciclo; o failover cai na proxima chave/modelo free.
        if request_timeout_s is not None:
            if not (0.1 <= float(request_timeout_s) <= 120.0):
                raise ValueError("request_timeout_s fora de 0.1..120")
            self._request_timeout_s = float(request_timeout_s)
        else:
            self._request_timeout_s = 30.0
        self.provider = (provider if provider is not None else os.getenv("AI_PROVIDER", "")).strip().lower()
        self._openrouter_trade_fallback = openrouter_trade_fallback is True
        self.api_key = api_key if api_key is not None else os.getenv("AI_API_KEY", "")
        self.daily_call_limit = int(daily_call_limit if daily_call_limit is not None else os.getenv("AI_DAILY_CALL_LIMIT", "200"))
        self.base_url = base_url or os.getenv("AI_API_BASE_URL") or self._PROVIDER_URLS.get(self.provider, "")

        # RPM limit: padrão 40, máximo 40, 0 inválido, não aumentado por config/env
        rpm = rpm_limit if rpm_limit is not None else 40
        if rpm <= 0 or rpm > 40:
            raise ValueError("rpm_limit deve estar entre 1 e 40")
        self._rpm_limit = rpm

        # Chave interna para compartilhar limiter (hash da api_key, nunca exposto)
        key_parts = f"{self.provider}\0{self.base_url}\0{self.api_key}"
        self._limiter_key = hashlib.sha256(key_parts.encode("utf-8")).hexdigest()[:32]

        # v22g (decisão registrada): o cache (chave model+system+user) NAO
        # tem identidade de ciclo — o prompt nao leva window/candle/
        # cycle_id, entao duas bordas com o mesmo instantaneo de
        # mercado colidem e o ciclo B reaproveitaria voto de outro
        # candle. Kwarg ADITIVO cache_enabled: default True (legado e
        # testes pinados intactos); o runner do ensaio opta por False
        # (cada ciclo chama o provedor; votos nunca cruzam ciclos).
        self._cache_enabled = bool(cache_enabled)
        self._cache: dict[str, str] = {}
        # v22x4 hotfix 9b: corpo REDIGIDO do ultimo HTTP 400 (ver
        # _redigir_corpo_http); o failover colhe p/ o llm_routes.
        self._last_400_body: str | None = None
        # Pacote 5: o ultimo 429 foi recusa por OTPM (parametrizacao).
        self._last_429_otpm = False
        self._clock = _clock or time.monotonic
        self._sleep = _sleep or asyncio.sleep
        self._limiter: _RateLimiter | None = None
        self.last_uso: dict | None = None
        # v22x37zz28c: kwargs do chat template (so por papel/clone); None = fora do payload.
        self._chat_template_kwargs: dict | None = None
        self._system_prefixo: str | None = None

    async def _get_limiter(self) -> _RateLimiter:
        loop=asyncio.get_running_loop()
        registry=_LOOP_LIMITERS.setdefault(loop,{})
        limiter=registry.get(self._limiter_key)
        if limiter is None:
            limiter=_RateLimiter(self._rpm_limit,self.daily_call_limit,self._clock,self._sleep)
            registry[self._limiter_key]=limiter
        else:
            limiter.rpm=min(limiter.rpm,self._rpm_limit)
            limiter.daily_limit=min(limiter.daily_limit,self.daily_call_limit)
        self._limiter=limiter
        return limiter

    def _payload(self, model: str, system: str, user: str) -> dict:
        # v22h: max_tokens/reasoning_effort SO entram quando setados —
        # com os defaults o payload e identico ao legado.
        if self._openrouter_trade_fallback:
            raw = OPENROUTER_TRADE_CONTEXT.get()
            if (self.provider != 'openrouter'
                    or self.base_url != self._PROVIDER_URLS['openrouter']
                    or type(model) is not str
                    or not re.fullmatch(r'[a-z0-9_.-]+/[a-z0-9_.-]+:free', model)
                    or type(raw) is not dict or raw.get('papel') != 'synthesis'):
                raise OpenRouterContextUnavailable('rota sem contexto autorizado')
            # Nunca derive a projeção do prompt antigo, mesmo durante retry.
            contexto = _openrouter_trade_context(raw)
            body = {
                'model': model,
                'messages': [{'role': 'system', 'content': _OPENROUTER_SYSTEM},
                             {'role': 'user', 'content': json.dumps(contexto, allow_nan=False,
                                                                  separators=(',', ':'))}],
                'provider': {'zdr': True, 'max_price': {'prompt': 0, 'completion': 0,
                                                       'request': 0}},
            }
            if self._max_tokens is not None:
                body['max_tokens'] = self._max_tokens
            return body
        if self._system_prefixo:
            system = self._system_prefixo + system
        body = {"model": model, "messages": [{"role": "system", "content": system},
                                             {"role": "user", "content": user}]}
        if self._max_tokens is not None:
            body["max_tokens"] = self._max_tokens
        if self._reasoning_effort is not None:
            body["reasoning_effort"] = self._reasoning_effort
        if self._json_response_format:
            body["response_format"] = {"type": "json_object"}
        if self._chat_template_kwargs:
            body["chat_template_kwargs"] = dict(self._chat_template_kwargs)
        return body

    async def complete(self, system: str, user: str, model: str) -> str:
        self._last_400_body = None
        self._last_429_otpm = False
        self.last_http_status = None
        self.last_ratelimit = None
        if self._openrouter_trade_fallback:
            body = self._payload(model, system, user)
            # O prompt original (e campos livres) foi descartado. Não o
            # registre, nem em hash, e nunca registre valores descartados.
            logging.getLogger(__name__).info('openrouter_contexto_redigido')
            system, user = (msg['content'] for msg in body['messages'])
        key = hashlib.sha256(f"{model}\0{system}\0{user}".encode("utf-8")).hexdigest()
        if self._cache_enabled and key in self._cache:
            return self._cache[key]

        if not self.api_key or not self.base_url:
            raise RuntimeError("configure AI_PROVIDER, AI_API_KEY e, se necessário, AI_API_BASE_URL")

        _otpm = teto_max_tokens(self.provider, model)
        if (_otpm is not None and self._max_tokens is not None
                and self._max_tokens > _otpm):
            raise MaxTokensAcimaOtpm(model, self._max_tokens, _otpm)

        limiter = await self._get_limiter()
        await limiter.acquire()

        self.last_ratelimit = None   # nunca herda headers de outra chamada
        _t0_saude = time.monotonic()
        try:
            async with httpx.AsyncClient(timeout=self._request_timeout_s) as client:
                response = await client.post(
                    self.base_url,
                    headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                    json=(body if self._openrouter_trade_fallback
                          else self._payload(model, system, user)),
                )
                if self._openrouter_trade_fallback and _openrouter_zdr_refused(response):
                    logging.getLogger(__name__).info('openrouter_zdr_incompativel')
                    # Mesmo contrato, teto free e prazo da tentativa, sem
                    # abrir o corpo legado ou ignorar o limitador local.
                    body = {**body, 'provider': {'max_price': body['provider']['max_price']}}

                    async def _post_without_zdr():
                        await limiter.acquire()
                        return await client.post(
                            self.base_url,
                            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                            json=body,
                        )

                    response = await asyncio.wait_for(
                        _post_without_zdr(),
                        timeout=max(0, self._request_timeout_s - (time.monotonic() - _t0_saude)),
                    )
                # v22x4 hotfix 9b (decisão registrada): HTTP 400 com JSON
                # mode (prompt sem a palavra json, param incompativel
                # com o modelo) refaz a chamada UMA vez sem
                # response_format — o parser tolerante absorve. O corpo
                # do 400 fica REDIGIDO em self._last_400_body para o
                # diagnostico do Driver (NUNCA chave/URL/token).
                # getattr: fakes de teste antigos nao tem status_code
                if (not self._openrouter_trade_fallback
                        and getattr(response, 'status_code', None) == 400):
                    self._last_400_body = _redigir_corpo_http(response)
                    if self._json_response_format:
                        body = self._payload(model, system, user)
                        body.pop("response_format", None)
                        response = await client.post(
                            self.base_url,
                            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                            json=body,
                        )
                        if getattr(response, 'status_code', None) == 400:
                            self._last_400_body = _redigir_corpo_http(response)
                self.last_http_status = getattr(response, 'status_code', None)
                self.last_ratelimit = _extrai_ratelimit(response)
                if getattr(response, 'status_code', None) == 429:
                    self._last_429_otpm = eh_429_otpm(
                        _redigir_corpo_http(response))
                response.raise_for_status()
                data = response.json()
        except Exception as _exc_http:
            _saude_marca_llm(False, type(_exc_http).__name__, _t0_saude)
            if not self._openrouter_trade_fallback:
                _erro_pende(_exc_http)
            raise
        _saude_marca_llm(True, None, _t0_saude)

        # v22h (Driver 12:05): rotas-roteador (OpenRouter 'openrouter/
        # free') escolhem o modelo — registrar o modelo REAL devolvido
        # em cada chamada, senao o p50/p95 mistura modelos. Atributo
        # ADITIVO (None quando o provedor nao devolve o campo).
        self._last_response_model = (model if self._openrouter_trade_fallback
                                     else data.get("model"))
        # v22x37zz27: uso/forma da chamada (so numeros e hash curto).
        self.last_uso = _diag_uso(data, system, user)
        try:
            result = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            _err = ValueError("resposta inesperada do provedor de IA")
            _err.diag_provedor = _diag_provedor(data)
            _err.diag_provedor.update(self.last_uso or {})
            raise _err from exc
        if not isinstance(result, str):
            _err = ValueError("resposta inesperado do provedor de IA")
            _err.diag_provedor = _diag_provedor(data)
            _err.diag_provedor.update(self.last_uso or {})
            raise _err

        if self._cache_enabled:
            self._cache[key] = result
        return result


# Pacote 5 (decisão registrada): teto de max_tokens por modelo Groq.
# - qwen/qwen3.8-27b: 1000 = OTPM MEDIDO na conta Free (429 com Limit
#   1000, Requested 1024). Os headers x-ratelimit-* da Groq so trazem
#   requests e tokens totais: NAO trazem limite de saida.
# - gpt-oss-20b e gpt-oss-120b: 2048 = piso MEDIDO, 1 amostra cada
#   (sonda 28/11 indices 5 e 6: HTTP 200 com max_tokens 2048, JSON on,
#   0,83 s e 0,877 s). A producao manda 1024 na Groq (aceite:~13951) e
#   2048 no papel multiround (TETO_TOKENS_PAPEL). OTPM real acima de 2048
#   NAO medido; amostra unica, sem teste de concorrencia.
# - Modelo Groq fora da tabela: teto conservador 400 (OTPM_PADRAO_GROQ).
# Outros provedores: sem validacao local (OTPM e conceito medido so na
# Groq; a producao usa max_tokens 512 neles).
OTPM_POR_MODELO = {"qwen/qwen3.8-27b": 1000,
                   "openai/gpt-oss-20b": 2048,
                   "openai/gpt-oss-120b": 2048}
OTPM_PADRAO_GROQ = 400


def teto_max_tokens(provider, model):
    """Teto local de max_tokens para (provedor, modelo); None = sem
    validacao local."""
    if model in OTPM_POR_MODELO:
        return OTPM_POR_MODELO[model]
    if str(provider or "").lower() == "groq":
        return OTPM_PADRAO_GROQ
    return None


class MaxTokensAcimaOtpm(RuntimeError):
    """max_tokens pedido acima do OTPM conhecido do modelo: recusado
    LOCALMENTE antes do POST (nao gasta chamada nem cota). RuntimeError
    (nao ValueError): o failover segue para a proxima rota."""

    def __init__(self, model, pedido, limite):
        super().__init__("max_tokens acima do OTPM do modelo")
        self.model = model
        self.pedido = pedido
        self.limite = limite


def eh_429_otpm(corpo) -> bool:
    """True se o corpo (ja redigido) de um 429 e a recusa por tamanho
    de saida (OTPM): parametrizacao errada, NAO esgotamento do modelo."""
    t = str(corpo or "")
    return "OTPM" in t or "output tokens per minute" in t.lower()


_RL_CHAVES = ('x-ratelimit-limit-requests', 'x-ratelimit-limit-tokens',
              'x-ratelimit-remaining-requests',
              'x-ratelimit-remaining-tokens',
              'x-ratelimit-reset-requests', 'x-ratelimit-reset-tokens',
              # outros provedores (nomes sem sufixo) e espera sugerida
              'x-ratelimit-limit', 'x-ratelimit-remaining',
              'x-ratelimit-reset', 'retry-after')


def _extrai_ratelimit(response) -> dict | None:
    """Headers de rate limit de QUALQUER provedor: so as chaves da
    whitelist _RL_CHAVES e so valor curto numerico ou duracao (ex. 1000,
    1m26.4s); data/texto livre e descartado. Fakes sem headers voltam
    None. Nunca levanta; nunca chave, cookie ou conteudo."""
    import re
    try:
        h = getattr(response, 'headers', None)
        if h is None:
            return None
        out = {}
        for k in _RL_CHAVES:
            v = h.get(k)
            if isinstance(v, str) and re.fullmatch(r'[0-9][0-9A-Za-z.]{0,31}', v):
                out[k] = v
        return out or None
    except Exception:
        return None


def _redigir_corpo_http(response) -> str | None:
    """v22x4 hotfix 9b (decisão registrada): extrai o motivo de um corpo
    de erro HTTP (ex. {"error":{"message":"..."}} da Groq) REDIGIDO:
    sem URLs, sem seguencias longas (chaves/tokens), teto de 240
    chars. Falha de parse = None (nunca levanta)."""
    try:
        texto = ""
        try:
            data = response.json()
            err = data.get("error") if isinstance(data, dict) else None
            if isinstance(err, dict):
                texto = str(err.get("message") or "")
            elif isinstance(err, str):
                texto = err
            if not texto and isinstance(data, dict):
                texto = str(data.get("message") or "")
        except Exception:
            texto = ""
        if not texto:
            texto = str(getattr(response, "text", "") or "")
        if not texto:
            return None
        import re as _re
        texto = _re.sub(r"https?://\S+", "<url>", texto)
        texto = _re.sub(r"[A-Za-z0-9_\-]{24,}", "<red>", texto)
        return texto[:240]
    except Exception:
        return None


class FakeLlmClient:
    """Cliente de teste que devolve uma resposta JSON fixa."""

    def __init__(self, response: str = '{"approve": true, "confidence": 0.7, "rationale": "dados favoráveis"}') -> None:
        self.response = response
        self.calls: list[tuple[str, str, str]] = []

    async def complete(self, system: str, user: str, model: str) -> str:
        self.calls.append((system, user, model))
        return self.response


def parse_vote_json(response: str) -> dict:
    """Extrai o primeiro objeto JSON válido, mesmo cercado por texto."""
    decoder = json.JSONDecoder()
    for index, char in enumerate(response):
        if char == "{":
            try:
                value, _ = decoder.raw_decode(response[index:])
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    raise ValueError("resposta sem objeto JSON válido")


def _candidatos_json(response):
    """v22j: substrings {...} BALANCEADAS na ordem em que abrem, com
    controle de string/escape — texto e raciocinio em volta sao
    ignorados sem afrouxar nada do conteudo."""
    i, n = 0, len(response)
    while i < n:
        if response[i] != '{':
            i += 1
            continue
        depth, in_str, esc, fim = 0, False, False, None
        for j in range(i, n):
            ch = response[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == '\\':
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    fim = j
                    break
        if fim is None:
            return
        yield response[i:fim + 1]
        i = fim + 1


_MOTIVOS_PARSE = (
    ('resposta excede tamanho', 'resposta_grande'),
    ('JSON inv', 'json_invalido'),
    ('resposta n', 'nao_objeto'),
    ('chaves inv', 'chaves'),
    ('direction deve', 'direction'),
    ('confidence deve', 'confidence_tipo'),
    ('confidence fora', 'confidence_faixa'),
    ('rationale inv', 'rationale'),
    ('source bounds', 'fontes_grandes'),
    ('Out of range float', 'numero_nao_finito'),
    # v22x37w: ValueError que nascem fora do parse do voto
    ('resposta inesperad', 'provedor_inesperado'),
    ('fallback de modelo', 'sem_fallback'),
    ('resposta sem objeto', 'sem_objeto'),
)


def _diag_uso(data, system, user) -> dict:
    """v22x37zz27 (so log): tamanho do prompt, tokens do provedor, chars
    de reasoning, finish e hash curto do prompt. NUNCA texto/chave."""
    import re
    out = {"prompt_chars": len(system) + len(user),
           "prompt_sha16": hashlib.sha256(
               (system + "\0" + user).encode("utf-8")).hexdigest()[:16]}
    try:
        uso = data.get("usage") if isinstance(data, dict) else None
        for k_out, k_in in (("prompt_tokens", "prompt_tokens"),
                            ("completion_tokens", "completion_tokens")):
            v = uso.get(k_in) if isinstance(uso, dict) else None
            out[k_out] = v if type(v) is int else None
        # pacote 5: tokens servidos do cache de prompt (so inteiro; a chave
        # so existe quando o provedor a mandou, o resto fica identico).
        _det = uso.get("prompt_tokens_details") if isinstance(uso, dict) else None
        _cd = _det.get("cached_tokens") if isinstance(_det, dict) else None
        if type(_cd) is int:
            out["cached_tokens"] = _cd
        ch = data.get("choices") if isinstance(data, dict) else None
        c0 = ch[0] if isinstance(ch, list) and ch else None
        msg = c0.get("message") if isinstance(c0, dict) else None
        fin = c0.get("finish_reason") if isinstance(c0, dict) else None
        out["finish_uso"] = (fin if isinstance(fin, str)
                             and re.fullmatch(r"[a-z_]{1,24}", fin) else None)
        rc = None
        if isinstance(msg, dict):
            rc = msg.get("reasoning_content") or msg.get("reasoning")
        out["reasoning_chars"] = len(rc) if isinstance(rc, str) else 0
    except Exception:
        pass
    return out


def _diag_provedor(data) -> dict:
    """v22x37z diag (so log): FORMA da resposta do provedor que nao trouxe
    texto. Apenas tokens curtos e contagens; NUNCA texto, prompt, chave."""
    import re
    out = {}
    try:
        ch = data.get("choices") if isinstance(data, dict) else None
        out["choices_n"] = len(ch) if isinstance(ch, list) else None
        c0 = ch[0] if isinstance(ch, list) and ch else None
        msg = c0.get("message") if isinstance(c0, dict) else None
        fin = c0.get("finish_reason") if isinstance(c0, dict) else None
        out["finish"] = (fin if isinstance(fin, str)
                         and re.fullmatch(r"[a-z_]{1,24}", fin) else None)
        cont = msg.get("content") if isinstance(msg, dict) else None
        out["content_tipo"] = type(cont).__name__
        out["tem_reasoning"] = bool(isinstance(msg, dict) and (
            msg.get("reasoning_content") or msg.get("reasoning")))
    except Exception:
        pass
    return out


def motivo_invalido(exc) -> str:
    """Codigo FIXO do motivo de uma resposta invalida (v22x37v). So casa
    o inicio da mensagem de erro com a lista fechada acima; o texto do
    erro, prompt, resposta e chaves nunca saem daqui."""
    try:
        msg = exc.args[0] if exc.args else ''
    except Exception:
        return 'outro'
    if type(msg) is not str:
        return 'outro'
    for prefixo, codigo in _MOTIVOS_PARSE:
        if msg.startswith(prefixo):
            return codigo
    return 'outro'


def origem_invalido(exc) -> str:
    """Origem do erro (v22x37w): 'arquivo.py:funcao:linha' do ultimo
    frame do traceback mais a CLASSE da causa (__cause__), so
    identificadores. Nunca texto de erro, prompt, resposta ou chave."""
    import os
    import re
    try:
        tb = exc.__traceback__
        if tb is None:
            return 'sem_traceback'
        while tb.tb_next is not None:
            tb = tb.tb_next
        cod = tb.tb_frame.f_code
        base = os.path.basename(cod.co_filename)
        out = '%s:%s:%d' % (base, cod.co_name, tb.tb_lineno)
        causa = type(exc.__cause__).__name__ if exc.__cause__ is not None else ''
        if causa:
            out += ':causa=' + causa
        if re.fullmatch(r'[A-Za-z0-9_.:=<>-]{1,120}', out):
            return out
    except Exception:
        pass
    return 'indisponivel'


def parse_directional_json_tolerant(response: str, *, rationale_max: int = 500) -> dict:
    """v22j (decisão registrada): extrai o PRIMEIRO JSON balanceado que
    passa no MESMO schema estrito de parse_directional_json — texto,
    raciocinio (<think>...) ou markdown em volta sao ignorados, e o
    SCHEMA DO VOTO NAO E AFROUXADO (chaves exatas, sem duplicadas,
    faixas e tamanhos intactos)."""
    if type(response) is not str:
        raise ValueError("JSON inválido")
    if len(response) > 65536:
        raise ValueError("resposta excede tamanho máximo")
    for cand in _candidatos_json(response):
        try:
            return parse_directional_json(cand, trunca_rationale=True,
                                          rationale_max=rationale_max)
        except ValueError:
            continue
    raise ValueError("JSON inválido")


def parse_directional_json(response: str, *, trunca_rationale: bool = False,
                           rationale_max: int = 500) -> dict:
    """Parse strict directional JSON with exact keys: direction, confidence, rationale.

    - direction: "CALL", "PUT" or "ESPERAR" (strict; frente 1:
      ESPERAR = dados presentes sem vantagem direcional)
    - confidence: int/float (not bool), finite 0..1
    - rationale: non-empty str <= 500 chars
    - Rejects extra/missing keys, WAIT/BUY/SELL, approve/stake/duration
    - Uses strict json.loads to reject trailing text/duplicate keys
    """
    if type(response) is not str:raise ValueError("JSON inválido")
    if len(response) > 4096:
        raise ValueError("resposta excede tamanho máximo")
    try:
        def _check_duplicates(pairs):
            seen = set()
            for k, _ in pairs:
                if k in seen:
                    raise json.JSONDecodeError("chave duplicada", response, 0)
                seen.add(k)
            return dict(pairs)
        data = json.loads(response, object_pairs_hook=_check_duplicates)
    except json.JSONDecodeError as exc:
        raise ValueError("JSON inválido") from exc
    if not isinstance(data, dict):
        raise ValueError("resposta não é objeto JSON")
    expected = {"direction", "confidence", "rationale"}
    if set(data.keys()) != expected:
        raise ValueError("chaves inválidas: esperadas direction,confidence,rationale")
    direction = data["direction"]
    if type(direction) is not str or direction not in ("CALL", "PUT", "ESPERAR"):
        raise ValueError("direction deve ser CALL, PUT ou ESPERAR")
    confidence = data["confidence"]
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        raise ValueError("confidence deve ser número (não bool)")
    if not 0 <= confidence <= 1:
        raise ValueError("confidence fora do intervalo 0..1")
    rationale = data["rationale"]
    if (trunca_rationale and isinstance(rationale, str) and rationale.strip()
            and len(rationale) > rationale_max):
        # v22x37zz24 (decisão registrada): texto longo NAO derruba o voto; corta em
        # 500 e marca o tamanho original (log). Somente no caminho tolerante.
        original = len(rationale)
        rationale = rationale[:rationale_max]
        return {"direction": direction, "confidence": float(confidence),
                "rationale": rationale, "_rationale_truncada_de": original}
    if (not isinstance(rationale, str) or not rationale
            or len(rationale) > rationale_max):
        raise ValueError("rationale inválida: string não vazia até %d chars"
                         % rationale_max)
    return {"direction": direction, "confidence": float(confidence), "rationale": rationale}


_ABST_VALORES = frozenset(('NONE', 'NA', 'N/A'))


def abstencao_do_modelo(response):
    """Pacote 7 (ordem do usuario 30/11 03:25): o modelo respondeu o esquema
    do voto (chaves exatas direction/confidence/rationale, confidence 0..1,
    rationale string nao vazia) com direction null/NONE/NA (qualquer caixa):
    abstencao legitima. NUNCA vira CALL/PUT. Qualquer outra forma (approve,
    chave faltando ou extra, valor invalido) devolve False e segue o caminho
    de invalid_response de hoje."""
    if type(response) is not str or len(response) > 65536:
        return False
    for cand in _candidatos_json(response):
        try:
            data = json.loads(cand)
        except ValueError:
            continue
        if type(data) is not dict:
            continue
        if set(data.keys()) != {"direction", "confidence", "rationale"}:
            continue
        d = data["direction"]
        if d is not None and not (type(d) is str
                                  and d.strip().upper() in _ABST_VALORES):
            continue
        c = data["confidence"]
        if isinstance(c, bool) or not isinstance(c, (int, float)):
            continue
        if not 0 <= c <= 1:
            continue
        r = data["rationale"]
        if type(r) is str and r.strip():
            return True
    return False


def multiround_cadeia_on(environ=None) -> bool:
    """Issue #270 (decisão registrada 09/12): ODT_MULTIRROUND_CADEIA=1 liga
    o failover do multiround_debate: rotulo agent='multiround_debate' nas
    chamadas internas do debate (cadeia do papel via ODT_POLICY_CADEIA,
    timeout por elo ODT_MULTIRROUND_TIMEOUT_ROTA_S) e parse invalido
    dispara complete_after_invalid ate voto util ou ModelUnavailable.
    Ausente/desligada = False (legado byte-identico)."""
    env = os.environ if environ is None else environ
    return (env.get('ODT_MULTIRROUND_CADEIA') or '').strip().lower() in (
        '1', 'true', 'yes', 'on')
