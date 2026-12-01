"""v22x37zz28: estado puro do rodizio de sonda de payout (sem rede).

Decide QUANDO sondar e QUAL par. Nao compra, nao toca ordem, stake ou
exposicao. O laco assincrono que chama session.proposal fica no runner."""
from collections import deque

INTERVALO_S = 5.0
BACKOFF_S = (5.0, 10.0, 20.0, 60.0)
SUCESSOS_PARA_VOLTAR = 3
ERROS_PARA_PAUSAR = 2
TETO_POR_MIN = 20
IDADE_MAX_S = 600.0
BORDA_S = 900
PAUSA_CURTA_S = (120.0, 240.0, 480.0)
PAUSA_CURTA_TETO_S = 600.0
PAUSA_ANTES_S = 100
PAUSA_DEPOIS_S = 15


def em_pausa_de_borda(epoch_utc, borda_s=BORDA_S,
                      antes_s=PAUSA_ANTES_S, depois_s=PAUSA_DEPOIS_S):
    """True de E-antes ate E+depois (E = multiplo de borda_s em UTC)."""
    r = epoch_utc % borda_s
    return r >= borda_s - antes_s or r < depois_s


def payout_velho(carimbo, agora, idade_max_s=IDADE_MAX_S):
    """True so quando ha carimbo numerico e ele passou da idade maxima.
    Sem carimbo (payout gravado pelo pipeline legado) = nao velho."""
    if type(carimbo) not in (int, float) or isinstance(carimbo, bool):
        return False
    return (agora - carimbo) > idade_max_s


class Rodizio:
    def __init__(self, symbols, *, teto_por_min=TETO_POR_MIN,
                 pausa_curta=False):
        self.pausa_curta = bool(pausa_curta)
        self.pausa_s = 0.0
        self.symbols = list(symbols)
        self.teto = teto_por_min
        self._i = 0
        self._nivel = 0
        self._ok_seq = 0
        self._erro_seq = 0
        self._proxima = 0.0
        self._pausado_ate = 0.0
        self._envios = deque()

    @property
    def intervalo_s(self):
        return BACKOFF_S[self._nivel]

    def devido(self, agora):
        """agora = relogio monotonico/epoch consistente do chamador."""
        if not self.symbols or agora < self._proxima or agora < self._pausado_ate:
            return False
        while self._envios and agora - self._envios[0] >= 60.0:
            self._envios.popleft()
        return len(self._envios) < self.teto

    def proximo_par(self, agora):
        """Escolhe o par da vez e agenda a proxima sonda."""
        s = self.symbols[self._i % len(self.symbols)]
        self._i += 1
        self._envios.append(agora)
        self._proxima = agora + self.intervalo_s
        return s

    def conta_envio(self, agora):
        """Conta uma cotacao extra (ex.: sonda PUT) no teto por minuto."""
        self._envios.append(agora)

    def ok(self, agora):
        self._erro_seq = 0
        self._ok_seq += 1
        if self._ok_seq >= SUCESSOS_PARA_VOLTAR:
            self._nivel = 0
            self._ok_seq = 0
        self._proxima = agora + self.intervalo_s

    def erro(self, agora, ate_proxima_borda_s=None):
        self._ok_seq = 0
        self._erro_seq += 1
        self._nivel = min(len(BACKOFF_S) - 1, self._nivel + 1)
        self._proxima = agora + 60.0
        if self._erro_seq < ERROS_PARA_PAUSAR:
            return
        if self.pausa_curta:
            k = self._erro_seq - ERROS_PARA_PAUSAR
            n = len(PAUSA_CURTA_S)
            p = PAUSA_CURTA_S[k] if k < n else PAUSA_CURTA_TETO_S
            self.pausa_s = min(p, PAUSA_CURTA_TETO_S)
            self._pausado_ate = agora + self.pausa_s
        elif ate_proxima_borda_s:
            self.pausa_s = float(ate_proxima_borda_s)
            self._pausado_ate = agora + self.pausa_s

    def pausado(self, agora):
        return agora < self._pausado_ate

    @property
    def erro_seq(self):
        return self._erro_seq
