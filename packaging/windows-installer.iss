#ifndef AppVersion
  #define AppVersion "0.2.0"
#endif
#ifndef SourceDir
  #error SourceDir must name the reviewed frozen Kele directory
#endif
#ifndef OutputDir
  #error OutputDir is required
#endif
#ifndef IconFile
  #error IconFile is required
#endif
#ifndef ChineseLanguageFile
  #define ChineseLanguageFile "compiler:Languages\ChineseSimplified.isl"
#endif

[Setup]
AppId={{B3585588-7BF7-4938-BBA8-479AE30B7E55}
AppName=可乐
AppVersion={#AppVersion}
AppPublisher=Kele Companion contributors
AppPublisherURL=https://github.com/zzy877/kele-companion
AppSupportURL=https://github.com/zzy877/kele-companion/issues
DefaultDirName={localappdata}\Programs\KeleCompanion
DefaultGroupName=可乐
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputDir}
OutputBaseFilename=Kele-Setup-{#AppVersion}-windows-x64
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\Kele.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
AppMutex=KeleCompanionAppRunning
CloseApplications=yes
RestartApplications=no
LicenseFile={#SourceDir}\_internal\LICENSE
SetupLogging=yes

[Languages]
Name: "chinesesimp"; MessagesFile: "{#ChineseLanguageFile}"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\可乐"; Filename: "{app}\Kele.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\可乐 App"; Filename: "{app}\Kele.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\Kele.exe"; Description: "打开可乐"; Flags: nowait postinstall skipifsilent

; No private profile/data directory appears in Files or UninstallDelete.
; Inno removes its installed files, leaving %LOCALAPPDATA%\KeleCompanion untouched.

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Item: TFindRec;
  Shell, Link: Variant;
  LinkPath, OurExecutable: String;
begin
  if CurUninstallStep <> usUninstall then Exit;
  OurExecutable := ExpandConstant('{app}\Kele.exe');
  try
    Shell := CreateOleObject('WScript.Shell');
    if FindFirst(ExpandConstant('{userstartup}\Kele-*.lnk'), Item) then begin
      try
        repeat
          LinkPath := ExpandConstant('{userstartup}\') + Item.Name;
          Link := Shell.CreateShortcut(LinkPath);
          { Remove only startup links whose actual target is this installation. }
          if CompareText(Link.TargetPath, OurExecutable) = 0 then DeleteFile(LinkPath);
        until not FindNext(Item);
      finally
        FindClose(Item);
      end;
    end;
  except
    Log('Optional application startup shortcut cleanup was unavailable.');
  end;
end;
