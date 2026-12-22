"""Medidor LOCAL de cota por modelo (pacote 5, serie agentes votam).

Conta o que ESTE processo enviou e confere com os headers x-ratelimit-* de
cada resposta. Estado em arquivo (lock + escrita atomica) para sobreviver a
reinicio do runner. So numeros: nunca chave, prompt ou resposta.

Fontes dos limites (cada uma com sua marca):
- 1000 req/dia e 8000 tokens/min: MEDIDOS nos headers das sondas de 28/11
  (x-ratelimit-limit-requests e x-ratelimit-limit-tokens) em qwen3.8-27b,
  gpt-oss-20b e gpt-oss-120b.
- 200000 tokens/dia: DA DOC (pagina Limits da Groq), nao medido.
- RPM: lacuna, nao confirmado (None). Reset: janela de 24 h MOVEL e a leitura
  segura. HIPOTESE (nao provada) que a janela diaria da Groq seja fixa ou
  movel; indicio: x-ratelimit-reset-requests = 1m26.4s = 86400/1000, como
  reposicao gradual de 1 requisicao a cada 86,4 s.
Falha fechada: arquivo ausente ou corrompido NAO zera em silencio. O medidor
recomeca em estado INCERTO (ATENCAO no /saude), nao trava o robo e passa a
confiar nos headers da proxima resposta (so requisicoes/dia vem nos headers;
tokens/dia nao vem e fica so na contagem local: lacuna declarada).
"""
from __future__ import annotations

import json
import math
import time
from collections import deque
from pathlib import Path

JANELA_DIA_S = 86400.0
JANELA_MIN_S = 60.0
LIMITES = {
    'openai/gpt-oss-20b': {'rpd': 1000, 'tpd': 200000, 'tpm': 8000},
    'openai/gpt-oss-120b': {'rpd': 1000, 'tpd': 200000, 'tpm': 8000},
    'qwen/qwen3.8-27b': {'rpd': 1000, 'tpd': 200000, 'tpm': 8000},
}
ARQ = 'medidor_cota.json'
MAX_BYTES = 262144
MAX_EVENTOS = 5000

# COMPLETADO (frente analise continua): a cota conhecida era so a do
# provedor com limites medidos acima (LIMITES). A cadeia de provedores
# gratuitos aprovada tem mais provedores, mas limite nao medido NAO se
# inventa aqui: limites_cadeia() recebe a configuracao do usuario
# (provedor -> modelo -> {rpd,tpd,tpm}) e achata em chaves
# 'provedor/modelo' para o mesmo MedidorCota. Sem configuracao, so os
# limites medidos entram, prefixados com o provedor deles.
PROVEDORES_CADEIA = ('nvidia', 'gemini', 'openrouter', 'groq')
_CHAVES_LIMITE = ('rpd', 'tpd', 'tpm')


def chave_cota(provedor, modelo):
    """Chave do medidor para um par provedor/modelo da cadeia."""
    if provedor not in PROVEDORES_CADEIA:
        raise ValueError('provedor_fora_da_cadeia')
    if type(modelo) is not str or not modelo:
        raise ValueError('modelo_invalido')
    return '%s/%s' % (provedor, modelo)


def limites_cadeia(config=None):
    """{chave_cota: {rpd,tpd,tpm}} para MedidorCota(limites=...).

    config: {provedor: {modelo: {'rpd':..,'tpd':..,'tpm':..}}} com
    valores numericos positivos ou None (sem teto conhecido naquela
    dimensao). Fail-closed: provedor fora da cadeia, modelo vazio,
    chave de limite desconhecida ou valor invalido levanta ValueError.
    config None = so os limites medidos de LIMITES, sob 'groq/'."""
    if config is None:
        return {chave_cota('groq', m): dict(lim)
                for m, lim in LIMITES.items()}
    if type(config) is not dict or not config:
        raise ValueError('config_cota_invalida')
    out = {}
    for provedor, modelos in config.items():
        if provedor not in PROVEDORES_CADEIA \
                or type(modelos) is not dict or not modelos:
            raise ValueError('config_cota_invalida')
        for modelo, lim in modelos.items():
            if type(lim) is not dict or not lim \
                    or any(k not in _CHAVES_LIMITE for k in lim):
                raise ValueError('config_cota_invalida')
            limpo = {}
            for k, v in lim.items():
                if v is not None and (not _num(v) or v <= 0):
                    raise ValueError('config_cota_invalida')
                limpo[k] = v
            out[chave_cota(provedor, modelo)] = limpo
    return out


def _fallback(componente, exc):
    try:
        from engine.data.saude_fontes import fallback
        fallback(componente, exc)
    except Exception:
        return None


