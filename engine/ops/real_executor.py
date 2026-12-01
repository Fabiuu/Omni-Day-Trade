"""Executor do modo REAL (v22x37) - NUNCA compra sozinho.

Decisoes (canal do usuario): 17:16 (ativacao SEM confirmacao dupla, so pelo
clique humano local com stake/limite digitados; volta DESLIGADO ao
reiniciar), 17:18 (REAL pelo site so pelo relay autenticado do Google com
comando assinado + nonce de validade curta, validado no real_guard), 17:19
(com REAL ligado a DEMO PARA; operacoes REAL marcadas como REAL no banco; o
aprendizado nao mistura sem a marca; limite diario atingido ou erro PARA o
REAL; PARAR TUDO desliga).

Este modulo e a porta unica da compra REAL: antes de CADA compra, o guard
(real_guard.guard_real_trade) valida fail-closed. NENHUMA rota de agente
ativa ou compra REAL: a ativacao e so pelo clique humano (real_config) e a
compra e so pelo fluxo aprovado com o guard liberando.
"""
from __future__ import annotations

from engine.ops import real_config, real_guard

_FLAG_REAL = "REAL"


class RealExecutor:
    """Encapsula a decisao e o guard da compra REAL.

    NUNCA compra por conta propria: so expõe o guard e a marcacao. O fluxo
    de compra (aceite_1) chama ativo() para decidir DEMO x REAL e, quando
    REAL, chama guard_compra() antes de CADA buy. Fail-closed em tudo.
    """

    def __init__(self, *, root=None):
        self._root = root

    def ativo(self) -> bool:
        """True SO se o REAL esta ativo E os parametros sao validos."""
        try:
            return real_config.ativo_e_valido(real_config.carregar(self._root))
        except Exception:
            return False

    def clique_na_sessao(self) -> bool:
        """True SO com o clique humano registrado NA SESSAO atual."""
        return real_config.clique_na_sessao(self._root)

    def guard_compra(self, *, perda_hoje, stake_operacao,
                     conta_real_existe: bool) -> dict:
        """Valida fail-closed antes de CADA compra REAL.

        Levanta real_guard.RealGuardBlocked (ou AtivacaoRecusada via guard)
        quando fora do permitido: limite diario atingido ou qualquer erro
        PARA o REAL (o chamador nao compra). Retorna os parametros
        validados (stake, account_pin) quando libera.
        """
        cfg = real_config.carregar(self._root)
        return real_guard.guard_real_trade(
            cfg, perda_hoje=perda_hoje, stake_operacao=stake_operacao,
            conta_real_existe=conta_real_existe)

    @staticmethod
    def marca_operacao() -> str:
        """A marca gravada no banco para operacoes REAL (aprendizado nao
        mistura sem a marca)."""
        return _FLAG_REAL
