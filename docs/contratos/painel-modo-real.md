# Contrato: painel × motor — modo REAL (avisos visuais)

Parte VISUAL do desenho C+A do REAL (aprovado). Só tela: a faixa
"REAL ATIVO", a pílula "reiniciou" e o estado visual do toggle
DEMO | REAL. Nada aqui liga rota nem muda modo — a ativação do REAL
(um clique, sem confirmação) entra na fatia do REAL. Esta é a
proposta que a fatia do REAL vai implementar do lado do motor; o
conteúdo abaixo é o mesmo da seção "Pontos de integração" da
descrição do PR.

## 1. Campo `reinicio` (status)

| Campo | Tipo | Obrigatório | Significado |
|---|---|---|---|
| `reinicio` | objeto ou ausente/null | não | Último reinício do motor (crash/HALT/reboot do PC). |
| `reinicio.em_epoch` | number (segundos, > 0) | sim, se o objeto existe | Instante do reinício, em epoch (segundos). É a chave de dispensa do aviso: fechar o aviso vale só até chegar um `em_epoch` diferente. |
| `reinicio.modo` | `'DEMO'` \| `'REAL'` | sim, se o objeto existe | Modo em que o motor voltou após o reinício. `REAL` mostra "reiniciou em REAL" com destaque mais forte; `DEMO` mostra "reiniciou em DEMO". |
| `reinicio.motivo` | string curta (≤ 120 caracteres) | não | Motivo do reinício, se conhecido (ex.: `crash`, `halt`). Aparece só no tooltip da pílula, nunca no texto visível. |

Regras da tela (fail-closed, em `web/lib/modo-real.ts`):

- Campo ausente, null ou malformado = aviso escondido, nunca quebra a tela.
- Malformado = não-objeto, `em_epoch` ausente/não-numérico/NaN/≤ 0, `modo` diferente de `'DEMO'`/`'REAL'`.
- `motivo` com tipo errado não esconde o aviso: só é descartado. Motivo com mais de 120 caracteres é cortado (não rejeitado).
- `em_epoch` com fração é normalizado para baixo (`Math.floor`) na leitura e na dispensa, para a comparação ser estável.
- Fechar o aviso grava o `em_epoch` no `localStorage` (chave `odt-reinicio-dispensado`). Um `em_epoch` diferente reexibe o aviso.
- Validação no render (local e relay): o painel passa o valor cru do campo (`data?.reinicio`, local ou relay) para `ReinicioAviso` (`web/app/ForexStatusPanel.tsx:485`); o componente valida antes de renderizar (`web/app/ModoRealAvisos.tsx:54`, via `reinicioVisivel`), que chama `validarReinicio` (`web/lib/modo-real.ts:48`). Ou seja: local (`state.json`) e relay passam pelo `validarReinicio` antes de renderizar. O relay ainda valida uma segunda vez no adaptador (`web/lib/relay-painel.ts:200`, `adaptRelayStatus`).

Quem publica (lado do motor — a implementar na fatia do REAL):

- No MESMO payload de status que o `ForexStatusPanel` já lê:
  - local: `state.json` do launcher (`/api/continuo/status` e `/api/forex/status` repassam o objeto como está);
  - relay: coluna `reinicio` do heartbeat em `odt_status` (o adaptador `web/lib/relay-painel.ts` já repassa o campo validado; ausente/malformado vira `null`).
- O motor publica o campo em TODOS os reinícios (crash/HALT/reboot), com o modo em que voltou. Sem o campo, a tela não mostra nada (não inventa).

## 2. Modo / conta (campos que já existem)

| Campo | Tipo | Origem |
|---|---|---|
| `conta` | `'DEMO'` \| `'REAL'` \| `null` | Status (local e relay). A fatia do REAL faz `conta` refletir o modo salvo (persistido). |
| `real_somente_leitura` | boolean | Status. `true` enquanto o robô só liquida contrato REAL aberto (sem compra). |

A tela calcula a conta em uso como hoje (nada muda):

```ts
const contaAtual = data?.real_somente_leitura ? 'REAL' : (data?.conta ?? 'DEMO');
```

- Faixa "REAL ATIVO" aparece só quando `contaAtual === 'REAL'`. Em DEMO não aparece nada (nem espaço reservado).
- O botão REAL do toggle fica com destaque vermelho quando ativo; o botão DEMO segue o destaque neutro quando ativo.

## 3. Gancho do clique: `onToggleConta(conta)`

