import pathlib
import re

RAIZ = pathlib.Path(__file__).resolve().parents[1]
ISS = (RAIZ / 'installer' / 'omni_day_trade.iss').read_text(encoding='utf-8')
PS1 = (RAIZ / 'ops' / 'painel' / 'omni-backup-task.ps1').read_text(
    encoding='utf-8')


def test_tarefa_em_pasta_propria_com_nome_unico_da_instalacao():
    assert "$pasta='\\OmniDayTrade\\'" in PS1
    assert 'SHA1' in PS1 and 'ComputeHash' in PS1 and 'Substring(0,8)' in PS1
    assert "$nome=('{0}-{1}' -f $base,$idInst)" in PS1
    assert 'Register-ScheduledTask -TaskPath $pasta -TaskName $nome' in PS1
    # nenhum nome generico de tarefa antigo
    assert 'OmniDayTrade-Backup' not in PS1


def test_desinstalador_remove_so_o_que_esta_na_lista():
    i = PS1.index('if($Remover){')
    bloco = PS1[i:PS1.index('return', i)]
    assert 'tarefas-instaladas.json' in PS1
    assert 'Get-Content -Raw -LiteralPath $lista' in bloco
    assert 'foreach($t in $itens)' in bloco
    assert '-TaskPath $t.path -TaskName $t.name' in bloco
    # sem lista = nao remove nada: nao ha nome literal no bloco
    assert not re.search(r"Unregister-ScheduledTask[^\n]*'[A-Za-z]", bloco)
    # a lista e gravada no install (sem duplicar)
    assert 'Set-Content -LiteralPath $lista' in PS1
    assert '$_.path -eq $pasta -and $_.name -eq $nome' in PS1


def test_atalho_da_area_de_trabalho_e_task_marcada_por_padrao():
    nome = [x for x in ISS.splitlines()
            if x.startswith('Name: "desktopicon"')][0]
    assert 'unchecked' not in nome
    icone = [x for x in ISS.splitlines()
             if x.startswith('Name: "{autodesktop}')][0]
    assert icone.rstrip().endswith('Tasks: desktopicon')
    # nenhum outro atalho de area de trabalho sem task
    for ln in ISS.splitlines():
        if ln.startswith('Name: "{autodesktop}'):
            assert 'Tasks: desktopicon' in ln
