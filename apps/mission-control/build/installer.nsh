; theStudio Console -- custom NSIS pages and hooks.
;
; Included by electron-builder (package.json build.nsis.include). Operator
; decisions of 2026-09-27 (docs/ELECTRON_INSTALLER.md):
;   * Docker Desktop: check and guide -- never install third-party software.
;   * Closing the window keeps the studio running in the tray (app side).
;   * Start with Windows: OFF by default, opt-in checkbox on the finish page.
;   * Uninstall: KEEP data by default; removing everything is an explicit,
;     twice-confirmed choice because the data includes audit evidence under
;     legal hold.
;   * Backups (output\backups) outlive even that, unless their own box is ticked.
;
; The uninstaller never runs Docker itself: it asks the app, run as plain Node
; (ELECTRON_RUN_AS_NODE=1), to execute resources\maintenance\maintenance.js,
; whose progress lines stream into the uninstall log.

!include nsDialogs.nsh
!include LogicLib.nsh

; Must equal AUTOSTART_NAME in electron/main.ts: one registry value, one setting.
!define FACTORY_AUTOSTART_NAME "com.thestudio.console"
!define FACTORY_RUN_KEY "Software\Microsoft\Windows\CurrentVersion\Run"
!define FACTORY_STARTUP_APPROVED_KEY "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
!define FACTORY_DOCKER_URL "https://docs.docker.com/desktop/setup/install/windows-install/"

; Installer and uninstaller are compiled in separate passes with warnings as
; errors, so each pass declares only what it uses. Declared at file level: this
; file is included before any page is defined.
!ifdef BUILD_UNINSTALLER
  Var FactoryKeepRadio
  Var FactoryRemoveRadio
  Var FactoryRemoveData
  Var FactoryBackupsBox
  Var FactoryRemoveBackups
!else
  Var FactoryPrereqDialog
  Var FactoryDockerLabel
  Var FactoryWslLabel
  Var FactoryHintLabel
!endif

; ---------------------------------------------------------------------------
; Installer: prerequisites page (after the install-location page)
; ---------------------------------------------------------------------------
; Page functions are defined inside the page macro: electron-builder inserts it
; after Modern UI is loaded, which MUI_HEADER_TEXT needs.
!macro customPageAfterChangeDir
Function FactoryPrereqPage
  ${If} ${isUpdated}
    Abort ; an update keeps the machine it already runs on
  ${EndIf}
  ${If} ${Silent}
    Abort ; silent install skips custom UI dialog
  ${EndIf}
  !insertmacro MUI_HEADER_TEXT "Prerequisites" "theStudio runs its services in Docker Desktop."
  nsDialogs::Create 1018
  Pop $FactoryPrereqDialog
  ${If} $FactoryPrereqDialog == error
    Abort
  ${EndIf}

  ${NSD_CreateLabel} 0 0 100% 24u "theStudio needs Docker Desktop with the WSL 2 backend. This installer checks for it but never installs third-party software for you."
  Pop $0
  ${NSD_CreateLabel} 0 32u 100% 12u ""
  Pop $FactoryDockerLabel
  ${NSD_CreateLabel} 0 48u 100% 12u ""
  Pop $FactoryWslLabel

  ${NSD_CreateButton} 0 70u 110u 16u "Get Docker Desktop"
  Pop $0
  ${NSD_OnClick} $0 FactoryOpenDockerDownload
  ${NSD_CreateButton} 118u 70u 70u 16u "Re-check"
  Pop $0
  ${NSD_OnClick} $0 FactoryRecheck

  ${NSD_CreateLabel} 0 96u 100% 36u "You can continue now and install Docker Desktop later: on first launch theStudio checks again and shows a status window while it downloads its services (several GB the first time)."
  Pop $FactoryHintLabel

  Call FactoryRefreshPrereqs
  nsDialogs::Show
FunctionEnd

Function FactoryPrereqLeave
FunctionEnd

  Page custom FactoryPrereqPage FactoryPrereqLeave
!macroend


!ifndef BUILD_UNINSTALLER

; Sets $0 to "running", "installed" or "missing".
Function FactoryDockerState
  ${If} ${FileExists} "$PROGRAMFILES64\Docker\Docker\Docker Desktop.exe"
    StrCpy $0 "installed"
  ${Else}
    StrCpy $0 "missing"
  ${EndIf}
FunctionEnd

