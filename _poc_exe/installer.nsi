; MoAn installer (NSIS 3). Script kept ASCII (ACP-safe); Chinese UI comes from SimpChinese.nlf
!define APP_NAME "MoAn"
!define APP_TITLE "MoAn Novel Studio"
!define APP_VERSION "0.1.0"
!define APP_EXE "MoAn.exe"
!define APP_ICON "moan.ico"
; Default dist dir: dist93 (auto next-chapter card + short expansion + setting candidates)
; Override: makensis /DDIST_DIR=distXX installer.nsi
; Never default to an older dist again; old installers stay in _old.
!ifndef DIST_DIR
  !define DIST_DIR "dist100"
!endif
!if /FileExists "${DIST_DIR}\MoAn\MoAn.exe"
!else
  !error "DIST_DIR=${DIST_DIR} has no MoAn.exe; refusing to pack a stale build"
!endif

Name "${APP_TITLE}"
OutFile "MoAn-Setup-${APP_VERSION}.exe"
Icon "${APP_ICON}"
UninstallIcon "${APP_ICON}"
InstallDir "$LOCALAPPDATA\Programs\MoAn"
InstallDirRegKey HKCU "Software\MoAn" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma

LoadLanguageFile "${NSISDIR}\Contrib\Language files\SimpChinese.nlf"

Page directory
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles

Section "Main"
  SetOutPath "$INSTDIR"
  ; P2-07: on upgrade, stale frontend assets from the previous build stay behind.
  ; Wipe only the bundled frontend dist; user data lives in %LOCALAPPDATA%\MoAn.
  RMDir /r "$INSTDIR\_internal\frontend\dist"
  File /r "${DIST_DIR}\MoAn\*.*"

  CreateDirectory "$SMPROGRAMS\${APP_TITLE}"
  CreateShortcut "$SMPROGRAMS\${APP_TITLE}\${APP_TITLE}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0
  CreateShortcut "$DESKTOP\${APP_TITLE}.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0

  WriteRegStr HKCU "Software\MoAn" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MoAn" "DisplayName" "${APP_TITLE}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MoAn" "UninstallString" "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MoAn" "DisplayVersion" "${APP_VERSION}"
  WriteUninstaller "$INSTDIR\uninstall.exe"
SectionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\${APP_TITLE}\${APP_TITLE}.lnk"
  RMDir "$SMPROGRAMS\${APP_TITLE}"
  Delete "$DESKTOP\${APP_TITLE}.lnk"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "Software\MoAn"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\MoAn"
  ; Keep %LOCALAPPDATA%\MoAn (user data / manuscripts)
SectionEnd







