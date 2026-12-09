"""issue #284 (decisão registrada, 12:00): GUARDA de regressao — FALHA se
algum teste NOVO injetar o pacote completo de relogio fake no run
(utc= + sleep_e8=) SEM pinnar o monotonic junto.

Motivo: o flake do test_restart_com_dois_abertos_drain_reconcilia
(run 48342551653) nasceu do _run_opcao_b com relogio fake e monotonic
REAL — guardas da borda mediam segundos reais no meio do cenario fake
e o dispatch morria sob carga do CI. O pino passou a ser obrigatorio
no _run_opcao_b; este lint impede a regressao em cenarios novos.

Legado (allowlist documentada): test_item8_e2e_pesado.py e
test_update1_item16_hook_runner.py rodam o mesmo pacote SEM o pino —
o _run_opcao_c depende de monotonic REAL por desenho (deadline de
--max-minutes, ver comentario no proprio arquivo). Pinnar esses dois e
trabalho separado; aqui eles ficam apenas registrados.
"""
import ast
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent

# Harnesses legados com o pacote fake SEM pino de monotonic (ver docstring).
LEGADO_SEM_PINO = {
    'test_item8_e2e_pesado.py',
    'test_update1_item16_hook_runner.py',
}


def _bundles_relogio_fake_sem_monotonic(path):
    """Devolve as linhas de chamadas/dicts com o pacote fake completo
    (utc= e sleep_e8=) sem monotonic= no MESMO bundle."""
    arvore = ast.parse(path.read_text(encoding='utf-8'))
    violacoes = []
    for no in ast.walk(arvore):
        if not isinstance(no, ast.Call):
            continue
        chaves = {kw.arg for kw in no.keywords if kw.arg}
        if 'utc' in chaves and 'sleep_e8' in chaves and \
                'monotonic' not in chaves:
            violacoes.append(no.lineno)
    return violacoes


def test_scanner_marca_bundle_sem_monotonic(tmp_path):
    alvo = tmp_path / 'test_exemplo_ruim.py'
    alvo.write_text(
        "kwargs = dict(utc=lambda: 0.0, sleep=s, sleep_e8=s8, feeds=f)\n"
        "runner.run(**kwargs)\n", encoding='utf-8')
    assert _bundles_relogio_fake_sem_monotonic(alvo) == [1]


def test_scanner_aceita_bundle_com_monotonic(tmp_path):
    alvo = tmp_path / 'test_exemplo_bom.py'
    alvo.write_text(
        "kwargs = dict(utc=lambda: 0.0, sleep=s, sleep_e8=s8,\n"
        "             monotonic=lambda: 0.0, feeds=f)\n"
        "runner.run(**kwargs)\n", encoding='utf-8')
    assert _bundles_relogio_fake_sem_monotonic(alvo) == []


def test_repo_sem_bundle_novo_de_relogio_fake_sem_monotonic():
    violacoes = {}
    for path in sorted(TESTS_DIR.glob('test_*.py')):
        if path.name in LEGADO_SEM_PINO:
            continue
        linhas = _bundles_relogio_fake_sem_monotonic(path)
        if linhas:
            violacoes[path.name] = linhas
    assert not violacoes, (
        'teste(s) com relogio fake (utc= + sleep_e8=) SEM monotonic= '
        'pinnado no mesmo bundle — issue #284: o monotonic fake e '
        'obrigatorio no pacote de relogio do run: %r' % violacoes)


def _fx():
    import importlib.util
    _fd = Path(__file__).with_name('test_aceite1_fixes_driver.py')
    _spec = importlib.util.spec_from_file_location(
        'aceite1_fixes_harness_guard', _fd)
    fx = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(fx)
    return fx


def test_assert_mesmo_relogio_pega_monotonic_importado_direto():
    """Teste negativo (ordem 13:01): um modulo que fez
    'from time import monotonic' FORA do shim TEM que falhar o assert
    — prova de que a guarda pega o import direto, nao so a separacao
    do shim."""
    import types

    import pytest
    pino = lambda: 123.0  # noqa: E731
    mod = types.ModuleType('fake_readonly_neg')
    # shim correto cobre so o atributo 'time'...
    mod.time = types.SimpleNamespace(monotonic=pino, time=lambda: 0.0)
    # ...mas o import direto cria um nome 'monotonic' proprio no
    # namespace do modulo, fora do alcance do shim:
    exec('from time import monotonic', mod.__dict__)
    assert mod.__dict__['monotonic'] is not pino
    with pytest.raises(AssertionError):
        _fx()._assert_mesmo_relogio(mod, {'monotonic': pino}, pino)


def test_assert_mesmo_relogio_pega_shim_separado():
    """Teste negativo 2: shim do readonly apontando pra OUTRA funcao
    (separado do pino da runner) tambem tem que falhar."""
    import types

    import pytest
    pino = lambda: 123.0  # noqa: E731
    outro = lambda: 456.0  # noqa: E731
    mod = types.ModuleType('fake_readonly_sep')
    mod.time = types.SimpleNamespace(monotonic=outro, time=lambda: 0.0)
    with pytest.raises(AssertionError):
        _fx()._assert_mesmo_relogio(mod, {'monotonic': pino}, pino)


def test_assert_mesmo_relogio_positivo_modulo_shimado():
    """Caso positivo: modulo com o shim correto (mesma funcao nos dois
    lados, sem 'monotonic' proprio) passa sem levantar."""
    import types
    pino = lambda: 123.0  # noqa: E731
    mod = types.ModuleType('fake_readonly_ok')
    mod.time = types.SimpleNamespace(monotonic=pino, time=lambda: 0.0)
    _fx()._assert_mesmo_relogio(mod, {'monotonic': pino}, pino)
