"""Execucao explicita da serie da sonda v1, fora da coleta normal da suite."""

import json
import os
from dataclasses import asdict
from pathlib import Path

import pytest

from scripts.sonda_item13_fixture_v1 import medir_episodio
from scripts.sonda_item13_v1 import EPISODIOS, VERSAO


@pytest.mark.parametrize('episodio', range(EPISODIOS))
@pytest.mark.asyncio
async def test_serie_item13_v1(episodio, tmp_path, monkeypatch, capsys):
    # Executar com namespace sem rede e ambiente limpo (ver roteiro).
    from tests import test_item8_e2e_pesado as fixture

    out = Path(os.environ['ODT_SONDA_ITEM13_SAIDA']).resolve(strict=True)
    root = Path(__file__).resolve().parents[1]
    if out == root or out.is_relative_to(root):
        raise ValueError('a medicao grava fora do checkout')
    destino = out / f'episodio-{episodio:02}.json'
    if destino.exists():
        raise FileExistsError('episodio ja registrado; nao sobrescrever')
    envios = []
    for aquecimento, etapa in ((True, 'warmup'), (False, 'medida')):
        pasta = tmp_path / etapa
        pasta.mkdir()
        with monkeypatch.context() as local:
            envios.extend(await medir_episodio(
                fixture, pasta, local, capsys, episodio, aquecimento))
    with destino.open('x', encoding='utf-8') as f:
        json.dump({'versao': VERSAO, 'envios': [asdict(e) for e in envios]}, f)
        f.write('\n')
