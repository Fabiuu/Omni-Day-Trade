# coding: utf-8
"""v22n f9n (parada do teste 5 as 07:22:07): Add-Content em
amostras.csv falhou por arquivo em uso, coincidindo com leitura do
Driver. Append com FileShare.ReadWrite+Delete + retry curto.
"""
import pathlib

CTRL = pathlib.Path(
    'ops/host/controlador-ensaio5-recursos-v22m.ps1'
).read_text(encoding='utf-8-sig')


def test_helper_append_compartilhado_e_retry():
    assert 'function Append-CsvLinha' in CTRL
    assert '[IO.FileMode]::Append' in CTRL
    assert '[IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete' in CTRL
    assert 'catch [IO.IOException]' in CTRL  # f9r: espaco (parse 5.1)
    assert 'if($tent -ge 10){throw}' in CTRL
    assert 'Start-Sleep -Milliseconds 300' in CTRL
    # UTF8 sem BOM, igual ao WriteAllText do cabecalho
    assert '[Text.UTF8Encoding]::new($false)' in CTRL


def test_dois_appends_usam_o_helper():
    assert CTRL.count('Append-CsvLinha $CsvPath $linha') == 1
    assert CTRL.count('Append-CsvLinha $ProcCsvPath') == 1
    assert 'Add-Content -Path $CsvPath' not in CTRL
    assert 'Add-Content -Path $ProcCsvPath' not in CTRL
