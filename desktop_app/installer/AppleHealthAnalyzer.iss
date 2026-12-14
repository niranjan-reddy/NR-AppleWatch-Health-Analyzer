#define AppName "NR's Apple Health Analyzer GA 2.4.0"
#define ProductPrefix "Apple Health Analyzer"
#define AppVersion "2.4.0"
#define AppPublisher "Apple Health Analyzer"
#define AppExeName "AppleHealthAnalyzer.exe"
#define VersionManagerExe "AppleHealthVersionManager.exe"

[Setup]
AppId={{80E34F12-A151-4B5F-99C2-0D68E4A1A57A}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\AppleHealthAnalyzer\GA-2.4.0
DefaultGroupName={#AppName}
UsePreviousAppDir=no
UsePreviousGroup=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
LicenseFile=..\EULA.txt
OutputDir=..\dist\installer
OutputBaseFilename=AppleHealthAnalyzer-GA-2.4.0-x64
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExeName}
SetupLogging=yes
CloseApplications=yes

[Files]
Source: "..\dist\AppleHealthAnalyzer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "payload\MicrosoftEdgeWebView2RuntimeInstallerX64.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: startmenu
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Tasks]
Name: "startmenu"; Description: "Create a Start Menu shortcut"; GroupDescription: "Choose shortcut locations:"
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Choose shortcut locations:"

[Run]
Filename: "{tmp}\MicrosoftEdgeWebView2RuntimeInstallerX64.exe"; Parameters: "/silent /install"; StatusMsg: "Installing the offline Microsoft Edge WebView2 runtime..."; Flags: waituntilterminated runhidden; Check: not IsWebView2RuntimeInstalled
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
const
  UninstallRegistryPath = 'Software\Microsoft\Windows\CurrentVersion\Uninstall';
  RuntimeClientKey = 'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

type
  TInstalledVersion = record
    Version: String;
    InstallDir: String;
    Uninstaller: String;
  end;
  TInstalledVersions = array of TInstalledVersion;
  TCheckBoxes = array of Boolean;

var
  InstalledVersions: TInstalledVersions;
  OlderVersionIndexes: array of Integer;
  OlderVersionList: TNewCheckListBox;
  OlderVersionsPage: TWizardPage;

function VersionPart(const S: String; PartIndex: Integer): Integer;
var
  I, CurrentPart, StartAt: Integer;
  Part: String;
begin
  CurrentPart := 0;
  StartAt := 1;
  for I := 1 to Length(S) + 1 do
  begin
    if (I > Length(S)) or (S[I] = '.') then
    begin
      if CurrentPart = PartIndex then
      begin
        Part := Copy(S, StartAt, I - StartAt);
        Result := StrToIntDef(Part, 0);
        Exit;
      end;
      Inc(CurrentPart);
      StartAt := I + 1;
    end;
  end;
  Result := 0;
end;

function CompareVersions(const LeftVersion, RightVersion: String): Integer;
var
  I, LeftPart, RightPart: Integer;
begin
  for I := 0 to 3 do
  begin
    LeftPart := VersionPart(LeftVersion, I);
    RightPart := VersionPart(RightVersion, I);
    if LeftPart < RightPart then
    begin
      Result := -1;
      Exit;
    end;
    if LeftPart > RightPart then
    begin
      Result := 1;
      Exit;
    end;
  end;
  Result := 0;
end;

function IsAnalyzerDisplayName(const Value: String): Boolean;
begin
  Result := (CompareText(Value, '{#ProductPrefix}') = 0) or
    (Pos('{#ProductPrefix} ', Value) = 1);
end;

function ResolveUninstaller(const InstallDir, UninstallString: String): String;
var
  CloseQuote, SpaceAt: Integer;
  Candidate: String;
