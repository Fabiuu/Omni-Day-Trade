# Contrato do harness do host (Driver 19:53, 4 itens de revisao do
# controlador de queda v22m). Sem PowerShell na caixa de CI: testes
# ESTATICOS/estruturais sobre os ps1 versionados em ops/host/.
# A prova funcional do evento FEED_RECONNECT no runner fica em
# tests/test_v22m2_reconnect_event.py (verde).
from pathlib import Path

HOST = Path(__file__).resolve().parent.parent / 'ops' / 'host'
CONTROLADOR = (HOST / 'controlador-queda-v22m.ps1').read_text(
    encoding='utf-8-sig')
SUPERVISOR = (HOST / 'supervisor_producao.ps1').read_text(
    encoding='utf-8-sig')
HELPER = (HOST / 'firewall-helper-ssh.ps1').read_text(
    encoding='utf-8-sig')


def test_dot_source_preserva_repodir_e_codehash():
    # Driver 19:53 (bloqueio): o dot-source do supervisor roda no escopo
    # do controlador; os defaults do supervisor (RepoDir/CodeHash)
    # sobrescreveriam os params. A emenda passa os DOIS explicitamente.
    linha = [l for l in CONTROLADOR.splitlines()
             if l.strip().startswith('. (Join-Path $PSScriptRoot')]
    assert len(linha) == 1
    assert '-RepoDir $RepoDir' in linha[0]
    assert '-CodeHash $CodeHash' in linha[0]
    # E os parametros existem no supervisor (a passagem amarra de verdade).
    assert '[string]$RepoDir' in SUPERVISOR
    assert '[string]$CodeHash' in SUPERVISOR


def test_janela_de_instalacao_do_corte_medida_a_parte():
    # Item 2: cut_epoch passa a ser o FIM do add das 3 regras; a janela
    # cut_requested -> cut_installed fica documentada.
    i_req = CONTROLADOR.index('cut_requested_epoch=')
    i_add = CONTROLADOR.index("foreach($program in $programs){")
    i_end = CONTROLADOR.index('cut_epoch=')
    i_dur = CONTROLADOR.index('cut_install_s=')
    assert i_req < i_add < i_end < i_dur


def test_recuperacao_inprocess_exige_feed_reconnect():
    # Item 1: tick pos-corte sozinho NAO prova reconnect. O gate exige
    # evento CONNECTED, attempt>=2, PID da arvore, run_id da tentativa e
    # emissao depois do corte instalado; e vem ANTES de recovered=$true.
    i_gate = CONTROLADOR.index("$x.type -eq 'FEED_RECONNECT'")
    bloco = CONTROLADOR[i_gate:CONTROLADOR.index('recovered=$true')]
    assert "$x.status -eq 'CONNECTED'" in bloco
    assert '[int]$x.attempt -ge 2' in bloco
    assert '$members -contains [int]$x.pid' in bloco
    assert '$x.run_id -eq $Ctx.RunId' in bloco
    assert '[double]$x.emitted_epoch -gt [double]$script:Diag.cut_epoch' \
        in bloco
    assert 'if($recs.Count -eq 0){return}' in bloco
    assert 'reconnect_proof' in bloco


def test_helper_aceita_ttl_opcional_bounded_e_nao_passa_ao_netsh():
    # Item 3 (helper): ttl opcional por regra; o arg e do helper e
    # NUNCA chega ao netsh.
    # EMENDA autorizada (decisão registrada): faixa 30..600 -> 5..600 — o
    # piso de 5s permite a REMOCAO AGENDADA do corte da (a) no helper
    # (alvo 8,5s -> ttl=9), independente do laço de supervisao.
    assert "'^ttl=(" in HELPER
    assert 'if($v -lt 5 -or $v -gt 600){$ok=$false}' in HELPER
    # v22m2c: ttl pode vir em qualquer posicao extra e NUNCA vai ao
    # netsh; remoteip= passa. O netsh roda com os 8 fixos + remoteip.
    assert 'Run-Netsh ([string[]]$netshArgs)' in HELPER
    assert "$netshArgs=@($a[0..7])" in HELPER
    # Compat: o add de 8 args (sem extras) segue aceito (extras so
    # avaliados quando Count>8).
    assert 'if($a.Count -gt 8){' in HELPER
    assert '$ttl=$CutTimeoutSec' in HELPER