def _num(v):
    return type(v) in (int, float) and math.isfinite(v) and v >= 0


class MedidorCota:
    def __init__(self, limites=None, *, margem=0.95, clock=None,
                 caminho=None):
        self._lim = dict(LIMITES if limites is None else limites)
        self._margem = float(margem)
        self._clock = clock or time.time
        self._ev = {}           # modelo -> deque[(t, tokens)]
        self._incerto = set()   # modelos sem contagem confiavel
        self._motivo = None     # None | 'estado_ausente' | 'estado_corrompido'
        self._caminho = Path(caminho) if caminho else None
        self._carrega()

    # ---- persistencia ----
    def _carrega(self):
        if self._caminho is None:
            return
        ev, inc, motivo = _le_arquivo(self._caminho)
        if motivo == 'estado_ausente':
            self._motivo = motivo
            self._incerto = set(self._lim)
            self._grava()
        elif motivo == 'estado_corrompido':
            try:   # guarda a copia ruim, nunca apaga em silencio
                self._caminho.replace(self._caminho.with_name(
                    self._caminho.name + '.corrompido'))
            except Exception as exc:
                _fallback('medidor_cota.copia_corrompido', exc)
            self._motivo = motivo
            self._incerto = set(self._lim)
            self._grava()
        else:
            self._ev = ev
            self._incerto = set(inc)
            self._motivo = 'incerto' if inc else None

    def _grava(self):
        if self._caminho is None:
            return
        try:
            from engine.ops.durable_json import lock_for, write_text_durable
            self._caminho.parent.mkdir(parents=True, exist_ok=True)
            doc = {'v': 1, 'incertos': sorted(self._incerto),
                   'modelos': {m: [[t, k] for t, k in dq][-MAX_EVENTOS:]
                               for m, dq in self._ev.items()}}
            with lock_for(self._caminho):
                write_text_durable(self._caminho, json.dumps(
                    doc, allow_nan=False, sort_keys=True))
        except Exception as exc:
            # nunca trava o robo; o /saude ve o arquivo velho/ausente
            _fallback('medidor_cota.grava', exc)

    # ---- contagem ----
    def _poda(self, modelo, t):
        dq = self._ev.setdefault(modelo, deque())
        while dq and t - dq[0][0] >= JANELA_DIA_S:
            dq.popleft()
        return dq

    def uso(self, modelo):
        t = self._clock()
        dq = self._poda(modelo, t)
        return (len(dq), sum(x[1] for x in dq),
                sum(x[1] for x in dq if t - x[0] < JANELA_MIN_S))

    def chaves(self):
        """Chaves com limite configurado, ordenadas. So nomes de
        modelo: nenhum valor de chave de API passa por aqui."""
        return sorted(self._lim)

    def conhece(self, modelo):
        """True se ha limite configurado para a chave. pode() trata
        desconhecido como ok (nao trava o robo); quem agenda analise
        continua usa conhece() para falhar fechado sem cota declarada."""
        return modelo in self._lim

    def pode(self, modelo, tokens_est=0):
        """(ok, motivo). Modelo sem limite conhecido = ok. Estado incerto
        NAO bloqueia (nao trava o robo); aparece como ATENCAO."""
        lim = self._lim.get(modelo)
        if not lim:
            return True, None
        req, tok, tmin = self.uso(modelo)
        est = max(0, int(tokens_est))
        if lim.get('rpd') is not None and req + 1 > lim['rpd'] * self._margem:
            return False, 'rpd'
        if lim.get('tpd') is not None and tok + est > lim['tpd'] * self._margem:
            return False, 'tpd'
        if lim.get('tpm') is not None and tmin + est > lim['tpm'] * self._margem:
            return False, 'tpm'
        return True, None

    # ---- reserva (opt-in ODT_MEDIDOR_RESERVA, chamada pelo runner) ----
    def _pendente_min(self, modelo):
        t = self._clock()
        res = getattr(self, '_res', None) or {}
        for k in [k for k, v in res.items() if t - v[1] >= JANELA_MIN_S]:
            res.pop(k, None)
        return sum(v[2] for v in res.values() if v[0] == modelo)

    def pode_reserva(self, modelo, tokens_est=0):
        """Como pode(), mas conta tambem o que chamadas concorrentes ja
        reservaram e ainda nao registraram (so o minuto: TPM)."""
        ok, mot = self.pode(modelo, tokens_est)
        if not ok:
            return ok, mot
        lim = self._lim.get(modelo)
        if lim and lim.get('tpm') is not None:
            tmin = self.uso(modelo)[2] + self._pendente_min(modelo)
            if tmin + max(0, int(tokens_est)) > lim['tpm'] * self._margem:
                return False, 'tpm'
        return True, None

    def reserva(self, modelo, tokens_est):
        """Reserva a estimativa ate registra()/libera(); expira em 60 s."""
        if getattr(self, '_res', None) is None:
            self._res = {}
            self._res_n = 0
        self._res_n += 1
        self._res[self._res_n] = (modelo, self._clock(),
                                  max(0, int(tokens_est)))
        return self._res_n

    def libera(self, rid):
        if rid is not None and getattr(self, '_res', None):
            self._res.pop(rid, None)

    def registra(self, modelo, tokens):
        t = self._clock()
        self._poda(modelo, t).append((t, max(0, int(tokens))))
        self._grava()

    def sincroniza(self, modelo, headers):
        """Confere com x-ratelimit-limit/remaining-requests da resposta.
        Incerto: a contagem de requisicoes passa a ser a dos headers. Nao
        incerto: sobe a contagem local se os headers mostrarem mais uso
        (nunca desce: outro processo pode ter gasto, o local so soma).
        Headers ausentes ou ruins: nao muda nada."""
        try:
            lim = int(headers['x-ratelimit-limit-requests'])
            rem = int(headers['x-ratelimit-remaining-requests'])
        except Exception:
            return False
        if lim <= 0 or rem < 0 or rem > lim:
            return False
        usado = lim - rem
        t = self._clock()
        dq = self._poda(modelo, t)
        if modelo in self._incerto:
            tokens_ant = sum(x[1] for x in dq)
            dq.clear()
            # usado vem do provedor; tokens/dia seguem so locais (lacuna)
            for _ in range(usado):
                dq.append((t, 0))
            if tokens_ant and dq:
                dq[-1] = (t, tokens_ant)
            self._incerto.discard(modelo)
            if not self._incerto:
                self._motivo = None
        elif usado > len(dq):
            for _ in range(usado - len(dq)):
                dq.appendleft((t, 0))
        self._grava()
        return True

    def estado(self):
        """{'estado': 'OK'|'ATENCAO', 'erro', 'incertos': [...]}. Sem I/O."""
        if self._incerto:
            return {'estado': 'ATENCAO', 'erro': self._motivo or 'incerto',
                    'incertos': sorted(self._incerto)}
        return {'estado': 'OK', 'erro': None, 'incertos': []}

    def snapshot(self):
        out = {}
        for m in sorted(set(self._lim) | set(self._ev)):
            req, tok, tmin = self.uso(m)
            lim = self._lim.get(m) or {}
            out[m] = {'req_24h': req, 'tok_24h': tok, 'tok_1min': tmin,
                      'rpd': lim.get('rpd'), 'tpd': lim.get('tpd'),
                      'tpm': lim.get('tpm'), 'incerto': m in self._incerto}
        return out