; Sets $0 to "ok" or "missing".
Function FactoryWslState
  ${If} ${FileExists} "$WINDIR\System32\wsl.exe"
    StrCpy $0 "ok"
  ${ElseIf} ${FileExists} "$WINDIR\Sysnative\wsl.exe"
    StrCpy $0 "ok"
  ${ElseIf} ${FileExists} "$SYSDIR\wsl.exe"
    StrCpy $0 "ok"
  ${Else}
    StrCpy $0 "missing"
  ${EndIf}
FunctionEnd

Function FactoryRefreshPrereqs
  Call FactoryDockerState
  ${If} $0 == "running"
    ${NSD_SetText} $FactoryDockerLabel "Docker Desktop:  installed and running  (OK)"
  ${ElseIf} $0 == "installed"
    ${NSD_SetText} $FactoryDockerLabel "Docker Desktop:  installed, not running -- start it before first launch"
  ${Else}
    ${NSD_SetText} $FactoryDockerLabel "Docker Desktop:  NOT INSTALLED -- required to run theStudio"
  ${EndIf}
  Call FactoryWslState
  ${If} $0 == "ok"
    ${NSD_SetText} $FactoryWslLabel "WSL 2:  available  (OK)"
  ${Else}
    ${NSD_SetText} $FactoryWslLabel "WSL 2:  not detected -- Docker Desktop's installer can enable it"
  ${EndIf}
FunctionEnd

Function FactoryOpenDockerDownload
  ExecShell "open" "${FACTORY_DOCKER_URL}"
FunctionEnd

Function FactoryRecheck
  Call FactoryRefreshPrereqs
FunctionEnd


!endif ; !BUILD_UNINSTALLER

