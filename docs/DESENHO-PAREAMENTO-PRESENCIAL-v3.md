# Desenho: pareamento presencial da ponte PC-nuvem (frente F, v3 - resolve 1-5 do Dev A 17:27)

Data: 2026-11-13. Autor: cacador em sombra (agente). Status: RASCUNHO v3 submetido ao Dev A. Base: v2 + revisao Dev A 17:27 (rascunho puro offline LIBERADO; contrato BLOQUEADO ate 1-5). OFFLINE; sem rede/relay/deploy/host; sem tocar main. ACEITE DESTA FASE: contrato de ARMAZENAMENTO/RESERVA/REVOGACAO/VALIDACAO offline - NAO de pareamento funcional. Wiring FECHADO para TODOS os estados.

## 1. Vinculo com owner + ceremony_id explicitos (resolve ponto 1 e 2)

Duas funcoes SEPARADAS, sem atalho que habilite wiring:

- verificar_habilitacao(store, device, owner, ceremony_id, key) -> SEMPRE PairingError nesta fase, INCLUSIVE com chave/owner/cerimonia correspondentes em RESERVA ou PENDENTE. E o unico ponto que o wiring (futuro, fora desta fase) chamaria; hoje nao existe caminho algum para habilitar.
- conferir_vinculo(store, device, owner, ceremony_id, key) -> relatorio {"corresponde": bool, "divergencias": [lista de campos divergentes]} ou PairingError so de ENTRADA malformada (chave nao-bytes/tamanho errado, nomes invalidos). O retorno NAO significa pronto/pareado/habilitado (nome e docstring dizem isso). Compara AO REGISTRO: device existe, owner igual, ceremony_id igual, fingerprint da chave igual, e reporta o estado atual. Funcao de diagnostico/teste, nao de gate.

## 2. Nenhum estado habilita (resolve ponto 2)

Sem estados habilitadores: RESERVA, PENDENTE e REVOGADO sao todos FECHADOS para wiring. A emissao NAO existe na API do store nesta fase: linhas PENDENTE so nascem por SEAM DE TESTE declarada (fixture que insere via SQL direto no banco de teste, em raiz temporaria declarada). NENHUMA flag de producao cria PENDENTE, emite segredo ou ativa nada; a CLI nao tem subcomando de emissao/ativacao.

## 3. Revogar: tabela explicita (resolve ponto 3)

| situacao | confirmacao | resultado |
| existente NAO revogado (RESERVA ou PENDENTE) | correta | REVOGADO persistido (transacao unica; tombstone terminal) |
| ja revogado | correta | idempotente: devolve o registro atual, NENHUMA alteracao |
| inexistente | correta | resultado explicito {"state": "INEXISTENTE"}, NENHUM registro criado |
| qualquer | errada | PairingError, NENHUMA alteracao |

Recomecar apos revogar exige device NOVO (reuso proibido nesta fase, tombstone eterno - ja fixado no v2).

## 4. Criacao do banco: explicita, offline, sem sobrescrever (resolve ponto 4)

- criar_db_pareamento(database_path) -> Path: cria o banco SOMENTE no caminho canonico derivado do database_path AUTORITATIVO do chamador (fixed_pairing_db_path), com O_EXCL: existente = RECUSA, NUNCA sobrescreve. E a unica forma de criar.
- PairingStore(database_path): a abertura NORMAL nunca cria; ausente/corrompido = RECUSA. O store NAO recebe --db-path proprio: deriva o caminho canonico do database_path (nada de validar um valor contra ele mesmo).
- Testes usam raiz temporaria declarada (tmp_path) com database_path de teste.

## 5. Retirados desta fase (resolve ponto 5)

- "expirar manualmente": RETIRADO (nao existe transicao nem coluna de expiracao).
- conferido_local_ms: RETIRADO (conferir nao persiste nada; leitura pura sem efeito).

## Precisao (resolve as correcoes finais)

- Dois formatos DISTINTOS e nomeados: digest interno = hex SHA-256 completo, 64 chars minusculos SEM hifens (e o que vai ao envelope e ao banco); formato exibido = o MESMO digest em 8 grupos de 8 com hifens (so tela, so leitura humana; funcao separada formatar_fingerprint).
- validar_envelope: tamanho maximo de entrada ANTES do parse (4096 bytes; maior = RECUSA) e chaves JSON DUPLICADAS rejeitadas (parse com object_pairs_hook que detecta duplicata); depois o schema estrito ja fixado no v2 (campos exatos, tipos estritos, alg/key_bytes fixos, fingerprint recomputado, versao exata).
- RETIRADA a promessa de emissao "atomica na mesma transacao": a emissao FUTURA e uma maquina de estados com recuperacao (reservar, emitir, confirmar, recuperar por revogar+recomecar com device novo), NAO uma garantia sqlite. Nesta fase so existem RESERVA -> REVOGADO e PENDENTE -> REVOGADO.

## Estados e transicoes desta fase (completo, sem outros)

- iniciar(owner, device, created_ms) -> RESERVA (sem segredo, sem fingerprint); device existente em qualquer estado = RECUSA (reuso proibido; duas cerimonias concorrentes: exatamente UMA vence - BEGIN IMMEDIATE + PK).
- revogar(device, confirmacao, revoked_ms) -> tabela do ponto 3.
- conferir(device) -> leitura pura.
- conferir_vinculo / verificar_habilitacao -> ponto 1.
- criar_db_pareamento -> ponto 4.
- PENDENTE: somente via seam de teste (fixture SQL), para provar que NADA nesta fase o habilita.

## Canarios desta fase (todos offline, raiz temporaria declarada)

- Vetor fixo de fingerprint (digest conhecido 64hex; formato exibido 8x8 com hifens) e vetor de canonicalizacao do envelope (byte a byte).
- Envelope: >4096 bytes = RECUSA antes do parse; chave duplicada = RECUSA; campo a mais/a menos, tipo errado, bool no lugar de int, versao/alg/key_bytes divergentes, fingerprint que nao bate = RECUSA.
- iniciar: persiste RESERVA sem segredo (varredura bytes brutos + representacoes no arquivo, WAL e SHM); device existente = RECUSA em qualquer estado; duas conexoes concorrentes: exatamente UMA vence; falha injetada no commit = sem linha parcial e proxima abertura nao permite.
- revogar: as 4 linhas da tabela do ponto 3, cada uma com estado persistido conferido apos REABRIR o banco.
- conferir_vinculo: correspondencia total = {"corresponde": True}; cada divergencia (owner, ceremony_id, chave, device inexistente) reportada por nome; entrada malformada = PairingError; retorno NAO promove estado (registro inalterado).
- verificar_habilitacao: RECUSA em TODOS os estados (RESERVA, PENDENTE via seam, REVOGADO), inclusive com todos os valores correspondentes.
- Criacao: criar_db_pareamento cria uma vez; segunda chamada = RECUSA (sem sobrescrever); abertura normal com banco ausente = RECUSA sem criar; banco corrompido = RECUSA; caminho derivado SOMENTE do database_path.
- CLI: nao existe subcomando de emissao/ativacao (varredura da ajuda e do codigo); --db-path nao existe como opcao.

## NAO entra (inalterado do v2)

Chave real gerada/exibida/provisionada (desenho de provisionamento separado); relay/rede/transporte/deploy; rotacao; Ed25519; QR; passkey; wiring (fechado para todos os estados nesta fase); mudanca no gate/poller/orquestrador.
