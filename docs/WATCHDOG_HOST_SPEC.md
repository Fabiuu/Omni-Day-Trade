# Watchdog do host: especificacao (Pacote 5, nada vai para a host sem ordem)

decisão registrada. E script/tarefa do Driver, nao do robo.

## Criterio
A saude medida e a do host, nao a do peer. O no do lado do assistente pode
sumir sozinho, entao o estado dele nunca decide reset.
Entradas: SO JSON (`VPN status --json` e `VPN netcheck --format=json`),
nunca texto. Os nomes de campo abaixo sao HIPOTESE ate o Driver mandar a
estrutura real sanitizada.
- self online: `VPN status --json`, Self.Online (HIPOTESE de campo: confirmar na saida real).
- coordenacao ok: `VPN status --json`, BackendState Running e sem aviso de
  servidor de coordenacao inalcancavel em Health (HIPOTESE: confirmar a redacao real).
- DERP alcancavel: `VPN netcheck` (HIPOTESE: netcheck JSON com DERPLatency nao vazio, ou campo equivalente).
- host ok = os tres verdadeiros. Algum falso = falha. Comando que falha ou saida
  ilegivel = desconhecido (nao prova falha).

## Acao
- falha por 10 min seguidos (lacuna > 12 min reinicia a janela): `down`/`up`, uma vez por 30 min.
- 2 resets sem recuperar: ALERTA, sem novo reset.
- desconhecido: nunca reseta; ALERTA apos 20 min.
- Recuperou (ok): zera contadores.
- Peer (online, last seen): registrado por rodada SO como log; nunca gatilho.

## Destino do alerta (decisão registrada)
Nao ha notificacao nova. ALERTA vira a fonte `watchdog_VPN` no /saude com
estado FALHA; o assistente le isso na proxima checagem do /saude.
Mecanismo (PROPOSTA, nao implementado), lido do codigo:
- /saude le o JSON do watchdog por `ODT_NETWORK_WATCHDOG_JSON` e o avalia em
  `engine/data/saude_fontes.py` (`avalia_acesso_host`, `painel_saude`, texto
  de alerta 'acesso_host FALHA (...)'; engine/api/painel_readonly.py:93).
- Esse leitor aceita SO schema 1 com via direct|derp; schema 2 e via
  'unreachable' viram FALHA 'formato_invalido' (teste
  tests/test_saude_acesso_host.py:38 afirma isso). O watchdog instalado
  (6e744ae6) escreve schema 2. Logo, com ele, a fonte apareceria como FALHA
  mesmo com a host boa. A VERIFICAR contra a arvore que o Driver usa.
- Proposta: o novo watchdog escreve um arquivo proprio (schema 3: ts, host
  ok|falha|desconhecido, acao, alerta, peer_online/peer_last_seen so como log) e
  uma funcao nova `avalia_watchdog_VPN` entra em `painel_saude` como fonte
  `watchdog_VPN`: FALHA se alerta, host=falha ou ts > 15 min; OK senao.
  Peer nunca entra no estado. Arquivo de teste novo; nada do leitor atual muda.

## Implementacao de referencia
`scripts/ops/criterio_watchdog_host.py` (funcao pura) e
`tests/test_criterio_watchdog_host.py`. O Driver porta a regra para o
PowerShell instalado (o atual usa ping ao peer: `watchdog-final-installed-...ps1`,
sha256 6e744ae6..., que NAO segue este criterio). Windows e saidas reais do VPN
so o Driver prova.