def test_controlador_ttl_300_no_exhaustion_e_ttl_9_no_inprocess():
    # EMENDA autorizada (decisão registrada): a exaustao do pump passa a ser
    # por TEMPO TOTAL (default 120s) — o corte do Exhaustion sobe para
    # 300s (120 + relaunch + margem). E o InProcess agenda a REMOCAO no
    # HELPER (ttl=9 ~= alvo 8,5s), independente do OnAttemptRunning que
    # nao roda no backoff entre tentativas (bug da (a) 21:44: remocao
    # em 15,8s derrubou a prova).
    i_guard = CONTROLADOR.index("if($Mode -eq 'Exhaustion'){$addArgs+=('ttl=300')}")
    i_sched = CONTROLADOR.index("if($Mode -eq 'InProcess'){$addArgs+=('ttl=9')}")
    i_add = CONTROLADOR.index('Rpc $addArgs|Out-Null')
    assert i_guard < i_add and i_sched < i_add
    # E a remocao por tempo (8,5s) continua exclusiva do InProcess.
    assert ("$Mode -eq 'InProcess' -and "
            '$script:CutClock.Elapsed.TotalMilliseconds -ge '
            '$TransientCutMilliseconds') in CONTROLADOR


def test_sem_segredo_nos_arquivos_do_harness():
    # PIN so entra por env e e limpo no finally; nada de segredo literal.
    for nome in ('controlador-queda-v22m.ps1', 'supervisor_producao.ps1',
                 'supvervisao_ensaio5.ps1', 'firewall-helper-ssh.ps1'):
        texto = (HOST / nome).read_text(encoding='utf-8-sig')
        assert 'PinPlain=$env:ODT_CFG_PIN' not in texto or \
            'Remove-Item Env:ODT_CFG_PIN' in texto
        for padrao in ('ghp_', 'sk-or-', 'nvapi-', 'gsk_', 'AIzaSy'):
            assert padrao not in texto


def test_regra_sai_sempre_e_ausencia_omni_no_relatorio():
    # decisão registrada: a regra sai SEMPRE (finally + verificacao pos-remocao
    # + watchdog auto-remocao) e o relatorio confirma "nenhuma regra Omni
    # ativa" + tarefa elevada temporaria apagada.
    i_finally = CONTROLADOR.rindex('}finally{')
    bloco = CONTROLADOR[i_finally:]
    # 1) Remocao propria no finally (RPC) antes do STOP do helper.
    assert bloco.index('Remove-Own') < bloco.index("'STOP'")
    # 2) Varredura final SEM admin (netsh show) por QUALQUER regra Omni.
    assert "[regex]::Matches($show,'ODT_')" in bloco
    assert 'omni_rules_remaining' in bloco
    assert "throw 'OMNI_RULE_STILL_ACTIVE'" in bloco
    # 3) Marca de tarefa elevada removida conferida do log do helper.
    assert 'HELPER_TASK_ABSENCE_VERIFIED' in bloco
    assert 'helper_task_absence_verified' in bloco
    assert "throw 'HELPER_CLEANUP_UNVERIFIED'" in bloco
    # 4) Verificacao pos-remocao da propria regra ja existia.
    assert "throw 'RULE_REMOVAL_UNVERIFIED'" in CONTROLADOR
    # 5) Watchdog auto-remocao cobre TODAS as regras (helper: cutEnd no
    # primeiro add; ttl por regra; default 90s).
    assert 'if($kind -eq \'add\' -and $null -eq $cutEnd)' in HELPER
    assert 'CUT_TIMEOUT_' in HELPER
    # 6) Helper apaga a tarefa agendada no finally com ausencia verificada.
    assert 'Remove-HelperTask $TaskName' in HELPER
    assert "throw 'HELPER_TASK_REMOVAL_FAILED'" in HELPER


