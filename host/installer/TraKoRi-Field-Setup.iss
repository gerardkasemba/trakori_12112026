; TraKoRi Field Tool installer. A technician runs this on their own laptop.
; It does not install the office host or a Windows service.

#define AppName "TraKoRi Field Tool"
#define AppVersion "1.0.0"

[Setup]
AppId=TraKoRiField
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=TraKoRi
DefaultDirName={localappdata}\TraKoRi Field
DefaultGroupName={#AppName}
OutputDir=..\dist
OutputBaseFilename=TraKoRi-Field-Setup
SetupIconFile=..\trakori\static\trakori.ico
WizardImageFile=field-wizard-side.bmp
WizardSmallImageFile=field-wizard-mark.bmp
WizardStyle=modern
WizardSizePercent=140
WizardImageStretch=yes
Compression=lzma2/fast
SolidCompression=no
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64
DisableDirPage=yes
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\TraKoRiField.exe
CloseApplications=yes
CloseApplicationsFilter=TraKoRiField.exe
RestartApplications=no
UsePreviousAppDir=yes
LicenseFile=FIELD-EULA.txt

[Files]
Source: "..\dist\TraKoRiField\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "FIELD-EULA.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "field-wizard-side.bmp"; DestDir: "{app}"; Flags: ignoreversion
Source: "field-wizard-mark.bmp"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\TraKoRi Field Tool"; Filename: "{app}\TraKoRiField.exe"; IconFilename: "{app}\TraKoRiField.exe"
Name: "{autodesktop}\TraKoRi Field Tool"; Filename: "{app}\TraKoRiField.exe"

[Run]
Filename: "{app}\TraKoRiField.exe"; Description: "Open TraKoRi Field Tool"; Flags: nowait postinstall skipifsilent

[Messages]
WelcomeLabel1=TraKoRi Field Tool
WelcomeLabel2=This installs the free Field Tool on this laptop. It does not replace or stop the TraKoRi office Host. Read the agreement, then continue. The tool opens in a browser on this computer. A pull or push needs internet and a Field Tool key.
LicenseLabel=Please read the TraKoRi Field Tool agreement.
LicenseLabel3=You must accept the agreement before setup can continue.
FinishedHeadingLabel=TraKoRi Field Tool is ready
FinishedLabel=The Field Tool opens in your browser. The office Host on this computer is unchanged.

[Code]
var
  UninstallCmd: String;
  AlreadyPage: TWizardPage;
  UpdateRadio: TNewRadioButton;
  RemoveRadio: TNewRadioButton;

function InstalledUninstall: String;
var
  Value: String;
  Folder: String;
begin
  Result := '';
  if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\TraKoRiField_is1', 'UninstallString', Value) then
    Result := RemoveQuotes(Value)
  else if RegQueryStringValue(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\TraKoRiField_is1', 'UninstallString', Value) then
    Result := RemoveQuotes(Value);
  if Result <> '' then
    Exit;
  Folder := ExpandConstant('{localappdata}\TraKoRi Field');
  if FileExists(Folder + '\unins000.exe') then
    Result := Folder + '\unins000.exe'
  else if FileExists(Folder + '\TraKoRiField.exe') then
    Result := 'installed';
end;

procedure ChoiceChanged(Sender: TObject);
begin
  if (RemoveRadio <> nil) and RemoveRadio.Checked then
    WizardForm.NextButton.Caption := 'Uninstall'
  else
    WizardForm.NextButton.Caption := 'Update';
end;

procedure InitializeWizard;
var
  Note: TNewStaticText;
begin
  UninstallCmd := InstalledUninstall;
  if UninstallCmd = '' then
    Exit;

  AlreadyPage := CreateCustomPage(wpWelcome,
    'TraKoRi Field Tool is already installed',
    'This laptop already has the Field Tool. Update replaces the Field Tool only. The office Host stays as it is.');
  UpdateRadio := TNewRadioButton.Create(AlreadyPage);
  UpdateRadio.Parent := AlreadyPage.Surface;
  UpdateRadio.Caption := 'Update (recommended)';
  UpdateRadio.Left := 0;
  UpdateRadio.Top := ScaleY(16);
  UpdateRadio.Width := AlreadyPage.SurfaceWidth;
  UpdateRadio.Checked := True;
  UpdateRadio.OnClick := @ChoiceChanged;

  RemoveRadio := TNewRadioButton.Create(AlreadyPage);
  RemoveRadio.Parent := AlreadyPage.Surface;
  RemoveRadio.Caption := 'Uninstall';
  RemoveRadio.Left := 0;
  RemoveRadio.Top := UpdateRadio.Top + ScaleY(36);
  RemoveRadio.Width := AlreadyPage.SurfaceWidth;
  RemoveRadio.OnClick := @ChoiceChanged;

  Note := TNewStaticText.Create(AlreadyPage);
  Note.Parent := AlreadyPage.Surface;
  Note.Caption := 'Update replaces the Field Tool in its own folder. It does not replace or stop the TraKoRi office Host.';
  Note.Left := 0;
  Note.Top := RemoveRadio.Top + ScaleY(40);
  Note.Width := AlreadyPage.SurfaceWidth;
  Note.Height := ScaleY(48);
  Note.AutoSize := False;
  Note.WordWrap := True;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (UninstallCmd <> '') and (PageID = wpWelcome);
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if (AlreadyPage <> nil) and (CurPageID = AlreadyPage.ID) then
    ChoiceChanged(nil);
  if (CurPageID = wpReady) and (UninstallCmd <> '') then
  begin
    WizardForm.ReadyLabel.Caption := 'Setup will update the Field Tool in its own folder. The office Host on this computer stays as it is.';
    WizardForm.NextButton.Caption := 'Update';
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
  if (AlreadyPage = nil) or (CurPageID <> AlreadyPage.ID) or (not RemoveRadio.Checked) then
    Exit;
  if MsgBox('Remove the Field Tool from this laptop? The office Host will stay.', mbConfirmation, MB_YESNO) <> IDYES then
  begin
    Result := False;
    Exit;
  end;
  if (UninstallCmd <> '') and (UninstallCmd <> 'installed') then
    Exec(UninstallCmd, '/SILENT', '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
  WizardForm.Close;
  Result := False;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
  Target: String;
  HostFolder: String;
begin
  Target := ExpandConstant('{app}');
  HostFolder := ExpandConstant('{autopf}\TraKoRi');
  if (CompareText(Target, HostFolder) = 0) or FileExists(Target + '\TraKoRiEngine.exe') then
  begin
    Result := 'The Field Tool does not install over the TraKoRi office Host.';
    Exit;
  end;
  Exec('taskkill.exe', '/IM TraKoRiField.exe /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := '';
end;
