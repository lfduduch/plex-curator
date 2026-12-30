#ifndef MyAppVersion
  #define MyAppVersion "1.2.3"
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

[Code]
var
  QualityPage: TInputOptionWizardPage;

procedure InitializeWizard;
begin
  QualityPage := CreateInputOptionPage(
    wpSelectTasks,
    'Padrão de Qualidade dos Downloads',
    'Escolha qual padrão de qualidade o Plex Curator deve seguir por padrão.',
    'Recomendamos 4K HDR para melhor qualidade de cinema com tamanho equilibrado. Você poderá alterar esta opção a qualquer momento nos Ajustes.',
    True,
    False
  );
  QualityPage.Add('4K HDR Balanceado — 2160p (Recomendado)');
  QualityPage.Add('4K Qualidade Máxima — Remux (sem compressão, arquivos maiores)');
  QualityPage.Add('1080p Full HD (arquivos menores e downloads mais rápidos)');
  QualityPage.Add('720p HD (economia máxima de espaço em disco)');
  QualityPage.SelectedValueIndex := 0;
end;

function GetSelectedQualityPreset: String;
begin
  case QualityPage.SelectedValueIndex of
    0: Result := '4k_hdr';
    1: Result := '4k_remux';
    2: Result := '1080p';
    3: Result := '720p';
  else
    Result := '4k_hdr';
  end;
end;

function GetSelectedQualityLabel: String;
begin
  case QualityPage.SelectedValueIndex of
    0: Result := '4K HDR Balanceado — 2160p (Recomendado)';
    1: Result := '4K Qualidade Máxima — Remux';
    2: Result := '1080p Full HD';
    3: Result := '720p HD';
  else
    Result := '4K HDR Balanceado — 2160p (Recomendado)';
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
var
  S: String;
begin
  S := '';
  if MemoDirInfo <> '' then S := S + MemoDirInfo + NewLine + NewLine;
  if MemoGroupInfo <> '' then S := S + MemoGroupInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then S := S + MemoTasksInfo + NewLine + NewLine;
  S := S + 'Padrão de qualidade dos downloads:' + NewLine + Space + GetSelectedQualityLabel;
  Result := S;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  DataDir: String;
  PrefsPath: String;
  JsonContent: String;
begin
  if CurStep = ssPostInstall then
  begin
    DataDir := ExpandConstant('{localappdata}\PlexCurator');
    ForceDirectories(DataDir);
    PrefsPath := DataDir + '\install_preferences.json';
    JsonContent := '{' + #13#10 +
      '  "quality_preset": "' + GetSelectedQualityPreset + '"' + #13#10 +
      '}' + #13#10;
    SaveStringToFile(PrefsPath, JsonContent, False);
  end;
end;
