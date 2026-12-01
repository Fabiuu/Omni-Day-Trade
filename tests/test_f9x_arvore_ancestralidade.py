# f9x (decisão registrada): o coletor do ensaio 5 valida a ancestralidade
# REAL de cada processo - um processo so entra na arvore com
# CreationDate MAIOR que o do pai na cadeia (PID reutilizado no meio da
# cadeia nao arrasta processo alheio, caso VPN PID 10532).
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CONTROLADOR = RAIZ / 'ops' / 'host' / 'controlador-ensaio5-recursos-v22m.ps1'
AMOSTRAGEM = RAIZ / 'ops' / 'amostragem_5s.ps1'


def _le(path):
    return path.read_bytes().decode('utf-8-sig')


def test_tree_members_exige_creation_maior_que_a_do_pai():
    src = _le(CONTROLADOR)
    assert '$creationDates[' in src
    assert '$proc2.CreationDate -gt $creationDates[$pai]' in src
    # validacao da RAIZ (pid reutilizado) segue intacta
    assert 'pid_reutilizado_ignorado' in src
    assert '$raiz[0].CreationDate -ne $RootCreation' in src


def test_amostragem_5s_exige_creation_maior_que_a_do_pai():
    src = _le(AMOSTRAGEM)
    assert '$pr.CreationDate -gt $tree[$parentId].CreationDate' in src
    # identidade por PID+CreationDate revalidada a cada amostra: intacta
    assert '$p.StartTime.ToFileTimeUtc() -ne $pr.CreationDate.ToFileTimeUtc()' in src


def test_controlador_sem_ascii_fora_e_comentario_registrado():
    src = _le(CONTROLADOR)
    src.encode('ascii')  # PS 5.1: ASCII-only
    assert 'f9x (decisão registrada)' in src