; Deletes the pages that Next (the console's web server) kept in the program folder APP. Versions
; up to 2.4.0 write them. Their paths can pass Windows' limit of 260 characters, which NSIS can't
; delete, and then the old version can't be removed. "\\?\" lifts the limit for cmd's rd.
!define FACTORY_PAGE_CACHE "resources\app.asar.unpacked\.next\standalone\.next\server\route-cache"
!macro factoryClearPageCache APP
  ${If} ${FileExists} "${APP}\${FACTORY_PAGE_CACHE}\*.*"
    nsExec::Exec '"$SYSDIR\cmd.exe" /d /c rd /s /q "\\?\${APP}\${FACTORY_PAGE_CACHE}"'
    Pop $R9
  ${EndIf}
!macroend

; A version without electron/upgrade.ts kept nothing to go back to, and the installer is about to remove it.
; So this copies what the update needs for that (electron/upgrade.ts reads it): the Compose
; files, the version and its own installer. Later versions keep these themselves
; (upgrade\good), and nothing is copied. Runs as the person, before any elevation.
!macro customInit
  Push $0
  Push $R9
  ; Also in the elevated copy of the installer: only that one may change an install for everyone.
  ReadRegStr $0 HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation
  ${If} $0 != ""
    !insertmacro factoryClearPageCache "$0"
  ${EndIf}
  ReadRegStr $0 HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation
  ${If} $0 != ""
    !insertmacro factoryClearPageCache "$0"
  ${EndIf}
  Pop $R9
  Pop $0
  ${IfNot} ${UAC_IsInnerInstance}
    Push $0
    Push $1
    Push $2
    SetShellVarContext current
    ReadRegStr $0 HKCU "${INSTALL_REGISTRY_KEY}" InstallLocation
    ReadRegStr $1 HKCU "${UNINSTALL_REGISTRY_KEY}" DisplayVersion
    ${If} $0 == ""
      ReadRegStr $0 HKLM "${INSTALL_REGISTRY_KEY}" InstallLocation
      ReadRegStr $1 HKLM "${UNINSTALL_REGISTRY_KEY}" DisplayVersion
    ${EndIf}
    StrCpy $2 "$APPDATA\${PRODUCT_NAME}\upgrade"
    ${If} $0 != ""
    ${AndIf} $1 != ""
    ${AndIf} ${FileExists} "$0\resources\deploy\docker-compose.yaml"
    ${AndIfNot} ${FileExists} "$2\good\build.json"
    ${AndIfNot} ${FileExists} "$2\installed\version.txt"
      CreateDirectory "$2\installed\deploy"
      ClearErrors
      CopyFiles /SILENT "$0\resources\deploy\*.*" "$2\installed\deploy"
      ${IfNot} ${Errors}
        ${If} ${FileExists} "$LOCALAPPDATA\${APP_INSTALLER_STORE_FILE}"
          CopyFiles /SILENT "$LOCALAPPDATA\${APP_INSTALLER_STORE_FILE}" "$2\installed\installer.exe"
        ${EndIf}
        ; Last: it says that the copy is whole.
        FileOpen $0 "$2\installed\version.txt" w
        FileWrite $0 $1
        FileClose $0
      ${EndIf}
      ClearErrors
    ${EndIf}
    ${If} $installMode == "all"
      SetShellVarContext all
    ${EndIf}
    Pop $2
    Pop $1
    Pop $0
  ${EndIf}
!macroend

!macro customInstall
  ; The uninstall shortcut passes the mode this copy was installed in, so it
  ; never asks about (or looks for) the other one.
  ${If} $installMode == "all"
    StrCpy $0 "/allusers"
  ${Else}
    StrCpy $0 "/currentuser"
  ${EndIf}
  CreateShortCut "$DESKTOP\${SHORTCUT_NAME}.lnk" "$INSTDIR\${APP_EXECUTABLE_FILENAME}" "" "$INSTDIR\${APP_EXECUTABLE_FILENAME}" 0
  CreateShortCut "$DESKTOP\Uninstall ${SHORTCUT_NAME}.lnk" "$INSTDIR\${UNINSTALL_FILENAME}" "$0" "$INSTDIR\${UNINSTALL_FILENAME}" 0
  ${If} ${FileExists} "$PROFILE\Desktop"
    CreateShortCut "$PROFILE\Desktop\${SHORTCUT_NAME}.lnk" "$INSTDIR\${APP_EXECUTABLE_FILENAME}" "" "$INSTDIR\${APP_EXECUTABLE_FILENAME}" 0
    CreateShortCut "$PROFILE\Desktop\Uninstall ${SHORTCUT_NAME}.lnk" "$INSTDIR\${UNINSTALL_FILENAME}" "$0" "$INSTDIR\${UNINSTALL_FILENAME}" 0
  ${EndIf}
  ; Clean up orphaned all-users uninstall entry if its executable was removed.
  ${IfNot} ${FileExists} "$PROGRAMFILES64\${PRODUCT_NAME}\${APP_EXECUTABLE_FILENAME}"
    DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\Uninstall\${UNINSTALL_APP_KEY}"
  ${EndIf}
!macroend

; ---------------------------------------------------------------------------
; Installer: finish page with run-now and opt-in "Start with Windows"
; ---------------------------------------------------------------------------
!macro customFinishPage
  Function FactoryStartApp
    ${if} ${isUpdated}
      StrCpy $1 "--updated"
    ${else}
      StrCpy $1 ""
    ${endif}
    ${StdUtils.ExecShellAsUser} $0 "$launchLink" "open" "$1"
  FunctionEnd

  Function FactoryEnableAutostart
    WriteRegStr HKCU "${FACTORY_RUN_KEY}" "${FACTORY_AUTOSTART_NAME}" '"$INSTDIR\${APP_EXECUTABLE_FILENAME}" --hidden'
  FunctionEnd

  !define MUI_FINISHPAGE_RUN
  !define MUI_FINISHPAGE_RUN_TEXT "Launch theStudio Console now"
  !define MUI_FINISHPAGE_RUN_FUNCTION "FactoryStartApp"
  ; MUI's second finish-page checkbox, repurposed; off unless the user opts in.
  !define MUI_FINISHPAGE_SHOWREADME ""
  !define MUI_FINISHPAGE_SHOWREADME_TEXT "Start theStudio when Windows starts (runs in the tray)"
  !define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED
  !define MUI_FINISHPAGE_SHOWREADME_FUNCTION "FactoryEnableAutostart"
  !insertmacro MUI_PAGE_FINISH
!macroend

; ---------------------------------------------------------------------------
; Uninstaller: keep-or-remove-data page (before anything is removed)
; ---------------------------------------------------------------------------
!macro customUnWelcomePage
Function un.FactoryDataPage
  ${If} ${Silent}
    Abort ; silent uninstall skips custom UI dialog and keeps data
  ${EndIf}
  !insertmacro MUI_HEADER_TEXT "Your studio data" "Choose what happens to your productions, media and settings."
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}

  ${NSD_CreateLabel} 0 0 100% 30u "theStudio's services and data live in Docker Desktop. The app itself is always removed; its data does not have to be."
  Pop $0

  ${NSD_CreateRadioButton} 0 36u 100% 12u "Keep my data (recommended)"
  Pop $FactoryKeepRadio
  ${NSD_CreateLabel} 12u 50u 96% 24u "Stops and removes theStudio's containers. Productions, media, settings and the key vault are kept, and a reinstall picks them up again."
  Pop $0

  ${NSD_CreateRadioButton} 0 76u 100% 12u "Remove my data"
  Pop $FactoryRemoveRadio
  ${NSD_CreateLabel} 12u 90u 96% 32u "Also deletes theStudio's data volumes and images: every production, all rendered media, the key vault and the spend and audit records. Other apps' data is not touched. This cannot be undone."
  Pop $0
  ${NSD_CreateCheckBox} 12u 124u 96% 12u "Delete my backups on this PC too"
  Pop $FactoryBackupsBox

  ${NSD_OnClick} $FactoryKeepRadio un.FactoryDataChoice
  ${NSD_OnClick} $FactoryRemoveRadio un.FactoryDataChoice
  ${NSD_Check} $FactoryKeepRadio
  EnableWindow $FactoryBackupsBox 0
  nsDialogs::Show
