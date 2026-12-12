"""Execucao explicita da serie da sonda v1, fora da coleta normal da suite."""

import asyncio
import faulthandler
import json
import os
import sys
import traceback
from dataclasses import asdict
from pathlib import Path

import pytest

from scripts.sonda_item13_fixture_v1 import medir_episodio
from scripts.sonda_item13_v1 import EPISODIOS, VERSAO, metadados_maquina

GANCHO_DIAGNOSTICO_S = 55


def _dump_tarefas(loop):
    """Despeja as tarefas asyncio pendentes com pilha (chamado aos 55 s).

    Tudo em stderr, nunca stdout: o harness parseia o stdout capturado
    como JSON e qualquer linha extra quebra o parse.
    """
    print(f'[sonda-diag] gancho disparado modulo={__name__} '
          f'id={id(sys.modules[__name__])}', file=sys.stderr, flush=True)
    pendentes = [t for t in asyncio.all_tasks(loop) if not t.done()]
    print(f'[sonda-diag] tarefas pendentes: {len(pendentes)}',
          file=sys.stderr, flush=True)
    for tarefa in pendentes:
        try:
            pilha = ''.join(traceback.format_list(tarefa.get_stack()))
        except Exception:
            pilha = '<sem pilha>'
        print(f'[sonda-diag] tarefa {tarefa.get_name()!r}\n{pilha}',
              file=sys.stderr, flush=True)


def _instalar_gancho_diagnostico(loop, *, atraso_s=GANCHO_DIAGNOSTICO_S):
    """Agenda o dump de diagnóstico aos 55 s, antes do timeout de 60 s.

    Usa o módulo que o pytest de fato coletou (este arquivo, via
    __name__), nunca uma segunda importação: o gancho anterior foi
    instalado em outra instância do módulo e o timer nunca foi agendado.
    Registra (log) o agendamento e o disparo. Só loga; não toca a
    medição, o JSON nem o JUnit. Devolve um cancelador.
    """
    modulo = sys.modules[__name__]
    print(f'[sonda-diag] gancho agendado modulo={__name__} '
          f'id={id(modulo)} atraso_s={atraso_s}', file=sys.stderr,
          flush=True)
    # sys.__stderr__ (fd real): sys.stderr sob captura do pytest não tem
    # fileno e enable() quebraria o episódio. O gancho é só diagnóstico:
    # se o faulthandler falhar, segue só com o dump asyncio.
    faulthandler_ativo = False
    try:
        faulthandler.enable(file=sys.__stderr__)
        faulthandler.dump_traceback_later(atraso_s, exit=False)
        faulthandler_ativo = True
    except Exception as exc:
        print(f'[sonda-diag] faulthandler indisponível: {exc!r}',
              file=sys.stderr, flush=True)
    handle = loop.call_later(atraso_s, _dump_tarefas, loop)

    def _cancelar():
        handle.cancel()
        if faulthandler_ativo:
            faulthandler.cancel_dump_traceback_later()

    return _cancelar


@pytest.mark.parametrize('episodio', range(EPISODIOS))
@pytest.mark.asyncio
async def test_serie_item13_v1(episodio, tmp_path, monkeypatch, capsys):
    # Executar com namespace sem rede e ambiente limpo (ver roteiro).
    from tests import test_item8_e2e_pesado as fixture

    out = Path(os.environ['SONDA_ITEM13_SAIDA']).resolve(strict=True)
    root = Path(__file__).resolve().parents[1]
    if out == root or out.is_relative_to(root):
        raise ValueError('a medicao grava fora do checkout')
    destino = out / f'episodio-{episodio:02}.json'
    if destino.exists():
        raise FileExistsError('episodio ja registrado; nao sobrescrever')
    cancelar_gancho = _instalar_gancho_diagnostico(asyncio.get_running_loop())
    try:
        envios = []
        for aquecimento, etapa in ((True, 'warmup'), (False, 'medida')):
            pasta = tmp_path / etapa
            pasta.mkdir()
            with monkeypatch.context() as local:
                envios.extend(await medir_episodio(
                    fixture, pasta, local, capsys, episodio, aquecimento))
    finally:
        cancelar_gancho()
    with destino.open('x', encoding='utf-8') as f:
        # ordem 04:54: todo artefato de medicao carrega os metadados de
        # maquina (IDs em sha256 com dominio, kernel/OS, sem valor bruto)
        json.dump({'versao': VERSAO, 'maquina': metadados_maquina(),
                   'envios': [asdict(e) for e in envios]}, f)
        f.write('\n')
