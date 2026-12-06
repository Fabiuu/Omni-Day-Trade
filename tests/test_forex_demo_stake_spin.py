"""Testes do item 1c: parar o DEMO após 3 recusas seguidas de stake."""

from engine.application.forex_demo_stake_spin import (
    MOTIVO_PARADA_STAKE,
    SpinStakeDemo,
)


def test_tres_recusas_seguidas_param():
    demo = SpinStakeDemo()

    assert demo.recusa() is False
    assert demo.deve_parar is False
    assert demo.recusa() is False
    assert demo.deve_parar is False
    assert demo.recusa() is True
    assert demo.deve_parar is True
    assert demo.contagem == 3


def test_menos_de_tres_nao_para():
    demo = SpinStakeDemo()

    assert demo.recusa() is False
    assert demo.deve_parar is False

    outro_demo = SpinStakeDemo()
    assert outro_demo.recusa() is False
    assert outro_demo.deve_parar is False


def test_neutra_nao_zera():
    demo = SpinStakeDemo()

    assert demo.recusa() is False
    demo.neutra()
    assert demo.recusa() is False
    demo.neutra()
    assert demo.recusa() is True


def test_ciclo_bom_zera():
    demo = SpinStakeDemo()

    assert demo.recusa() is False
    assert demo.recusa() is False
    demo.ciclo_bom()
    assert demo.contagem == 0
    assert demo.recusa() is False
    assert demo.recusa() is False
    assert demo.deve_parar is False
    assert demo.contagem == 2
    assert demo.recusa() is True
    assert demo.deve_parar is True


def test_ciclo_bom_sem_recusa_previa():
    demo = SpinStakeDemo()

    demo.ciclo_bom()

    assert demo.contagem == 0
    assert demo.deve_parar is False


def test_parada_latched():
    demo = SpinStakeDemo()

    demo.recusa()
    demo.recusa()
    assert demo.recusa() is True
    assert demo.deve_parar is True

    demo.ciclo_bom()
    demo.neutra()

    assert demo.deve_parar is True
    assert demo.recusa() is True


def test_motivo_exato():
    assert MOTIVO_PARADA_STAKE == "stake divergente: confira a engrenagem"


def test_sessao_nova_zerada():
    primeira = SpinStakeDemo()
    segunda = SpinStakeDemo()

    primeira.recusa()
    segunda.recusa()

    assert primeira.contagem == 1
    assert segunda.contagem == 1
    assert primeira.deve_parar is False
    assert segunda.deve_parar is False


import json
import os
import importlib.util
from pathlib import Path

import pytest


def test_contador_persistido_sobrevive_a_novo_boot(tmp_path):
    caminho = tmp_path / "contador.json"
    primeira = SpinStakeDemo(caminho=caminho)

    assert primeira.recusa() is False
    assert primeira.recusa() is False

    segunda = SpinStakeDemo(caminho=caminho)
    assert segunda.contagem == 2
    assert segunda.recusa() is True
    assert segunda.deve_parar is True
    assert json.loads(caminho.read_text(encoding="utf-8")) == {"consecutivas": 3}


def test_tres_recusas_em_tres_boots_seguidos_param(tmp_path):
    caminho = tmp_path / "contador.json"
    resultados = []

    for _ in range(3):
        demo = SpinStakeDemo(caminho=caminho)
        resultados.append(demo.recusa())

    assert resultados == [False, False, True]


def test_ciclo_bom_entre_boots_zera(tmp_path):
    caminho = tmp_path / "contador.json"

    primeiro = SpinStakeDemo(caminho=caminho)
    assert primeiro.recusa() is False
    assert primeiro.recusa() is False

    segundo = SpinStakeDemo(caminho=caminho)
    assert segundo.recusa() is False
    assert segundo.recusa() is False

    terceiro = SpinStakeDemo(caminho=caminho)
    terceiro.ciclo_bom()

    quarto = SpinStakeDemo(caminho=caminho)
    assert quarto.contagem == 0
    assert json.loads(caminho.read_text(encoding="utf-8")) == {"consecutivas": 0}
    assert quarto.recusa() is False

    quinto = SpinStakeDemo(caminho=caminho)
    assert quinto.recusa() is False


def test_boot_novo_nao_zera_o_contador(tmp_path):
    caminho = tmp_path / "contador.json"
    primeiro = SpinStakeDemo(caminho=caminho)
    primeiro.recusa()
    conteudo = caminho.read_bytes()

    SpinStakeDemo(caminho=caminho)

    assert caminho.read_bytes() == conteudo


