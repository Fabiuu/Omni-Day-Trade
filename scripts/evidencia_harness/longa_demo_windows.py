"""Roteiro Windows da DEMO longa portatil (decisao registrada do dono): duas
partes de 210 min na grade M15, em cadeia (B comeca onde A termina), com
checkpoint hash-encadeado por parte. Sem BUY fora da entrada DEMO-only:
o spawn recebido DEVE chamar scripts/longa_demo_portatil.py (que recusa
REAL na inicializacao); este roteiro so orquestra janela, checkpoint e
aborto fail-closed."""
from pathlib import Path

from scripts.evidencia_harness.segmento_demo_windows import (
    checkpoint, janela, le_totais)

PARTE_MINUTOS = 210
PARTES = ('A', 'B')


class ParteFalhou(RuntimeError):
    """Spawn da parte retornou saida diferente de zero: aborta a cadeia."""


def roda_longa(*, janela_inicio, spawn, agora, work_root, db_path, build,
               exe_sha256):
    """Roda as partes A e B em cadeia. Retorna evidencia com checkpoints.

    Fail-closed: janela fora da grade/limites (janela()), saida != 0 de
    qualquer parte (ParteFalhou, sem chamar a proxima) ou intent nao
    terminal no DB (ValueError do le_totais, sem gravar checkpoint).
    """
    work_root = Path(work_root)
    inicio, fim = janela(janela_inicio, PARTE_MINUTOS, agora)
    hashes = {}
    for parte in PARTES:
        if spawn(parte, fim) != 0:
            raise ParteFalhou('parte_%s_falhou' % parte)
        totais = le_totais(Path(db_path))
        hashes['checkpoint_' + parte] = checkpoint(
            work_root / ('checkpoint-%s.json' % parte), build=build,
            exe=exe_sha256, inicio=inicio, fim=fim, parte=parte,
            totais=totais)
        inicio, fim = fim, fim + PARTE_MINUTOS * 60
    return {'partes': list(PARTES), 'totais': totais, **hashes}