- Local: `web/app/ForexStatusPanel.tsx`, função exportada `onToggleConta(conta: 'REAL' | 'DEMO'): 'stub'`.
- É o ÚNICO gancho do clique do toggle DEMO | REAL. O clique chama só ele, sem confirmação e sem etapas extras.
- Hoje é STUB (avisa no console, devolve `'stub'`, nenhum `fetch`). A fatia do REAL troca SÓ o corpo do STUB pela chamada de um clique (um único POST, sem confirmação); a assinatura e o ponto de chamada não mudam.
- A tela NÃO chama nenhuma rota `web/app/api/forex/real-site/*` — essas rotas continuam sendo ligadas só pela fatia do REAL.

## 4. Componentes reutilizáveis (props)

Arquivo `web/app/ModoRealAvisos.tsx` (estética Liquid Glass da referência, em `web/app/v7.css`):

### `FaixaRealAtivo({ conta })`

| Prop | Tipo | Significado |
|---|---|---|
| `conta` | `string \| null \| undefined` | Conta em uso (a `contaAtual` do painel). Renderiza a faixa só quando `=== 'REAL'`; nos demais casos retorna `null`. |

Renderiza `<div className="v7-faixa-real" role="status" data-testid="faixa-real-ativo">REAL ATIVO</div>` no topo da tela principal. O espaço (20 px) só existe quando a faixa existe (regra `.v7-screen:has(> .v7-faixa-real)`); em DEMO a geometria da referência fica idêntica.

### `PilhaAviso({ texto, forte, testId, titulo, onFechar })`

Pílula de aviso reutilizável, no mesmo padrão dos avisos do canto (backup/host/recusas: vidro, canto inferior direito, `role="status"`).

Posição: canto inferior direito, empilhada ACIMA da pílula de versão do rodapé (`bottom:36px` em `web/app/v7.css` — rodapé 18 px + gap 8 px + padding inferior 10 px), nunca sobrepondo a versão.

| Prop | Tipo | Significado |
|---|---|---|
| `texto` | `string` | Texto visível da pílula. |
| `forte` | `boolean` (opcional) | Destaque mais forte (vermelho) — reinício em REAL, erro. |
| `testId` | `string` | `data-testid` para os testes. |
| `titulo` | `string` (opcional) | Tooltip (ex.: motivo do motor). |
| `onFechar` | `() => void` | Chamado no clique no X; quem usa decide a persistência. |

### `ReinicioAviso({ reinicio })`

| Prop | Tipo | Significado |
|---|---|---|
| `reinicio` | `unknown` | Valor cru do campo `reinicio` do status (de propósito: ausente/null/malformado = escondido). |

Lê o `em_epoch` dispensado do `localStorage`, valida com `reinicioVisivel` e renderiza `PilhaAviso` com o texto (`reiniciou em REAL` / `reiniciou em DEMO`), `forte` quando o modo é `REAL` e `titulo` com o motivo.

### Reuso pelo item 1c

A mensagem do 1c ("stake divergente: confira a engrenagem") usa a mesma `PilhaAviso`, alimentada por um campo do status que o 1c vai definir (nome e formato a cargo do 1c; a pílula só recebe `texto`/`forte`/`testId`/`titulo`/`onFechar`). Para não divergirem com o tempo, cada helper de teste espelhado (`_run_opcao_b` / `_run_opcao_c`) tem comentário apontando para o gêmeo — o mesmo vale aqui: mudou a pílula, mudou nos dois usos.

## 5. Endpoints (nenhum novo nesta parte)

Esta parte não cria, não chama e não muda endpoint. O que a tela já consome continua igual:

- `/api/continuo/status` (local), `/api/forex/status` (local), `/api/forex/relay/status` (relay) — o campo `reinicio` viaja dentro do payload de status que já existe.
- Nenhuma rota `real-site/*` é chamada pela tela nesta parte.

## 6. Testes

`web/tests/modo-real-avisos.test.mjs` (padrão `.test.mjs`, `node --test` via `web/scripts/run_web_tests.sh`):

- faixa aparece em REAL e some em DEMO (inclusive `null`, `undefined`, minúsculo);
- `reinicio` ausente/null/malformado = escondido (lista de casos);
- texto REAL vs DEMO; fechar e reaparecer com `em_epoch` novo;
- dispensa persiste no armazenamento (ida e volta) e nunca lança;
- relay repassa `reinicio` validado (ausente/malformado = `null`);
- painel renderiza faixa e aviso com os dados certos; toggle mostra o modo ativo; `onToggleConta` segue STUB sem `fetch`; painel não chama rota `real-site`;
- CSS: faixa no topo com espaço só em REAL, pílula no canto, toggle vermelho.

Mutantes verificados (todos morrem): faixa sempre visível; aviso ignorando o `em_epoch` dispensado; validação aceitando qualquer `modo`; componente sem o gate; relay repassando sem validar.
