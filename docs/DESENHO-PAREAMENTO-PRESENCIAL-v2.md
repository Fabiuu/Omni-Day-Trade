# Desenho: pareamento presencial da ponte PC-nuvem (frente F, v2 - fecha A-E do contrato Dev A 17:24)

Data: 2026-11-13. Autor: cacador em sombra (agente). Status: RASCUNHO v2 submetido ao Dev A. Base: v1 + contrato Dev A 17:24 (rascunho puro/testes LIBERADO; BLOQUEADO como contrato fechado ate A-E). OFFLINE; sem rede/relay/deploy/host; sem tocar main. Wiring SOMENTE apos este v2 aprovado.

## Respostas do Dev A 17:24 (fixadas)

1. Sqlite guarda SOMENTE fingerprint+metadados. O provisionamento do segredo PRECISA de desenho proprio: stdout/.env NAO e seguro por ser presencial; sem chave em chat/log/artefato/revisor; saida secreta isolada e autorizada NO FUTURO; NENHUMA chave real e gerada agora. Consequencia: neste recorte generate_device_key existe APENAS como seam de teste; a cerimonia real de emissao fica DESABILITADA ate o desenho de provisionamento (recorte separado).
2. Revogacao terminal por credencial/ceremony_id. Repareamento exige chave e ceremony_id NOVOS e preserva o tombstone antigo. Linha unica device PK sobrescrita APAGA a terminalidade => DECISAO: reuso do MESMO device PROIBIDO nesta fase (device revogado fica tombstoned para sempre; um PC novo usa device NOVO). Revisitar no recorte de rotacao.
3. CLI python -m offline (NAO autoriza executar no PC). --db-path livre PROIBIDO: o store aceita SOMENTE o caminho canonico do wiring/latch (fixed_pairing_db_path ao lado do banco principal, mesma regra F6); sem fallback, sem banco novo silencioso; ausencia/corrupcao/erro = RECUSA.
4. Alfabeto: Crockford inconsistente (31 simbolos) DESCARTADO. FIXADO: fingerprint = hex SHA-256 COMPLETO (64 chars) em 8 grupos de 8, com vetores fixos de teste. Digest completo, sem tamanho implicito.

## Modelo de estado (fecha B e D)

Tabela pairing(device TEXT PRIMARY KEY, owner TEXT NOT NULL, fingerprint TEXT NOT NULL, state TEXT NOT NULL, ceremony_id TEXT NOT NULL, created_ms INTEGER NOT NULL, revoked_ms INTEGER). Sem chave em NENHUM campo.

Estados (transicoes em TRANSACAO UNICA, BEGIN IMMEDIATE):
- RESERVA: cerimonia aberta, segredo ainda NAO emitido. Crash aqui: revogar (idempotente) e recomecar; nada a reexibir porque nada foi emitido.
- PENDENTE: metadados+fingerprint registrados apos emissao FUTURA. PENDENTE NUNCA habilita o gate (B). Sem relay, este recorte NAO produz "pareado ponta a ponta": a confirmacao local (fingerprint digitado confere com o store) e LIMITADA a registrar conferido_local_ms e NAO promove estado nem imprime segredo. O wiring permanece FECHADO para PENDENTE.
- REVOGADO: terminal (tombstone). revogar e IDEMPOTENTE: revogar device inexistente, em qualquer estado, ou ja revogado devolve o estado atual sem erro e sem efeito (registro de tentativa fora do escopo deste recorte). Confirmacao digitada = o nome do device (evita erro de operador; NAO autentica pessoa nem protege contra quem edita banco/.env - declarado).
Concorrencia (D): duas cerimonias concorrentes NAO vencem ambas - BEGIN IMMEDIATE serializa; a segunda ve UNIQUE/state e RECUSA. Erro sqlite em QUALQUER ponto = RECUSA (excecao tipada PairingError), nunca cai em permitir.
Emissao (D): como a emissao real esta DESABILITADA neste recorte (resposta 1), o fluxo implementado e so RESERVA -> (revogar|expirar manualmente). A transicao RESERVA -> PENDENTE so existe atras da seam de emissao, desligada por padrao (flag de teste), e o crash entre registrar e exibir NAO existe porque nao ha exibicao neste recorte. Quando o provisionamento for desenhado, a regra sera: registrar PENDENTE na MESMA transacao da emissao; crash antes de exibir = revogar e recomecar, SEM reexibir.

## Vinculacao ao segredo configurado (fecha A)

