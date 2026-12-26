; Makes the Windows installer. It needs no administrator.
#define Name "Push-to-talk mic"
#define Version GetEnv("APP_VERSION")

[Setup]
AppId={{5C0C9A0F-52F4-4E0B-9C1D-5A7B3E9F2C10}
AppName={#Name}
AppVersion={#Version}
AppPublisher=Push-to-talk mic
DefaultDirName={localappdata}\Programs\{#Name}
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19041
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#Name}.exe
OutputDir=..\dist
OutputBaseFilename=Push-to-talk-mic-Windows
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\{#Name}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Tasks]
Name: desktopicon; Description: "Put an icon on the desktop"

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\{#Name}.exe"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\{#Name}.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "{#Name}"; ValueType: none; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#Name}.exe"; Description: "Open {#Name} now"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Data: String;
begin
  Data := ExpandConstant('{localappdata}\{#Name}');
  if (Step = usPostUninstall) and DirExists(Data) and not UninstallSilent then
    if MsgBox('Also delete the speech model (547 MB) and your settings?', mbConfirmation, MB_YESNO) = IDYES then
      DelTree(Data, True, True, True);
end;
