"""Guarda do modo REAL (v22x37) - fail-closed, espelha o demo_guard.

Decisao (canal do usuario, 17:16): o REAL so opera quando o usuario o
ativou por clique humano (botao 'Ligar' na tela local, SEM confirmacao
dupla), com stake e limite de perda diaria digitados por ele na mesma
tela. NENHUM agente compra REAL sozinho: este guard e a unica porta do
executor REAL e bloqueia em qualquer condicao fora do permitido.

Fail-closed em tudo: REAL inativo, parametro ausente/invalido, stake da
operacao diferente do digitado, limite diario atingido ou conta pinada
ausente = bloqueado. A excecao NUNCA carrega token, stake ou saldo.
"""
from __future__ import annotations

import math

from engine.ops import real_config


class RealGuardBlocked(RuntimeError):
    """Operacao REAL bloqueada (condicao fora do permitido)."""


def _bloqueia(motivo: str) -> None:
    # A mensagem so cita o motivo classe, nunca valor de stake/saldo.
    raise RealGuardBlocked(f"real_bloqueado:{motivo}")


def assert_real_ativo(cfg: dict) -> None:
    """Bloqueia se o REAL nao esta ativo E valido."""
    if not real_config.ativo_e_valido(cfg):
        _bloqueia("inativo_ou_invalido")


def assert_stake_operacao(cfg: dict, stake_operacao) -> float:
    """Bloqueia se o stake da operacao difere do digitado pelo usuario."""
    esperado = cfg.get("real_stake")
    if not real_config._valor_valido(esperado):
        _bloqueia("stake_config_invalido")
    if (type(stake_operacao) not in (int, float)
            or isinstance(stake_operacao, bool)
            or not math.isfinite(stake_operacao)
            or stake_operacao != esperado):
        _bloqueia("stake_operacao_diverge")
    return float(esperado)


def assert_dentro_do_limite(cfg: dict, perda_hoje) -> None:
    """Bloqueia se a perda diaria ja atingiu o limite digitado."""
    limite = cfg.get("real_limite_diario")
    # Ajuste (o dono via assistente): limite OPCIONAL - None = SEM clamp
    # (o aviso fica na tela de ativacao); presente invalido = fail-closed.
    if limite is None:
        return
    if not real_config._valor_valido(limite):
        _bloqueia("limite_config_invalido")
    if (type(perda_hoje) not in (int, float)
            or isinstance(perda_hoje, bool)
            or not math.isfinite(perda_hoje)):
        _bloqueia("perda_desconhecida")
    if perda_hoje >= limite:
        _bloqueia("limite_diario_atingido")


def assert_conta_pinada(cfg: dict, conta_real_existe: bool) -> str:
    """Bloqueia se a conta REAL pinada nao existe (ou e do tipo errado).

    O chamador passa conta_real_existe=True SO se a conta pinada foi
    encontrada E e do tipo real (a verificacao e do bootstrap).
    """
    pin = cfg.get("real_account_pin")
    if not isinstance(pin, str) or not pin.strip():
        _bloqueia("conta_nao_pinada")
    if conta_real_existe is not True:
        _bloqueia("conta_pinada_ausente_ou_tipo_errado")
    return pin.strip()


def guard_real_trade(cfg: dict, *, perda_hoje, stake_operacao,
                     conta_real_existe: bool) -> dict:
    """Unica porta do executor REAL. Bloqueia em qualquer condicao fora
    do permitido; retorna os parametros validados quando libera."""
    assert_real_ativo(cfg)
    stake = assert_stake_operacao(cfg, stake_operacao)
    assert_dentro_do_limite(cfg, perda_hoje)
    pin = assert_conta_pinada(cfg, conta_real_existe)
    return {"stake": stake, "account_pin": pin}
