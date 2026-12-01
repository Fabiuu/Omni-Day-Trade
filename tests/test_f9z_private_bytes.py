# f9z (decisão registrada): Private Bytes/commit por processo junto do
# working set (o Windows pode aparar o RSS de processo ocioso/minimizado;
# a meta nao pode passar so por causa do trim). Schema v7 ADITIVO do
# amostras.csv (7a coluna private_bytes); CSVs v1 seguem validos.
import pathlib

from scripts.check_recursos_ensaio5 import HEADER, HEADER_V7, _le_amostras

CTRL = pathlib.Path(
    'ops/host/controlador-ensaio5-recursos-v22m.ps1'
).read_text(encoding='utf-8-sig')

V1 = 'ts_epoch,pid,cpu_total_s,rss_bytes,cpu_pct,monotonic_s\n'
V7 = V1.strip() + ',private_bytes\n'


def _csv(tmp_path, header, linhas):
    p = tmp_path / 'amostras.csv'
    p.write_text(header + ''.join(linhas), encoding='utf-8')
    return str(p)


def test_v7_aceito_e_private_parseado(tmp_path):
    p = _csv(tmp_path, V7, ['1700000000,123,1.5,104857600,2.5,10.0,209715200\n'])
    amostras, erro, v7 = _le_amostras(p)
    assert erro is None and v7 is True
    assert amostras[0]['private_bytes'] == 209715200
    assert amostras[0]['rss_bytes'] == 104857600


def test_v1_segue_valido_sem_private(tmp_path):
    p = _csv(tmp_path, V1, ['1700000000,123,1.5,104857600,2.5,10.0\n'])
    amostras, erro, v7 = _le_amostras(p)
    assert erro is None and v7 is False
    assert amostras[0]['private_bytes'] == 0


def test_header_desconhecido_rejeitado(tmp_path):
    p = _csv(tmp_path, 'ts_epoch,pid\n', ['1,2\n'])
    amostras, erro, v7 = _le_amostras(p)
    assert amostras is None and erro == 'csv_header_invalido'


def test_v7_campo_a_menos_rejeitado(tmp_path):
    p = _csv(tmp_path, V7, ['1700000000,123,1.5,104857600,2.5,10.0\n'])
    amostras, erro, v7 = _le_amostras(p)
    assert amostras is None and erro == 'csv_linha_2_campos'


def test_v7_private_invalido_rejeitado(tmp_path):
    p = _csv(tmp_path, V7, ['1700000000,123,1.5,104857600,2.5,10.0,abc\n'])
    amostras, erro, v7 = _le_amostras(p)
    assert amostras is None and erro == 'csv_linha_2_invalida'


def test_controlador_grava_private_bytes():
    assert ',private_bytes' in CTRL
    assert 'PrivateMemorySize64' in CTRL
    # append unico via helper (robusto) intacto
    assert CTRL.count('Append-CsvLinha $CsvPath $linha') == 1
    CTRL.encode('ascii')  # PS 5.1: ASCII-only


def test_header_v7_e_aditivo_sobre_o_v1():
    assert HEADER_V7 == HEADER + ('private_bytes',)
