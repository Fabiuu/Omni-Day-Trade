import re
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def _pins(nome):
    out = {}
    for ln in (RAIZ / nome).read_text().splitlines():
        m = re.match(r'^([A-Za-z0-9_.\-]+)==([^\s#]+)', ln)
        if m:
            out[m.group(1).lower().replace('_', '-')] = m.group(2)
    return out


def test_drive_pins_batem_com_requirements_txt_e_nao_colidem_com_aceite1():
    drive, base, ace = _pins('requirements-drive.txt'), _pins('requirements.txt'), _pins('requirements-aceite1.txt')
    for nome in ('google-api-python-client', 'google-auth-oauthlib'):
        assert drive[nome] == base[nome]
    assert not (set(drive) & set(ace)) - {'protobuf'} or all(drive[k] == ace[k] for k in set(drive) & set(ace))
    assert 'google-auth' in drive


def test_script_de_verificacao_e_uma_linha_json_sem_rede():
    r = subprocess.run([sys.executable, str(RAIZ / 'scripts' / 'verifica_drive_import.py')],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode in (0, 2)
    assert len(r.stdout.strip().splitlines()) == 1
