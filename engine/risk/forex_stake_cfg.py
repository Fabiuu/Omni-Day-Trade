"""Parsing and validation for fixed USD forex stake settings."""

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import re
from typing import Mapping

from engine.risk.stake_regra import stake_valido


# Fonte: mensagem da API Deriv "stake amount at least 0.35"
# (https://github.com/deriv-com/python-deriv-api/issues/30); piso conservador,
# pois a Deriv valida o valor no proposal.
DERIV_MINIMO_STAKE_USD = Decimal("0.35")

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
    if not stake_valido(valor):
        raise ValueError(f"{prefixo}: use um valor decimal válido com até 2 casas")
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


def cfg_do_env(
    env: Mapping[str, str], *, minimo_stake: Decimal | None = None
) -> ForexCfg:
    stake_texto = env.get("ODT_FOREX_STAKE_USD", "1")
    stake = parse_stake_usd(stake_texto, minimo=minimo_stake)
    limite_sessao = parse_limite_usd(env.get("ODT_FOREX_LIMITE_PERDA_SESSAO_USD"))
    limite_diario = parse_limite_usd(env.get("ODT_FOREX_LIMITE_PERDA_DIARIA_USD"))
    avisos = avisos_limites(stake, limite_sessao, limite_diario)
    return ForexCfg(stake, limite_sessao, limite_diario, avisos)


def abre_cfg_da_sessao(
    env: Mapping[str, str],
    emit,
    *,
    minimo: Decimal | None = None,
    fonte_minimo: str | None = None,
) -> ForexCfg:
    if minimo is None:
        minimo = DERIV_MINIMO_STAKE_USD
        fonte_minimo = "reserva"
    elif fonte_minimo is None:
        raise ValueError("fonte_minimo obrigatoria quando minimo e informado")

    emit(f"forex_minimo_stake: fonte={fonte_minimo} valor={minimo}")
    try:
        cfg = cfg_do_env(env, minimo_stake=minimo)
    except ValueError as exc:
        emit(f"forex_cfg_recusada: {exc}")
        raise

    limite_sessao = (
        str(cfg.limite_perda_sessao_usd)
        if cfg.limite_perda_sessao_usd is not None
        else "DESLIGADO"
    )
    limite_diario = (
        str(cfg.limite_perda_diaria_usd)
        if cfg.limite_perda_diaria_usd is not None
        else "DESLIGADO"
    )
    emit(
        f"forex_cfg: stake={cfg.stake_usd} limite_sessao={limite_sessao} "
        f"limite_diario={limite_diario}"
    )
    for aviso in cfg.avisos:
        emit(f"aviso: {aviso}")
    if cfg.limite_perda_sessao_usd is None and cfg.limite_perda_diaria_usd is None:
        emit("limite de perda: DESLIGADO")
    return cfg


async def resolve_minimo_stake(
    symbol,
    *,
    contracts_for,
    proposal_teste,
    emit,
    reserva=DERIV_MINIMO_STAKE_USD,
):
    """Resolve o menor stake conhecido, consultando fontes em ordem segura."""

    def decimal_positivo(valor):
        if isinstance(valor, bool) or not isinstance(valor, (int, float, str, Decimal)):
            return None
        try:
            resultado = Decimal(str(valor).strip())
        except (InvalidOperation, ValueError):
            return None
        return resultado if resultado.is_finite() and resultado > 0 else None

    try:
        resposta = await contracts_for(symbol)
        if not isinstance(resposta, Mapping) or resposta.get("error"):
            raise ValueError("resposta invalida")
        dados = resposta.get("contracts_for")
        disponiveis = dados.get("available") if isinstance(dados, Mapping) else None
        valores = []
        if isinstance(disponiveis, (list, tuple)):
            for contrato in disponiveis:
                if not isinstance(contrato, Mapping) or contrato.get("contract_type") not in ("CALL", "PUT"):
                    continue
                valor = decimal_positivo(contrato.get("min_stake"))
                if valor is not None:
                    valores.append(valor)
        if not valores:
            raise ValueError("minimo ausente")
        minimo = max(valores)
    except Exception as exc:
        emit(f"forex_minimo_stake: contracts_for indisponivel ({type(exc).__name__})")
    else:
        emit(f"forex_minimo_stake: fonte=contracts_for valor={minimo}")
        return minimo, "contracts_for"

    try:
        resposta = await proposal_teste(symbol, Decimal("0.01"))
        erro = resposta.get("error") if isinstance(resposta, Mapping) else None
        mensagem = erro.get("message") if isinstance(erro, Mapping) else None
        correspondencia = re.search(r"at least ([0-9]+(?:\.[0-9]+)?)", mensagem) if isinstance(mensagem, str) else None
        if correspondencia is None:
            raise ValueError("minimo ausente")
        minimo = decimal_positivo(correspondencia.group(1))
        if minimo is None:
            raise ValueError("minimo invalido")
    except Exception as exc:
        emit(f"forex_minimo_stake: proposal indisponivel ({type(exc).__name__})")
    else:
        emit(f"forex_minimo_stake: fonte=proposal valor={minimo}")
        return minimo, "proposal"

    minimo = decimal_positivo(reserva)
    if minimo is None:
        raise ValueError("reserva deve ser um decimal positivo")
    emit(f"forex_minimo_stake: fonte=reserva valor={minimo}")
    return minimo, "reserva"
