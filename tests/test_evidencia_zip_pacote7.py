import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
PS = (RAIZ / 'installer' / 'build_payload.ps1').read_text(encoding='utf-8')


def test_copia_zip_do_manifesto_ao_lado_da_evidencia():
    i = PS.index("Copy-Item $EvidencePath (Join-Path $evDir 'dry-evidence.json')")
    bloco = PS[i:]
    assert "ConvertFrom-Json" in bloco
    assert "zip_name" in bloco and "zip_sha256" in bloco
    # so nome de arquivo, sem caminho (igual ao checker do PC)
    assert "[IO.Path]::GetFileName($evZipNome) -ne $evZipNome" in bloco
    # sha256 conferido no build e zip copiado para payload\evidence
    assert "Get-FileHash $evZipOrigem -Algorithm SHA256" in bloco
    assert "Copy-Item $evZipOrigem (Join-Path $evDir $evZipNome)" in bloco
    # zip citado e ausente = falha (fail-closed); placeholder so
    # com -PermitirEvidenciaTeste explicito (bug 7)
    assert "zip da evidencia ausente" in bloco
    assert "EVIDENCIA_SEM_ZIP" in bloco


def test_manifesto_e_pre_checagem_continuam_antes():
    assert PS.index("evidencia de DRY ausente") < PS.index("$evZipNome=$null")
    assert PS.index("$evZipNome=$null") < PS.index("PAYLOAD_OK")
