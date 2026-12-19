; Inno Setup script for Media Library.
; Layout: <root>\app\MediaLibrary.exe (program), <root>\data\ + category folders (user data).
; Upgrade replaces only app\; uninstall never removes data\ or category folders.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\MediaLibrary"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist\installer"
#endif

#define MyAppName "Media Library"

[Setup]
AppId={{5D7F2A1B-4C7E-4C2A-9F64-7D8B2F5B2A31}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppVerName={#MyAppName} {#AppVersion}
AppPublisher=Media Library
; Fresh installs prefer the first non-system fixed drive (see GetDefaultInstallDir);
; upgrades keep their previous directory because UsePreviousAppDir=yes.
DefaultDirName={code:GetDefaultInstallDir}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=MediaLibrary-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\app\MediaLibrary.exe
SetupIconFile=..\src\media_library\assets\branding\catgirl_icon_rounded_dark.ico
CloseApplications=yes
RestartApplications=no
UsePreviousAppDir=yes
UsePreviousGroup=yes
ChangesAssociations=no
ChangesEnvironment=no
DisableWelcomePage=no
VersionInfoCompany=Media Library
VersionInfoDescription=Media Library installer
VersionInfoVersion={#AppVersion}.0

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\src\media_library\assets\branding\catgirl_icon_rounded_dark.ico"; DestDir: "{app}"; DestName: "MediaLibrary.ico"; Flags: ignoreversion

[Dirs]
Name: "{app}\data"; Flags: uninsneveruninstall
Name: "{app}\待整理"; Flags: uninsneveruninstall
Name: "{app}\游戏"; Flags: uninsneveruninstall
Name: "{app}\混合合集"; Flags: uninsneveruninstall
Name: "{app}\番剧"; Flags: uninsneveruninstall
Name: "{app}\视频"; Flags: uninsneveruninstall
Name: "{app}\图片"; Flags: uninsneveruninstall
Name: "{app}\音声"; Flags: uninsneveruninstall

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\app\MediaLibrary.exe"; WorkingDir: "{app}"; IconFilename: "{app}\MediaLibrary.ico"; IconIndex: 0
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\app\MediaLibrary.exe"; WorkingDir: "{app}"; IconFilename: "{app}\MediaLibrary.ico"; IconIndex: 0; Tasks: desktopicon

[Run]
Filename: "{app}\app\MediaLibrary.exe"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[Code]
const
  DRIVE_FIXED = 3;

function GetDriveTypeW(RootPathName: String): UINT;
  external 'GetDriveTypeW@kernel32.dll stdcall';

function GetDefaultInstallDir(Param: String): String;
var
  Index: Integer;
  DriveLetter, DriveRoot, SystemDrive: String;
begin
  { Inno calls this while expanding DefaultDirName, before the wizard exists. }
  SystemDrive := Uppercase(Copy(ExpandConstant('{sd}'), 1, 1));
  for Index := Ord('A') to Ord('Z') do
  begin
    DriveLetter := Chr(Index);
    DriveRoot := DriveLetter + ':\';
    if (DriveLetter <> SystemDrive) and (GetDriveTypeW(DriveRoot) = DRIVE_FIXED) then
    begin
      Result := DriveRoot + 'MediaLibrary';
      Exit;
    end;
  end;
  { Single-drive machines fall back to the previous per-user default. }
  Result := ExpandConstant('{localappdata}\Programs\MediaLibrary');
end;

function ClosestExistingDir(const Path: string): string;
var
  Candidate, Parent: string;
begin
  Candidate := Path;
  while (Candidate <> '') and (not DirExists(Candidate)) do
  begin
    Parent := ExtractFileDir(Candidate);
    if (Parent = Candidate) or (Parent = '') then
    begin
      Candidate := '';
      Break;
    end;
    Candidate := Parent;
  end;
  Result := Candidate;
end;

function DirectoryIsWritable(const Path: string): Boolean;
var
  ExistingDir, Probe: string;
begin
  Result := False;
  ExistingDir := ClosestExistingDir(Path);
  if ExistingDir = '' then
    Exit;
  Probe := AddBackslash(ExistingDir) + '.media-library-write-probe.tmp';
  Result := SaveStringToFile(Probe, 'probe', False);
  if Result then
    DeleteFile(Probe);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: string;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    Dir := WizardForm.DirEdit.Text;
    if Copy(Dir, 1, 2) = '\\' then
    begin
      MsgBox('Media Library needs a local writable folder; network/UNC locations are not supported.'
        + #13#10 + #13#10
        + '媒体库需要本机可写文件夹；不支持网络共享 / UNC 路径。请选择本机的文件夹。',
        mbError, MB_OK);
      Result := False;
    end
    else if DirExists(AddBackslash(Dir) + 'app')
      and (not FileExists(AddBackslash(Dir) + 'app\.media-library-install')) then
    begin
      MsgBox('The selected folder already contains an "app" folder that was not created by Media Library. Choose another folder so unrelated files are not removed.'
        + #13#10 + #13#10
        + '所选目录已经包含一个不是由媒体库创建的 app 文件夹。为免误删其他文件，请选择其他目录（或先移走该 app 文件夹）。',
        mbError, MB_OK);
      Result := False;
    end
    else if not DirectoryIsWritable(Dir) then
    begin
      MsgBox('The selected folder is not writable. Choose a local folder you can write to, such as one under your user folder. Do not use Program Files, a read-only network location, or a protected system folder.'
        + #13#10 + #13#10
        + '所选目录不可写。请选择当前用户可以写入的本机目录（例如用户文件夹下新建的文件夹），不要使用 Program Files、只读网络位置或受保护的系统目录。',
        mbError, MB_OK);
      Result := False;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ManagedAppDir: string;
begin
  if CurStep = ssInstall then
  begin
    ManagedAppDir := AddBackslash(ExpandConstant('{app}')) + 'app';
    { Only clean app\ when it carries our install marker; never touch unrelated folders. }
    if FileExists(ManagedAppDir + '\.media-library-install') then
      DelTree(ManagedAppDir, True, True, True);
  end;
end;
