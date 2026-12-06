"""Item 1c: controle de recusas de stake.

Este comportamento vale somente para o DEMO; o fluxo REAL permanece intocado.
"""


MOTIVO_PARADA_STAKE = "stake divergente: confira a engrenagem"
LIMITE_RECUSAS_STAKE = 3


class SpinStakeDemo:
    """Conta recusas consecutivas e lanca a parada do DEMO no limite."""

    def __init__(self) -> None:
        self._contagem = 0
        self._deve_parar = False

    @property
    def contagem(self) -> int:
        """Retorna a quantidade de recusas consecutivas."""
        return self._contagem

    @property
    def deve_parar(self) -> bool:
        """Indica se a parada do DEMO foi lanciada."""
        return self._deve_parar

    def recusa(self) -> bool:
        """Registra uma recusa e retorna se o DEMO deve parar."""
        self._contagem += 1
        if self._contagem >= LIMITE_RECUSAS_STAKE:
            self._deve_parar = True
        return self._deve_parar

    def ciclo_bom(self) -> None:
        """Zera as recusas consecutivas sem desfazer a parada latched."""
        self._contagem = 0

    def neutra(self) -> None:
        """Nao altera a contagem de recusas."""
        return None