def test_corte_escopo_ip_deriv_resolvido_na_hora_e_tcp_por_pid():
    # v22m2c (decisão registrada + Driver 20:15): corte SOMENTE por IP remoto
    # da Deriv, JUNTO com o program= do runtime exclusivo (nunca regra
    # global: executor/collector de producao fora do escopo). Host
    # resolvido NA HORA; conexao TCP conferida por PID no instante do
    # corte; sem resolucao = fail-closed (CUT_SCOPE_UNRESOLVED).
    assert "[string[]]$FeedHosts=@('ws.derivws.com','api.derivws.com')" \
        in CONTROLADOR
    assert 'GetHostAddresses($h)' in CONTROLADOR
    assert "AddressFamily -eq 'InterNetwork'" in CONTROLADOR
    assert "throw 'CUT_SCOPE_UNRESOLVED'" in CONTROLADOR
    assert 'Get-NetTCPConnection -State Established' in CONTROLADOR
    assert '$members -contains [int]$_.OwningProcess' in CONTROLADOR
    assert '$ips -contains $_.RemoteAddress' in CONTROLADOR
    assert "('remoteip='+($ips -join ','))" in CONTROLADOR
    # E o program= segue presente na MESMA regra (escopo duplo).
    i_add = CONTROLADOR.index("$addArgs=@('advfirewall'")
    bloco = CONTROLADOR[i_add:i_add + 400]
    assert "('program='+$program)" in bloco
    assert 'remoteip=' in bloco


def test_helper_allowlist_remoteip_validado_e_ttl_fora_do_netsh():
    # v22m2c (helper): remoteip= validado octeto a octeto (0..255, 1..16
    # IPs) e PASSA ao netsh; ttl= segue helper-only; um de cada no max.
    assert "'^remoteip=([0-9A-Fa-f.,:]+)$'" in HELPER
    assert '$ips.Count -lt 1 -or $ips.Count -gt 16' in HELPER
    assert 'if($o.Count -ne 4){$ok=$false;break}' in HELPER
    assert '$n -lt 0 -or $n -gt 255' in HELPER
    assert "if($ok -and $ttlN -le 1 -and $ipN -le 1){return 'add'}" \
        in HELPER
    i_call = HELPER.index('$netshArgs=@($a[0..7])')
    bloco = HELPER[i_call:i_call + 400]
    assert "$x.StartsWith('remoteip=')" in bloco
    assert 'Run-Netsh ([string[]]$netshArgs)' in bloco
    # ttl NUNCA monta o netshArgs.
    assert "ttl=" not in bloco.split('$netshArgs=@($a[0..7])')[1].replace(
        "$x.StartsWith('remoteip=')", '')


def test_duas_variacoes_de_instante_de_corte_por_eventos_cycle():
    # v22m2c (decisão registrada): (a) BetweenCycles corta so apos cycle_done
    # (fora da janela; caso principal); (b) DuringCollection corta dentro
    # da coleta (ultimo evento collect_start). Gate por eventos CYCLE do
    # proprio runner, nunca por relogio solto.
    assert "[ValidateSet('BetweenCycles','DuringCollection')]" in CONTROLADOR
    assert "$x.type -eq 'CYCLE'" in CONTROLADOR
    assert "$CutTiming -eq 'BetweenCycles' -and $last.phase -ne 'cycle_done'" \
        in CONTROLADOR
    assert "$CutTiming -eq 'DuringCollection' -and $last.phase -ne 'collect_start'" \
        in CONTROLADOR
    # Runner emite as 3 fases (opt-in junto com --feed-tick-log).
    runner = Path(__file__).resolve().parent.parent / 'scripts' / (
        'aceite_1_live_demo.py')
    src = runner.read_text()
    assert "phase='window_open'" in src
    assert "phase='collect_start'" in src
    assert src.count("phase='cycle_done'") == 7
    # Evento CYCLE aditivo no MESMO arquivo do FEED_TICK.
    assert "type='CYCLE'" in src


def test_recuperacao_exige_duas_bordas_e_ciclo_seguinte():
    # v22m2c (decisão registrada): recovered so com smoke >=2 bordas (entry_s
    # distintos) + ciclo seguinte concluido POS-remocao; na variacao (b)
    # tambem o ciclo cortado concluido (descarte sem ordem).
    i_gate = CONTROLADOR.index("$x.type -eq 'FEED_RECONNECT'")
    bloco = CONTROLADOR[i_gate:CONTROLADOR.index('recovered=$true')]
    assert '$bordas.Count -lt 2' in bloco
    assert 'boundaries_observed' in bloco
    assert '$donePos.Count -eq 0){return}' in bloco
    assert 'emitted_epoch -gt [double]$script:Diag.removal_epoch' in bloco
    assert 'discarded_cycle' in bloco
    assert 'next_cycle' in bloco