begin
  Candidate := '';
  if (Length(UninstallString) > 0) and (UninstallString[1] = '"') then
  begin
    CloseQuote := Pos('"', Copy(UninstallString, 2, Length(UninstallString)));
    if CloseQuote > 0 then
      Candidate := Copy(UninstallString, 2, CloseQuote - 1);
  end
  else
  begin
    SpaceAt := Pos(' ', UninstallString);
    if SpaceAt > 0 then
      Candidate := Copy(UninstallString, 1, SpaceAt - 1)
    else
      Candidate := UninstallString;
  end;

  if FileExists(Candidate) then
    Result := Candidate
  else
  begin
    Result := AddBackslash(InstallDir) + 'unins000.exe';
    if not FileExists(Result) then
      Result := '';
  end;
end;

procedure AddInstalledVersion(const Version, InstallDir, Uninstaller: String);
var
  I: Integer;
begin
  for I := 0 to GetArrayLength(InstalledVersions) - 1 do
    if PathSame(InstalledVersions[I].InstallDir, InstallDir) then
      Exit;

  I := GetArrayLength(InstalledVersions);
  SetArrayLength(InstalledVersions, I + 1);
  InstalledVersions[I].Version := Version;
  InstalledVersions[I].InstallDir := InstallDir;
  InstalledVersions[I].Uninstaller := Uninstaller;
end;

procedure ScanUninstallRoot(const RootKey: Integer);
var
  SubKeys: TArrayOfString;
  I: Integer;
  SubKey, DisplayName, Publisher, Version, InstallDir, UninstallString, Uninstaller: String;
begin
  if not RegGetSubkeyNames(RootKey, UninstallRegistryPath, SubKeys) then
    Exit;

  for I := 0 to GetArrayLength(SubKeys) - 1 do
  begin
    SubKey := UninstallRegistryPath + '\' + SubKeys[I];
    if not RegQueryStringValue(RootKey, SubKey, 'DisplayName', DisplayName) then
      Continue;
    if not IsAnalyzerDisplayName(DisplayName) then
      Continue;
    if not RegQueryStringValue(RootKey, SubKey, 'Publisher', Publisher) then
      Continue;
    if CompareText(Publisher, '{#AppPublisher}') <> 0 then
      Continue;
    if not RegQueryStringValue(RootKey, SubKey, 'DisplayVersion', Version) then
      Continue;
    if not RegQueryStringValue(RootKey, SubKey, 'InstallLocation', InstallDir) then
      Continue;
    if not RegQueryStringValue(RootKey, SubKey, 'UninstallString', UninstallString) then
      Continue;

    Uninstaller := ResolveUninstaller(InstallDir, UninstallString);
    if Uninstaller <> '' then
      AddInstalledVersion(Version, InstallDir, Uninstaller);
  end;
end;

procedure ScanInstalledVersions();
begin
  SetArrayLength(InstalledVersions, 0);
  ScanUninstallRoot(HKCU64);
  ScanUninstallRoot(HKLM64);
  ScanUninstallRoot(HKCU32);
  ScanUninstallRoot(HKLM32);
end;

procedure CollectOlderVersionIndexes();
var
  I, Count: Integer;
begin
  SetArrayLength(OlderVersionIndexes, 0);
  for I := 0 to GetArrayLength(InstalledVersions) - 1 do
  begin
    if CompareVersions(InstalledVersions[I].Version, '{#AppVersion}') <= 0 then
    begin
      Count := GetArrayLength(OlderVersionIndexes);
      SetArrayLength(OlderVersionIndexes, Count + 1);
      OlderVersionIndexes[Count] := I;
    end;
  end;
end;

function InitializeSetup(): Boolean;
var
  I: Integer;
  NewerVersions: String;
begin
  Result := True;
  ScanInstalledVersions();
  NewerVersions := '';
  for I := 0 to GetArrayLength(InstalledVersions) - 1 do
    if CompareVersions(InstalledVersions[I].Version, '{#AppVersion}') > 0 then
      NewerVersions := NewerVersions + Chr(13) + Chr(10) + '  GA ' + InstalledVersions[I].Version;

  if NewerVersions <> '' then
    Result := MsgBox(
      'A newer Apple Health Analyzer version is already installed:' + Chr(13) + Chr(10) +
      NewerVersions + Chr(13) + Chr(10) + Chr(13) + Chr(10) +
      'Continue and install GA 2.4.0 alongside it?',
      mbConfirmation, MB_YESNO) = IDYES;
