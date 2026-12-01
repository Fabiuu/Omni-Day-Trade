# Ensaio forex sintético offline

Estado: entrada manual finita, NÃO aplicação operacional, ciclo runtime15+15,
Windows validado, conexão Deriv ou permissão de compra. Os900s são timestamps
simulados, sem esperar30minutos ou consultar relógio. Não produz lucro observado.

Na raiz deste checkout, com o Python de desenvolvimento existente:

    python scripts/forex_offline_rehearsal.py --root /caminho/absoluto/pai-existente/novo-ensaio

O root é uma pasta NOVA descartável. Use a grafia absoluta canônica nativa da
plataforma, sem ponto, ponto-ponto, separadores repetidos, symlinks ou separador
final. O pai deve existir. Um root existente, mesmo vazio ou parcial de falha,
é recusado. Não há --force, --resume, abreviação--ro, input ou conta. Exatamente
um --root e seu valor são aceitos. --help não cria arquivos.

O script não importa application/core, executor, DemoExecutionHarness,
DerivClient, sender ou runtimelegado. Não usa rede, credenciais, fontes externas,
processos filhos, loops periódicos, startup ou modelos. Não lê bancos, memória
ou backups existentes. Imports normais leem fontes/dependências do checkout;
checagens de destino leem apenas metadata dos componentes do path. Não instala
nada nem tenta rodar no PC pessoal por conta própria.

## O que acontece

1. Cria exclusivamente o leaf novo com modo0700(POSIX), sem chmod nos pais.
2. Roda o cenário fixo forex/frxEURUSD/duração900, policy11/quorumoriginal9,
   initialanalysis900s comcompletion, uma intenção/aceitação hipotética.
3. Ensaios independentes P2 usam receipts frescos:899999999us bloqueado e
   900000000us aceito somente comofixture. TTL continua30000000us.
4. Caminho positivo P2provisional -> terminalC1won -> correçãofixturelost ->
   inventário observado -> reconcilehashatual -> FINALP2fresh com EMA literal
   '0.973000000000'. Uma intenção e duas aplicações econômicas, não ordens.
5. Inicializa rehearsal-v2.sqlite, appendreal, retryidêntico comheadoriginal,
   recoverHISTORY_ONLY. ROchecks verificam commits/attempt/contract/decision/
   checkpoint/markerref1, integridade e bytes inalterados pela leitura. Recover
   recomputa o histórico pela API atual, mas não reidrata estado operacional.
6. Cria rehearsal-summary.json exclusivamente com modo0600(POSIX), relê e
   confere tipos e valores exatos antes de imprimir o mesmo resumo JSON.

Sucesso sai0 e escreve sóJSONfechado emstdout; stderrvazio. Argumento/root
recusado sai2 e sóREHEARSAL_INPUT_REJECTED. Falha apósrootnovo sai3 e só
REHEARSAL_FAILED. Sem path/argv/traceback/warnings na mensagem. Conteúdo parcial
fica preservado e bloqueia a próxima execução. Nunca há limpeza/prune/reuso.

Artefatos observados em Linux: rehearsal-v2.sqlite e rehearsal-summary.json.
SQLite pode produzir auxiliares próprios durante operações; não apagamos para
mascarar evidência. O resumo não tem paths/segredos/URLs/commitgitfictício. Peso é
string exata, flagsboolsfalse, contagensint. Global live_ready/windows_validated/
execution_allowed/purchase_gate/calibrated semprefalse; admission_blockedtrue.
Não fornece relatório passável como autorização a outra API.

## Limites das provas

Testes executam subprocess realnormal e-O, socketsbloqueados antes dosimports,
inspeção dos módulos carregados, reusorecusadosem mutação, pathsinválidos e
symlinks, erros comsentinel, falhas deappend/recover/summarysemcleanup e import
inerte. Timeout do teste é60s, não uma promessa de execução em qualquer PC.
AST é evidência, não sandbox; callbacks e imports transitivos não são garantia
universal de ausência de I/O em qualquer código alterado depois.

Não é proteção contra substituição concorrente de paths, mounts ou todos os
reparsepoints/ACLsWindows. Não é prova de fsync/powerloss/durabilidade, rollback
global, exposição global entre contas/processos ou sourceTTL. Archivev2 é
incompatível comcálculoantigo; não migrar/copiar um archiveantigo para o root.
Não publicar/sincronizar artefatos do ensaio automaticamente. Dadosde memória/
histórico/backups não são apagados por este script.

Readiness continuaBLOCKED. Live/providercoverage, NO_BUYreal, Windows,
privatepanelwiring, runtime15+15, pacote/instalador e os outros gates continuam
abertos. Um futuro smoke no alvo precisa de escopo/autorização próprios. Nenhum
build/install/deploy/conta/gasto/ordem está liberado por este ensaio.
