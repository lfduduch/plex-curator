#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
#endif

[Setup]
AppId={{8F9F4D42-5E1E-4C16-94F4-1A2E5C3E1902}
AppName=Plex Curator
AppVersion={#MyAppVersion}
AppPublisher=Plex Curator
DefaultDirName={localappdata}\Programs\PlexCurator
DefaultGroupName=Plex Curator
OutputDir={#OutputDir}
OutputBaseFilename=PlexCurator-Setup-v{#MyAppVersion}
SetupIconFile={#IconPath}
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
CloseApplications=yes
RestartApplications=yes
WizardStyle=modern

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na Área de Trabalho"; GroupDescription: "Atalhos:"
Name: "autostart"; Description: "Iniciar automaticamente com o Windows (em segundo plano)"; GroupDescription: "Automação:"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Plex Curator"; Filename: "{app}\PlexCurator.exe"
Name: "{autodesktop}\Plex Curator"; Filename: "{app}\PlexCurator.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "PlexCurator"; ValueData: """{app}\PlexCurator.exe"" --minimized"; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\PlexCurator.exe"; Description: "Abrir Plex Curator agora"; Flags: nowait postinstall skipifsilent
