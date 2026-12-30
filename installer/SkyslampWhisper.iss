; Skyslamp Whisper - Windows installer (Inno Setup 6.3+ / 7.x)
;
; Standard machine-wide install into C:\Program Files\SkyslampWhisper with the
; usual UAC prompt (portable use without installation is served by the ZIPs).
; The app keeps config, history, API key, logs and models next to the exe, so
; the installer grants Users modify rights on the app folder - otherwise a
; normal user could not write anything under Program Files.
;
; Build (after build.ps1 has produced dist\SkyslampWhisper):
;   ISCC.exe /DAppVersion=1.1.1 installer\SkyslampWhisper.iss
; or simply:
;   powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1

#ifndef AppVersion
  ; Must match APP_VERSION in src/utils.py (checked by tests/test_version.py).
  #define AppVersion "1.1.1"
#endif

#define AppName "Skyslamp Whisper"
#define AppExe "SkyslampWhisper.exe"
#define AppPublisher "Skyslamp"
#define AppUrl "https://github.com/modesthatred/skyslamp-whisper"
#define SourceDir "..\dist\SkyslampWhisper"
#define OutputDir "..\dist"

[Setup]
; Stable application id: never change it, otherwise upgrades install side by side.
AppId={{6B1D9E3A-4C2F-4F7B-9E61-5A0C7D8B2F14}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
AppCopyright=GPL-3.0, based on WhisperWriter by Savannah Bell
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoCompany={#AppPublisher}
VersionInfoDescription={#AppName} Setup

; Standard machine-wide install into C:\Program Files\SkyslampWhisper (UAC prompt).
; /CURRENTUSER is accepted on the command line for automated tests only.
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline
DefaultDirName={autopf}\SkyslampWhisper
DisableProgramGroupPage=yes
DefaultGroupName={#AppName}
AllowNoIcons=yes
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

OutputDir={#OutputDir}
OutputBaseFilename=SkyslampWhisper-{#AppVersion}-win-x64-setup
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
LicenseFile=..\LICENSE
WizardStyle=modern
Compression=lzma2/max
SolidCompression=no
CloseApplications=yes
RestartApplications=no
SetupLogging=yes

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Program files. Never shipped by the build, but excluded defensively so a local
; dev folder accidentally used as SourceDir can never leak user data.
Source: "{#SourceDir}\*"; DestDir: "{app}"; Excludes: "API_KEY.txt,history.jsonl,logs\*,unsent_recordings\*,src\config.yaml,*.pyc,__pycache__"; Flags: ignoreversion recursesubdirs createallsubdirs
; Default config: install only when missing (upgrades keep the user's settings)
; and never delete it on uninstall.
Source: "{#SourceDir}\src\config.yaml"; DestDir: "{app}\src"; Flags: onlyifdoesntexist uninsneveruninstall

[Dirs]
; The app writes config.yaml, history.jsonl, API_KEY.txt, logs/, models/ and
; unsent_recordings/ next to the exe. Under Program Files a regular user cannot
; do that, so grant Modify on the app folder; files copied below inherit it.
Name: "{app}"; Permissions: users-modify

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Comment: "{#AppName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
; Belt and suspenders: make sure the modify ACE also reaches files that already
; existed before this run (upgrades) or were copied without inheritance.
Filename: "{sys}\icacls.exe"; Parameters: """{app}"" /grant *S-1-5-32-545:(OI)(CI)M /T /C /Q"; Flags: runhidden
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
