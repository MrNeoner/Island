[Setup]
AppName=Island
AppVersion=1.0.0
AppPublisher=MrNeoner
DefaultDirName=D:\Island
DefaultGroupName=Island
OutputDir=D:\liquid-island
OutputBaseFilename=Island_Setup
SetupIconFile=D:\liquid-island\icon.ico
UninstallDisplayIcon={app}\Island.exe
Compression=lzma2/ultra64
SolidCompression=yes
PrivilegesRequired=lowest
DisableProgramGroupPage=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "autostart"; Description: "Запускать Island при старте Windows"; GroupDescription: "Дополнительно"; Flags: unchecked

[Files]
Source: "D:\liquid-island\dist\Island\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Island"; Filename: "{app}\Island.exe"
Name: "{autodesktop}\Island"; Filename: "{app}\Island.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Island"; ValueData: """{app}\Island.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\Island.exe"; Description: "Запустить Island"; Flags: nowait postinstall skipifsilent