def test_smoke_boundaries_flag_e_gate_dos_sete_retornos():
    # v22m2c: --smoke-boundaries N (default 1 = pinado). TODOS os 7
    # retornos do smoke gated em _v20_smoke_pronto(); o teto estica
    # N-1 grades; a saida final nunca cai no caminho de quote/ordem.
    runner = Path(__file__).resolve().parent.parent / 'scripts' / (
        'aceite_1_live_demo.py')
    src = runner.read_text()
    assert "parser.add_argument('--smoke-boundaries', type=int, default=1)" \
        in src
    # Item 1 (#500): fases do pipeline devolvem ('return', codigo)
    # ao driver, que retorna o codigo; os 7 sites seguem gated.
    assert src.count("return ('return', _v20_smoke_done())") == 7
    assert src.count('if _v20_smoke_pronto():') == 7
    assert "_smoke_timeout = min(_ate_janela + 90.0, 17.0 * 60.0)" \
        in src
    assert 'if args.smoke_boundaries > 1:' in src
    assert '(args.smoke_boundaries - 1) * DURATION_S' in src
    # O ultimo site (v20_smoke_no_order) e seguido de continue — sem
    # queda no caminho de quote.
    i = src.index("outcome='v20_smoke_no_order'")
    trecho = src[i:i + 1400]
    assert 'if _v20_smoke_pronto():' in trecho
    assert '\n' + ' ' * 24 + "return ('continue', None)\n" in trecho


def test_cleanup_espera_regras_e_tarefa_no_mesmo_deadline():
    # registro: o diag final reportava helper_task_absence=false
    # com o helper concluindo 2,7s depois. O sweep agora espera as DUAS
    # condicoes no mesmo laco/deadline (30s).
    i = CONTROLADOR.index('$sweepDeadline=(Get-Date).AddSeconds(30)')
    bloco = CONTROLADOR[i:i + 900]
    i_while = bloco.index('while((Get-Date) -lt $sweepDeadline)')
    corpo = bloco[i_while:]
    assert corpo.index("$rest=@([regex]::Matches") < corpo.index(
        "$taskOk=(Test-Path")
    assert 'if($rest.Count -eq 0 -and $taskOk){break}' in corpo
    assert 'HELPER_TASK_ABSENCE_VERIFIED' in bloco
    assert 'omni_rules_remaining=$rest.Count' in CONTROLADOR
    assert 'helper_task_absence_verified=$taskOk' in CONTROLADOR


def test_contrato_v22m_18_casos_congelado_byte_identico():
    # registro: contrato de aceite v22m (18 casos) NUNCA muda.
    import hashlib
    contrato = Path(__file__).resolve().parent / (
        'test_driver_v22m_reconnect_acceptance.py')
    sha = hashlib.sha256(contrato.read_bytes()).hexdigest()
    assert sha == ('68b439018f43b8f7a4d39d8d381150707b0ae610580a4'
                   'ec92b7769b1b097f2da')


def test_harness_vida_longa_para_duas_bordas():
    # v22m2c: 2 bordas da grade de 15min pedem deadline/supervisor
    # longos; o supervisor do harness sobe para 40min e o runner recebe
    # --smoke-boundaries 2.
    assert '[int]$DeadlineSeconds=2400' in CONTROLADOR
    assert 'MaxMinutes=40' in CONTROLADOR
    assert "'--smoke-boundaries','2'" in CONTROLADOR


