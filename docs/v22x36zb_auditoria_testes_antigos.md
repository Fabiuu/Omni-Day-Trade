# v22x36zb - auditoria pos-v4 dos testes antigos (ordem DONO de 25/11)

Escopo: os testes antigos atualizados sob as regras novas da DEMO
(sem pausa por streak, sem limite diario, boot desliga o REAL), entre
d21ad7e9 e 9267f5af. Criterio: cada assert novo reflete exatamente a
regra aprovada; nenhuma checagem lateral afrouxada alem do que a ordem
cobre; protecoes do REAL intactas. Metodo: leitura dos diffs dos 5
commits + codigo de producao correspondente + probe isolado para o
achado. Os 8 arquivos rodaram verdes (135 passed) no SHA 9267f5af.
Este documento NAO entra no pacote v4 nem em producao sem o DONO ver
o relatorio (ordem 01:57). O v4 do dry segue pinado em f30d9141.

Veredito geral: 18 testes antigos tocados; 17 fieis as regras; 1
vacuoso, corrigido em 9267f5af.

## Regra 1 - DEMO sem pausa automatica por streak
(decisão registrada)

1. tests/test_forex_atomic_reserve.py::test_pause_reopen_blocks_no_new_intent
   -> renomeado test_pause_reopen_does_not_block_new_intent.
   Antes: 5 perdas + pytest.raises('paused') por conexao reaberta.
   Agora: a reserva passa (1 intent). FIEL.
2. tests/test_forex_demo_dispatch_ledger.py::test_unknown_denial_never_transitions_to_dispatchable
   Modo 'pause' saiu do parametrize de negacao; caso coberto pelo NOVO
   test_pause_pre_gravada_nao_nega_o_unknown (pausa legada gravada NAO
   nega intent->unknown). FIEL.
3. tests/test_forex_settlement.py::test_five_losses_three_pairs_and_gain_does_not_clear_pause
   -> test_five_losses_three_pairs_no_pause_ever_armed: streak=5 com
   pause_until_ms=0; o ganho reseta a streak e a pausa segue 0. FIEL.
4. tests/test_forex_streak.py::test_three_pairs_aggregated_streak_and_pause
   pause_until_ms==0; read_streak reporta paused False em qualquer
   instante. FIEL.
5. tests/test_forex_streak.py::test_gain_during_pause_keeps_deadline
   -> test_gain_resets_streak_without_pause. FIEL.
6. tests/test_forex_streak.py::test_new_loss_post_expiry_new_cycle
   -> test_losses_keep_counting_without_pause: streak 6, pausa 0. FIEL.
7. tests/test_forex_streak.py::test_close_reopen_db_persists_pause
   -> test_close_reopen_db_persists_streak: o que persiste e a streak;
   pausa 0 apos reabrir o banco. FIEL.
8. tests/test_forex_streak.py::test_post_expiry_continues_counting_and_missing_state
   -> test_continues_counting_and_missing_state: streak acumula 6..10,
   pausa 0; missing_streak_state e clock_before_settlement seguem
   exigidos. FIEL (checagens laterais intactas).

## Regra 2 - DEMO sem limite diario de US$10
(decisão registrada)

9. tests/test_forex_atomic_reserve.py::test_net_boundary_is_not_double_reserved_and_is_persisted
   -> test_net_boundary_sem_bloqueio_de_exposure_na_demo: a 2a reserva
   passa (3 intents), tudo persistido. FIEL.
10. tests/test_forex_atomic_reserve.py::test_net_limit_rolls_back_and_keeps_seed
    -> test_net_limit_latched_registrado_mas_nao_bloqueia: a reserva
    passa, o loss_latched fica REGISTRADO (read_control reporta) e a
    seed segue intacta. FIEL.
11. tests/test_forex_atomic_reserve.py::test_latch_denial_commit_reopen_then_gain_and_utc
    -> test_latch_registrado_reopen_gain_e_utc_sem_bloqueio: latch
    registrado, nunca bloqueia (conexao reaberta, apos ganho, dia
    seguinte). FIEL.
