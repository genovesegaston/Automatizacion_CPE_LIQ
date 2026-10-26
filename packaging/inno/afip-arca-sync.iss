; Instalador de AFIP/ARCA Sync (Inno Setup).
;
; Toma como fuente el build "onedir" que genera PyInstaller en
; dist/afip-arca-sync/ (ver packaging/pyinstaller/afip_arca_sync.spec y
; packaging/build.ps1, que corre este script automaticamente si Inno Setup
; esta instalado).
;
; Se instala sin pedir permisos de administrador (PrivilegesRequired=lowest)
; para que funcione en PCs donde el usuario final no tiene cuenta admin.

; MyAppName se usa para el grupo del Menu Inicio y los nombres de accesos
; directos, que Inno Setup arma como rutas: una "/" ahi se interpreta como
; separador de carpeta y rompe la estructura (crea subcarpetas en vez de un
; unico grupo). Por eso se usa un nombre sin "/" para paths, y el nombre
; "lindo" con "/" solo donde es un texto libre (AppName, que va a registro
; de Windows/Agregar o quitar programas, no a una ruta de archivo).
#define MyAppName "AFIP - ARCA Sync"
#define MyAppDisplayName "AFIP/ARCA Sync"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Macondo"
#define MyAppExeName "afip-arca-sync.exe"
#define SourceDir "..\..\dist\afip-arca-sync"

[Setup]
AppId={{B3E6C6C1-7B6E-4E7B-9C6E-AFIPARCASYNC1}
AppName={#MyAppDisplayName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\AFIP-ARCA-Sync
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist_installer
OutputBaseFilename=AFIP-ARCA-Sync-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}
; Sin icono propio todavia: si se agrega packaging/assets/app.ico, descomentar:
; SetupIconFile=..\assets\app.ico

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el Escritorio"; GroupDescription: "Accesos directos:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Abrir {#MyAppDisplayName}"; Flags: nowait postinstall skipifsilent