def test_descarte_amarrado_ao_ciclo_cortado_e_next_distinto():
    # v22m2d (Driver 20:31): a prova de descarte da variacao (b) exige o
    # cycle_done do PROPRIO ciclo cortado (entry_s amarrado no armem do
    # corte, concluido DEPOIS do corte, outcome documentado) e o
    # next_cycle com entry_s DISTINTO — uma coleta que terminou antes da
    # queda ser percebida NAO conta como descarte.
    assert 'cut_cycle_entry_s=$last.entry_s' in CONTROLADOR
    i_gate = CONTROLADOR.index("$x.type -eq 'FEED_RECONNECT'")
    bloco = CONTROLADOR[i_gate:CONTROLADOR.index('recovered=$true')]
    assert '$_.entry_s -eq $script:Diag.cut_cycle_entry_s' in bloco
    assert '-and $null -ne $_.outcome' in bloco
    assert "$_.entry_s -ne $script:Diag.cut_cycle_entry_s" in bloco
    assert 'emitted_epoch -gt [double]$script:Diag.cut_epoch' in bloco
    # a amarracao acontece ANTES do add das regras (no armem do corte)
    i_arm = CONTROLADOR.index('cut_cycle_entry_s=$last.entry_s')
    i_add = CONTROLADOR.index("foreach($program in $programs){")
    assert i_arm < i_add


def test_helper_valida_ipv6_estrito_e_rejeita_entradas_invalidas():
    import re
    """v22m2e (registro:30): remoteip aceita IPv4 E IPv6 estritos
    (1..16 enderecos) e rejeita ranges, mascaras, any e parciais.
    O ws da Deriv conecta via IPv6 (Cloudflare 2606:4700::/32)."""
    src = HELPER
    # regex ampliada: hex + dois-pontos (IPv6) alem de IPv4
    assert src.count("$x -match '^remoteip=([0-9A-Fa-f.,:]+)$'") == 1
    # IPv4 estrito: 4 octetos, sem '0.0.0.0' (any)
    assert "$o.Count -ne 4" in src
    assert "$ip -eq '0.0.0.0'" in src
    # IPv6: exige ':' e parse real via TryParse; rejeita IPv6Any (::)
    assert "[System.Net.IPAddress]::TryParse($ip,[ref]$addr)" in src
    assert "$addr.Equals([System.Net.IPAddress]::IPv6Any)" in src
    # sem ranges ('-') nem mascaras ('/') — o regex nao admite esses chars
    # sem mascaras ('/') na classe; ranges ('1.2.3.4-5') caem no
    # TryParse (IPv6) ou no split de octetos (IPv4)
    assert '/' not in re.search(r"\^remoteip=\(\[([^\]]+)\]", src).group(1)


def test_controlador_resolve_a_e_aaaa_e_exige_outcome_de_descarte():
    """v22m2e (registro:30): resolucao A+AAAA (a Deriv conecta via
    IPv6) e o guard da (b) exige outcome de descarte (ciclo concluido
    com direcao v20_smoke_no_order NAO conta)."""
    src = CONTROLADOR
    assert "AddressFamily -eq 'InterNetwork'" in src
    assert "AddressFamily -eq 'InterNetworkV6'" in src
    assert "$_.outcome -ne 'v20_smoke_no_order'" in src

def test_smoke_estaciona_entre_ciclos_com_evento_observavel():
    # v22m2e (Driver 20:44): concluido o ciclo sem sair (bordas
    # pendentes), o smoke NAO recoleta na MESMA borda: estaciona ate a
    # proxima janela (entry_s distinto) via _entries_puladas, com a
    # espera observavel (waiting_next_edge) p/ o controlador cortar.
    from pathlib import Path
    runner = Path(__file__).resolve().parent.parent / 'scripts' / (
        'aceite_1_live_demo.py')
    src = runner.read_text()
    assert src.count("phase='waiting_next_edge'") == 5
    # cada estacionamento vem logo apos um gate _v20_smoke_pronto
    import re
    gates = list(re.finditer(
        r"if _v20_smoke_pronto\(\):\n[ \t]+return \('return', _v20_smoke_done\(\)\)\n",
        src))
    est = [m for m in gates
           if src[m.end():m.end() + 900].lstrip().startswith(
               '# v22m2e')]
    assert len(est) == 5
    for m in est:
        trecho = src[m.end():m.end() + 900]
        assert '_entries_puladas.add(entry_s)' in trecho
        assert 'next_entry_s=entry_s + DURATION_S' in trecho
    # e o controlador aceita a espera como janela de corte da (a)
    assert "$last.phase -ne 'waiting_next_edge'" in CONTROLADOR
    assert "$last.phase -ne 'cycle_done'" in CONTROLADOR
