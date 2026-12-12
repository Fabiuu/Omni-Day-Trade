"""Item 267 (ordem do dono): o stop-server do ensaio NUNCA usa porta fixa
por padrao (8137 conflita com a producao instalada) e o shutdown do
finally so acontece com o PID do proprio ensaio conferido — nunca
derrubar processo alheio. Contratos ESTATICOS sobre os .ps1 (sem pwsh no
ambiente dev, mesmo padrao do test_ensaio1_checker)."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SUP = (REPO / 'ops' / 'host' / 'supervisor_producao.ps1').read_bytes().decode('utf-8-sig')
CTL = (REPO / 'ops' / 'host' / 'controlador-ensaio1-live-demo.ps1').read_bytes().decode('utf-8-sig')


def test_supervisor_nunca_fixa_8137_por_padrao():
    assert '$stopSrvPort = 8137' not in SUP
    # nenhuma ATRIBUICAO fixa (comentarios explicando a mudanca valem)
    assert 'StopServerPorta = 8137' not in SUP


def test_supervisor_escolhe_porta_livre_quando_sem_parametro():
    # ausencia do parametro = TcpListener em loopback na porta 0 (o SO
    # escolhe uma LIVRE), registrada no diag
    assert 'TcpListener' in SUP and 'Loopback' in SUP
    assert 'porta LIVRE escolhida em runtime' in SUP
    i_livre = SUP.index('TcpListener')
    i_param = SUP.index("$portaFixa = ($null -ne $Cfg.StopServerPorta)")
    # o parametro (quando presente) manda; a porta livre e o fallback
    assert i_param < i_livre
    # 0 = sem stop-server (guarda preservada)
    assert 'if ($stopSrvPort -le 0) {' in SUP


def test_shutdown_so_com_pid_do_proprio_ensaio():
    # o finally confere o DONO da escuta antes de qualquer POST de
    # shutdown: HasExited primeiro, OwningProcess depois, POST por ultimo
    assert 'Get-NetTCPConnection' in SUP and 'OwningProcess' in SUP
    assert '$stopSrvProc.HasExited' in SUP
    i_exit = SUP.index('$stopSrvProc.HasExited')
    i_dono = SUP.index('OwningProcess')
    i_post = SUP.index("Invoke-RestMethod -Method Post -Uri ('http://127.0.0.1:' + $stopSrvPort + '/forex/demo/shutdown')")
    assert i_dono < i_post and i_exit < i_post
    # recusa explicita quando a porta nao e do nosso pid
    assert 'NENHUM shutdown enviado (item 267' in SUP


def test_controlador_expoe_stopserverporta_sem_padrao_fixo():
    assert '[int]$StopServerPorta=-1' in CTL
    # repasse ao cfg do supervisor so quando informada (>= 0)
    assert "$cfg['StopServerPorta'] = $StopServerPorta" in CTL
    assert 'if ($StopServerPorta -ge 0)' in CTL
    # nenhuma ATRIBUICAO fixa no controlador (comentarios valem)
    assert 'StopServerPorta = 8137' not in CTL


def test_corrida_de_porta_livre_tenta_outra_e_registra(tmp_path):
    # corrida: porta livre escolhida e ocupada antes do bind = NOVA
    # tentativa com outra porta, registrada no diag, sem cair em 8137
    assert '$tentativaPorta = 0' in SUP and '$tentativaPorta += 1' in SUP
    assert '$tentativaPorta -gt 3' in SUP
    # confirmacao do bind pelo dono da escuta ANTES de aceitar a porta
    i_start = SUP.index('Start-RunnerProc $Cfg.Pythonw')
    i_bind = SUP.index('Get-NetTCPConnection -LocalPort $stopSrvPort -State Listen', i_start)
    assert i_bind > i_start
    assert 'bind NAO confirmado' in SUP and 'tentativa descartada' in SUP
    assert 'StopServerPorta = 8137' not in SUP


def test_esgotadas_as_tentativas_falha_fechado_diag_e_painel():
    # ordem do dono (23:56 + 00:04): esgotadas as 3 tentativas (ou a
    # porta fixa do operador indisponivel), o supervisor FALHA FECHADO
    # com erro claro no diag E no painel, NUNCA sobe sem porta, SEM
    # filho vivo e SEM ordem enviada.
    assert 'o ensaio segue SEM stop-server' not in SUP
    # caminho da porta livre esgotada: alerta (diag + painel) e sai antes do runner
    i_esgot = SUP.index('$tentativaPorta -gt 3')
    i_alert1 = SUP.index('Write-SupervisorAlert $trial', i_esgot)
    i_ret1 = SUP.index('return 1', i_alert1)
    seg1 = SUP[i_esgot:i_ret1 + 20]
    assert 'FALHA FECHADA - o ensaio NUNCA sobe sem stop-server' in seg1
    # HALT persistente (o root que o painel le) gravado no fechamento
    assert 'Set-Content -Encoding UTF8 $haltPersistente' in seg1
    assert "codigo='stop_server_sem_porta'" in seg1
    # porta fixa do operador indisponivel: mesmo fechamento
    i_fixa_if = SUP.index("if ($portaFixa) {", i_esgot)
    seg = SUP[i_fixa_if:i_fixa_if + 700]
    seg = seg[:seg.index('return 1')]
    assert 'Write-SupervisorAlert $trial' in seg and 'FALHA FECHADA' in seg
    assert 'porta fixa do operador (' in seg
    assert 'Set-Content -Encoding UTF8 $haltPersistente' in seg
    # o alerta e o canal diag+painel: log SUPERVISOR_ALERTA + ALERT.txt + HALT_SISTEMA
    assert 'Log "SUPERVISOR_ALERTA: $Msg"' in SUP
    assert "Set-Content (Join-Path $Trial.TrialDir 'ALERT.txt')" in SUP
    assert "Join-Path $Trial.WorkRoot 'HALT_SISTEMA'" in SUP
    # SEM filho vivo: toda tentativa descartada encerra o filho pelo
    # PROPRIO pid antes de seguir (retry ou falha fechada)
    i_desc = SUP.index('tentativa descartada')
    i_kill = SUP.index('Stop-Process -Id $stopSrvProc.Id', i_desc)
    i_null = SUP.index('$stopSrvProc = $null', i_kill)
    assert i_desc < i_kill < i_null
    # SEM ordem enviada: os dois retornos vem ANTES do loop que lanca o
    # runner (ordens so existem com runner vivo)
    i_loop = SUP.index('while ($true) {', i_ret1)
    assert i_ret1 < i_loop
    i_ret2 = SUP.index('return 1', i_fixa_if)
    assert i_ret2 < i_loop


def test_halt_persistente_so_limpa_com_porta_confirmada():
    # ordem do dono (00:04): o HALT_SISTEMA dessa falha (no work root
    # persistente, o que o painel le) so se limpa no PROXIMO start com
    # porta confirmada - nunca some sozinho antes, nunca trava pra sempre.
    # caminho persistente calculado do MESMO root do boot REAL/painel
    assert "Join-Path $realRoot 'HALT_SISTEMA'" in SUP
    i_hp = SUP.index('$haltPersistente = Join-Path')
    assert 'IsNullOrEmpty($realRoot)' in SUP[i_hp - 200:i_hp]
    # a limpeza so existe DENTRO da confirmacao de bind (porta confirmada)
    i_bind = SUP.index("[string]$donoBind -eq [string]$stopSrvProc.Id")
    i_rm = SUP.index('Remove-Item $haltPersistente -Force', i_bind)
    seg = SUP[i_bind:i_rm + 400]
    assert 'Test-Path $haltPersistente' in seg
    assert 'ConvertFrom-Json' in seg
    # so o NOSSO halt: guarda por origem E codigo
    assert "origem -eq 'supervisor_producao'" in seg
    assert "codigo -eq 'stop_server_sem_porta'" in seg
    assert 'LIMPO no start com porta confirmada' in seg
    # uma UNICA remocao no arquivo inteiro (nunca noutro caminho)
    assert SUP.count('Remove-Item $haltPersistente') == 1
    # nunca some sozinho: nenhuma remocao antes da confirmacao de bind
    assert 'Remove-Item $haltPersistente' not in SUP[:i_bind]
    # grava so na falha fechada (3 caminhos), nunca no caminho feliz
    assert SUP.count("codigo='stop_server_sem_porta'") == 3
    assert SUP.count('Set-Content -Encoding UTF8 $haltPersistente') == 3
    # cada gravacao e seguida de return 1 (so na falha fechada)
    import re
    for m in re.finditer(re.escape('Set-Content -Encoding UTF8 $haltPersistente'), SUP):
        assert 'return 1' in SUP[m.end():m.end() + 120]
    # persiste no restart: nenhuma LINHA com $haltPersistente mistura o
    # dir do trial (recriado a cada start) - so o root PERSISTENTE
    for linha in SUP.splitlines():
        if '$haltPersistente' in linha:
            assert '$trial' not in linha and 'TrialDir' not in linha


def test_stopserverporta_zero_loga_aviso_claro_no_diag():
    # ordem do dono (00:04): StopServerPorta=0 e rota EXPRESSA do
    # operador, mas com AVISO claro no diag.
    i_if = SUP.index('if ($stopSrvPort -le 0) {')
    seg = SUP[i_if:i_if + 400]
    assert 'AVISO - StopServerPorta=0' in seg
    assert 'escolha EXPRESSA do operador' in seg
    assert 'SEM stop-server' in seg
    assert seg.index('AVISO') < seg.index('break')


def test_kill_espera_pid_sumir_antes_da_proxima_porta():
    # ordem do dono (00:13): depois de matar o filho da porta descartada,
    # espera o PID SUMIR de fato (timeout curto) antes de tentar a
    # proxima porta - sem briga por porta, sem zumbi. Nao sumiu: aborta
    # com diag claro e NAO spawna outro filho.
    i_kill = SUP.index('Stop-Process -Id $stopSrvProc.Id')
    i_wait = SUP.index('Wait-Process -Id $stopSrvProc.Id -Timeout 5', i_kill)
    i_check = SUP.index('Get-Process -Id $stopSrvProc.Id -ErrorAction SilentlyContinue', i_wait)
    assert i_kill < i_wait < i_check
    # nao sumiu: alerta (diag + painel) e return 1 SEM novo spawn
    i_alert = SUP.index('Write-SupervisorAlert $trial', i_check)
    i_ret = SUP.index('return 1', i_alert)
    seg = SUP[i_check:i_ret + 20]
    assert 'FALHA FECHADA' in seg and 'SEM spawnar outro filho' in seg
    assert 'Set-Content -Encoding UTF8 $haltPersistente' in seg
    # investigavel sem reproduzir (ordem 00:20): PID, porta e o tempo
    # esperado gravados no ALERT.txt e no diag
    assert "pid ' + $stopSrvProc.Id + ', porta ' + $stopSrvPort + '" in seg
    assert 'esperou 5s' in seg
    # o aborto sai ANTES do loop do runner (nenhum filho novo depois)
    i_loop = SUP.index('while ($true) {', i_ret)
    assert i_ret < i_loop
    # sumiu: log explicito libera a proxima tentativa
    i_morto = SUP.index('confirmado morto; proxima tentativa de porta liberada', i_check)
    assert i_morto > i_check
