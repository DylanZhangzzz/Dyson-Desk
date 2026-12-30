Unicode true
RequestExecutionLevel user
ManifestDPIAware true
!include MUI2.nsh
!include LogicLib.nsh
!include x64.nsh

!define PRODUCT "Dyson Desk"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\DysonDesk"
!define STAGE "..\dist\DysonDesk"
Name "${PRODUCT}"
OutFile "..\dist\Dyson-Desk-Setup-x64.exe"
InstallDir "$LOCALAPPDATA\Programs\Dyson Desk"
SetCompressor /SOLID zlib
SetDatablockOptimize on
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${PRODUCT}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "FileDescription" "Dyson Desk per-user installer"
VIAddVersionKey "LegalCopyright" "Copyright (c) 2026 DylanZhangzzz"
!define MUI_ICON "..\build\desk.ico"
!define MUI_UNICON "..\build\desk.ico"
!define MUI_WELCOMEPAGE_TITLE "Install Dyson Desk"
!define MUI_WELCOMEPAGE_TEXT "Unofficial desktop controls for the Dyson Solarcycle Morph CD06.$\r$\n$\r$\nSetup installs the application for your Windows account. Python is included.$\r$\n$\r$\nFirst pairing requires a separate app authorization code and your MyDyson account. Neither is included. Close any running copy before installing."
!define MUI_FINISHPAGE_RUN "$INSTDIR\DysonDesk.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Open Dyson Desk"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "SimpChinese"

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "Dyson Desk requires 64-bit Windows."
    Abort
  ${EndIf}
FunctionEnd

!macro CheckClosed program
  ${If} ${FileExists} "$INSTDIR\${program}"
    ClearErrors
    FileOpen $1 "$INSTDIR\${program}" a
    ${If} ${Errors}
      MessageBox MB_ICONSTOP|MB_OK "Quit Dyson Desk and close the command-line tool, then try again." /SD IDOK
      SetErrorLevel 2
      Abort
    ${EndIf}
    FileClose $1
  ${EndIf}
!macroend

Section "Dyson Desk"
  !insertmacro CheckClosed "DysonDesk.exe"
  !insertmacro CheckClosed "dyson-desk-cli.exe"
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${STAGE}\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Dyson Desk.lnk" "$INSTDIR\DysonDesk.exe"
  WriteRegStr HKCU "${KEY}" "DisplayName" "${PRODUCT}"
  WriteRegStr HKCU "${KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${KEY}" "DisplayIcon" "$INSTDIR\DysonDesk.exe"
  WriteRegStr HKCU "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${KEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  !insertmacro CheckClosed "DysonDesk.exe"
  !insertmacro CheckClosed "dyson-desk-cli.exe"
  ; Keep the registration and uninstaller available if any file is locked.
  ClearErrors
  !include "..\build\uninstall-files.nsh"
  ${If} ${Errors}
    MessageBox MB_ICONSTOP|MB_OK "Some files are in use. Close the app and retry uninstalling." /SD IDOK
    SetErrorLevel 2
    Abort
  ${EndIf}
  !include "..\build\uninstall-dirs.nsh"
  ReadRegStr $0 HKCU "${KEY}" "InstallLocation"
  ${If} $0 == $INSTDIR
    Delete "$SMPROGRAMS\Dyson Desk.lnk"
    DeleteRegKey HKCU "${KEY}"
  ${EndIf}
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