@pytest.mark.parametrize(
    "conteudo",
    [
        b"",
        b"{",
        b"[]",
        b"{}",
        b'{"consecutivas": "2"}',
        b'{"consecutivas": -1}',
        b'{"consecutivas": 1.5}',
        b"\xff\xfe",
    ],
)
def test_arquivo_corrompido_vale_zero_e_avisa(tmp_path, conteudo):
    caminho = tmp_path / "contador.json"
    caminho.write_bytes(conteudo)
    avisos = []

    demo = SpinStakeDemo(caminho=caminho, aviso=avisos.append)

    assert demo.contagem == 0
    assert len(avisos) == 1
    assert isinstance(avisos[0], str)
    assert avisos[0] != ""
    assert demo.recusa() is False
    assert json.loads(caminho.read_text(encoding="utf-8")) == {"consecutivas": 1}


def test_arquivo_ausente_nao_avisa(tmp_path):
    avisos = []

    demo = SpinStakeDemo(caminho=tmp_path / "contador.json", aviso=avisos.append)

    assert demo.contagem == 0
    assert avisos == []


def test_gravacao_atomica_usa_os_replace(tmp_path, monkeypatch):
    import engine.application.forex_demo_stake_spin as modulo

    caminho = tmp_path / "contador.json"
    chamadas = []
    original = modulo.os.replace

    def registra(origem, destino):
        chamadas.append((origem, destino))
        return original(origem, destino)

    monkeypatch.setattr(modulo.os, "replace", registra)
    demo = SpinStakeDemo(caminho=caminho)
    demo.recusa()

    assert len(chamadas) == 1
    origem, destino = chamadas[0]
    assert origem != destino
    assert Path(origem).parent == Path(destino).parent
    assert sorted(p.name for p in tmp_path.iterdir()) == ["contador.json"]


def test_falha_de_gravacao_nao_levanta(tmp_path):
    avisos = []
    caminho = tmp_path / "inexistente" / "contador.json"

    demo = SpinStakeDemo(caminho=caminho, aviso=avisos.append)

    assert demo.recusa() is False
    assert demo.contagem == 1
    assert len(avisos) == 1
    assert isinstance(avisos[0], str)
    assert avisos[0] != ""


def test_grava_halt_stake_formato_igual_ao_launcher(tmp_path):
    from engine.application.forex_demo_stake_spin import grava_halt_stake

    caminho = tmp_path / "HALT_SISTEMA"

    assert grava_halt_stake(tmp_path, agora=lambda: 1234.56789) is True
    texto = caminho.read_text(encoding="utf-8")
    assert texto == json.dumps(
        {"motivo": MOTIVO_PARADA_STAKE, "ts": 1234.568}, sort_keys=True
    )
    assert set(json.loads(texto)) == {"motivo", "ts"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["HALT_SISTEMA"]


def test_grava_halt_stake_nao_sobrescreve(tmp_path):
    from engine.application.forex_demo_stake_spin import grava_halt_stake

    caminho = tmp_path / "HALT_SISTEMA"
    caminho.write_text("x", encoding="utf-8")

    assert grava_halt_stake(tmp_path) is False
    assert caminho.read_text(encoding="utf-8") == "x"


def test_grava_halt_stake_oserror(tmp_path):
    from engine.application.forex_demo_stake_spin import grava_halt_stake

    assert grava_halt_stake(tmp_path / "inexistente") is False


def test_formato_igual_ao_launcher_halt(tmp_path):
    from engine.application.forex_demo_stake_spin import grava_halt_stake

    launcher_path = Path(__file__).parents[1] / "scripts" / "launcher_demo_continuo.py"
    spec = importlib.util.spec_from_file_location("launcher_demo_continuo", launcher_path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)

    launcher_root = tmp_path / "a"
    launcher_root.mkdir()
    gravalizador_root = tmp_path / "b"
    gravalizador_root.mkdir()
    config = type("Config", (), {"work_root": launcher_root})()
    launcher._halt(config, MOTIVO_PARADA_STAKE)

    assert grava_halt_stake(gravalizador_root, agora=lambda: 0) is True
    launcher_json = json.loads((launcher_root / "HALT_SISTEMA").read_text(encoding="utf-8"))
    gravalizador_json = json.loads(
        (gravalizador_root / "HALT_SISTEMA").read_text(encoding="utf-8")
    )
    assert set(launcher_json) == {"motivo", "ts"}
    assert set(gravalizador_json) == {"motivo", "ts"}
    assert (launcher_root / "HALT_SISTEMA").read_text(encoding="utf-8").index(
        "motivo"
    ) < (launcher_root / "HALT_SISTEMA").read_text(encoding="utf-8").index("ts")
    assert (gravalizador_root / "HALT_SISTEMA").read_text(encoding="utf-8").index(
        "motivo"
    ) < (gravalizador_root / "HALT_SISTEMA").read_text(encoding="utf-8").index("ts")
