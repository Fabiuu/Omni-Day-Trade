"""B4: máquina de estados de supervisão, NÃO deploy em produção. PURA: quem roda o
loop chama tick(); trabalho é callable injetado. Erro latcha após
max_restarts com backoff crescente e teto — nunca loop apertado em falha.
Não inicia com Windows, não instala nada, não toca rede por conta própria."""
from __future__ import annotations

import math
from dataclasses import dataclass

MAX_RESTARTS = 5
BACKOFF_BASE_S = 10.0
BACKOFF_MAX_S = 600.0


@dataclass
class SupervisorState:
    status: str = "running"      # running | backing_off | latched
    restarts: int = 0
    last_error: str = ""
    next_retry_at: float = 0.0


class Supervisor:
    def __init__(self, work, *, max_restarts=MAX_RESTARTS,
                 base_s=BACKOFF_BASE_S, max_s=BACKOFF_MAX_S):
        if type(max_restarts) is not int or not 1 <= max_restarts <= 100:
            raise ValueError("max_restarts inteiro 1..100")
        for v in (base_s, max_s):
            if not math.isfinite(v) or v <= 0:
                raise ValueError("backoff inválido")
        self.work = work
        self.max_restarts = max_restarts
        self.base_s = base_s
        self.max_s = max_s
        self.state = SupervisorState()

    def tick(self, now: float) -> str:
        """Um ciclo. Retorna o status após o ciclo. Chamador decide dormir."""
        if not math.isfinite(now) or now < 0:
            raise ValueError("clock inválido")
        st = self.state
        if st.status == "latched":
            return st.status  # latch exige intervenção humana, não auto-reset
        if st.status == "backing_off" and now < st.next_retry_at:
            return st.status
        try:
            self.work()
        except Exception as exc:  # trabalho é fronteira; erro vira estado
            st.restarts += 1
            st.last_error = type(exc).__name__  # sem mensagem: pode vazar dado
            if st.restarts >= self.max_restarts:
                st.status = "latched"
                return st.status
            delay = min(self.base_s * (2 ** (st.restarts - 1)), self.max_s)
            st.next_retry_at = now + delay
            st.status = "backing_off"
            return st.status
        st.status = "running"
        st.restarts = 0
        st.last_error = ""
        return st.status
