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
3. Versão **DECIDIDA pelo dono (09/12): 1.1.0** — bump aplicado em
   `#define MyAppVersion` no `.iss` (FONTE ÚNICA; o build propaga para
   `payload\VERSION`). É update por cima do 1.0.0 instalado: MESMO AppId,
   sem desinstalar; o indicador de atualização compara só o X.Y.Z.
4. Rodar `installer\build_payload.ps1` no Windows do host com `-Commit`,
   `-LlmService`, `-LlmUsername`, `-EvidencePath`.
5. Compilar o `.iss` (Inno 6) → `installer\saida\OmniDayTrade-Setup-<versao>.exe`.
6. **Na build instalada** (antes do aceite): abrir a tela de Ajustes, ligar os
   2 toggles, fechar/reabrir o app e confirmar que `config-local.json` manteve
   `true`/`true` — é a prova instalada da linha 1 da tabela acima.

### 4.1 Checklist seco VERIFICADO (ordem 03:13 de 09/12, não depende do Next)

- **Pasta escolhível**: o assistente mostra a página de diretório (não há
  `DisableDirPage` no `.iss`); `DefaultDirName={userdocs}\OmniDayTrade` é só
  o padrão. `PrivilegesRequired=lowest` → qualquer pasta do usuário, sem
  admin. No update por cima, o Inno reusa a pasta da instalação anterior
  (mesmo AppId).
- **Registro em Apps instalados**: sem `CreateUninstallRegKey=no` e sem
  `Uninstallable=no` → o Inno registra a desinstalação em HKCU e o app
  aparece em "Apps instalados" (por usuário), com nome, versão
  (`AppVersion={#MyAppVersion}+{#MyAppBuild}`) e ícone
  (`UninstallDisplayIcon`).
- **Sem caminho de máquina hardcoded**: grep no repo — nenhuma ocorrência
  do nome do PC de referência fora do teste de privacidade
  `tests/test_privacidade_loginid_demo.py`, que é justamente a guarda que
  PROÍBE o vazamento do nome (assert de ausência). Installer, engine,
  scripts e web: zero ocorrências.
- **Migração de config/memória no upgrade**: prova do item 34
  (`installer/update_dry.py`, seção 5.1) — A→B pelo caminho real preserva
  byte a byte `work/` + `data/` (banco, memórias, `config/real.json`,
  `config-local.json`). No `.iss`, o payload leva `work\` e `data\`
  VAZIOS (`build_payload.ps1` cria os diretórios vazios) e `[Files]` usa
  `ignoreversion` — o update só sobrescreve arquivos do payload, nunca
  toca os dados existentes. Caso 1.0.0 → 1.1.0 em pasta NÃO padrão
  coberto por teste (`test_update_100_para_110_pasta_nao_padrao`):
  `real.json` e `config-local.json` saem byte a byte iguais. Na
  DESINSTALAÇÃO (dicas do dono, 09/12), `work/`/`data/` NUNCA são
  apagados — o desinstalador remove só app/python/evidence, o RemoveDir
  da raiz falha só em log (sem diálogo de erro) e a mensagem final diz
  onde os dados ficaram (`/KEEPDATA=1` virou no-op de compatibilidade;
  registro em `installer/CHANGELOG.md` 1.1.0).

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

### 5.1 Update por cima de instalação existente (ordem 02:51 de 09/12)

Cenário: instala a versão A, roda, instala a B **por cima** (mesmo AppId
no `.iss` ⇒ mesmo diretório) e prova que sobrevivem:

- o banco (`data/omni.db`);
- a memória dos agentes (`work/agents-memory/`, `work/pair-memory/`,
  `work/refusals/`);
- o **modo DEMO/REAL salvo** (`work/config/real.json` — formato de
  `engine/ops/real_config.py`, fail-closed: REAL desligado por padrão);
- os toggles do Ajustes (`work/config-local.json`).

Prova automática EXISTENTE e ampliada nesta preparação:
`installer/update_dry.py` (item 34) roda exatamente esse cenário no job
dry do CI — instalação A semeada com dados falsos no layout real
(incluindo agora `work/config/real.json` e `work/config-local.json`),
update A→B pelo caminho real (zip de staging + `aplica_zip`, com backup
e rollback) e comparação **byte a byte** de tudo sob `work/` + `data/`;
um update B→C com smoke falho prova o rollback. A mesma prova roda na
suite Linux em `tests/test_item34_migracao_sem_perda.py`.

**Sem pedir token**: o caminho de update não tem etapa de credencial —
o token Deriv fica no Gerenciador de Credenciais (labels `ODT_CFG_*`),
fora do diretório instalado, então update por cima nunca pede token
novo.

### 5.2 RAM/CPU do boot até o painel abrir (ordem 02:51 de 09/12)

Script pronto nesta preparação: `installer/mede_boot_painel.ps1` —
sobe o painel read-only da instalação (mesma construção do job dry:
Python embed + `engine.api.painel_readonly_main`), amostra RAM e CPU do
processo a cada 2s até o painel responder 200 (timeout 10 min), grava
`work\evidence\boot-metricas.json` (amostras + resumo: segundos até o
painel, RAM pico, CPU médio/pico) e imprime linhas `BOOT_METRICA` no
stdout. Read-only sobre o app: só observa o processo que ele mesmo
iniciou e o encerra ao final.

**Wiring no CI é frente da Muse**: anexar a chamada do script ao passo
de boot do `dry-windows.yml` e o JSON ao log/artefato do job —
`.github/workflows/*` não entra nesta preparação. O resumo do JSON é a
referência de desempenho citada no aceite 5 do roteiro.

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
