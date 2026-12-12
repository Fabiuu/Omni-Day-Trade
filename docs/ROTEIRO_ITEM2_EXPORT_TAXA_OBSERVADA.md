# Item 2: export da taxa observada em DEMO

O ensaio offline usa dados sintéticos. Não é uma medição de acerto nem um aceite do PC. A taxa observada só será apurada no próximo ensaio DEMO autorizado, sem interferir na decisão de aceite do Fábio.

## Escolher a origem

- Use somente um par verificado do ensaio avaliado: backup já publicado pelo motor ou o par gerado offline pela rota abaixo. Para o backup publicado pelo motor, procure `backups/backup_<timestamp>.db.gz` e o par `<arquivo>.manifest.json`. Confirme o vínculo pelo work-root, horário de fechamento, timestamp do manifesto e registro DEMO do próprio ensaio. Nunca presuma que o banco instalado, o último backup disponível ou o snapshot de outro ensaio são a origem certa.
- Não abra nem copie o `omni.db` original, vivo ou fechado. Em modo WAL, mesmo uma conexão `mode=ro` ou um backup SQLite pode tocar os sidecars da origem. Não tente remover ou reconstruir sidecars.
- Trabalhe dentro da pasta única Omni autorizada, nunca na Área de Trabalho. Use o runtime portátil já instalado (`.\runtime-win\python\python.exe -X utf8`). Nada é apagado sem autorização expressa.

## Verificar e copiar

1. Confirme que backup e manifesto existem. O manifesto deve ser de formato `db`, versão `1`, identificar o mesmo arquivo e registrar `verified=sqlite_integrity_ok+sha256`. Confirme os tamanhos (`bytes` e `raw_bytes`) e a identificação do ensaio. Pare se faltar qualquer membro do par, se forem de um ensaio diferente ou se o tamanho bruto for inválido (vazio ou acima de 2 GiB, o limite de verificação do próprio backup).
2. Calcule o SHA-256 do `.db.gz` original, com `certutil -hashfile "<backup>.db.gz" SHA256` ou `hashlib.file_digest` em leitura binária. Compare com `sha256` do manifesto do par. Se divergir, pare com **SHA256 do manifesto diverge do snapshot**, sem abrir SQLite e sem publicar relatório.
3. Em diretório novo da pasta Omni, copie o `.db.gz` e confirme o mesmo SHA-256 na cópia comprimida. Expanda somente a cópia para `snapshot-copia.db`, sem sobrescrever e sem aceitar mais ou menos bytes que `raw_bytes`. Não restaure o snapshot em um diretório ativo. Anote o SHA-256 da cópia SQLite.
4. Abra só `snapshot-copia.db` com `sqlite3.connect(uri, uri=True)`, usando URI `file:` com `?mode=ro`, e confirme `PRAGMA integrity_check = ok`. O exportador existente, `analysis/medicao.py`, também usa `mode=ro`. Confirme, no resultado em memória de `gerar_relatorio`, que há operações liquidadas antes de chamar a CLI: o exportador legado formata amostra vazia como zero; **não rode a CLI nesse caso**. Registre **taxa pendente** se não houver operações liquidadas. Não confunda ausência de dados com zero acertos.

## Exportar e registrar a prova

Com a cópia validada e não vazia, use o exportador `analysis/medicao.py` da revisão comprovada. Exemplo a partir da pasta Omni única, ajustando apenas os caminhos da cópia e do destino:

```text
.\runtime-win\python\python.exe -X utf8 .\analysis\medicao.py --db ".\item2\snapshot-copia.db" --saida ".\item2\saida"
```

Confira que a saída contém somente resumo e quatro recortes: par, hora UTC, direção e agente. Agentes podem somar mais que o total quando o mesmo sinal teve vários aprovadores. Não publique loginid, contract_id, dados individuais ou os arquivos de banco. Se o medidor usar a chave `origens.real`, ela significa caminho de ordem no ledger, não comprova o tipo de conta; a prova DEMO continua sendo o registro do ensaio.

Antes de entregar, recalcule SHA-256 do backup original e da cópia SQLite e compare cada qual com seu valor de antes do export. Mtime não substitui SHA-256. Se algum mudou, pare e não entregue. Grave um `manifesto-export.json` separado (sem alterar o manifesto do motor): hash do snapshot original, hash da cópia SQLite, total de operações e contagens de cada recorte. Registre separadamente o vínculo entre ensaio e backup publicado. Entregue apenas o relatório agregado e o manifesto de export; não divulgue a cópia ou o backup. Retenha ou limpe temporários apenas de acordo com a autorização dada para aquele ensaio.

`tests/test_item2_medicao_export.py` testa o protocolo com backup e manifesto sintéticos, verifica as duas conexões somente leitura, compara os SHA-256 da origem antes/depois e valida as contagens. Também verifica que a falta de um membro do par, hash divergente e snapshot sem operações bloqueiam a publicação da taxa.


## Gerador opcional, offline, a partir de cópia já destacada

A longa permanece como está. Checkpoint, resumo de execução e sucesso do empacotador não comprovam aquisição, fechamento, completude ou isolamento DEMO da origem. Sem uma entrega autorizada de cópia destacada e vinculada ao mesmo ensaio, o item 2 fica pendente. Não obtenha a cópia por este roteiro, não renomeie o journal original para tentar fazê-lo passar e não use um banco com sidecars ou vinculado ao ambiente ativo.