def _le_arquivo(caminho):
    """(eventos, incertos, motivo). motivo: None | 'estado_ausente' |
    'estado_corrompido'. So leitura."""
    try:
        raw = Path(caminho).read_bytes()
    except FileNotFoundError:
        return {}, [], 'estado_ausente'
    except Exception:
        return {}, [], 'estado_corrompido'
    try:
        if len(raw) > MAX_BYTES:
            raise ValueError('grande')
        doc = json.loads(raw.decode('utf-8'))
        if type(doc) is not dict or doc.get('v') != 1 \
                or type(doc.get('modelos')) is not dict:
            raise ValueError('formato')
        inc = doc.get('incertos', [])
        if type(inc) is not list or any(type(x) is not str for x in inc):
            raise ValueError('formato')
        ev = {}
        for m, lst in doc['modelos'].items():
            if type(m) is not str or type(lst) is not list:
                raise ValueError('formato')
            dq = deque()
            for e in lst:
                if (type(e) is not list or len(e) != 2
                        or not _num(e[0]) or not _num(e[1])):
                    raise ValueError('formato')
                dq.append((float(e[0]), int(e[1])))
            ev[m] = dq
        return ev, inc, None
    except Exception:
        return {}, [], 'estado_corrompido'


def avalia_estado_arquivo(caminho):
    """Para o /saude, SO leitura (nao grava, sem rede, nunca levanta).
    None = arquivo ausente (medidor nao ativo ou ainda nao iniciou: nao
    aparece). ATENCAO = corrompido ou com modelos incertos. OK senao."""
    ev, inc, motivo = _le_arquivo(caminho)
    if motivo == 'estado_ausente':
        return None
    if motivo:
        return {'estado': 'ATENCAO', 'erro': motivo, 'incertos': []}
    if inc:
        return {'estado': 'ATENCAO', 'erro': 'incerto',
                'incertos': sorted(inc)}
    return {'estado': 'OK', 'erro': None, 'incertos': []}
