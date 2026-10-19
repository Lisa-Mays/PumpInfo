; PumpDash uninstall cleanup, merged into Tauri's NSIS installer
; (tauri.conf.json > bundle > windows > nsis > installerHooks).
;
; A real uninstall removes everything PumpDash keeps on the PC:
;   - the Dexcom and Tandem logins saved in Windows Credential Manager
;   - %APPDATA%\PumpDash: the backend log and the pump upload log
;   - %APPDATA% and %LOCALAPPDATA%\com.pumpdash.glucose: settings, webview data, app log
;
; Upgrades keep all of it. The updater runs the old uninstaller with /UPDATE,
; and installing a newer version over an older one runs it in place from the
; install folder (with _?=). A real uninstall, from Settings or the Start menu,
; always runs from a temporary copy of uninstall.exe, so $EXEDIR differs.

!macro PUMPDASH_IF_REAL_UNINSTALL
  ${If} $UpdateMode <> 1
  ${AndIf} $EXEDIR != $INSTDIR
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  ; the backend knows which logins it saved, so it removes them. it's copied
  ; aside now and run after the app's files are gone: running it here would
  ; remove the logins even when the uninstall is then cancelled at the
  ; "PumpDash is running" prompt
  !insertmacro PUMPDASH_IF_REAL_UNINSTALL
    InitPluginsDir
    CopyFiles /SILENT "$INSTDIR\pumpdash-backend.exe" "$PLUGINSDIR\pumpdash-backend.exe"
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  !insertmacro PUMPDASH_IF_REAL_UNINSTALL
    ${If} ${FileExists} "$PLUGINSDIR\pumpdash-backend.exe"
      ; no console window; the exit code is ignored so a keychain error can't block the uninstall
      nsExec::Exec '"$PLUGINSDIR\pumpdash-backend.exe" --forget-credentials'
      Pop $0
    ${EndIf}
    ; the signed-in user's folders, also for an all-users install
    SetShellVarContext current
    RMDir /r "$APPDATA\PumpDash"
    RMDir /r "$APPDATA\${BUNDLEID}"
    RMDir /r "$LOCALAPPDATA\${BUNDLEID}"
  ${EndIf}
!macroend
