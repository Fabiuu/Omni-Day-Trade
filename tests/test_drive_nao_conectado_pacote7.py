import json
import pathlib

from engine.ops.backup_status import drive_estado, ler

RAIZ = pathlib.Path(__file__).resolve().parents[1]
TSX = (RAIZ / 'web' / 'app' / 'BackupAviso.tsx').read_text(encoding='utf-8')
API = (RAIZ / 'engine' / 'api' / 'painel_estatico.py').read_text(
    encoding='utf-8')


def test_sem_arquivo_e_nao_conectado(tmp_path):
    assert drive_estado(tmp_path) == 'nao_conectado'


def test_so_conectado_com_marca_valida(tmp_path):
    (tmp_path / 'drive-conectado.json').write_text(
        json.dumps({'conectado': True}))
    assert drive_estado(tmp_path) == 'conectado'
    for ruim in ('{"conectado": "true"}', '[]', 'nao e json', '{}'):
        (tmp_path / 'drive-conectado.json').write_text(ruim)
        assert drive_estado(tmp_path) == 'nao_conectado'


def test_marca_grande_ou_symlink_nao_conta(tmp_path):
    (tmp_path / 'drive-conectado.json').write_text(
        '{"conectado": true, "x": "%s"}' % ('a' * 2000))
    assert drive_estado(tmp_path) == 'nao_conectado'


def test_ler_legado_continua_igual(tmp_path):
    assert 'drive' not in ler(tmp_path)


def test_rota_e_painel_mostram_drive_nao_conectado():
    assert "dados['drive'] = drive_estado(forex_root)" in API
    assert "Drive nao conectado" in TSX
    assert "estado.drive === 'conectado' ? ''" in TSX
