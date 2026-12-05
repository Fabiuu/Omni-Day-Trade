"""Parsing and validation for fixed USD forex stake settings."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from typing import Mapping


_USD_PATTERN = re.compile(r"\+?(?:\d+(?:\.\d{1,2})?|\.\d{1,2})\Z")


@dataclass(frozen=True)
class ForexCfg:
    stake_usd: Decimal
    limite_perda_sessao_usd: Decimal | None
    limite_perda_diaria_usd: Decimal | None
    avisos: tuple = ()


def _parse_usd(texto: object, prefixo: str, *, vazio_permitido: bool = False) -> Decimal | None:
    if texto is None:
        if vazio_permitido:
            return None
        raise ValueError(f"{prefixo}: valor ausente")
    if not isinstance(texto, str):
        texto = str(texto)
    texto = texto.strip()
    if not texto and vazio_permitido:
        return None
    if not texto:
        raise ValueError(f"{prefixo}: valor vazio")
    if not _USD_PATTERN.fullmatch(texto):
        raise ValueError(f"{prefixo}: use um valor decimal válido com até 2 casas")
    try:
        valor = Decimal(texto)
    except (InvalidOperation, ValueError):
        raise ValueError(f"{prefixo}: valor decimal inválido") from None
    if not valor.is_finite():
        raise ValueError(f"{prefixo}: valor deve ser finito")
    if valor <= 0:
        raise ValueError(f"{prefixo}: valor deve ser maior que zero")
    return valor


def parse_stake_usd(texto: object, minimo: Decimal | None = None) -> Decimal:
    valor = _parse_usd(texto, "invalid_stake_usd")
    assert isinstance(valor, Decimal)
    if minimo is not None and valor < minimo:
        raise ValueError(f"invalid_stake_usd: abaixo do minimo permitido ({minimo})")
    return valor


def parse_limite_usd(texto: object) -> Decimal | None:
    return _parse_usd(texto, "invalid_limite_usd", vazio_permitido=True)


def avisos_limites(
    stake: Decimal,
    limite_sessao: Decimal | None,
    limite_diario: Decimal | None,
) -> tuple[str, ...]:
    aviso = "limite de perda menor que 1 entrada"
    return tuple(
        aviso
        for limite in (limite_sessao, limite_diario)
        if limite is not None and limite < stake
    )


def cfg_do_env(env: Mapping[str, str]) -> ForexCfg:
    stake_texto = env.get("ODT_FOREX_STAKE_USD", "1")
    stake = parse_stake_usd(stake_texto)
    limite_sessao = parse_limite_usd(env.get("ODT_FOREX_LIMITE_PERDA_SESSAO_USD"))
    limite_diario = parse_limite_usd(env.get("ODT_FOREX_LIMITE_PERDA_DIARIA_USD"))
    avisos = avisos_limites(stake, limite_sessao, limite_diario)
    return ForexCfg(stake, limite_sessao, limite_diario, avisos)
