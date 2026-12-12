# ROTEIRO — Export da taxa observada (item 2) no RECEPCAO01 — prova pendente do Quadro

Ordem do dono (04:37 12/12): export SOMENTE com agregados, sem loginid
nem contract_id; comando exato; paths dentro da pasta Omni única;
limpeza dos temporários no fim; leitura sem mutar o banco. Revisão do
responsável pelo PC incorporada (04:37) + verificação da rota de cópia
(04:55).

Escopo: SOMENTE LEITURA. A decisão de aceite é 100% do Fabin — este
export só produz o relatório de agregados.

## Ferramenta

- `analysis/medicao.py` deste commit (stdlib puro, standalone;
  sha256 2c43aea17f06fc0c6bb6583f14c2925bb16df23579986ebb78449568623fb8ae
  nesta revisão — conferir com certutil ANTES de rodar; se mudar de
  commit, atualizar este campo no mesmo commit).
- Saída: `relatorio.json` + `relatorio.md` com SÓ agregados (resumo +
  4 cortes: por_par, por_hora, por_direcao, por_agente; hora em UTC).
  Blindado por teste: `tests/test_item2_medicao_export.py` FALHA se o
  relatorio contiver contract_id, loginid ou estrutura não-agregada.

## Fonte do dado: snapshot do PRÓPRIO motor (rota única autorizada)

PROVADO em teste (tests/test_item2_medicao_export.py + verificação da
API de backup, 04:56): qualquer leitura do journal original em modo WAL
toca sidecar — com o motor vivo ALTERA o `-shm`, e mesmo a API
`Connection.backup` ALTERA o `-shm` da origem viva e RECRIA
`-wal`/`-shm` numa origem fechada em WAL. **Não existe leitura/cópia do
omni.db original sem mutação.** Por isso:

1. A fonte é o snapshot que o PRÓPRIO MOTOR produz ao fechar a sessão
   do ensaio: `<work-root do ensaio>\backups\omni-*.db` com par
   `.manifest.json` (export_database_report, keep=7, integrity_check
   verificado pelo próprio mecanismo). Ler esse arquivo (cópia por
   leitura simples) NÃO muta nada do ensaio.
2. O snapshot reflete o journal ATÉ o fechamento daquela sessão —
   registrar no reporte o nome do snapshot e o timestamp do manifesto
   (o recorte temporal é esse, nunca "o banco vivo").
3. **Condições de parada (PARAR e reportar, sem improviso):**
   - não existe snapshot do ensaio avaliado em `backups\` (sessão não
     fechada pelo fluxo normal, pasta ausente, retenção já podou);
   - par manifesto ausente ou integrity do snapshot em dúvida;
   - qualquer tentação de ler/copiar o `omni.db` original, vivo ou
     fechado — PROIBIDO (mutação provada). Sem ordem expressa do Fabin
     cobrindo outra rota, o export NÃO acontece.

## Pré-passo — amarração do journal ao ensaio (obrigatória)

O `--db` NUNCA é presumido da base instalada
(`Documents\OmniDayTrade\work\data\omni.db` é placeholder da instalação,
NÃO do ensaio). Resolver na hora e registrar no reporte:
1. O work-root do ensaio avaliado (pasta única), o snapshot escolhido
   (nome + manifesto) e o vínculo snapshot↔ensaio.
2. O spawn log DO PRÓPRIO ENSAIO com `prova_sem_ordens=virtual`
   (isolamento DEMO daquele ensaio; log de outro ensaio NÃO vale).

## Passos (tudo dentro de C:\Users\Usuario\OmniDayTrade-testes)

Regras do PC sempre: pasta única; NADA na Área de Trabalho; olha a tela
antes de digitar; teclado virtual do CRD (Enter por clique); loginid e
token NUNCA em texto, print ou log; NADA se apaga sem ordem expressa.

```
cd C:\Users\Usuario\OmniDayTrade-testes
mkdir item2
rem 1) copiar item2-medicao-v2.py para .\item2\ e conferir:
certutil -hashfile .\item2\item2-medicao-v2.py SHA256
rem    ^ tem de dar 2c43aea1...fb8ae; diferente = PARAR e reportar

rem 2) copiar o snapshot do ensaio (leitura simples de arquivo; o
rem    original do snapshot NAO e alterado):
copy "<work-root do ensaio>\backups\<snapshot-do-ensaio>.db" .\item2\omni-snapshot.db

rem 3) export sobre a CÓPIA do snapshot (nunca sobre o journal vivo):
.\runtime-win\python\python.exe -X utf8 .\item2\item2-medicao-v2.py --db ".\item2\omni-snapshot.db" --saida ".\item2\saida"
```

- Resultado esperado: exit 0 e a linha
  `medicao: N operacoes (W wins, win_rate ..., ev ...)`.
- Se exit 1 (erro de banco): PARAR e reportar a mensagem exata.
- Runtime portátil deste PC: `runtime-win\python\python.exe` (revisão
  do responsável pelo PC; o caminho omnidayt-e7a5bdf3\python.exe NÃO
  existe neste layout). Nunca instalar Python nem pacotes.

## Entrega ao Fabin (texto, só agregados)

Colar o `relatorio.md` inteiro no reporte + caminho dos arquivos +
amarração do pré-passo (ensaio, work-root, snapshot + manifesto, spawn
log). Nada de loginid nem contract_id — o relatório já é só agregados,
e o teste blinda.

## Limpeza

Apagar SOMENTE `.\item2\omni-snapshot.db` (a cópia) e sidecars dela, se
a leitura os criar. O snapshot original em `backups\` NUNCA é tocado
nem apagado (evidência do ensaio). O relatório (`.\item2\saida\`) e o
script ficam como evidência. Nada mais se apaga.