Quando houver uma entrega aprovada, registre separadamente o vínculo com o ensaio, a prova DEMO, o fechamento e o SHA-256 da cópia antes de colocá-la numa pasta de staging exclusiva de entrada como `entrada-destacada.sqlite`. Não use hardlink, symlink ou junction. Em uma árvore verificada que contenha o gerador, invoque com o runtime portátil em pasta única e com destino novo dentro da pasta autorizada:

```text
.\runtime-win\python\python.exe -X utf8 -m scripts.item2_snapshot_offline --staging .\item2\entrada --saida .\item2\par-gerado --sha256-copia <SHA256-DA-ENTREGA-APROVADA> --horario-ensaio <FECHAMENTO-ISO8601-COM-FUSO>
```

A verificação de integridade abre apenas um temporário privado SQLite com `mode=ro&immutable=1`. A cópia entregue é somente lida. Identidade, tamanho, mtime e SHA-256 são conferidos antes e depois; o gzip é verificado por expansão. O manifesto registra `sha256_origem` (SQLite bruto), `sha256` (gzip) e `ensaio_utc` (fechamento confirmado, normalizado para UTC; não é o horário de geração). Não registre loginid nem contract_id. Antes do export pela rota offline, confirme também que o SHA-256 do SQLite expandido corresponde a `sha256_origem` e que o horário corresponde à entrega autorizada. O manifesto é publicado por último. Não consuma arquivo único, par divergente ou qualquer saída após falha/estado incerto. Não repita por cima, apague ou recupere artefatos por conta própria. O manifesto do par descreve integridade, não substitui o vínculo operacional com o ensaio. Depois de validar o par e a proveniência, execute o export descrito acima. Não divulgue o backup nem a cópia SQLite.

Para checar `sha256_par`, recalcule `sha256_par(meta)` do módulo gerador a partir do manifesto JSON carregado e compare com o campo gravado. Esse SHA-256 é do JSON canônico colocado em UTF-8 (chaves ordenadas, sem espaços, ASCII escapado), excluído o próprio campo `sha256_par`. O JSON inclui `sha256` do gzip: é preciso conferir os dois hashes. Isso vincula o manifesto lógico e o gzip sem tentar hashear um campo que conteria o próprio hash. Não é assinatura nem prova do ensaio.

## Automacao pos-ensaio no PowerShell

O script `scripts/item2_pos_ensaio.ps1` nao inicia nem para motor, nao usa
credenciais, nao abre o journal original em SQLite e nao publica no Quadro.
Use somente depois da longa autorizada, com a arvore de ferramentas revisada
e o runtime portatil dentro da pasta unica. O checkout no Actions usa somente
fixture sintetica; sucesso no Actions nao prova fechamento ou taxa no PC.

O operador prepara `item2-fechamento.json` no `work-root` **exclusivo do
ensaio**, depois de conferir localmente o fechamento gracioso de todos os
escritores, zero pendencias, a conta virtual DEMO da propria longa e a
independencia da instalacao. Ausencia de sidecars sozinha nao comprova isso.
Nao crie o registro se houver duvida. Campos, sem IDs ou credenciais:

- `schema` (1), `exit_code` (0), `filhos_ativos`, `outros_escritores` e
  `intents_pendentes` (todos 0), `demonstrado_demo` (true).
- `build` (commit de 40 hex), `pacote_sha256` (64 hex), `db_rel` (caminho
  relativo do `omni.db` realmente usado pelo launcher dentro do work-root),
  `journal_sha256` (SHA-256 binario de 64 hex desse journal ja fechado).
- `fechamento_epoch` (segundos UTC do fechamento real), `ultima_linha`
  (linha final `decisao=concluida partes=A,B resumo_sha256=... encerramento=ok`
  do orquestrador). Preserve `checkpoint-A.json`, `checkpoint-B.json` e
  `resumo-longa.json` no mesmo work-root. Nao substitua esses arquivos por
  copias de outro ensaio. O script verifica formato e coerencia, mas nao
  atesta a origem nem o isolamento em lugar do operador.

Em Windows PowerShell, com `$pastaOmni`, `$workRel`, `$repoRel` e
`$fechamentoComFuso` previamente conferidos (caminhos relativos ao root,
exceto a propria pasta; horario ISO 8601 real, com segundos e fuso):

```powershell
& (Join-Path $pastaOmni "$repoRel\scripts\item2_pos_ensaio.ps1") `
  -PastaOmni $pastaOmni -Ensaio $workRel `
  -PythonRel 'runtime-win\python\python.exe' -RepoRel $repoRel `
  -Fechamento $fechamentoComFuso
```

O diretorio `item2` nao deve existir no inicio. O script nao sobrescreve
uma tentativa anterior. Se nao for seguro criar o diretorio, apenas informa
`item 2 pendente`; se ja criou seu diretorio exclusivo, registra cada etapa
em `item2/evidencia/gates.json` (UTC, resultado e hashes disponiveis).
Use as evidencias apenas se a ultima etapa for `export` com `ok=true` e o
processo sair com 0. Revise em texto os agregados e os manifestos antes de
anexar ao Quadro. Nao publique a copia, o gzip, o banco, o atestado do
operador ou logs brutos. A limpeza de arquivos de staging fica com o operador
apos a revisao e somente onde houver autorizacao expressa; o script nao
remove artefatos de uma tentativa, nem toca a base instalada ou sidecars.
