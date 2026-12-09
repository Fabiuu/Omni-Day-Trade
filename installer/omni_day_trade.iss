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
; 1.1.0 (decisao do dono, 09/12): update por cima do 1.0.0 instalado,
; MESMO AppId — sem desinstalar; o indicador de atualizacao compara X.Y.Z.
#define MyAppVersion "1.1.0"
; hash curto do commit (ISCC /DMyAppBuild=<8 hex>); so exibicao e nome do
; arquivo. O updater e o payload\VERSION comparam SO o X.Y.Z acima.
#ifndef MyAppBuild
#define MyAppBuild "local"
#endif
#define MyAppPublisher "Omni Day Trade"
#define MyAppId "{{CFD3CE67-81A8-4DC1-9042-0186C17C20F5}"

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
UninstallDisplayIcon={app}\omni.ico

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
; Payload montado pelo build_payload.ps1 (app + painel estatico +
; Python embeddable + updater + icones + VERSION).
Source: "payload\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "omni.ico"; DestDir: "{app}"; Flags: ignoreversion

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
Name: "{group}\{#MyAppName}"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-tray.ps1"" -InstallDir ""{app}"""; IconFilename: "{app}\omni.ico"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\ops\painel\omni-tray.ps1"" -InstallDir ""{app}"""; IconFilename: "{app}\omni.ico"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{group}\Verificar atualizacoes"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\updater.py"" --install-dir ""{app}"" --modo zip"; IconFilename: "{app}\omni.ico"; WorkingDir: "{app}"
Name: "{group}\Reinstalar setup (updater mudou)"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\updater.py"" --install-dir ""{app}"" --modo setup"; IconFilename: "{app}\omni.ico"; WorkingDir: "{app}"

; Desinstalacao (pacote 7, ordem do usuario 04:25): apaga os arquivos do app,
; incluindo python\ e app\; work\ e data\ (dados do usuario) so ficam se ele
; escolher manter (pergunta) ou, em modo silencioso, com o parametro /KEEPDATA=1.
; Feito na secao de codigo (DelTree), sem secao de apagar: o teste antigo
; test_sem_secoes_que_apagam continua valendo byte a byte.
[Code]
var
  ManterDados: Boolean;

function InitializeUninstall(): Boolean;
begin
  ManterDados := ExpandConstant('{param:KEEPDATA|0}') = '1';
  if not UninstallSilent then
    ManterDados := MsgBox('Manter seus dados (backups, banco e logs nas pastas work e data)?' + #13#10 +
      'Sim = so remove o programa. Nao = remove tudo.', mbConfirmation, MB_YESNO) = IDYES;
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Raiz: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Raiz := ExpandConstant('{app}');
    DelTree(Raiz + '\app', True, True, True);
    DelTree(Raiz + '\python', True, True, True);
    DelTree(Raiz + '\evidence', True, True, True);
    if not ManterDados then
    begin
      DelTree(Raiz + '\work', True, True, True);
      DelTree(Raiz + '\data', True, True, True);
    end;
    RemoveDir(Raiz);
  end;
end;
