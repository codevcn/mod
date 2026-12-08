; Inno Setup 6 Installer Script cho Mod CLI (PyInstaller --onedir)
; Biên dịch qua: packaging\build_installer.ps1 hoặc iscc /DMyAppVersion=1.1.1 packaging\modcli.iss

#ifndef MyAppVersion
  #define MyAppVersion "1.1.1"
#endif

#define MyAppName "Mod CLI"
#define MyAppPublisher "codevcn"
#define MyAppURL "https://github.com/codevcn/mod"
#define MyAppExeName "mod.exe"
#define MyAppWorkerExeName "modw.exe"

[Setup]
AppId={{8F6A4E21-7C39-4B2A-9D5E-1A4C7E8B9012}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\ModCLI
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ChangesEnvironment=yes
CloseApplications=yes
RestartApplications=no
OutputDir=..\dist\installer
OutputBaseFilename=ModCLI-Setup-v{#MyAppVersion}
SetupIconFile=assets\modcli.ico
LicenseFile=..\LICENSE
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
VersionInfoVersion={#MyAppVersion}.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "addtopath"; Description: "Add Mod CLI install folder to PATH environment variable (Recommended)"; GroupDescription: "System integration:"
Name: "desktopicon"; Description: "Create a Mod CLI shortcut on Desktop"; GroupDescription: "Additional shortcuts:"; Flags: unchecked
Name: "unlockbatdesktop"; Description: "Create a Desktop shortcut to unlock keyboard immediately (unlock.bat)"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist\ModCLI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Mod CLI"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Keyboard Lock\Lock Keyboard"; Filename: "{app}\{#MyAppWorkerExeName}"; Parameters: "run lock-keyboard lock"
Name: "{group}\Keyboard Lock\Unlock Keyboard"; Filename: "{app}\{#MyAppWorkerExeName}"; Parameters: "run lock-keyboard unlock"
Name: "{group}\Keyboard Lock\Toggle Keyboard Lock"; Filename: "{app}\{#MyAppWorkerExeName}"; Parameters: "run lock-keyboard toggle"
Name: "{group}\Keyboard Lock\Keyboard Lock Status"; Filename: "{app}\launchers\status.bat"; WorkingDir: "{app}\launchers"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\Open Launchers Folder"; Filename: "{app}\launchers"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Mod CLI"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon
Name: "{autodesktop}\Mod Unlock Keyboard"; Filename: "{app}\launchers\unlock.bat"; WorkingDir: "{app}\launchers"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: unlockbatdesktop

[Run]
Filename: "{app}\{#MyAppExeName}"; Parameters: "setup-config wizard"; Description: "Run Mod CLI configuration wizard (mod setup-config wizard)"; Flags: postinstall skipifsilent nowait unchecked

[Code]
procedure GetEnvPathLocation(var RootKey: Integer; var SubKey: String);
begin
  if IsAdminInstallMode() then begin
    RootKey := HKEY_LOCAL_MACHINE;
    SubKey := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment';
  end else begin
    RootKey := HKEY_CURRENT_USER;
    SubKey := 'Environment';
  end;
end;

function NormalizeDirToken(const S: String): String;
begin
  Result := Trim(S);
  while (Length(Result) > 1) and (Result[Length(Result)] = '\') do
    Delete(Result, Length(Result), 1);
end;

procedure AddDirToPath(const TargetDir: String);
var
  RootKey: Integer;
  SubKey, OrigPath, NewPath, NormTarget, Token, NormToken, Remaining: String;
  P: Integer;
  AlreadyPresent: Boolean;
begin
  GetEnvPathLocation(RootKey, SubKey);
  if not RegQueryStringValue(RootKey, SubKey, 'Path', OrigPath) then
    OrigPath := '';

  NormTarget := Lowercase(NormalizeDirToken(TargetDir));
  if NormTarget = '' then
    Exit;

  AlreadyPresent := False;
  Remaining := OrigPath;
  while Remaining <> '' do begin
    P := Pos(';', Remaining);
    if P > 0 then begin
      Token := Copy(Remaining, 1, P - 1);
      Delete(Remaining, 1, P);
    end else begin
      Token := Remaining;
      Remaining := '';
    end;
    NormToken := Lowercase(NormalizeDirToken(Token));
    if (NormToken <> '') and (NormToken = NormTarget) then begin
      AlreadyPresent := True;
      Break;
    end;
  end;

  if AlreadyPresent then
    Exit;

  NewPath := Trim(OrigPath);
  if (NewPath <> '') and (NewPath[Length(NewPath)] <> ';') then
    NewPath := NewPath + ';';
  NewPath := NewPath + NormalizeDirToken(TargetDir);

  RegWriteExpandStringValue(RootKey, SubKey, 'Path', NewPath);
end;

procedure RemoveDirFromPath(const TargetDir: String);
var
  RootKey: Integer;
  SubKey, OrigPath, NewPath, NormTarget, Token, NormToken, Remaining: String;
  P: Integer;
begin
  GetEnvPathLocation(RootKey, SubKey);
  if not RegQueryStringValue(RootKey, SubKey, 'Path', OrigPath) then
    Exit;

  NormTarget := Lowercase(NormalizeDirToken(TargetDir));
  if NormTarget = '' then
    Exit;

  NewPath := '';
  Remaining := OrigPath;
  while Remaining <> '' do begin
    P := Pos(';', Remaining);
    if P > 0 then begin
      Token := Copy(Remaining, 1, P - 1);
      Delete(Remaining, 1, P);
    end else begin
      Token := Remaining;
      Remaining := '';
    end;
    NormToken := Lowercase(NormalizeDirToken(Token));
    if (Trim(Token) <> '') and (NormToken <> NormTarget) then begin
      if NewPath <> '' then
        NewPath := NewPath + ';';
      NewPath := NewPath + Trim(Token);
    end;
  end;

  RegWriteExpandStringValue(RootKey, SubKey, 'Path', NewPath);
end;

procedure ReleaseKeyboardLockIfActive(const AppDir: String);
var
  WorkerExe: String;
  ResultCode: Integer;
begin
  WorkerExe := AddBackslash(AppDir) + '{#MyAppWorkerExeName}';
  if FileExists(WorkerExe) then
    Exec(WorkerExe, 'run lock-keyboard unlock', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then begin
    ReleaseKeyboardLockIfActive(ExpandConstant('{app}'));
  end else if CurStep = ssPostInstall then begin
    if WizardIsTaskSelected('addtopath') then
      AddDirToPath(ExpandConstant('{app}'));
  end;
end;

function InitializeUninstall(): Boolean;
begin
  ReleaseKeyboardLockIfActive(ExpandConstant('{app}'));
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  UserDataDir: String;
begin
  if CurUninstallStep = usPostUninstall then begin
    RemoveDirFromPath(ExpandConstant('{app}'));
    UserDataDir := ExpandConstant('{userappdata}\ModCLI');
    if (not UninstallSilent()) and DirExists(UserDataDir) then begin
      if MsgBox(
        'Do you also want to remove your Mod CLI configuration folder (' + UserDataDir + ')?' + #13#10 +
        'Select No (recommended) to keep setup-config.json, .env tokens and aliases for future upgrades.',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2
      ) = IDYES then
        DelTree(UserDataDir, True, True, True);
    end;
  end;
end;
