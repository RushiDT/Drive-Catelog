; Inno Setup Script for Drive Catalog Manager
; Download Inno Setup from: https://jrsoftware.org/isdl.php

[Setup]
AppId={{8A84DB5F-D228-4775-B15E-CC6FDFDA0A98}
AppName=Drive Catalog Manager
AppVersion=1.1
CloseApplications=yes
AppPublisher=Rushikesh
DefaultDirName={autopf}\Drive Catalog Manager
DefaultGroupName=Drive Catalog Manager
UninstallDisplayIcon={app}\app.exe
Compression=lzma2
SolidCompression=yes
OutputDir=installer
OutputBaseFilename=DriveCatalogSetup
SetupIconFile=app.ico

[Files]
Source: "dist\app.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "dist\settings.json"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Drive Catalog Manager"; Filename: "{app}\app.exe"
Name: "{autodesktop}\Drive Catalog Manager"; Filename: "{app}\app.exe"

[Run]
Filename: "{app}\app.exe"; Description: "Launch Drive Catalog Manager"; Flags: nowait postinstall skipifsilent runasoriginaluser
