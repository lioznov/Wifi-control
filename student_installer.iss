#define AppName "Класс - компьютер ученика"
#define AppExeName "Хост окна консоли.exe"

[Setup]
AppId={{0D68D3C5-23E7-4D60-B4E7-2D2286A6C91A}
AppName={#AppName}
AppVersion=1.0
DefaultDirName={localappdata}\ClassroomStudent
DefaultGroupName=Класс
PrivilegesRequired=lowest
OutputDir=installer-output
OutputBaseFilename=ClassroomStudent-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
UninstallDisplayIcon={app}\{#AppExeName}

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "dist\Хост окна консоли\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: files; Name: "{app}\ClassroomStudent.exe"

[Icons]
Name: "{autodesktop}\Класс - компьютер ученика"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{autoprograms}\Класс\Компьютер ученика"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{userstartup}\Класс - компьютер ученика"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Запустить программу ученика"; Flags: nowait postinstall skipifsilent
