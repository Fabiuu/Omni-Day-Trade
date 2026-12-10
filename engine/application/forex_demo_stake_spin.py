"""Item 1c: controle de recusas de stake.

Este comportamento vale somente para o DEMO; o fluxo REAL permanece intocado.
O contador e persistido em arquivo no work_root, vale entre boots e zera somente
apos um ciclo bom.

O contador permanece em 3 depois do HALT_SISTEMA. Se o dono limpar o HALT sem
consertar a engrenagem, a primeira recusa seguinte para a sessao de novo, pois
o contador so zera em ciclo bom.
"""


import json
import os
import time
from pathlib import Path
from typing import Callable


MOTIVO_PARADA_STAKE = "stake divergente: confira a engrenagem"
LIMITE_RECUSAS_STAKE = 3


class SpinStakeDemo:
    """Conta recusas consecutivas e lanca a parada do DEMO no limite."""

    def __init__(
        self,
        caminho: Path | None = None,
        aviso: Callable[[str], None] | None = None,
    ) -> None:
        self._caminho = Path(caminho) if caminho is not None else None
        self._aviso = aviso
        self._contagem = 0
        self._deve_parar = False
        self._carregar()

    def _avisa(self, texto: str) -> None:
        """Emite um aviso sem permitir que a notificacao afete o controle."""
        if self._aviso is None:
            return
        try:
            self._aviso(texto)
        except Exception:
            return

    def _carregar(self) -> None:
        if self._caminho is None:
            return
        try:
            with self._caminho.open("r", encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
        except FileNotFoundError:
            return
        except (OSError, UnicodeDecodeError, ValueError, TypeError):
            self._avisa("Contador de recusas ilegivel; tratado como zero.")
            return

        if (
            not isinstance(dados, dict)
            or "consecutivas" not in dados
            or type(dados["consecutivas"]) is not int
            or dados["consecutivas"] < 0
        ):
            self._avisa("Contador de recusas ilegivel; tratado como zero.")
            return

        self._contagem = dados["consecutivas"]

    def _persistir(self) -> None:
        if self._caminho is None:
            return
        temporario = self._caminho.with_name(self._caminho.name + ".tmp")
        try:
            with temporario.open("w", encoding="utf-8") as arquivo:
                arquivo.write(json.dumps({"consecutivas": self._contagem}))
            os.replace(temporario, self._caminho)
        except OSError:
            try:
                temporario.unlink()
            except OSError:
                pass
            self._avisa("Falha ao gravar o contador de recusas.")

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
        self._persistir()
        if self._contagem >= LIMITE_RECUSAS_STAKE:
            self._deve_parar = True
        return self._deve_parar

    def ciclo_bom(self) -> None:
        """Zera as recusas consecutivas sem desfazer a parada latched."""
        self._contagem = 0
        self._persistir()

    def neutra(self) -> None:
        """Nao altera a contagem de recusas."""
        return None


def grava_halt_stake(
    work_root: Path,
    agora: Callable[[], float] = time.time,
    *, contagem: int | None = None,
) -> bool:
    """Grava o marcador de parada do stake sem sobrescrever um existente."""
    destino = Path(work_root) / "HALT_SISTEMA"
    temporario = Path(work_root) / "HALT_SISTEMA.tmp"
    try:
        if destino.exists():
            return False
        registro = {"motivo": MOTIVO_PARADA_STAKE, "ts": round(agora(), 3)}
        conteudo = json.dumps(registro, sort_keys=True)
        temporario.write_text(conteudo, encoding="utf-8")
        os.replace(temporario, destino)
    except OSError:
        try:
            temporario.unlink()
        except OSError:
            pass
        return False
    if type(contagem) is int and contagem >= LIMITE_RECUSAS_STAKE:
        try:
            from engine.storage.halt_status import write_halt_measurement

            write_halt_measurement(destino, conteudo, dict(
                valor=contagem, limite=LIMITE_RECUSAS_STAKE,
                unidade="recusas_consecutivas"), rule="stake_divergente")
        except Exception:
            # A parada ja foi gravada; falha de telemetria nao muda o retorno.
            return True
    return True
