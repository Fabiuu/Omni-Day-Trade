# v8 candidato offline v3 - 16/11/2026 12:08 BRT

NAO instalado, NAO commitado, NAO enviado ao GitHub. Substitui apenas a proposta local v2 para nova revisao Dev A. v1 e v2 continuam arquivadas.
Baseline: task/coletor-a2 ba290b5. Corpo DerivClient legado preservado como prefixo byte-exato (21227 bytes).

## Tres achados corrigidos

1. Transporte explicito: proxy=None,open_timeout=15,close_timeout=2,ping_interval=None,ping_timeout=None,compression=None,max_size=65536,max_queue=4. Sem proxy automatico e sem pings periodicos do cliente. Mensagens de controle/protocolo recebidas continuam a cargo da biblioteca; nao e promessa de zero trafego de controle. Timeout de close nao substitui confirmacao de estado CLOSED no lifecycle. Essas escolhas nao autorizam teste externo nem operacao continua.
2. Tick valido exige req_id inteiro nao-bool igual ao request, echo_req exato, subscription.id string nao-vazia e estavel naquela geracao, symbol R_100, epoch inteiro nao-bool positivo, quote numerica finita positiva, pip_size numerico finito nao-negativo. Validacao ocorre ANTES das filas herdadas e do SQLite. Uma falha termina o reader, sinaliza EOF/erro aos consumidores e nao vira Tick valido. Recusa frame nao-texto ou maior65536bytes. Sem mudanca na validacao do cliente legado.
3. Budget publico no namespace public_options_R_100_v1, separado de tick_recorder legado. Nao migra, reseta nem interpreta historico legado como budget publico. Ausente=0. String decimal canonica ASCII nao-negativa e exigida; invalida/negativa/esgotada recusa ANTES do transporte. Maximo3 tentativas persistidas no escopo de UM writer protegido pela trava correspondente do entrypoint, nao3 a cada reinicio. A sequencia preflight+load+set NAO e CAS/lock atomico unico: com dois recorders/processos que usem locks diferentes nao ha garantia global3. Uso operacional somente pelo entrypoint com sua trava; chamadas diretas nesta revisao sao apenas de teste. A tentativa e reservada no SQLite ANTES da factory/conexao; cancel/crash nao a devolve. Sem reset automatico de falha/bloqueio.403/429/520 trava instancia e last_error persistido impede abrir novo recorder/processo. Transitora: ate3 tentativas com pausas5s/10s DENTRO da mesma execucao. Nao ha garantia temporal minima entre reinicios; o estado nao persiste um not-before. Nao alegar protecao temporal cross-processo/reinicio. Um cancel/erro antes do socket ainda pode consumir budget, deliberadamente fail-closed. Launcher mantem seu lock entre processos; este codigo nao substitui esse lock por um novo coordenador distribuido.

## Correcao adicional v3

Qualquer envelope com error nao-nulo e recusado ANTES de fila/SQLite, mesmo update apos primeiro tick/ACK. Canario proprio primeiro falhou contra v2, depois passou; o negativo original error_frame do Dev A fica intacto e agora morre com StopAsyncIteration, sem entregar o tick101. Nenhum payload/mensagem externa de erro e copiado para logs: codigo fixo PublicApiError/error_envelope.

## Testes

CPython3.13.17 E CPython3.15.0 em Linux, websockets17.4, pydantic-settings2.16.3. Nao testado em Windows3.15/tray nesta rodada.

33 testes novos passam:
```
python -m unittest -v test_public_candidate test_public_integration test_public_extra test_public_validation_budget test_public_loopback
```
31 usam modulos reais e fake somente no transporte.2 usam cliente+servidor websockets reais em127.0.0.1, redirecionando apenas a URL de conexao. Nenhuma rede Deriv externa. Incluem primeiro tick como ACK real,1conexao/1subscribe, SQLite, tipos invalidos, envelope/subscription, env+.env, reserva de budget antes do socket/cancel/restart, estado2/3/invalido, legado isolado, cleanup/concurrencia/EOF.

Regressao COMPLETA dos4 modulos relevantes fornecidos, nao suite global do repositorio:
```
python -m pytest -q --asyncio-mode=auto tests/test_deriv_client_lifecycle.py tests/test_deriv_client_eof.py tests/test_45_reconexao.py tests/test_01_coletor.py
```
Nos dois runtimes Linux,80 passam,1 falha preexistente: test_tick_recorder_usa_reconexao usa mock sem keyword log, que ja existia no baseline. Mesmo erro reproduzido no ba290b5 em3.13.17 e3.15.0. Testes existentes e conftest intactos. Resultado anexado, nenhuma exclusao de teste para vender verde.

Negativos originais Dev A intactos no pacote:
- negative_tick_devA_original.py: exit1/StopAsyncIteration, nao entrega o Tick invalido.
- error_frame_negative_devA_original.py: exit1/StopAsyncIteration depois do primeiro tick valido, nao entrega o update com error.
- budget_negative_devA_original.py: exit1 por TypeError do connector antigo sem kwargs. NAO e prova do budget corrigido. Os testes novos semeiam a chave publica real e verificam zero chamadas quando3/invalido, uma quando2 e zero na repeticao, alem da reserva antes de connect. Chave legado3 sozinha nao significa budget publico esgotado, deliberadamente sem migracao.

## Nao comprovado / proximos gates

- Revisao independente Dev A e seus negativos sobre estes bytes.
- Suite global do repositorio e ensaio Windows3.15/tray completo ainda nao rodados.
- Operacao continua externa deste candidato nao testada nem autorizada so pela preferencia de stream.
- R_100 e sintetico; nao e substituto silencioso de forex/frxEURUSD. Nada de conta/ordem/REAL.
- Worktree Cloud Shell ainda contem a proposta original rejeitada; este patch corrigido nao foi aplicado la nem instalado. Aplicacao/deployment/push seguem gate do Main/Dev A e evidencia de autoridade do usuario.
