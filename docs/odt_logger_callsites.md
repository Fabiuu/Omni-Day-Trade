# odt_logger — lista de callsites (gate de logs, parte b, v6 (rodada tabela))

Tabela `_CAUSAS` embutida em `odt_logger.py` (v6, sha256 0ebb18c9...; v5 era b6fb702d...) e sua
derivação. Regra: nenhum callsite passa `str(excecao)`, payload, header ou
variável de ambiente; o detalhe é sempre um código curto da allowlist da
causa. Detalhe fora da allowlist é omitido pelo logger (contrato 3d) e a
linha sobrevive só com a causa — os pontos "sem detalhe" abaixo são usados
conscientemente onde a tabela não tem código honesto (lacunas declaradas,
candidatas a ampliação em nova rodada do gate).

## Causas derivadas dos fontes do bridge (árvore enginesrc)

| causa | detalhes allowlisted | origem (arquivo → ponto) |
|---|---|---|
| `comando_rejeitado` | `invalid_envelope`, `version`, `invalid_field`, `invalid_params`, `params_limit`, `command_out_of_scope`, `forbidden_content`, `stop_takes_no_params`, `validity`, `bad_signature`, `id_mismatch`, `wrong_owner`, `wrong_device`, `future`, `expired`, `version_mismatch` | `engine/bridge/contract.py` → `CommandGate._reject` (funil: cobre `_validate` e o `handle`) |
| `comando_incerto` | `no_local_ack`, `status_not_sanitized`, `callback_error` | `contract.py` → `CommandGate._execute` (resultados `uncertain`) |
| `lote_invalido` | `seq_invalida`, `acima_limite_eventos`, `acima_limite_bytes`, `conteudo_proibido` | `contract.py` → `build_batch` (cada `raise ValueError`; loga antes de propagar) |
| `lote_rejeitado_relay` | `invalid_envelope`, `forbidden_content`, `bad_signature`, `out_of_sequence` | `contract.py` → `verify_batch` (cada `{"ok": False}`) |
| `latch_persistencia` | `leitura_restore`, `gravacao` | `contract.py` → `StopLatch.bind` (leitura/restore falhou → parado, fail-closed), `StopLatch._persist` (gravação falhou) e `StopLatch.rearm_local` (UPDATE do journal falhou → retorna False) |
| `envelope_rejeitado` | `invalid_envelope`, `command_out_of_scope`, `payload_limit`, `invalid_field`, `future_envelope`, `expired`, `id_mismatch`, `bad_signature`, `replay_store_full` | `engine/bridge/pc_cloud_bridge.py` → `BridgeReceiver._reject` (funil: cobre `_check` e o `receive` com `replay_store_full`) |
| `fila_local` | `raiz_invalida`, `symlink_recusado`, `fila_cheia`, `acima_limite_bytes`, `linha_corrompida`, `linha_invalida`, `falha_escrita`, `falha_ack` | `pc_cloud_bridge.py` → `_check_project_root` (raiz inexistente = `raiz_invalida`; symlink em componente = `symlink_recusado`), `_open_nofollow` (ELOOP = `symlink_recusado`; EISDIR e fstat não-regular = `raiz_invalida`), `LocalQueue.__init__`/`ack` (symlink), `LocalQueue._read_all` (UTF-8 inválido ou JSON quebrado = `linha_corrompida`; linha não-objeto = `linha_invalida`; arquivo/linhas acima do limite = `acima_limite_bytes`/`fila_cheia`), `LocalQueue.enqueue` (`fila_cheia`, `acima_limite_bytes`, `falha_escrita`), `LocalQueue.ack` (`falha_ack`), `LocalQueue._locked` (OSError no open/flock/unlock do lock → rótulo da operação: `falha_escrita` em enqueue, `falha_ack` em ack, **sem detalhe** em pending/leitura) |
| `heartbeat` | `clock_invalido`, `stale`, `desconectado` | `pc_cloud_bridge.py` → `HeartbeatMonitor.beat`/`state` (`clock_invalido` nos raises; `stale`/`desconectado` **só em transição de estado** — poll repetido do mesmo estado não reloga, para não violar o bound de disco; `beat()` válido reseta o marcador: episódio novo loga de novo) |
| `envelope_saida` | `comando_fora_escopo`, `ttl_invalido`, `payload_invalido`, `chave_fraca` | `pc_cloud_bridge.py` → `make_envelope` (cada `raise`, incluindo `_check_key`/`_check_ttl`/`_payload_bytes` chamados por ele; clock inválido loga **sem detalhe** — a tabela não tem código para esse ponto) |

