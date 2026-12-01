"""
Pin explícito de sessão DEMO dedicada para Deriv.

Este módulo NÃO implementa autenticação, NÃO concede permissão de compra,
e a authority é sempre 'none'. O integrador DEVE fornecer a identidade
esperada de fora de qualquer base de dados (âncora pendente).
Nunca registra segredos nem identificadores completos.
"""
from dataclasses import dataclass
import re
from typing import Any

# t1e (decisão registrada): o identificador da conta NAO e mais provado por
# prefixo (VRTC); contas novas de wallet demo podem vir VRW/DOT. A prova
# de DEMO e a resposta autenticada (is_virtual=1 + USD + id==pin). Aqui
# so a FORMA: 4..32 chars de [A-Za-z0-9_-] (mesmo alfabeto da API nova).
_ID_FORMA = re.compile(r'[A-Za-z0-9_-]{4,32}')


def _forma_id_ok(valor) -> bool:
    return (isinstance(valor, str)
            and _ID_FORMA.fullmatch(valor) is not None)


@dataclass(frozen=True)
class DedicatedDemoPin:
    """Configuração esperada para a conta DEMO dedicada."""
    expected_loginid: str
    expected_currency: str
    expected_broker: str = 'deriv'

    def __post_init__(self) -> None:
        if not _forma_id_ok(self.expected_loginid):
            raise ValueError('expected_loginid must be a well-formed account id')
        if not isinstance(self.expected_currency, str) or not self.expected_currency:
            raise ValueError('expected_currency must be a non-empty string')


@dataclass(frozen=True)
class DedicatedSessionDecision:
    """Resultado da validação da sessão DEMO dedicada."""
    allowed: bool
    reasons: tuple
    authority: str = 'none'

    def diagnostic(self) -> dict:
        """Retorna diagnóstico sem nenhum identificador."""
        return {
            'allowed': self.allowed,
            'reasons': list(self.reasons),
            'authority': self.authority,
        }


def validate_dedicated_demo_session(payload: Any, *, pin: DedicatedDemoPin) -> DedicatedSessionDecision:
    """
    Valida se o payload corresponde à sessão DEMO dedicada esperada.

    Fail-closed: nunca levanta exceção por payload ruim.
    Retorna DedicatedSessionDecision com allowed=False e reason codes.
    """
    # Pin validation (programming error) - done in __post_init__
    # but we validate again here for safety
    if not _forma_id_ok(pin.expected_loginid):
        raise ValueError('expected_loginid must be a well-formed account id')
    if not isinstance(pin.expected_currency, str) or not pin.expected_currency:
        raise ValueError('expected_currency must be a non-empty string')

    # Payload must be a dict
    if not isinstance(payload, dict):
        return DedicatedSessionDecision(False, ('invalid_payload_type',), 'none')

    # Check for secret-like keys (case-insensitive)
    secret_keywords = ('token', 'secret', 'password', 'api_key', 'cookie')
    for key in payload.keys():
        key_lower = str(key).lower()
        for keyword in secret_keywords:
            if keyword in key_lower:
                return DedicatedSessionDecision(False, ('secret_like_field',), 'none')

    # Required keys
    required_keys = {'loginid', 'is_virtual', 'currency', 'environment', 'broker'}
    payload_keys = set(payload.keys())

    if payload_keys != required_keys:
        missing = required_keys - payload_keys
        extra = payload_keys - required_keys
        if missing:
            return DedicatedSessionDecision(False, ('missing_fields',), 'none')
        if extra:
            return DedicatedSessionDecision(False, ('unknown_fields',), 'none')

    # is_virtual must be int 1 (bool True is rejected)
    is_virtual = payload.get('is_virtual')
    if type(is_virtual) is not int or is_virtual != 1:
        return DedicatedSessionDecision(False, ('not_virtual_demo',), 'none')

    # loginid: forma + identidade EXATA do pin (a prova de demo vem do
    # is_virtual/moeda/ambiente da resposta autenticada, nao do prefixo)
    loginid = payload.get('loginid')
    if not _forma_id_ok(loginid):
        return DedicatedSessionDecision(False, ('account_mismatch',), 'none')
    if loginid != pin.expected_loginid:
        return DedicatedSessionDecision(False, ('account_mismatch',), 'none')

    # currency validation
    currency = payload.get('currency')
    if currency != pin.expected_currency:
        return DedicatedSessionDecision(False, ('currency_mismatch',), 'none')

    # environment validation
    environment = payload.get('environment')
    if environment != 'demo':
        return DedicatedSessionDecision(False, ('environment_not_demo',), 'none')

    # broker validation
    broker = payload.get('broker')
    if broker != pin.expected_broker:
        return DedicatedSessionDecision(False, ('broker_mismatch',), 'none')

    # All valid
    return DedicatedSessionDecision(True, (), 'none')
