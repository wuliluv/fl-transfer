#ifndef AppVersion
  #error "Pass /DAppVersion=x.y.z via packaging/build.py"
#endif
#define AppName "FL Transfer"
#define AppExe "FL Transfer.exe"
#define Repo "https://github.com/wuliluv/fl-transfer"

[Setup]
AppId={{AA738F70-98FD-4363-8777-4A81F9E84471}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=wuliluv
AppPublisherURL={#Repo}
AppSupportURL={#Repo}/issues
AppUpdatesURL={#Repo}/releases
VersionInfoVersion={#AppVersion}.0
VersionInfoDescription=FL Transfer 安装程序
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DefaultDirName={localappdata}\Programs\FL Transfer
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Uninstallable=not PortableUpdate
CreateUninstallRegKey=not PortableUpdate
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
OutputDir=..\release
OutputBaseFilename=FL-Transfer-Setup-{#AppVersion}-x64
CloseApplications=yes
CloseApplicationsFilter=FL Transfer.exe
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "zhcn"; MessagesFile: "compiler:Languages\Chinese.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
zhcn.RuntimeFailed=需要 Microsoft Edge WebView2。请联网重试，或先安装 WebView2 运行时。
en.RuntimeFailed=Microsoft Edge WebView2 is required. Connect to the internet and retry, or install WebView2 first.
zhcn.RuntimeInfo=正在安装 Microsoft Edge WebView2 运行时…
en.RuntimeInfo=Installing the Microsoft Edge WebView2 Runtime...

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\release\work\MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy
Source: "{#AppFolder}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Check: not PortableUpdate
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon; Check: not PortableUpdate

[Run]
Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
var
  RestartToken: String;

function OpenProcessForWait(Access: LongWord; Inherit: Boolean; PID: LongWord): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForExit(Handle: THandle; Timeout: LongWord): LongWord;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function ReleaseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function PortableUpdate: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:FLPORTABLE|0}') = '1');
end;

function WaitForTransfer: String;
var
  PID, I: Integer;
  Parent: THandle;
  Token: String;
begin
  Result := '';
  PID := StrToIntDef(ExpandConstant('{param:FLUPDATE|0}'), 0);
  if not WizardSilent or (PID <= 0) then exit;
  Result := 'The FL Transfer update could not start.';
  Token := ExpandConstant('{param:FLTOKEN|}');
  if Length(Token) <> 32 then exit;
  for I := 1 to Length(Token) do
    if Pos(Token[I], '0123456789abcdef') = 0 then exit;
  if not FileExists(ExpandConstant('{src}\resume.json')) then exit;
  Parent := OpenProcessForWait($00100000, False, PID);
  if Parent = 0 then exit;
  try
    if not SaveStringToFile(ExpandConstant('{src}\ready'), '1', False) then exit;
    if WaitForExit(Parent, 45000) <> 0 then exit;
    RestartToken := Token;
    Result := '';
  finally
    ReleaseHandle(Parent);
  end;
end;

procedure DeinitializeSetup();
var
  Code: Integer;
  ProgramPath: String;
begin
  { Also return to the previous version if Setup rolled back after a failed install. }
  if RestartToken <> '' then begin
    ProgramPath := ExpandConstant('{app}\{#AppExe}');
    if FileExists(ProgramPath) then
      if not Exec(ProgramPath, '--finish-update=' + RestartToken, ExpandConstant('{app}'),
                  SW_SHOWNORMAL, ewNoWait, Code) then
        Log('FL Transfer could not restart, code ' + IntToStr(Code));
  end;
end;

function RuntimeInstalled(RootKey: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(RootKey, 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'pv', Version)
            and (Version <> '') and (Version <> '0.0.0.0');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
begin
  Result := '';
  if RuntimeInstalled(HKLM32) or RuntimeInstalled(HKCU) then begin
    Result := WaitForTransfer();
    exit;
  end;
  WizardForm.PreparingLabel.Caption := CustomMessage('RuntimeInfo');
  ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
  if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install', '', SW_HIDE,
              ewWaitUntilTerminated, ExitCode) or not (RuntimeInstalled(HKLM32) or RuntimeInstalled(HKCU)) then
    Result := CustomMessage('RuntimeFailed')
  else
    Result := WaitForTransfer();
end;
