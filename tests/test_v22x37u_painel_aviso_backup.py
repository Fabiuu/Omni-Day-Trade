"""v22x37u: aviso de backup no painel v7 (checagem estatica do TSX)."""
from pathlib import Path

W = Path(__file__).resolve().parents[1] / 'web/app'


def test_aviso_so_com_alerta_e_ligado_na_home():
    s = (W / 'BackupAviso.tsx').read_text(encoding='utf-8')
    assert "/api/backup/status" in s
    # v22x37x: linha sempre visivel; alerta so muda a cor (ambar)
    assert "typeof estado.estado !== 'string') return null" in s
    assert "data-alerta" in s
    h = (W / 'config' / 'config-extras.tsx').read_text(encoding='utf-8')  # reapontado p/ engrenagem, lote aprovado 04/12
    assert '<BackupAviso />' in h
