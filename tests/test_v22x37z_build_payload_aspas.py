"""v22x37z: o python -c do smoke do build_payload.ps1 nao pode ter aspas
duplas literais (Windows PowerShell 5.1 as remove do argumento nativo:
print("EMBED_OK") virava print(EMBED_OK) -> NameError, build RC1 do f1cf4a2c)."""
import re
from pathlib import Path

PS1 = Path(__file__).resolve().parents[1] / 'installer' / 'build_payload.ps1'


def _linhas_c():
    txt = PS1.read_text(encoding='utf-8')
    return [l for l in txt.splitlines()
            if 'Invoke-Native' in l and "'-c'" in l]


def test_ha_os_dois_smokes_python_c():
    assert len(_linhas_c()) == 2


def test_smoke_embed_ok_so_com_aspas_simples_no_python():
    linha = [l for l in _linhas_c() if 'painel_readonly_main' in l][0]
    m = re.search(r"@\('-c',\"(.*)\"\)\s*$", linha)
    assert m, linha
    codigo = m.group(1)
    assert codigo == "import engine.api.painel_readonly_main;print('EMBED_OK')"
    assert '"' not in codigo


def test_nenhum_arg_c_de_aspas_simples_do_ps_carrega_aspa_dupla_no_python():
    for l in _linhas_c():
        m = re.search(r"@\('-c','([^']*)'\)", l)
        if m:
            assert '"' not in m.group(1), l
