"""Bug 11: poda de tarefas de backup orfas no registro.

Instalacao apagada sem desinstalar deixava a tarefa dela na pasta
propria do Agendador disparando para sempre contra executavel
inexistente. A poda roda no registro da tarefa nova e so alcanca
tarefa da mesma pasta, com o mesmo prefixo, que nao seja a desta
instalacao e cujas acoes apontem todas para caminho absoluto local
inexistente em unidade presente. Leitura estatica do .ps1, no mesmo
padrao dos demais testes do instalador; quem prova o Agendador e o
Windows.
"""
from pathlib import Path

R = Path(__file__).resolve().parents[1]
PS1 = (R / 'ops' / 'painel' / 'omni-backup-task.ps1').read_text(
    encoding='utf-8')


def _bloco_poda():
    i = PS1.index('# bug 11: poda de orfas')
    return PS1[i:PS1.index('Register-ScheduledTask', i)]


def test_poda_so_na_pasta_propria_e_prefixo_de_backup():
    bloco = _bloco_poda()
    assert 'Get-ScheduledTask -TaskPath $pasta' in bloco
    assert r"'^Backup(Diario|Horario)-'" in bloco
    # nunca a tarefa desta instalacao
    assert '$_.TaskName -ne $nome' in bloco


def test_poda_so_com_executavel_absoluto_inexistente():
    bloco = _bloco_poda()
    assert r"'^[A-Za-z]:\\'" in bloco
    assert 'Test-Path -LiteralPath $exe' in bloco
    # unidade ausente nao prova orfa
    assert 'GetPathRoot($exe)' in bloco
    assert 'Unregister-ScheduledTask -TaskPath $_.TaskPath' in bloco
    assert '-TaskName $_.TaskName' in bloco


def test_poda_nao_toca_backup_nem_desinstalador():
    bloco = _bloco_poda()
    # poda e de tarefa, nunca de arquivo de backup
    assert 'Remove-Item' not in bloco
    assert '.enc' not in bloco
    # caminho -Remover continua tirando so o que esta na lista
    i = PS1.index('if($Remover){')
    remover = PS1[i:PS1.index('return', i)]
    assert 'tarefas-instaladas.json' in PS1
    assert 'foreach($t in $itens)' in remover
    # poda fica fora do caminho -Remover (so no registro)
    assert PS1.index('# bug 11: poda de orfas') > i