O store vincula owner+device+ceremony_id+fingerprint da chave EFETIVAMENTE configurada. Na montagem (futuro wiring, so apos v2 aprovado): le-se a chave configurada; AUSENTE, malformada (nao-hex), tamanho errado (!=32 bytes) ou fingerprint DIVERGENTE do registro ativo = RECUSA ANTES de montar o executor. A funcao pura deste recorte: verificar_configuracao(store, device, key_bytes) -> None ou PairingError; valida formato/tamanho da chave e a igualdade do fingerprint. Ela NAO le env nem arquivo: a chave chega por parametro (seam).

## Revogacao: promessa LIMITADA (fecha C)

A recusa no build_pc_side prova SOMENTE que NOVOS starts nao sobem com credencial revogada. Instancia VIVA continua com a chave em memoria ate encerrar: DECLARADO, sem promessa de derrubada imediata. Verificacao de geracao antes de CADA efeito (com concorrencia) fica para recorte futuro e NAO e prometida aqui.

## Envelope: schema estrito (fecha E)

Fingerprint confirma IGUALDADE do segredo, NAO identidade nem autoridade (declarado na tela da cerimonia futura). JSON canonico NAO e autenticacao. validar_envelope(texto) -> dict ou PairingError, com schema ESTRITO: v == "omnidayt.bridge.pairing.v2" exato; campos exatos {v, owner, device, key_hex, created_ms, fingerprint, alg, key_bytes, ceremony_id} (nenhum a mais, nenhum a menos); tipos estritos (str/int; sem bool, float, null, lista, dict aninhado); owner/device com tamanho 1..64 e alfabeto restrito [a-z0-9._-]; key_hex exatamente 64 hex; alg == "HMAC-SHA256" e key_bytes == 32 (fixos); created_ms int >= 0 com teto declarado (<= 2^53); ceremony_id 64 hex; fingerprint 64 hex igual ao SHA-256 da chave (recomputado na validacao).

## Caminho canonico (fecha 3)

fixed_pairing_db_path(database_path) -> Path: SEMPRE "bridge_pairing.db" ao lado do banco principal (mesma regra F6 do gate). O store RECUSA qualquer outro caminho passado a PairingStore (comparacao por caminho absoluto normalizado); ausencia do arquivo na abertura NAO cria banco novo silencioso: o wiring falha fechado e a cerimonia (futura) e quem cria, explicitamente. Arquivo corrompido: erro sqlite = RECUSA.

## Canarios (fecha lista do Dev A 17:24)

- Vetores FIXOS de fingerprint (chave bytes(range(32)) -> hex SHA-256 conhecido, grupos de 8) e de canonicalizacao (envelope conhecido byte a byte).
- verificar_configuracao: chave ausente (None), nao-bytes, hex malformado, tamanho errado (31/33), fingerprint divergente, owner errado, device errado = RECUSA; correto = None.
- PENDENTE nunca habilita (verificar_configuracao com state=PENDENTE = RECUSA nesta fase - nenhum estado habilita sem o desenho de provisionamento e o relay).
- Revogado NAO habilita apos reopen nem com envelope antigo (state e tombstone persistem).
- Repareamento do mesmo device = RECUSA mesmo apos revogar (reuso proibido nesta fase; tombstone intacto).
- Concorrencia: duas conexoes sqlite abrem RESERVA do mesmo device; exatamente UMA vence; a outra recebe PairingError.
- Crash/falha de commit: falha injetada no meio da transacao deixa o arquivo no estado anterior (sem linha parcial) e a proxima abertura RECUSA ou ve o tombstone, nunca permite.
- db ausente/corrompido/caminho divergente do canonico = RECUSA (sem criar banco novo).
- Vazamento: procurar a chave em bytes brutos E representacoes (hex, repr, base64) em stdout/stderr/excecoes, arquivo sqlite, WAL e SHM - NAO so key_hex. (Neste recorte nenhuma chave real e gerada fora dos testes; o canario usa chave de teste e varre tudo.)
- Envelope estrito: campo a mais/a menos, tipo errado, bool no lugar de int, versao divergente, alg divergente, key_bytes != 32, fingerprint que nao bate com a chave = RECUSA.

## Declaracoes (limites deste recorte)

- NENHUMA chave real e gerada, exibida ou provisionada agora; saida secreta isolada e autorizada = recorte futuro.
- Confirmacao digitada evita erro de operador; NAO autentica pessoa; NAO protege contra quem edita banco ou .env; NAO promete apagar segredo ja exibido.
- Sem relay, NAO existe "pareado ponta a ponta": o estado util deste recorte e RESERVA/PENDENTE/REVOGADO com wiring FECHADO.
- NAO entra: relay/rede/transporte/deploy, rotacao, Ed25519, QR, passkey, provisionamento do segredo (desenho separado), mudanca no gate/poller/orquestrador alem do ponto de recusa no wiring (este, so apos v2 aprovado).
