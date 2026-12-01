# Desenho: pareamento presencial da ponte PC-nuvem (frente F, v1 - RASCUNHO para contrato do Dev A)

Data: 2026-11-13. Autor: cacador em sombra (agente). Status: RASCUNHO submetido ao Dev A para contrato. Recorte autorizado pelo Main 17:22: design + codigo puro + canarios, OFFLINE, branch task, SEM rede/deploy/host, sem tocar main. Rotacao de chave fica DEPOIS (recorte separado), salvo outra ordem do Dev A.

## Contexto e base (o que ja existe, verificado no codigo da candidata 9329c5b)

- CommandGate (engine/bridge/contract.py): chave HMAC de >= 32 bytes (MIN_KEY_BYTES=32), owner, device, journal sqlite com nonce UNICO, replay devolve resultado anterior, "executed" so com ACK local, fail-closed.
- StopLatch: PARAR TUDO persiste em db FIXO (F6: fixed_gate_db_path), rearm so local.
- wiring.build_pc_side: monta latch+gate+executor protegido; orquestrador liga quando settings.pc_bridge_key (hex) presente; sem transporte = fail-closed.
- F-relay-spec.md: tabela devices(id, owner, hmac_key_ref, paired_at, revoked_at) no relay FUTURO; chave HMAC fora das linhas lidas pelo painel; "ativar 2FA antes do pareamento"; Ed25519 fora (nao stdlib, decisao separada do dono).
- F-bridge-polling.md lista "pareamento presencial" e "rotacao de chave" como pendencias. NENHUM dos dois existe no codigo (grep confirma).

## Problema

A chave HMAC compartilhada PC<->relay precisa NASCER em algum lugar e chegar aos dois lados SEM canal confiavel previo. A cerimonia e PRESENCIAL: o operador (dono) esta fisicamente no PC e transporta o material pessoalmente (olho/digitacao) para o lado relay quando o relay existir. Neste recorte: SOMENTE o lado PC, puro. Relay/rede NAO entram.

## Proposta (modulo novo engine/bridge/pairing.py - PURO: sem rede, sem processo, sem dependencia nova, stdlib only)

1. generate_device_key() -> bytes: os.urandom(32). Funcao separada = seam de teste declarada. A chave NUNCA vai a log/journal/stdout alem da tela da cerimonia.
2. key_fingerprint(key) -> str: SHA-256 da chave, exibido em base32 Crockford SEM caracteres ambiguos (sem 0/O/1/I/L), em grupos de 4 (ex.: "XXXX-XXXX-XXXX-XXXX"). E o que o operador CONFERE igual nos dois lados. O fingerprint NUNCA contem nem revela a chave.
3. Envelope de pareamento (JSON canonico, mesma funcao _canon do contrato): {"v", "owner", "device", "key_hex", "created_ms", "fingerprint"}. Exibido UMA vez na tela da cerimonia, com aviso explicito; NUNCA persistido com a chave; apagavel da tela.
4. PairingStore (sqlite local, arquivo fixo ao lado do banco, padrao do gate): tabela pairing(device PK, owner, key_fingerprint, created_ms, revoked_ms, ceremony_id). PROPOSTA: NAO persistir a chave - so fingerprint + metadados. A chave vai para o .env do PC (PC_BRIDGE_KEY, operador cola uma vez), alinhado com "credencial de dispositivo fica local" e com a config atual. Persistir a chave no sqlite mudaria o modelo de segredo: NAO fazer sem decisao do Dev A.
5. Regras duras:
   - iniciar duas vezes o MESMO device sem revogar = RECUSA (nunca sobrescreve credencial);
   - revogar exige confirmacao digitada do nome do device; revogado e terminal: reuso exige cerimonia NOVA (chave nova);
   - wiring.build_pc_side consulta o store e RECUSA iniciar com device revogado ou nao pareado (fail-closed);
   - relogio so para created_ms/revoked_ms registrados; nenhuma decisao de seguranca depende de relogio.
6. CLI da cerimonia (python -m engine.bridge.pairing): subcomandos iniciar / conferir / revogar; saida ASCII curta; --db-path obrigatorio e fixo (padrao do F6: nunca ":memory:"); SEM opcao que imprima a chave fora da cerimonia.

## Cerimonia (passos do operador, quando o relay existir)

1. No PC: iniciar -> gera chave, mostra envelope UMA vez + fingerprint.
2. Operador copia key_hex para o .env do PC (PC_BRIDGE_KEY) e transporta owner/device/key_hex pessoalmente ao relay (digitacao unica no painel futuro).
3. Operador confere o fingerprint IGUAL nos dois lados; divergencia = aborta e revoga.
4. Revogar a qualquer momento: revogar + confirmacao; efeito imediato no PC (gate nao sobe) e, quando houver relay, revogacao la (recorte do relay).

## Canarios (tests/test_bridge_pairing.py)

- Duas geracoes produzem chaves DIFERENTES de 32 bytes.
- Fingerprint: formato Crockford agrupado, deterministico para a mesma chave, NAO contem a chave nem hex dela; chaves diferentes = fingerprints diferentes.
- Envelope canonico deterministico (mesma entrada = mesmo texto; ordem de chaves estavel).
- Store: iniciar persiste fingerprint+metadados SEM a chave (varredura do arquivo sqlite nao encontra key_hex); reiniciar sem revogar = RECUSA; revogar persiste e SOBREVIVE a reabrir o db; revogar device inexistente = RECUSA.
- Fail-closed: wiring recusa device revogado e device nao pareado (canario via build_pc_side com store injetado - seam declarada).
- Vazamento: journal/log da cerimonia NAO contem key_hex nem a chave (varredura dos artefatos escritos).
- Confirmacao de revogacao errada (nome divergente) = NAO revoga.

## NAO entra (declarado)

- Relay, rede, transporte, deploy, contas externas (gates separados).
- Rotacao de chave (recorte seguinte, apos este).
- Ed25519/assinatura de chave publica (nao stdlib; decisao separada do dono, ja registrada em F-relay-spec).
- QR code (dependencia nova), passkey/WebAuthn (fica no relay).
- Mudanca no CommandGate/PollClient/Orchestrator alem do ponto de recusa fail-closed no wiring.

## Perguntas ao Dev A (contrato)

1. Persistir SOMENTE fingerprint (proposta) ou a chave no sqlite local? (Proposta: so fingerprint; chave so no .env.)
2. Revogacao terminal exigindo cerimonia nova completa (proposta: sim)?
3. CLI python -m como interface da cerimonia no PC (proposta: sim)?
4. Base32 Crockford para o fingerprint (sem ambiguos) ou outro alfabeto?
