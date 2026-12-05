"""Ordem registrada 03/12: as guardas ESTATICAS do full rodam no pre_pr,
para pegar antes do CI (o filtro de path posix so foi pego pelo full).
Toda tests/test_guarda_*.py nova entra na lista do pre_pr.sh; os extras
nomeados (sem 'guarda' no nome) ficam travados aqui."""
import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
EXTRAS = (
    'test_arquivos_rastreados_sem_git.py',
    'test_filtros_path_posix.py',
    'test_relay_contrato_schema.py',
    'test_forex_host_context_roles.py',
    'test_pin_opentelemetry_api.py',
)


def test_pre_pr_lista_todas_as_guardas_estaticas():
    script = (RAIZ / 'scripts' / 'pre_pr.sh').read_text(encoding='utf-8')
    achados = sorted(p.name for p in (RAIZ / 'tests').glob('test_guarda_*.py'))
    assert achados, 'glob test_guarda_*.py nao achou nada'
    faltando = [n for n in list(achados) + list(EXTRAS)
                if 'tests/%s' % n not in script]
    assert not faltando, 'pre_pr.sh nao roda: %s' % faltando
