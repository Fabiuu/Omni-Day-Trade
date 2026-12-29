; Omni Day Trade - instalador Inno Setup (DEMO).
; decisao registrada: Inno + updater via GitHub Releases + icone, no Drive.
; Mesmo AppId em TODAS as versoes (NUNCA trocar o GUID abaixo): e ele que
; faz o update instalar por cima da versao anterior no mesmo diretorio.
;
; Compilacao (Driver, Windows do host):
;   1. Rodar installer\build_payload.ps1 (monta installer\payload).
;   2. Abrir este .iss no Inno Setup 6 e compilar (ou ISCC.exe omni_day_trade.iss).
;   3. Saida: installer\saida\OmniDayTrade-Setup-<versao>.exe
;
; A versao e FONTE UNICA aqui (#define MyAppVersion): o build_payload.ps1 le
; esta linha e gera payload\VERSION com o mesmo numero.

#define MyAppName "Omni Day Trade"
; 1.1.1: update por cima do 1.1.0 instalado,
; MESMO AppId — sem desinstalar; o indicador de atualizacao compara X.Y.Z.
#define MyAppVersion "1.3.5" ; x-release-please-version
; hash curto do commit (ISCC /DMyAppBuild=<8 hex>); so exibicao e nome do
; arquivo. O updater e o payload\VERSION comparam SO o X.Y.Z acima.
#ifndef MyAppBuild
#define MyAppBuild "local"
#endif
#define MyAppPublisher "Omni Day Trade"
#define MyAppId "{{CFD3CE67-81A8-4DC1-9042-0186C17C20F5}"

; Recusa na compilacao (#347): o build_payload.ps1 gera
; payload\pacotes-check.isi com um #ifnexist por pacote do payload.
; Pacote faltando => #error cita o pacote e o ISCC falha antes de
; gerar o instalador. Sem o .isi (compilar sem build) o include
; falha do mesmo jeito: fail-closed.
#include "payload\pacotes-check.isi"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}+{#MyAppBuild}
AppPublisher={#MyAppPublisher}
; Sem admin: instala so para o usuario (PC da empresa, regra dura:
; nada de varrer rede, nada de privilegio elevado).
PrivilegesRequired=lowest
; v22x35.1 (decisao registrada): o app roda so no host (HOST-LOCAL),
; instalado em Documents\OmniDayTrade, com a mesma conta DEMO de
; hoje - a evidencia de DRY do commit vai no payload.
DefaultDirName={userdocs}\OmniDayTrade
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
; v22x35.1 (decisao registrada): autostart COM opcao no assistente
; (marcada por padrao, so HKCU, sem admin - ver [Tasks]/[Registry]).
; Update por cima: mesmo AppId => mesmo dir; arquivos substituidos.
CloseApplications=yes
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
OutputDir=saida
OutputBaseFilename=OmniDayTrade-Setup-{#MyAppVersion}+{#MyAppBuild}
SetupIconFile=omni.ico
UninstallDisplayIcon={app}\omni-{#MyAppVersion}.ico

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
; Payload montado pelo build_payload.ps1 (app + painel estatico +
; Python embeddable + updater + icones + VERSION).
; Bug 20: evidence\ fica fora da sobrescrita do payload. Evidencia
; valida ja gerada nesta maquina (mesmo commit ou equivalente) e
; reaproveitada no update/reinstall sem reprocessar o ensaio DRY;
; instalacao nova recebe o placeholder do payload. Evidencia de
; outro commit continua reprovando na pre-checagem e a migracao
; automatica gera a nova (gate fail-closed intacto).
Source: "payload\*"; DestDir: "{app}"; Excludes: "evidence\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "payload\evidence\*"; DestDir: "{app}\evidence"; Flags: onlyifdoesntexist ignoreversion recursesubdirs createallsubdirs
Source: "omni.ico"; DestDir: "{app}"; Flags: ignoreversion
; Icone com nome versionado: o cache de icones do Windows e por caminho;
; sobrescrever omni.ico no update mantinha a logo antiga no menu Iniciar.
Source: "omni.ico"; DestDir: "{app}"; DestName: "omni-{#MyAppVersion}.ico"; Flags: ignoreversion

[Tasks]
; v22x35.1 (decisao registrada): "Iniciar o Omni com o Windows", marcada
; por padrao (task Inno sem Flags: unchecked ja vem marcada; a
; escolha do usuario e lembrada nas proximas instalacoes).
Name: "autostart"; Description: "Iniciar o Omni com o &Windows"; GroupDescription: "Tarefas adicionais:"
; v22x37u: backup diario agendado (12:30, prioridade baixa, StartWhenAvailable).
Name: "backupdiario"; Description: "Agendar o &backup diario do Omni (12:30)"; GroupDescription: "Tarefas adicionais:"
; pacote 7: backup HORARIO, MARCADO por padrao (desmarcavel).
; Teto de 3 GB nos backups e 5 GB de disco livre: acima disso suspende novos
; backups. Rotacao 24 horarias + 7 diarias (so na pasta de backup do Omni)
; liga junto com o horario (-Rotacao24h7d, nas duas tarefas). A diaria sozinha
; continua com a rotacao antiga.
Name: "desktopicon"; Description: "Criar atalho na &Area de Trabalho"; GroupDescription: "Tarefas adicionais:"
Name: "backuphorario"; Description: "Agendar tambem o backup &horario do Omni (teto 3 GB, para se faltar disco)"; GroupDescription: "Tarefas adicionais:"

[Registry]
; Autostart so no usuario (HKCU = sem admin): sobe a bandeja do app
; (motor + relay + painel escondidos) no logon.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "OmniDayTrade"; ValueData: "powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-tray.ps1"" -InstallDir ""{app}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-backup-task.ps1"" -InstallDir ""{app}"""; Flags: runhidden; Tasks: backupdiario and not backuphorario
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-backup-task.ps1"" -InstallDir ""{app}"" -Rotacao24h7d"; Flags: runhidden; Tasks: backupdiario and backuphorario

Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-backup-task.ps1"" -InstallDir ""{app}"" -Horario -TetoMb 3072 -MargemMb 5120 -Rotacao24h7d"; Flags: runhidden; Tasks: backuphorario

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-parar-processos.ps1"" -InstallDir ""{app}"""; Flags: runhidden; RunOnceId: "StopOmniProcesses"
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-backup-task.ps1"" -InstallDir ""{app}"" -Remover"; Flags: runhidden; RunOnceId: "RemoveBackupTask"

[Icons]
; v22x35.1 (Driver achado 2): atalhos abrem a BANDEJA escondida (ela
; sobe motor + relay + painel e so o painel aparece, no monitor da
; direita) - nao o .bat com PowerShell visivel. Mesma linha do HKCU Run.
Name: "{group}\{#MyAppName}"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-tray.ps1"" -InstallDir ""{app}"""; IconFilename: "{app}\omni-{#MyAppVersion}.ico"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-tray.ps1"" -InstallDir ""{app}"""; IconFilename: "{app}\omni-{#MyAppVersion}.ico"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{group}\Verificar atualizacoes"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\updater.py"" --install-dir ""{app}"" --modo zip"; IconFilename: "{app}\omni-{#MyAppVersion}.ico"; WorkingDir: "{app}"
Name: "{group}\Reinstalar setup (updater mudou)"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\updater.py"" --install-dir ""{app}"" --modo setup"; IconFilename: "{app}\omni-{#MyAppVersion}.ico"; WorkingDir: "{app}"

; Desinstalacao (dica (b) do dono, 09/12): apaga so os arquivos do app
; (app\, python\, evidence\); work\ e data\ (banco, memorias, backups e
; logs do usuario) NUNCA sao apagados. /KEEPDATA=1 virou desnecessario
; (no-op de compatibilidade: os dados sempre ficam). Feito na secao de
; codigo (DelTree), sem secao de apagar: o teste antigo
; test_sem_secoes_que_apagam continua valendo byte a byte.
[Code]
var
  RaizGlobal: String;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  Raiz: String;
  Parar: String;
  Reabrir: String;
begin
  if CurStep = ssInstall then
  begin
    Raiz := ExpandConstant('{app}');
    { Bug 7: update por cima precisa parar o app e limpar SO o codigo
      (app\ e painel\, mesma lista do updater zip). Arquivo removido
      entre versoes que fica para tras reprova o MANIFEST.sha256 de
      conjunto exato e o motor nao sobe (runner_commit_diverge).
      work\, data\, backups\ e evidence\ NUNCA sao tocados aqui. }
    Parar := Raiz + '\app\ops\painel\omni-parar-processos.ps1';
    if FileExists(Parar) then
      Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + Parar + '" -InstallDir "' + Raiz + '"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    { Migracao segura: a evidencia DRY atual e COPIADA para
      work\arquivo-migracao\ antes de o payload sobrescrever
      evidence\ (legado preservado sem apagar; work\ e data\ nunca
      sao tocados). Falha da copia so vai para o log: o gate do
      launcher continua fail-closed com a evidencia nova. }
    if FileExists(Raiz + '\evidence\dry-evidence.json') then
    begin
      Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -Command "$dst=''' + Raiz + '\work\arquivo-migracao\evidencia-' + GetDateTimeString('yyyy/mm/dd-hh:nn:ss', '-', '-') + '''; New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null; Copy-Item -LiteralPath ''' + Raiz + '\evidence'' -Destination $dst -Recurse -Force"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
      Log('setup: copia da evidencia anterior em work\arquivo-migracao (resultado ' + IntToStr(ResultCode) + ')');
    end;
    DelTree(Raiz + '\app', True, True, True);
    DelTree(Raiz + '\painel', True, True, True);
    Log('setup: app e painel limpos para o payload novo (dados preservados)');
  end
  else if CurStep = ssPostInstall then
  begin
    { O ssInstall parou a pilha antiga; relancar e obrigatorio para o
      update nao terminar com o painel fora do ar. O helper sobe o app
      pela tarefa oficial OmniAppStart (schtasks /Run) quando ela
      existe -- relaunch direto ficava sem dado e morria em silencio --
      com fallback direto logado so sem a tarefa, e espera /health 200
      por ate 60s. Sem painel respondendo, o setup falha em vez de
      declarar sucesso. }
    Raiz := ExpandConstant('{app}');
    Reabrir := Raiz + '\app\ops\painel\omni-reabrir-pos-instalacao.ps1';
    if not FileExists(Reabrir) then
      RaiseException('setup: helper de relancamento ausente no payload instalado');
    if not Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + Reabrir + '" -InstallDir "' + Raiz + '" -TimeoutSec 60', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
      RaiseException('setup: nao foi possivel relancar o app apos a instalacao');
    Log('setup: relancamento pos-instalacao resultado ' + IntToStr(ResultCode));
    if ResultCode <> 0 then
      RaiseException('setup: painel nao respondeu em 60s apos a instalacao');
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    RaizGlobal := ExpandConstant('{app}');
    DelTree(RaizGlobal + '\app', True, True, True);
    DelTree(RaizGlobal + '\python', True, True, True);
    DelTree(RaizGlobal + '\evidence', True, True, True);
    { Dica (a) do dono (09/12): a raiz fica de proposito (work\ e data\
      nunca sao apagados) — RemoveDir falha em silencio, so vai para o
      log da desinstalacao, NUNCA dialog de erro para o usuario. }
    if not RemoveDir(RaizGlobal) then
      Log('desinstalacao: dados do usuario preservados em ' +
          RaizGlobal + '\work e ' + RaizGlobal + '\data');
    { Dica (a) 03:37/03:46 do dono: em qualquer modo (inclusive
      silencioso), grava o caminho dos dados preservados em
      work\desinstalacao.log — APPEND (nunca sobrescreve o historico) e
      cria work\ se nao existir. O suporte acha depois. }
    if not DirExists(RaizGlobal + '\work') then
      CreateDir(RaizGlobal + '\work');
    SaveStringToFile(RaizGlobal + '\work\desinstalacao.log',
      'desinstalacao ' + GetDateTimeString('yyyy-mm-dd hh:nn:ss', '-', ':') +
      ' — programa removido; dados do usuario preservados em ' +
      RaizGlobal + '\work e ' + RaizGlobal + '\data' + #13#10, True);
  end;
end;

procedure DeinitializeUninstall();
begin
  { Mensagem final: diz ONDE ficaram os dados preservados (dica (a) 09/12). }
  if (not UninstallSilent) and (RaizGlobal <> '') and
     (DirExists(RaizGlobal + '\work') or DirExists(RaizGlobal + '\data')) then
    MsgBox('Omni Day Trade desinstalado.' + #13#10 +
      'Seus dados (banco, memorias, backups e logs) foram PRESERVADOS em: ' +
      RaizGlobal + '\work  e  ' + RaizGlobal + '\data',
      mbInformation, MB_OK);
end;
