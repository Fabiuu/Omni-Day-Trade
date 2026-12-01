import pathlib

RAIZ = pathlib.Path(__file__).resolve().parents[1]
TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(encoding='utf-8')
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(encoding='utf-8')


def test_abrir_painel_usa_string_array_tipado():
    i = TRAY.index('function Abrir-Painel')
    f = TRAY[i:TRAY.index('function Parar-Tudo', i)]
    assert '[string[]]$argsNav=@(' in f
    assert "('--app={0}' -f $url)" in f
    assert 'Start-Process -FilePath ([string]$exe) -ArgumentList $argsNav' in f
    assert '-ArgumentList (@(' not in f
    assert '[string]$exe=[string](@(Get-Navegador)[0])' in f


def test_appid_do_inno_um_guid_com_chaves_escapadas_certas():
    linha = [x for x in ISS.splitlines() if x.startswith('#define MyAppId')][0]
    # "{{" escapa a abertura; uma "}" fecha. O Inno grava {GUID}_is1.
    assert linha == '#define MyAppId "{{CFD3CE67-81A8-4DC1-9042-0186C17C20F5}"'
    assert '9C1DACF2' not in ISS
