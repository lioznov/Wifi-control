#define AppName "Класс - панель преподавателя"
#define AppExeName "ClassroomTeacher.exe"

[Setup]
AppId={{9B8A748A-94F3-459A-B02A-362E6B587B24}
AppName={#AppName}
AppVersion=1.0
DefaultDirName={localappdata}\ClassroomTeacher
DefaultGroupName=Класс
PrivilegesRequired=lowest
OutputDir=installer-output
OutputBaseFilename=ClassroomTeacher-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExeName}

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "dist\ClassroomTeacher\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autodesktop}\Класс - панель преподавателя"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{autoprograms}\Класс\Панель преподавателя"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Запустить панель преподавателя"; Flags: nowait postinstall skipifsilent
