"""Roda testes que citam modulos Python alterados; na duvida, roda o full.

Este seletor textual adianta feedback. O workflow suite-completa permanece
independente e obrigatorio, inclusive quando o seletor encontra testes.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _selecao(base: str) -> tuple[list[str] | None, str]:
    try:
        diff = subprocess.run(
            ['git', 'diff', '--no-renames', '--name-only', '-z',
             f'{base}...HEAD', '--', 'engine/', 'scripts/'],
            capture_output=True, check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None, 'git diff falhou'

    modulos = sorted({os.fsdecode(p) for p in diff.stdout.split(b'\0')
                      if p.endswith(b'.py')})
    if not modulos:
        return [], 'nenhum modulo Python alterado em engine/ ou scripts/'

    selecionados = set()
    for caminho in modulos:
        partes = Path(caminho).with_suffix('').parts
        if partes[-1] == '__init__':
            return None, f'{caminho}: inicializador de pacote'
        curto, qualificado = partes[-1], '.'.join(partes)
        try:
            busca = subprocess.run(
                ['rg', '--no-config', '-l', '-0', '-F', '-g', '*.py',
                 '-e', curto, '-e', qualificado, 'tests/'],
                capture_output=True, check=False,
            )
        except OSError:
            return None, 'rg indisponivel'
        if busca.returncode not in (0, 1) or busca.stderr:
            return None, f'rg falhou para {caminho}'
        achados = {os.fsdecode(p) for p in busca.stdout.split(b'\0') if p}
        testes = set()
        for arquivo in achados:
            nome = Path(arquivo).name
            if nome == 'conftest.py':
                return None, f'{caminho}: referencia em conftest.py'
            if nome.startswith('test_') or nome.endswith('_test.py'):
                testes.add(arquivo)
        if not testes:
            return None, f'{caminho}: nenhum teste encontrado pelo seletor'
        selecionados.update(testes)
    return sorted(selecionados), f'{len(modulos)} modulo(s) alterado(s)'


def main(base: str, *, ci: bool = False) -> int:
    testes, motivo = _selecao(base)
    if testes == []:
        print(f'pre_pr: seletor: nao se aplica ({motivo})', flush=True)
        return 0
    if testes is None:
        if ci:
            print(f'pre_pr: seletor: FULL em suite-completa neste commit ({motivo})', flush=True)
            return 0
        print(f'pre_pr: seletor: FULL ({motivo})', flush=True)
    else:
        print(f'pre_pr: seletor: {len(testes)} arquivo(s) ({motivo})', flush=True)
        for teste in testes:
            print(f'  {teste}', flush=True)
    env = dict(os.environ, RUN_TESTS_TIMEOUT='210') if ci else None
    rc = subprocess.call(['bash', 'scripts/run_tests.sh', '-q',
                          '-p', 'no:cacheprovider', *(testes or [])], env=env)
    if ci and rc in (124, 137):
        print('pre_pr: seletor: limite de tempo atingido; FULL em suite-completa neste commit',
              flush=True)
        return 0
    return rc


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], ci=sys.argv[2:] == ['--ci']))