end;

procedure InitializeWizard();
var
  I, VersionIndex: Integer;
begin
  CollectOlderVersionIndexes();
  if GetArrayLength(OlderVersionIndexes) = 0 then
    Exit;

  OlderVersionsPage := CreateCustomPage(
    wpSelectDir,
    'Earlier versions are installed',
    'Choose any existing version to remove, or leave all boxes unchecked to keep them.');
  OlderVersionList := TNewCheckListBox.Create(WizardForm);
  OlderVersionList.Parent := OlderVersionsPage.Surface;
  OlderVersionList.Left := 0;
  OlderVersionList.Top := 0;
  OlderVersionList.Width := OlderVersionsPage.SurfaceWidth;
  OlderVersionList.Height := OlderVersionsPage.SurfaceHeight;

  for I := 0 to GetArrayLength(OlderVersionIndexes) - 1 do
  begin
    VersionIndex := OlderVersionIndexes[I];
    OlderVersionList.AddCheckBox(
      'GA ' + InstalledVersions[VersionIndex].Version,
      InstalledVersions[VersionIndex].InstallDir,
      0, False, True, False, False, nil);
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  I, VersionIndex, ExitCode: Integer;
  SelectedCount: Integer;
begin
  Result := True;
  if (OlderVersionsPage = nil) or (CurPageID <> OlderVersionsPage.ID) then
    Exit;

  SelectedCount := 0;
  for I := 0 to GetArrayLength(OlderVersionIndexes) - 1 do
    if OlderVersionList.Checked[I] then
      Inc(SelectedCount);
  if SelectedCount = 0 then
    Exit;

  if MsgBox(
    'Remove the ' + IntToStr(SelectedCount) + ' selected installation(s) before installing GA 2.4.0?' +
    Chr(13) + Chr(10) + Chr(13) + Chr(10) + 'Unselected versions will remain installed.',
    mbConfirmation, MB_YESNO) <> IDYES then
  begin
    Result := False;
    Exit;
  end;

  for I := 0 to GetArrayLength(OlderVersionIndexes) - 1 do
  begin
    if not OlderVersionList.Checked[I] then
      Continue;
    VersionIndex := OlderVersionIndexes[I];
    if not Exec(
      InstalledVersions[VersionIndex].Uninstaller,
      '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /NOCANCEL',
      InstalledVersions[VersionIndex].InstallDir,
      SW_HIDE, ewWaitUntilTerminated, ExitCode) or (ExitCode <> 0) then
    begin
      MsgBox(
        'Could not remove GA ' + InstalledVersions[VersionIndex].Version +
        '. Close any running Apple Health Analyzer windows and try again.',
        mbError, MB_OK);
      Result := False;
      Exit;
    end;
  end;
end;

function RuntimeInstalledAt(const RootKey: Integer; const SubKey: String): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(RootKey, SubKey, 'pv', Version) and
    (Version <> '') and (Version <> '0.0.0.0');
end;

function IsWebView2RuntimeInstalled(): Boolean;
begin
  Result :=
    RuntimeInstalledAt(HKLM64, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}') or
    RuntimeInstalledAt(HKLM64, RuntimeClientKey) or
    RuntimeInstalledAt(HKCU, RuntimeClientKey);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ExitCode: Integer;
begin
  if (CurUninstallStep = usUninstall) and not UninstallSilent then
    if not Exec(
      ExpandConstant('{app}\{#VersionManagerExe}'),
      '--manage-uninstall',
      ExpandConstant('{app}'),
      SW_SHOW, ewWaitUntilTerminated, ExitCode) then
      MsgBox(
        'The installed-version selector could not be started. Only this version will be removed.',
        mbError, MB_OK)
    else if ExitCode <> 0 then
      MsgBox(
        'The version selector reported a problem. This version will still be removed.',
        mbError, MB_OK);
  end;
