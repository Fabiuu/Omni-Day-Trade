# Continuidade do desenvolvimento e migracao de ambiente

Plano do dono em 07/11: se o produto ainda nao estiver concluido na segunda,
migrar o ambiente de desenvolvimento Codex para outra nuvem gratuita. Isto NAO e
migracao da hospedagem do produto, instalacao no PC do host ou mudanca para
Oracle automaticamente. Sem cartao, upgrade pago ou contorno de quotas.

## Estimativa, nao saldo faturado

Fonte ao vivo: Codespace criado06/11/2026 09:22:36-03, maquina basicLinux32gb
(2cores/8GB). Em07/11 15:35:13-03 passaram30h12min37s. Se ativo sem pausa desde
criacao, esse ambiente teria consumido~30h13 das60h equivalentes em2cores,
restando~29h47 e chegando a domingo08/11 21:22:36-03. Pausas estendem esse
horizonte; uso de outros Codespaces/uso anterior da conta pode encurta-lo.
Uptime do boot atual nao mede tempo acumulado faturado. BillingAPI exige escopo
user ausente e navegador esta deslogado; saldo oficial NAO foi verificado.
Nao prometer domingo inteiro/segunda com base em tempo decorrido.

GitHubFree inclui120core-hours e15GB-month por conta/ciclo, nao por Codespace.
Uso e tempo ativo, nao numero de workers nem ocupacao CPU. Armazenamento tem
quota separada. Fonte atual:
https://docs.github.com/en/billing/concepts/product-billing/github-codespaces

## Checkpoint antes de mudar ou esgotar

1. Integrar somente trabalho revisado com testes verdes. Commit/push de fontes,
   docs e manifests sem segredos; preservar trabalho nao integrado em branch ou
   arquivo privado claramente marcado, nao apagar worktree por estar antigo.
2. Verificar remoto e SHA de cada branch/commit; registrar ultimo resultado de
   testes e todos os gates ainda abertos (capturaPC/Windows/modelos reais).
3. Pacote portatil FCC/Codex e chaves ja esta no Drive PRIVADO, pasta
   CodexConfiguracao. Nunca adicionar os instaladores sensiveis ao repositorio.
   Base Python preparada paraSSH/Linux exigePython3.11+,Git,Node/npm; Windows
   tem wrapper separado. Revalidar package/patch/catalog e versoes no destino.
4. Antes de escolher nova nuvem, validar acessoSSH/CLI, capacidade para repo/testes,
   limites reais gratuitos e termos. Nenhum cartao/modelo pago. Nao migrar chaves
   para fonte publica nem copiar credenciais de login nativoChatGPT.
5. No destino autorizado: restaurar repo privado e deps fixadas, configurar
   segredos por arquivo privado/ambiente, repetir testes offline e smokeFCC
   limitado sem cota nativa. Confirmar que auth e catalogo nao expuseram chaves.
6. So depois da validacao do destino encerrar ambiente anterior. Nao apagar
   Codespace, snapshots ou backups antes de conferir recuperacao do trabalho.

Destino ainda nao selecionado. Nenhuma conta/nuvem criada nesta etapa.
