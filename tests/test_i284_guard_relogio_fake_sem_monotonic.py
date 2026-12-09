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
