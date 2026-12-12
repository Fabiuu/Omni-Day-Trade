import json
import shutil
import subprocess
import sys
from pathlib import Path

from scripts import sonda_item13_v1


def test_fixture_sintetica_preflight_forma_serie_completa_e_rejeita_artefato_ausente(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    fixture = tmp_path / 'fixture sintetica'
    fixture.mkdir()
    helper = repo / 'scripts/evidencia_harness/item13_identidade_fixture.py'
    agregador = Path(sonda_item13_v1.__file__)
    # Reproduz o layout e as flags do modo stage do preflight, sem executar probe.
    for script in (helper, agregador):
        shutil.copyfile(script, fixture / script.name)
    series = fixture / 'series'
    python = [sys.executable, '-E', '-s', '-S', '-B']
    subprocess.run([*python, str(fixture / helper.name), 'stage', str(series)],
                   check=True, capture_output=True, timeout=15)

    assert {arquivo.name for arquivo in series.iterdir()} == {
        f'episodio-{indice:02}.{ext}' for indice in range(10) for ext in ('json', 'xml')
    }
    comando = [*python, str(fixture / agregador.name), str(series)]
    resumo = subprocess.run(comando, check=True, capture_output=True, timeout=15)
    dados = json.loads(resumo.stdout)
    assert dados['amostras'] == dados['aquecimentos_excluidos'] == 30

    # O agregador deve falhar fechado, sem imprimir resumo parcial, nos dois formatos.
    for ext in ('json', 'xml'):
        artefato = series / f'episodio-09.{ext}'
        ausente = artefato.with_suffix('.ausente')
        artefato.rename(ausente)
        rejeitado = subprocess.run(comando, check=False, capture_output=True, timeout=15)
        ausente.rename(artefato)
        assert rejeitado.returncode != 0 and rejeitado.stdout == b''
        assert b'FileNotFoundError' in rejeitado.stderr and artefato.name.encode() in rejeitado.stderr


def test_probe_recusa_sid_inesperado_antes_de_tcp_sem_stdout(monkeypatch, capsys):
    import runpy
    from types import SimpleNamespace

    import pytest

    caminho = Path(__file__).resolve().parents[1] / 'scripts/evidencia_harness/item13_identidade_fixture.py'
    monkeypatch.syspath_prepend(str(caminho.parent.parent))
    probe = runpy.run_path(str(caminho))['probe']
    monkeypatch.setenv('SystemRoot', 'fixture-windows')

    def whoami_simulado(*_args, **_kwargs):
        return SimpleNamespace(stdout='"fixture-user","synthetic-sid-observed"\n')

    def tcp_nao_deve_executar(*_args, **_kwargs):
        pytest.fail('TCP nao pode rodar com a identidade errada')

    monkeypatch.setattr(subprocess, 'run', whoami_simulado)
    monkeypatch.setitem(probe.__globals__, 'tcp', tcp_nao_deve_executar)
    with pytest.raises(SystemExit) as rejeicao:
        probe(SimpleNamespace(sid='synthetic-sid-expected'))
    assert rejeicao.value.code == 23
    assert capsys.readouterr() == ('', 'ITEM13_IDENTITY_MISMATCH\n')
