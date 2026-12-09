# Preparação do instalador final — lado engine/host (ordem 02:23 de 09/12)

Escopo deste documento: o que a **build nova** do instalador precisa garantir do
lado do engine/host, já contando com o painel no **Next 15.5.28**. Fora de
escopo (frente do painel): `web/`, o upgrade 14.2.35 → 15.5.28 em si,
workflows/CI e o pipeline de build em Actions. O instalador consome `web/`
como estiver no commit da build (`installer/build_payload.ps1:102-106`:
`npm ci` + `npm run build` + exige `out/index.html`).

## 1. Verificações de engine CONFIRMADAS na main (evidência arquivo:linha)

| # | Risco (fonte) | Estado | Evidência |
|---|---|---|---|
| 1 | Tela de Ajustes persiste `demo96_sem_entradas_forcadas` e `demo96_vol_extrema_sombra` (ATENÇÃO ESPECIAL da #254, item 1) | **CONFIRMADO no código** | `engine/storage/ajustes_demo.py`: `CHAVES` com os 2 toggles, persistidos em `<work_root>/config-local.json` via `POST /config/preferencias` (`engine/api/config_local.py:68,78`), fail-closed (arquivo ausente/inválido = OFF), lidos a cada ciclo. O payload leva `engine/` **inteiro** (`installer/build_payload.ps1:63-64`, robocopy `/E`), logo o módulo viaja por construção. Resta confirmar **na build instalada** (passo 4 abaixo), porque o PC congelado de hoje não tem o Ajustes do pacote. |
| 2 | Instalador levar o `_PERFIL_ENV_FIXA` — sem ele, aprendizado e regime (itens 3/5/10/17) morrem calados (ATENÇÃO ESPECIAL da #254, item 17) | **CONFIRMADO por construção** | `_PERFIL_ENV_FIXA` vive no próprio launcher (`scripts/launcher_demo_continuo.py:489`) e é injetada no ambiente do runner (`:788 env.update`), com `ODT_APRENDIZADO_LLM=1` (`:500`) e `ODT_APRENDIZADO_NUMERICO=1` (`:514`). O payload copia `scripts/` inteiro (mesmo robocopy). O perfil não depende de env da máquina de build. |
| 3 | Python embeddable importa o painel | **Coberto no build** | Smoke obrigatório no `build_payload.ps1:149` (`import engine.api.painel_readonly_main` no embeddable; build falha se quebrar). |
| 4 | Backend do Ajustes no payload | **CONFIRMADO** | `engine/api/config_local.py` (POST `/config/preferencias`) entra pelo mesmo robocopy de `engine/`. A **tela** (front) é `web/` — frente do painel. |

## 2. Pré-requisito de build atualizado para o Next 15.5.28

- O `build_payload.ps1` já exige "Node LTS" na máquina de build. Com o painel
  no **Next 15.5.28**, fixar: **Node.js LTS ≥ 20** (Next 15 exige Node
  `^18.18.0 || ^19.8.0 || >= 20.0.0`; o LTS atual atende). Hoje
  `web/package.json` ainda está em `next 14.2.35` — o upgrade é da frente do
  painel; este documento só registra o pré-requisito que ele impõe ao build.
- Demais pré-requisitos inalterados: Windows de build com `curl.exe`, Inno
  Setup 6, checkout do SHA aprovado, `-Commit` (40 hex), `-LlmService`/
  `-LlmUsername`, `-EvidencePath` (evidência de dry do commit).

## 3. Ambiente do teste de ~7h em DEMO (configuração DECIDIDA 08/12 — fonte: issue #254)

Na sessão do teste (NÃO no `_PERFIL_ENV_FIXA` — regra da casa: cada flag só
entra no perfil fixo depois de dry próprio verde + decisão registrada):

- **Toggles da tela de Ajustes** (persistidos em `config-local.json`, gravar
  pela tela depois de instalar): `demo96_sem_entradas_forcadas` = **ON**
  (exercita o item 1; episódio sem quórum é recusado e o piso duro de payout
  volta a valer) e `demo96_vol_extrema_sombra` = **ON** (exercita o item 21).
- **Envs da sessão**: `ODT_FLAG_STREAK_STAKE=1` (item 15; nasce OFF,
  DEMO-only, piso 0,35, nunca aumenta), `ODT_FLAG_EXPOSICAO_MOEDA=1`
  (item 16; nasce OFF, fail-closed), `ODT_FOREX_LIMITE_PERDA_DIARIA_USD` =
  **10× a stake da sessão** (item 9; vazio = limite desligado).
- **Stake da sessão**: `ODT_FOREX_STAKE_USD` definido manualmente pelo dono
  (stake A+ fixa por sessão; sem teto automático; default 1 USD).
- **A flag de golden replay NUNCA no vivo** (ordem registrada 03/12; literal
  e nota em `docs/FLAGS_OPT_IN.md`; guarda em
  `tests/test_guarda_golden_replay_so_em_fixtures.py`).
- Demais flags: manter o perfil do launcher como está (tabela D da #254).

## 4. Checklist pré-build

1. SHA aprovado com **full green + junit B=0** (artefato suite-completa) e
   nodeids sem perda contra a main.
2. Evidência de dry do commit em mãos (`-EvidencePath`).
3. Versão decidida pelo dono: bump de `#define MyAppVersion` em
   `installer/omni_day_trade.iss` (FONTE ÚNICA da versão; o build propaga para
   `payload\VERSION`). Não bump sem decisão dele.
4. Rodar `installer\build_payload.ps1` no Windows do host com `-Commit`,
   `-LlmService`, `-LlmUsername`, `-EvidencePath`.
5. Compilar o `.iss` (Inno 6) → `installer\saida\OmniDayTrade-Setup-<versao>.exe`.
6. **Na build instalada** (antes do aceite): abrir a tela de Ajustes, ligar os
   2 toggles, fechar/reabrir o app e confirmar que `config-local.json` manteve
   `true`/`true` — é a prova instalada da linha 1 da tabela acima.

## 5. Requisitos do dono (ordem 02:40 de 09/12)

- **Instalação limpa testada**: o ALVO nunca precisa de Node, Python ou git —
  o payload leva Python embeddable próprio (`build_payload.ps1`); Node só na
  máquina de BUILD. Prova automática existente: o job `windows dry
  (install/boot/panel/uninstall)` do CI roda instalar→boot→painel→desinstalar
  em runner limpo a cada PR. Antes do corte final: **1 passada manual em
  VM/máquina limpa** (sem Node global nem nada pré-instalado). O PC da
  recepção NÃO é ambiente de teste — segue congelado com o motor rodando;
  reinstalação nele só no passo final, com tudo pronto e testado.
- **DEMO por padrão + token reaproveitado**: o app instalado sobe em DEMO por
  padrão; REAL só pelo clique do dono. As credenciais (Deriv e LLM) vivem no
  Gerenciador de Credenciais do Windows (labels `ODT_CFG_*`), FORA do
  payload — update/reinstalação por cima (mesmo AppId no `.iss`) reaproveita
  o token já configurado e NUNCA pede token novo.
- **Fechamento**: o instalador final só FECHA depois do merge do upgrade do
  painel para Next 15.5.28 (frente do painel). Até lá, isto é preparação.
- **Item 4/nightly backtest**: frente da Muse — fora do escopo desta
  preparação.

## 6. Prova do item 19 ANTES das 7h (DECIDIDO 08/12)

Golden replay com fixtures (relógio injetado), rodado **separado** (nunca no
vivo), antes do teste de ~7h:

```
python -m pytest -q tests/test_update1_revisao_semanal.py \
  tests/test_revisao_semanal_wiring.py \
  tests/test_golden_borda_off_byte_a_byte.py \
  tests/test_v22x37f_replay_identico.py
```

Verde = prova do item 19 registrada. A flag de golden replay permanece
fora do perfil e fora do vivo.
