; Instalador de Overlay Translator (Inno Setup 6).
;
; No lo compiles a mano: scripts/build.py pasa la versión y las rutas con /D.
; Este archivo se guarda en UTF-8 con BOM: sin él, Inno Setup lo leería con la
; codificación ANSI del sistema y estropearía las tildes.
;
; Decisiones (ver docs/adr/0007-empaquetado.md):
; - Instalación por usuario sin administrador ({autopf} = %LOCALAPPDATA%\Programs):
;   la aplicación no necesita privilegios y así una actualización nunca pide UAC.
; - AppMutex: si la aplicación está abierta, el instalador pide cerrarla antes de
;   sustituir sus archivos. El nombre coincide con utils/instance.py.
; - [InstallDelete] borra la carpeta _internal anterior: PyInstaller cambia los
;   nombres de algunas DLL entre versiones y las viejas quedarían huérfanas.

#ifndef AppVersion
  #error Falta /DAppVersion. Usa scripts/build.py.
#endif
#ifndef SourceDir
  #error Falta /DSourceDir (carpeta generada por PyInstaller).
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
#ifndef IconFile
  #error Falta /DIconFile.
#endif
#ifndef OutputBaseFilename
  #define OutputBaseFilename "OverlayTranslator-" + AppVersion + "-win64-setup"
#endif

#define AppName "Overlay Translator"
#define AppExe "OverlayTranslator.exe"
#define AppMutexName "overlay-translator-instance"
#define AppUrl "https://github.com/JANL-05/overlay-translator"

[Setup]
AppId={{02DC4843-012A-494F-BC92-C1E85744B809}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=JANL-05
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoDescription=Instalador de {#AppName}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Windows 10 2004: la versión mínima con la API de exclusión de capturas.
MinVersion=10.0.19041
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBaseFilename}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
LicenseFile=..\LICENSE
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
AppMutex={#AppMutexName}
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
spanish.StartupGroup=Inicio automático:
english.StartupGroup=Startup:
spanish.StartupTask=Iniciar {#AppName} al iniciar sesión en Windows
english.StartupTask=Start {#AppName} when I sign in to Windows
spanish.RemoveUserData=¿Borrar también la configuración, el historial, la caché de traducciones y los modelos descargados?%n%nLas claves de API del Administrador de credenciales de Windows no se borran.
english.RemoveUserData=Also delete settings, history, translation cache and downloaded models?%n%nAPI keys stored in Windows Credential Manager are kept.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startup"; Description: "{cm:StartupTask}"; GroupDescription: "{cm:StartupGroup}"; Flags: unchecked

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon
Name: "{userstartup}\{#AppName}"; Filename: "{app}\{#AppExe}"; Parameters: "--minimized"; Tasks: startup

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  { En modo silencioso (/VERYSILENT) se toma la respuesta por defecto: no borrar. }
  if CurUninstallStep = usPostUninstall then
  begin
    if SuppressibleMsgBox(CustomMessage('RemoveUserData'), mbConfirmation,
      MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
    begin
      DelTree(ExpandConstant('{localappdata}\overlay-translator'), True, True, True);
    end;
  end;
end;
