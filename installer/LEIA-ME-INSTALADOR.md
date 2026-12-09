# Instalador Omni Day Trade (DEMO) - guia do Driver

decisão registrada: instalador Inno + updater via GitHub
Releases + icone, setup no Drive. Parent (23/11): acrescido de UI v7 local.
A UI v7 local e o export estatico do painel servido pela propria FastAPI
(`engine.api.painel_readonly` + `OMNIDAYT_PAINEL_ESTATICO_DIR`), SEM Node
no PC alvo - o mesmo caminho validado no smoke do host.

## Arquivos

- `omni_day_trade.iss` - script Inno Setup 6. AppId FIXO
  `{CFD3CE67-81A8-4DC1-9042-0186C17C20F5}` (NUNCA trocar: e o que faz o
  update instalar por cima). Versao na linha `#define MyAppVersion`.
- `build_payload.ps1` - monta `installer\payload` (app + painel estatico +
  Python embeddable 3.13.17 + site-packages vendorizados + updater +
  icone + VERSION). O embeddable roda no alvo SEM Python instalado
  (venv nao era portavel: apontava caminho absoluto do build).
- `updater.py` - updater via GitHub Releases (tag vX.Y.Z, assets
  `OmniDayTrade-Setup-X.Y.Z.exe` + `SHA256SUMS.txt`; confere sha256 antes
  de executar; token so pela env `OMNIDAYT_GH_TOKEN` se o repo for privado).
- `Iniciar-Omni.bat` - atalho principal: painel v7 local em
  http://127.0.0.1:3100 (somente leitura; `-ModoCompleto` documentado no
  proprio .bat).
- `omni.ico` - icone (multi-tamanho, gerado de `web/public/icon-512.png`).

## Build do setup (Windows do Driver, checkout do SHA aprovado)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File installer\build_payload.ps1 `
  -RepoDir C:\caminho\OmniDayT `
  -EvidencePath C:\caminho\para\dry-evidence.json `
  -Commit <SHA40-do-checkout>
ISCC.exe installer\omni_day_trade.iss
```

- `-EvidencePath` (obrigatorio, v22x35.1): evidencia de DRY ACEITA do
  MESMO commit (gerada no DRY do host). Vai em
  `payload\evidence\dry-evidence.json`; sem ela o motor NAO sobe
  (gate fail-closed do launcher, que tambem confere o pin da conta
  DEMO do host).
- `-Commit` (obrigatorio): SHA git completo do checkout; vai em
  `payload\COMMIT` e alimenta o `--runner-commit` do continuo.

Saida: `installer\saida\OmniDayTrade-Setup-<versao>.exe`.

## Publicacao

1. `Get-FileHash .\OmniDayTrade-Setup-<versao>.exe -Algorithm SHA256` e
   gravar em `SHA256SUMS.txt` no formato `<hash>  <nome-do-exe>`.
2. GitHub Release em `Fabiuu/Omni-Day-Trade` com tag `v<versao>` e os dois
   assets (setup + SHA256SUMS.txt). E o que o updater consome.
3. Subir o setup tambem no Drive do dono (pasta de releases).

## O que o app instalado faz (v22x35.1, host HOST-LOCAL)

- Instala em `Documents\OmniDayTrade` (sem admin, so o usuario).
- Assistente oferece "Iniciar o Omni com o Windows" (MARCADA por
  padrao, so HKCU). No logon, `omni-tray.ps1` sobe motor + relay +
  painel ESCONDIDOS, com icone na bandeja (Abrir painel / PARAR TUDO
  / Retomar / Sair).
- Primeira execucao: sem token no Credential Manager, abre a tela de
  Configuracao Inicial; o token Deriv DEMO vai DIRETO para o
  Credential Manager (campo mascarado, nunca em arquivo/log), com
  botao de testar conexao DEMO e recusa de conta nao-DEMO. Com o
  token salvo, a tela e pulada e o painel abre direto.
- A janela do painel abre no monitor da DIREITA (http://127.0.0.1:3100).
- PARAR TUDO local grava STOP_DONO direto no work (sinal
  persistente); o botao do painel Vercel manda comando assinado HMAC
  (odt_commands) que o relay executa no Windows.
- O motor so sobe com a evidencia de DRY do commit e o token da
  MESMA conta DEMO do host (pin conferido pelo launcher).

## Regras duras

- Instalacao sem admin (`PrivilegesRequired=lowest`).
- SEM varredura de rede.
- SmartScreen/AV podem alertar (exe sem Authenticode): NAO contornar;
  seguir a politica da TI (allowlist por hash, ver docs/empacotamento-pc.md).

## Guia de instalacao do dono (PC proprio, NAO o PC da empresa)

1. Baixe o OmniDayTrade-Setup-1.1.0+<hash>.exe e confira o sha256 informado.
2. O Windows pode mostrar "O Windows protegeu o computador" (SmartScreen,
   o exe nao tem assinatura Authenticode). Neste PC proprio: clique em
   "Mais informacoes" e depois em "Executar assim mesmo".
3. Instalacao silenciosa (teste do ): passe as tarefas SEM aspas
   internas, ex.: `/TASKS=backupdiario,backuphorario`. Com aspas o
   instalador devolve rc=1.
4. Desinstalar: remove so o programa (app, python, evidence). Os dados
   (work e data — banco, memorias, backups, logs) NUNCA sao apagados e a
   mensagem final do desinstalador diz ONDE eles ficaram. `/KEEPDATA=1`
   virou desnecessario (aceito, sem efeito).
5. A versao exibida e 1.1.0+<hash do commit>. O aviso de atualizacao compara
   so o X.Y.Z — sobre o 1.0.0 instalado, este 1.1.0 entra como UPDATE por
   cima (mesmo AppId, mesmo diretorio, sem desinstalar; DB, memoria dos
   agentes e config salva preservados — prova do item 34).

## Pendencias conhecidas (validar no primeiro build)

- `data\omni.db` nasce vazio ate o runner local gravar; o painel responde
  503 nas rotas de dados ate existir DB (comportamento esperado).
- Requisito de build: Node LTS + curl.exe so na maquina que COMPILA
  (o payload leva Python embeddable 3.13.17 proprio; o alvo nao
  precisa de Python).
- `omni-tray.ps1` e os `.ps1` do payload nao foram executados no
  sandbox (sem pwsh): o host valida no primeiro build.
- Primeiro duplo-clique real no alvo e validacao do Driver (o smoke da
  host cobriu a FastAPI+estatico, nao o setup instalado).