Observações de cobertura:
- `duplicate` (BridgeReceiver) NÃO é falha: caminho idempotente esperado,
  não gera linha. Decisão registrada aqui para o gate.
- Os motivos `uncertain` do CommandGate já são persistidos no journal; a
  linha de log é o espelho local exigido pelo diagnóstico 06:50.
- Linhas **sem detalhe** (lacunas declaradas, herdadas da v5): OSError de
  leitura/abertura em `_read_all` e em `_locked` na operação de leitura
  (`pending`), e clock inválido em `make_envelope`. Candidatas a ampliação
  em nova rodada; não ampliei por conta própria (contrato 3b).
- Erros de CONSTRUÇÃO (`CREATE TABLE` no `__init__` do `CommandGate` e do
  `_ReplayStore`) não logam: propagam sincronamente a quem instancia —
  não são falha de runtime. Delimitação declarada.

## Causas de runtime compartilhadas (loop do coletor + journal do bridge)

| causa | detalhes allowlisted | origem |
|---|---|---|
| `coletor_runtime` | `hmac_ausente`, `ws_queda`, `reconexao_backoff`, `disco_erro`, `sqlite_erro`, `config_invalida`, **`autorizacao_recusada`, `reconexao_esgotada` (v6)** | Diagnóstico 06:50 (loop principal do coletor — **PENDENTE de conferência quando o código do loop for revisto**; o loop não está na árvore enginesrc disponível offline). **Desde o R20 também cobre o journal SQLite do bridge**: `contract.py` → `CommandGate._previous`, `CommandGate.handle` (INSERT) e `CommandGate._save` logam `sqlite_erro` e propagam a exceção (comportamento fail-closed inalterado). |

Quando o loop do coletor for revisto, cada ponto de falha esperada dele deve
apontar para um detalhe existente ou pedir ampliação da tabela em nova
rodada do gate. A tabela só muda por revisão (contrato 3b: sem API de
registro em runtime).

## Adicao v6 (14/11, leitura do Dev A 16:18 via Main; tabela+testes+mapa, sem callsite ativo nesta arvore)

| detalhe novo | callsite previsto (R23, ainda sem chamada ativa) |
|---|---|
| `autorizacao_recusada` | `engine/deriv/reconexao.py` `run_with_reconnect`: caminho fatal `_is_fatal_error` (DerivError `RealAccountForbidden`/`AuthorizationError`) — recusa de seguranca do broker, NAO `ws_queda`. |
| `reconexao_esgotada` | `engine/deriv/reconexao.py` `run_with_reconnect`: caminho `should_retry` False por `max_attempts` (give_up) — NAO `reconexao_backoff` (nao ha backoff apos a ultima tentativa). |

Decisoes registradas para o gate:
- Cancelamento local (`asyncio.CancelledError`, `close()` local) NAO gera
  linha: desligamento normal, nao e falha (Dev A 16:18).
- `hmac_ausente`: SEM callsite no loop do coletor (HMAC e do bridge);
  permanece na tabela sem uso ate o diagnostico indicar o ponto. Lacuna
  declarada, nao removida por conta propria.
- `str(exc)` no journal SQLite (`tick_recorder.py`, `reconexao.py`) e
  EXCLUSAO EXPLICITA deste gate: pode conter texto de provedor;
  sanitizacao sera revisada em rodada propria. Nao afirmar "zero segredo
  do sistema" enquanto ela existir.
- Cobertura terminal do loop so sera declarada CONCLUIDA no R23, com os
  callsites acima ativos e testados.
