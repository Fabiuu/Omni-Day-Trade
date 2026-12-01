"""Guarda do icone oficial (aprovado 15:46, aplicado 15:47): o MESMO
icone em todos os lugares - instalador/exe/atalho/bandeja (omni.ico),
favicon local+Vercel e header (web/public). Bandeja NAO usa variante
so da iris (descartada 15:47). Sem dependencia de PIL: cabecalhos
PNG/ICO parseados na mao."""
import hashlib
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets' / 'icone-oficial-20261130'


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _png_dim_e_tipo(p):
    b = p.read_bytes()
    assert b[:8] == b'\x89PNG\r\n\x1a\n', p
    w, h = struct.unpack('>II', b[16:24])
    return w, h, b[25]  # color type 6 = RGBA, 2 = RGB


def _ico_sizes(p):
    b = p.read_bytes()
    assert b[:4] == b'\x00\x00\x01\x00', p
    n = struct.unpack('<H', b[4:6])[0]
    sizes = set()
    for i in range(n):
        e = 6 + i * 16
        w, h = b[e], b[e + 1]
        sizes.add((w or 256, h or 256))
    return sizes


def test_omni_ico_aplicado_e_identico_ao_oficial():
    assert _sha(ROOT / 'installer' / 'omni.ico') == _sha(ASSETS / 'omni-icon.ico')


def test_omni_ico_tem_todos_os_tamanhos():
    assert _ico_sizes(ROOT / 'installer' / 'omni.ico') == {
        (16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)}


def test_png_1024_oficial_rgba():
    assert _png_dim_e_tipo(ASSETS / 'omni-icon-1024.png') == (1024, 1024, 6)


def test_web_public_tamanhos():
    assert _png_dim_e_tipo(ROOT / 'web/public/icon-192.png')[:2] == (192, 192)
    assert _png_dim_e_tipo(ROOT / 'web/public/icon-512.png')[:2] == (512, 512)
    assert _png_dim_e_tipo(ROOT / 'web/public/apple-touch-icon.png')[:2] == (180, 180)


def test_referencias_de_build_apontam_para_o_icone():
    assert 'SetupIconFile=omni.ico' in (ROOT / 'installer/omni_day_trade.iss').read_text()
    assert "Join-Path $InstallDir 'omni.ico'" in (ROOT / 'ops/painel/omni-tray.ps1').read_text()
    assert '/icon-192.png' in (ROOT / 'web/app/layout.tsx').read_text()
    manifest = (ROOT / 'web/public/manifest.json').read_text()
    assert '/icon-192.png' in manifest and '/icon-512.png' in manifest


def test_variante_iris_descartada():
    assert not list(ASSETS.glob('bandeja-*.png'))
