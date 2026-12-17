; Inno Setup script: builds dist\DocToMarkdown-Setup-<version>.exe from dist\DocToMarkdown.
; First run: python build\build_app.py   Then: ISCC build\DocToMarkdown.iss

#define AppName "Doc to Markdown"
#define AppVersion "1.0.0"
#define AppId "SolomonAwoke.DocToMarkdown"

[Setup]
AppId={{6F3E2A41-9C8B-4D7E-A1F2-5B6C7D8E9F10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Solomon Awoke
AppPublisherURL=https://github.com/Solomon-Awoke/doc-to-markdown
AppSupportURL=https://github.com/Solomon-Awoke/doc-to-markdown/issues
DefaultDirName={localappdata}\Programs\DocToMarkdown
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=DocToMarkdown-Setup-{#AppVersion}
SetupIconFile=..\ui\app.ico
UninstallDisplayIcon={app}\app\ui\app.ico
UninstallDisplayName={#AppName}
LicenseFile=..\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\DocToMarkdown\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\doc_to_markdown.pyw"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\ui\app.ico"; AppUserModelID: "{#AppId}"; Comment: "Convert documents to Markdown"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\doc_to_markdown.pyw"""; WorkingDir: "{app}\app"; IconFilename: "{app}\app\ui\app.ico"; AppUserModelID: "{#AppId}"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\app\doc_to_markdown.pyw"""; WorkingDir: "{app}\app"; Description: "Open {#AppName} now"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; Python writes __pycache__ folders next to the code
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\runtime"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Data := ExpandConstant('{localappdata}\DocToMarkdown');
    if DirExists(Data + '\packs') or FileExists(Data + '\settings.json') then
      if SuppressibleMsgBox('Also remove the downloaded modes (Accurate, Amharic) and your settings?' + #13#10#13#10 +
                'Choose No to keep them, so they work straight away if you install the app again.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      begin
        DelTree(Data + '\packs', True, True, True);
        DeleteFile(Data + '\settings.json');
        DeleteFile(Data + '\accurate-download.log');
        DeleteFile(Data + '\amharic-download.log');
      end;
  end;
end;