FunctionEnd

; The box about backups belongs to "Remove my data": it is off otherwise.
Function un.FactoryDataChoice
  Pop $0
  ${NSD_GetState} $FactoryRemoveRadio $0
  ${If} $0 == ${BST_CHECKED}
    EnableWindow $FactoryBackupsBox 1
  ${Else}
    ${NSD_Uncheck} $FactoryBackupsBox
    EnableWindow $FactoryBackupsBox 0
  ${EndIf}
FunctionEnd

Function un.FactoryDataLeave
  StrCpy $FactoryRemoveData "0"
  StrCpy $FactoryRemoveBackups "0"
  ${NSD_GetState} $FactoryRemoveRadio $0
  ${If} $0 == ${BST_CHECKED}
    StrCpy $1 "Your backups on this PC are kept, and a reinstall finds them again."
    ${NSD_GetState} $FactoryBackupsBox $0
    ${If} $0 == ${BST_CHECKED}
      StrCpy $FactoryRemoveBackups "1"
      StrCpy $1 "Your backups on this PC are deleted too: nothing can bring your films back, unless you have a second copy elsewhere."
    ${EndIf}
    MessageBox MB_YESNO|MB_ICONEXCLAMATION|MB_DEFBUTTON2 \
      "Permanently delete theStudio's data?$\r$\n$\r$\nThis removes every production, all rendered media, your key vault, and the spend and audit records.$\r$\n$\r$\n$1$\r$\n$\r$\nIf you might need any of it, choose No and keep your data." \
      IDYES factory_confirmed
    Abort ; back to the page, nothing removed
    factory_confirmed:
    StrCpy $FactoryRemoveData "1"
  ${EndIf}
FunctionEnd

  !insertmacro MUI_UNPAGE_WELCOME
  UninstPage custom un.FactoryDataPage un.FactoryDataLeave
!macroend


; ---------------------------------------------------------------------------
; Uninstaller: stop/remove the stack, then clean up app-level state
; ---------------------------------------------------------------------------
; Deletes everything in the folder PARENT except the entry KEEP. A folder that
; is not there has nothing to delete. Uses $0 and $1.
!macro factoryDeleteAllBut PARENT KEEP
  FindFirst $0 $1 "${PARENT}\*.*"
  ${DoWhile} $1 != ""
    ${If} $1 != "."
    ${AndIf} $1 != ".."
    ${AndIf} $1 != "${KEEP}"
      ${If} ${FileExists} "${PARENT}\$1\*.*"
        RMDir /r "${PARENT}\$1"
      ${Else}
        Delete "${PARENT}\$1"
      ${EndIf}
    ${EndIf}
    FindNext $0 $1
  ${Loop}
  FindClose $0
!macroend

