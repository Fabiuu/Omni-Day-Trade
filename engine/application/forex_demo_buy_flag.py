"""
Flag de compra DEMO explícita, OFF por padrão; NÃO é autorização de compra,
authority sempre 'none'; ligar exige payload de sessão válido contra o pin
dedicado; cada avaliação revalida o payload atual (sem cache); nunca registra
segredos nem identificadores.
"""
from .forex_dedicated_demo_session import (
    DedicatedDemoPin,
    DedicatedSessionDecision,
    validate_dedicated_demo_session,
)


class DemoBuyFlag:
    """Estado explícito de flag de compra DEMO, gerenciado pelo dono.

    Inicia desabilitado. Para habilitar, exige pin do tipo exato
    DedicatedDemoPin e validação bem-sucedida do session_payload contra esse pin.
    A avaliação sempre revalida o payload atual contra o pin armazenado.
    """

    def __init__(self) -> None:
        self._enabled = False
        self._pin: DedicatedDemoPin | None = None

    @property
    def enabled(self) -> bool:
        """Retorna True se a flag está habilitada, False caso contrário."""
        return self._enabled

    def enable(self, *, pin: DedicatedDemoPin, session_payload) -> None:
        """
        Habilita a flag após validação bem-sucedida do session_payload.

        Args:
            pin: Instância exata de DedicatedDemoPin (type() deve ser DedicatedDemoPin).
            session_payload: Payload da sessão a ser validado contra o pin.

        Raises:
            TypeError: Se pin não for exatamente do tipo DedicatedDemoPin.
            ValueError: Se a validação falhar ('dedicated_demo_session_required').
        """
        if type(pin) is not DedicatedDemoPin:
            raise TypeError('pin must be a DedicatedDemoPin instance')

        decision = validate_dedicated_demo_session(session_payload, pin=pin)
        if not decision.allowed:
            raise ValueError('dedicated_demo_session_required')

        self._pin = pin
        self._enabled = True

    def disable(self) -> None:
        """Desabilita a flag e limpa o pin armazenado."""
        self._enabled = False
        self._pin = None

    def evaluate(self, *, session_payload) -> DedicatedSessionDecision:
        """
        Avalia o session_payload atual contra o pin armazenado.

        Se a flag estiver desabilitada, retorna decisão com allowed=False
        e reason 'buy_flag_disabled'.

        Se habilitada, revalida o payload contra o pin e retorna a decisão
        inalterada (allowed=True apenas se o payload atual ainda corresponder).
        """
        if not self._enabled or self._pin is None:
            return DedicatedSessionDecision(False, ('buy_flag_disabled',), 'none')

        return validate_dedicated_demo_session(session_payload, pin=self._pin)
