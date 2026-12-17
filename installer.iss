; Instalador do PS_AUTOMAÇÃO (Inno Setup 6)
#define AppName "PS_AUTOMAÇÃO"
#define AppVersion "1.1.0"
#define AppExe "PS_AUTOMACAO.exe"

[Setup]
AppId={{6E1B7C2A-9F3D-4B8E-A1C5-3D7F0A2B9C41}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Enesa - DP
DefaultDirName={localappdata}\Programs\PS_AUTOMACAO
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
OutputDir=installer_output
OutputBaseFilename=PS_AUTOMACAO_Setup
SetupIconFile=assets\ps_automacao.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; O app é de usuário único e tem um destino fixo: o assistente fica em 3 telas.
DisableProgramGroupPage=yes
DisableReadyPage=yes
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Enesa - DP
VersionInfoDescription={#AppName}
UninstallDisplayName={#AppName}
; Fecha o app se ele estiver aberto, para permitir atualizar por cima.
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Desinstalar {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"

[Run]
Filename: "{app}\{#AppExe}"; Description: "Abrir {#AppName}"; Flags: nowait postinstall skipifsilent