12. tests/test_forex_demo_dispatch_ledger.py::test_unknown_denial_never_transitions_to_dispatchable
    Modo 'loss' saiu do parametrize; NOVO
    test_loss_latched_nao_nega_o_unknown cobre o caso. FIEL.
    (+ arquivo NOVO tests/test_demo_sem_pausa_limite_diario.py: teste
    da regra, nao e teste antigo)

## Regra 3 - boot desliga o REAL
(v22x36o 445726e2; corpo do stop-server ganha real_desativado;
DONO confirmado com o DONO, revogando o byte-identico
das 22:00; commit 5ff66709)

13. tests/test_forex_demo_stop_server.py::test_live_ack_roundtrip
    Corpo esperado dict(ACK, real_desativado=True); status 200 e
    Cache-Control no-store intactos. FIEL. O assert REFORCA a protecao
    do REAL (o shutdown desliga o REAL).
14. tests/test_forex_demo_stop_server.py::test_live_bridge_failure_is_503
    503 + dict(ERR, real_desativado=True); fail-closed intacto. FIEL.

## Varredura 22:08 - achados tardios

15. tests/test_forex_demo_reservation.py::test_guards_rollback_or_deny_no_dispatch
    (74437d03) 'pause' e 'daily_loss' sairam do parametrize de negacao
    (ficam kill, kill_during_quote, source_expired, tokei_during_quote,
    decision_mutation, atomic_mutation, stopped_quote); NOVO
    test_guards_pausa_automatica_nao_negam_dispatch_na_demo afirma a
    regra nos 2 modos (reserva passa, nenhum buy, latch registrado).
    FIEL.
16. tests/test_forex_persistent_reservation.py::test_preparation_restart_uses_persistent_risk_not_caller_window
    (e922317b) 'loss' saiu do denial; NOVO
    test_restart_com_perda_diaria_registra_latch_sem_negar_na_demo
    (restart nao esconde a perda, latch registrado, reserva passa).
    FIEL.
17. tests/test_forex_persistent_session.py::test_new_restart_does_not_hide_earlier_daily_loss
    (e922317b) -> test_new_restart_registra_perda_diaria_sem_bloquear_na_demo.
    FIEL.

## Achado da auditoria (o 1 vacuoso) - corrigido em 9267f5af

18. tests/test_forex_persistent_reservation.py::test_preparation_restart_uses_persistent_risk_not_caller_window
    guard 'pause': tinha ficado no parametrize de negacao. Probe
    isolado mostrou ValueError 'active_pair': desde o v22x36q a pausa
    por streak NUNCA bloqueia (engine/risk/manager.py, reserva le o
    estado so para integridade, fail-closed em corrupcao), e o caso so
    passava porque o intent do 1o boot seguia ocupando o par. Ou seja:
    o teste diria "pausa nega" sem a pausa negar - vacuoso.
    Correcao (9267f5af): 'pause' saiu do parametrize (ficam kill,
    missing, changed_key) + NOVO
    test_restart_com_pausa_pre_gravada_nao_nega_na_demo: pausa legada
    NAO nega a reserva apos restart; o estado da streak segue gravado
    (5, pause_until_ms futuro); nenhum buy sai. 8/8 no arquivo,
    135/135 nos 8 arquivos.

## Protecoes REAL (verificado)

- Todos os asserts tocados sao do escopo DEMO. O limite diario no
  REAL fica com o real_guard (comentario em engine/risk/manager.py,
  ordem 20:48). Nada do REAL foi afrouxado.
- 'kill' segue negando em TODOS os testes de guard.
- Os itens 13/14 reforcam o desligamento do REAL no boot.
- Sentinelas sagradas (STOP/STOP_dono/HALT_SISTEMA) intocadas.
- Guards reais respeitados (nunca contornados): one_active_intent_per_scope,
  day_rewind, late_cross_day_settlement, persistent_risk_context_conflict.

## Proximos passos (ordem 02:00)

- Dry do v4 (f30d9141) no PC ate o dispatch das 02:15; criterio: zero
  Stop/reconnect; volta ao 98908c5 as 02:30 se limpo.
