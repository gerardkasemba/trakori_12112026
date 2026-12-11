; TraKoRi designated-host installer.
; Build with installer\build.ps1. The download a company runs is TraKoRi-Host-Setup.exe.
; Authenticode signing is a separate step after this exe is built.

#define AppName "TraKoRi"
#define AppVersion "1.0.0"

[Setup]
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=TraKoRi
DefaultDirName={autopf}\TraKoRi
DefaultGroupName={#AppName}
OutputDir=..\dist
OutputBaseFilename=TraKoRi-Host-Setup
SetupIconFile=..\trakori\static\trakori.ico
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64
DisableProgramGroupPage=yes
WizardStyle=modern
UninstallDisplayIcon={app}\TraKoRiEngine.exe
CloseApplications=yes

[Files]
Source: "..\dist\TraKoRiEngine\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "install_host.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "uninstall_host.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "lock_data.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\TraKoRi"; Filename: "{app}\TraKoRiEngine.exe"
Name: "{autodesktop}\TraKoRi"; Filename: "{app}\TraKoRiEngine.exe"

[Run]
Filename: "{app}\install_host.cmd"; Flags: runhidden waituntilterminated

[UninstallRun]
Filename: "{app}\uninstall_host.cmd"; Flags: runhidden waituntilterminated

[Messages]
FinishedLabel=TraKoRi is installed on this office PC. The host agent is starting. On this computer, open http://localhost:8080
