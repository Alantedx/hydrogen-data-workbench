!define PRODUCT_NAME "HYDROGEN_EXE"
!define PRODUCT_VERSION "1.0.0"
!define PRODUCT_PUBLISHER "HYDROGEN"
!define PRODUCT_WEB_SITE ""
!define PRODUCT_DIR_REGKEY "Software\Microsoft\Windows\CurrentVersion\App Paths\HYDROGEN_EXE.exe"
!define PRODUCT_UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCT_NAME}"

Name "${PRODUCT_NAME} ${PRODUCT_VERSION}"
OutFile "C:\Users\1\Desktop\HYDROGEN_EXE_Setup.exe"
InstallDir "$PROGRAMFILES64\HYDROGEN_EXE"
InstallDirRegKey HKLM "${PRODUCT_DIR_REGKEY}" ""
RequestExecutionLevel admin

Section "Install"
  SetOutPath "$INSTDIR"
  File "dist\HYDROGEN_EXE.exe"

  CreateDirectory "$SMPROGRAMS\HYDROGEN_EXE"
  CreateShortCut "$SMPROGRAMS\HYDROGEN_EXE\HYDROGEN_EXE.lnk" "$INSTDIR\HYDROGEN_EXE.exe"
  CreateShortCut "$DESKTOP\HYDROGEN_EXE.lnk" "$INSTDIR\HYDROGEN_EXE.exe"

  WriteUninstaller "$INSTDIR\uninst.exe"
  WriteRegStr HKLM "${PRODUCT_DIR_REGKEY}" "" "$INSTDIR\HYDROGEN_EXE.exe"
  WriteRegStr HKLM "${PRODUCT_UNINST_KEY}" "DisplayName" "$(^Name)"
  WriteRegStr HKLM "${PRODUCT_UNINST_KEY}" "UninstallString" "$INSTDIR\uninst.exe"
  WriteRegStr HKLM "${PRODUCT_UNINST_KEY}" "DisplayVersion" "${PRODUCT_VERSION}"
  WriteRegStr HKLM "${PRODUCT_UNINST_KEY}" "Publisher" "${PRODUCT_PUBLISHER}"
SectionEnd

Section "Uninstall"
  Delete "$INSTDIR\HYDROGEN_EXE.exe"
  Delete "$INSTDIR\uninst.exe"
  RMDir "$INSTDIR"

  Delete "$SMPROGRAMS\HYDROGEN_EXE\HYDROGEN_EXE.lnk"
  RMDir "$SMPROGRAMS\HYDROGEN_EXE"
  Delete "$DESKTOP\HYDROGEN_EXE.lnk"

  DeleteRegKey HKLM "${PRODUCT_DIR_REGKEY}"
  DeleteRegKey HKLM "${PRODUCT_UNINST_KEY}"
SectionEnd