- Aprovado o dry: merge (NAO cherry-pick/rebase; sem reescrever
  historico, sem force push) dos commits de testes, incluindo 9267f5af,
  sobre o SHA aprovado; suite oficial completa no SHA final; so entao
  proposta do proximo pacote.

## v22x36i: testes que dependiam do bug do snapshot (decisão registrada)

- Bug: snapshot_reserved_demo_intent nao recebia forex_symbols, entao todo
  par nao-major (frx25) morria em decision_binding_changed no snapshot.
- Dois testes de tests/test_v22x37c_fallback_calendario.py passavam POR
  CAUSA do bug (a fila inteira terminava em no_signal_documented com zero
  ordens): test_high_na_moeda_do_par_bloqueia e
  test_sem_janela_tem_pacing_e_log_1x_por_borda.
- Com o fix, so as assercoes finais mudaram (autorizado pelo DONO):
  o EURUSD segue bloqueado pelo Tokei (tokei_blocked, mantido) e o
  frxAUDCAD despacha porque o High EUR nao e moeda dele; no teste de
  pacing, o fallback sem janela nunca despacha o frxEURUSD (o pacing 1x
  por borda segue provado). Nenhum gate foi afrouxado.

## v22x37g: test_token_probe_wiring_e_arquivo (decisão registrada)

- Falha pre-existente (igual em 74648fde e dd9a8341): o teste recortava o
  fonte de 'def _grava_token_probe' ate 'def _start_pump' e exigia que
  '_time_message' nao aparecesse. Entre os dois marcadores entrou depois o
  keepalive read-only (_readonly_keepalive), que usa session._time_message
  de proposito (hora do servidor, sem auth). Codigo correto, recorte velho.
- Ajuste autorizado pelo DONO, sem tirar a protecao: o recorte da sonda de
  token agora termina em 'async def _readonly_keepalive', e continua
  provando balance autenticada e ausencia de _time_message na sonda. Nova
  assercao explicita: o keepalive usa session._time_message() e NAO usa
  balance nem authorize (roda sem auth). Nenhuma outra assercao mudou.

## a3f93e8c: test_v21_ciclo::test_excecao_inesperada_de_agente_aborta_coleta_fail_closed (DONO BRT)

- Falha desde a3f93e8c (24/11 22:14 EST), passava em 98908c5. Nao tem
  relacao com P2, janela_deriv nem cooldown 429.
- Mudanca de contrato: excecao de UM agente vira abstencao registrada
  (reason_code agent_error, voto nao conta), a coleta nao propaga mais.
- Autorizado pelo DONO: so a assercao final do teste mudou (agora
  espera agent_errors com a classe e reason_code agent_error).
- Garantias (decisão registrada): (1) correcadecisão registrada: DEMO = alerta + quorum
  forcado/FALLBACK_FORCADO (E-8) com todos os gates, como antes; so no
  REAL (conta nao DEMO verificada) a maioria abstida por excecao
  bloqueia a ordem (_bloqueia_maioria_abstida);
  (2) log por agente com excecao (classe), fase e pilha
  funcao:arquivo:linha, sem str(exc) nem linha de codigo.
- Testes novos: tests/test_v22x37h_abstencao_contrato.py (6).

## aeb4d6b6: test_v22x4_supervisor_kill_scope::test_kills_conferem_registro_no_arquivo_do_exec (DONO BRT)

- Falha desde aeb4d6b6 (registro, ordem sem force kill),
  passava em 98908c5. Nao e ambiente: o teste le o texto do ps1.
- Mudanca de contrato: os 2 sites "kill conferido" foram removidos; o
  supervisor nao mata mais, so sinaliza STOP e registra INCIDENTE.
- Autorizado pelo DONO: so as asserts dos 2 sites mudaram. Novas:
  nenhum Stop-Process/Kill no ps1; sinal STOP no work do exec;
  sobreviventes = INCIDENTE sem kill; PID reutilizado nunca expande.
  O sinal e a sentinela STOP do exec (nao existe ENCERRAR_RUNNER no ps1).