; An uninstall without a window (/S) keeps all data. For a test PC, or one that is given away,
; /REMOVEDATA removes it, and /REMOVEBACKUPS as well the backups on this PC.
!macro customUnInit
  ${If} ${Silent}
  ${AndIfNot} ${isUpdated}
    ${GetParameters} $R0
    ClearErrors
    ${GetOptions} $R0 "/REMOVEDATA" $R1
    ${IfNot} ${Errors}
      StrCpy $FactoryRemoveData "1"
      ClearErrors
      ${GetOptions} $R0 "/REMOVEBACKUPS" $R1
      ${IfNot} ${Errors}
        StrCpy $FactoryRemoveBackups "1"
      ${EndIf}
    ${EndIf}
    ClearErrors
  ${EndIf}
!macroend

!macro customUnInstall
  ${ifNot} ${isUpdated}
    ; Silent uninstalls (/S) never show the page: they keep data, unless told (customUnInit).
    ${If} $FactoryRemoveData == "1"
      StrCpy $R9 "purge"
    ${Else}
      StrCpy $R9 "down"
    ${EndIf}

    SetShellVarContext current
    ; Electron's userData folder is named after the product name.
    StrCpy $R8 "$APPDATA\${PRODUCT_NAME}"

    DetailPrint "Stopping theStudio services ($R9)..."
    System::Call 'Kernel32::SetEnvironmentVariable(t "ELECTRON_RUN_AS_NODE", t "1")'
    nsExec::ExecToLog '"$INSTDIR\${APP_EXECUTABLE_FILENAME}" "$INSTDIR\resources\maintenance\maintenance.js" $R9 --deploy-dir "$INSTDIR\resources\deploy" --env "$R8\backend.env" --version ${VERSION}'
    Pop $0
    System::Call 'Kernel32::SetEnvironmentVariable(t "ELECTRON_RUN_AS_NODE", i 0)'
    ${If} $0 != 0
      DetailPrint "Some theStudio services could not be stopped cleanly (code $0). See the log above."
    ${EndIf}

    DeleteRegValue HKCU "${FACTORY_RUN_KEY}" "${FACTORY_AUTOSTART_NAME}"
    DeleteRegValue HKCU "${FACTORY_STARTUP_APPROVED_KEY}" "${FACTORY_AUTOSTART_NAME}"
    Delete "$DESKTOP\${SHORTCUT_NAME}.lnk"
    Delete "$DESKTOP\Uninstall ${SHORTCUT_NAME}.lnk"
    ${If} ${FileExists} "$PROFILE\Desktop\${SHORTCUT_NAME}.lnk"
      Delete "$PROFILE\Desktop\${SHORTCUT_NAME}.lnk"
    ${EndIf}
    ${If} ${FileExists} "$PROFILE\Desktop\Uninstall ${SHORTCUT_NAME}.lnk"
      Delete "$PROFILE\Desktop\Uninstall ${SHORTCUT_NAME}.lnk"
    ${EndIf}
    ${If} $installMode == "all"
      SetShellVarContext all
      Delete "$DESKTOP\${SHORTCUT_NAME}.lnk"
      Delete "$DESKTOP\Uninstall ${SHORTCUT_NAME}.lnk"
      SetShellVarContext current
    ${EndIf}

    ; $R9 still says what to remove below.
    Push $R9
    !insertmacro factoryClearPageCache "$INSTDIR"
    Pop $R9

    ; The installer keeps a copy of itself (some 250 MB) that nothing else removes.
    Delete "$LOCALAPPDATA\${APP_INSTALLER_STORE_FILE}"
    ${GetParent} "$LOCALAPPDATA\${APP_INSTALLER_STORE_FILE}" $0
    RMDir "$0"

    ${If} $R9 == "purge"
      DetailPrint "Removing application data in $R8"
      ${If} $FactoryRemoveBackups == "1"
        RMDir /r "$R8"
      ${Else}
        !insertmacro factoryDeleteAllBut "$R8" "output"
        !insertmacro factoryDeleteAllBut "$R8\output" "backups"
        ; These go only when they are empty.
        RMDir "$R8\output\backups"
        RMDir "$R8\output"
        RMDir "$R8"
        ${If} ${FileExists} "$R8\output\backups\*.*"
          DetailPrint "Kept your backups in $R8\output\backups"
        ${EndIf}
      ${EndIf}
    ${Else}
      ; backend.env holds the secrets that unlock the kept volumes; a
      ; reinstall must find it or the old database can no longer be opened.
      DetailPrint "Kept application data in $R8 (configuration and secrets for your kept data)"
    ${EndIf}
  ${endIf}
!macroend
