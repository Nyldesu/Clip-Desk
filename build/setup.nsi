Unicode true
Target amd64-unicode
!define VER "2.2.0"
!define KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Clip Desk"
!include MUI2.nsh
!include FileFunc.nsh
!include x64.nsh
Name "Clip Desk"
OutFile "out\Clip Desk Setup.exe"
InstallDir "$PROGRAMFILES64\Clip Desk"
InstallDirRegKey HKLM "${KEY}" "InstallLocation"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
ManifestDPIAware true
BrandingText "Clip Desk ${VER}"
VIProductVersion "${VER}.0"
VIAddVersionKey "ProductName" "Clip Desk"
VIAddVersionKey "FileDescription" "Clip Desk Setup"
VIAddVersionKey "FileVersion" "${VER}"
VIAddVersionKey "ProductVersion" "${VER}"
VIAddVersionKey "LegalCopyright" ""
!define MUI_ICON "..\launcher\app.ico"
!define MUI_UNICON "..\launcher\app.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "side.bmp"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_TEXT "Clip Desk is installed, with a shortcut on your desktop.$\r$\n$\r$\nIf you used the zip version, open Settings, Storage in Clip Desk to bring over your videos and settings."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "Open Clip Desk"
!define MUI_FINISHPAGE_RUN_FUNCTION Open
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; through Explorer, so the app runs as the person and not as administrator
Function Open
  Exec '"$WINDIR\explorer.exe" "$INSTDIR\Clip Desk.exe"'
FunctionEnd

!macro CLOSED un
Function ${un}Closed
  again:
  FindWindow $0 "ClipDeskWindow"
  StrCmp $0 0 ok
  MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION "Clip Desk is open. Close it, then select OK." /SD IDCANCEL IDOK again
  SetErrorLevel 2
  Quit
  ok:
FunctionEnd
!macroend
!insertmacro CLOSED ""
!insertmacro CLOSED "un."

; only what this installer put there, in case the folder holds something else
!macro CLEAR
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "$INSTDIR\web"
  Delete "$INSTDIR\app.py"
  Delete "$INSTDIR\engine.py"
  Delete "$INSTDIR\README.txt"
  Delete "$INSTDIR\installed.txt"
  Delete "$INSTDIR\Clip Desk.exe"
!macroend

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "Clip Desk needs 64-bit Windows." /SD IDOK
    Abort
  ${EndIf}
  SetRegView 64
  ReadRegStr $0 HKLM "${KEY}" "InstallLocation"
  StrCmp $0 "" +2
  StrCpy $INSTDIR $0
FunctionEnd
Function un.onInit
  SetRegView 64
FunctionEnd

Section
  Call Closed
  SetShellVarContext all
  !insertmacro CLEAR
  SetOutPath "$INSTDIR"
  File /r "out\files\*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\Clip Desk.lnk" "$INSTDIR\Clip Desk.exe"
  CreateShortcut "$SMPROGRAMS\Clip Desk.lnk" "$INSTDIR\Clip Desk.exe"
  WriteRegStr HKLM "${KEY}" "DisplayName" "Clip Desk"
  WriteRegStr HKLM "${KEY}" "DisplayVersion" "${VER}"
  WriteRegStr HKLM "${KEY}" "DisplayIcon" "$INSTDIR\Clip Desk.exe"
  WriteRegStr HKLM "${KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "${KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKLM "${KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD HKLM "${KEY}" "EstimatedSize" $0
SectionEnd

Section "Uninstall"
  Call un.Closed
  SetShellVarContext all
  !insertmacro CLEAR
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$DESKTOP\Clip Desk.lnk"
  Delete "$SMPROGRAMS\Clip Desk.lnk"
  DeleteRegKey HKLM "${KEY}"
  SetShellVarContext current
  IfFileExists "$LOCALAPPDATA\Clip Desk\*.*" 0 done
  MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Delete your Clip Desk settings, previews and speech model too?$\r$\n$\r$\nClips you've saved and your original videos stay either way. Videos you dragged into Clip Desk are copies, and those are deleted." /SD IDNO IDNO done
  RMDir /r "$LOCALAPPDATA\Clip Desk"
  done:
SectionEnd
