; TraKoRi designated-host installer.
; Build with installer\build.ps1. The download a company runs is TraKoRi-Host-Setup.exe.
; installer\build.ps1 signs the program and this installer with Azure Artifact Signing.

#define AppName "TraKoRi"
#define AppVersion "1.0.0"

[Setup]
AppId=TraKoRi
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=TraKoRi
DefaultDirName={autopf}\TraKoRi
DefaultGroupName={#AppName}
OutputDir=..\dist
OutputBaseFilename=TraKoRi-Host-Setup
SetupIconFile=..\trakori\static\trakori.ico
WizardImageFile=wizard-side.bmp
WizardSmallImageFile=wizard-mark.bmp
WizardStyle=modern
WizardSizePercent=140
Compression=lzma2/fast
SolidCompression=no
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64
DisableDirPage=yes
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\TraKoRiEngine.exe
CloseApplications=no
UsePreviousAppDir=yes
LicenseFile=EULA.txt

[Files]
Source: "..\dist\TraKoRiEngine\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "install_host.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "uninstall_host.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "lock_data.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "EULA.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "wizard-dashboard.bmp"; Flags: dontcopy
Source: "stop_host.cmd"; DestDir: "{app}"; Flags: ignoreversion
Source: "stop_host.cmd"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\TraKoRi"; Filename: "{app}\TraKoRiEngine.exe"
Name: "{autodesktop}\TraKoRi"; Filename: "{app}\TraKoRiEngine.exe"

[UninstallRun]
Filename: "{app}\uninstall_host.cmd"; Flags: runhidden waituntilterminated

[Messages]
WelcomeLabel1=Set up this office PC
WelcomeLabel2=TraKoRi runs on this computer and shares the copiers with the rest of the office. The picture is the office dashboard. When setup finishes, TraKoRi opens.
FinishedHeadingLabel=TraKoRi is ready
FinishedLabel=The office host is starting.%n%nTraKoRi is opening on this PC.

[Code]
var
  UninstallCmd: String;
  AlreadyPage: TWizardPage;
  UpdateRadio: TNewRadioButton;
  RemoveRadio: TNewRadioButton;
  Dashboard: TBitmapImage;
  InstallStarted: Boolean;
  InstallFinished: Boolean;

function InstalledUninstall: String;
var
  Value: String;
begin
  Result := '';
  if RegQueryStringValue(HKLM, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\TraKoRi_is1', 'UninstallString', Value) then
    Result := RemoveQuotes(Value);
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
  ExtractTemporaryFile('wizard-dashboard.bmp');
  Dashboard := TBitmapImage.Create(WizardForm);
  Dashboard.Bitmap.LoadFromFile(ExpandConstant('{tmp}\wizard-dashboard.bmp'));
  Dashboard.Stretch := True;
  Dashboard.Visible := False;

  if UninstallCmd = '' then
    Exit;

  AlreadyPage := CreateCustomPage(wpWelcome,
    'TraKoRi is already installed',
    'This PC already has TraKoRi. Update is recommended. It keeps the copiers and settings. Uninstall removes the program.');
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
  Note.Caption := 'Update replaces the program in the same folder. Uninstall removes TraKoRi from this PC.';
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
var
  PageWidth, ImgHeight: Integer;
begin
  if Dashboard <> nil then
    Dashboard.Visible := CurPageID = wpInstalling;
  if (CurPageID = wpInstalling) and (Dashboard <> nil) then
  begin
    PageWidth := WizardForm.InstallingPage.Width;
    ImgHeight := PageWidth * Dashboard.Bitmap.Height div Dashboard.Bitmap.Width;
    if ImgHeight > WizardForm.InstallingPage.Height - ScaleY(80) then
      ImgHeight := WizardForm.InstallingPage.Height - ScaleY(80);
    Dashboard.Parent := WizardForm.InstallingPage;
    Dashboard.SetBounds(0, 0, PageWidth, ImgHeight);
    WizardForm.StatusLabel.Top := ImgHeight + ScaleY(8);
    WizardForm.FilenameLabel.Top := WizardForm.StatusLabel.Top + WizardForm.StatusLabel.Height + ScaleY(2);
    WizardForm.ProgressGauge.Top := WizardForm.FilenameLabel.Top + WizardForm.FilenameLabel.Height + ScaleY(8);
    WizardForm.ProgressGauge.Left := 0;
    WizardForm.ProgressGauge.Width := PageWidth;
  end;
  if (AlreadyPage <> nil) and (CurPageID = AlreadyPage.ID) then
    ChoiceChanged(nil);
  if (CurPageID = wpReady) and (UninstallCmd <> '') then
  begin
    WizardForm.ReadyLabel.Caption := 'Setup will update TraKoRi in the same folder. Copiers and settings on this PC stay.';
    WizardForm.NextButton.Caption := 'Update';
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Result := '';
  NeedsRestart := False;
  InstallStarted := True;
  ExtractTemporaryFile('stop_host.cmd');
  Exec(ExpandConstant('{tmp}\stop_host.cmd'), '', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if CurStep <> ssPostInstall then
    Exit;
  WizardForm.StatusLabel.Caption := 'Starting TraKoRi';
  if (not Exec(ExpandConstant('{app}\install_host.cmd'), '', '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
  begin
    WizardForm.FinishedHeadingLabel.Caption := 'TraKoRi did not start';
    WizardForm.FinishedLabel.Caption := 'The program was copied, but the Windows service did not start. Run this setup again and choose Update.';
    MsgBox('TraKoRi was copied, but the service did not start. Run this setup again and choose Update.', mbError, MB_OK);
    Exit;
  end;
  InstallFinished := True;
  ExecAsOriginalUser(ExpandConstant('{app}\TraKoRiEngine.exe'), '', ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, ResultCode);
end;

procedure DeinitializeSetup;
var
  ResultCode: Integer;
begin
  // A cancelled update disables the service before files are copied. Put the old one back.
  if (not InstallStarted) or InstallFinished or (UninstallCmd = '') then
    Exit;
  Exec(ExpandConstant('{sys}\sc.exe'), 'config TraKoRiService start= auto', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\sc.exe'), 'start TraKoRiService', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  ResultCode: Integer;
begin
  Result := True;
  if (AlreadyPage = nil) or (CurPageID <> AlreadyPage.ID) or (not RemoveRadio.Checked) then
    Exit;
  if MsgBox('Remove TraKoRi from this PC?', mbConfirmation, MB_YESNO) <> IDYES then
  begin
    Result := False;
    Exit;
  end;
  Exec(UninstallCmd, '/SILENT', '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
  WizardForm.Close;
  Result := False;
end;
