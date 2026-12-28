; Remember where the installer was run from: the graphics pack is usually next to it.
!macro NSIS_HOOK_POSTINSTALL
  CreateDirectory "$APPDATA\${BUNDLEID}"
  FileOpen $0 "$APPDATA\${BUNDLEID}\installer_dir.txt" w
  FileWriteUTF16LE /BOM $0 "$EXEDIR"
  FileClose $0
!macroend

; The servers outlive the window and hold their files: stop ours (by path AND by name, never anything else:
; the official application has its own, and the install folder may be shared) and wait for them.
!macro VOIX_STOP_OURS
  System::Call 'Kernel32::SetEnvironmentVariable(t "VOIX_APP", t "$INSTDIR\")'
  System::Call 'Kernel32::SetEnvironmentVariable(t "VOIX_DATA", t "$APPDATA\${BUNDLEID}\")'
  ; the installer is 32-bit, so is this PowerShell: Get-Process would hide the path of 64-bit programs
  nsExec::Exec `powershell.exe -NoProfile -NonInteractive -Command "$$p = @(Get-CimInstance Win32_Process | Where-Object { $$_.ExecutablePath -and ($$_.ExecutablePath.StartsWith($$env:VOIX_APP, 'OrdinalIgnoreCase') -or $$_.ExecutablePath.StartsWith($$env:VOIX_DATA, 'OrdinalIgnoreCase')) -and @('voix-studio.exe','voix-studio-server.exe','voix-studio-server-cuda.exe','voicebox-mcp.exe') -contains $$_.Name }); $$p | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force -ErrorAction SilentlyContinue }; if ($$p) { Wait-Process -Id $$p.ProcessId -Timeout 30 -ErrorAction SilentlyContinue }"`
  Pop $0
!macroend

!macro NSIS_HOOK_PREINSTALL
  !insertmacro VOIX_STOP_OURS
  ; a voice withdrawn from this version must not stay from the one before
  RMDir /r "$INSTDIR\starter-voices"
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  !insertmacro VOIX_STOP_OURS
!macroend
