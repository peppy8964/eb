!macro NSIS_HOOK_PREINSTALL
  ; Every installer execution is a fresh setup, including overwrite installs.
  CreateDirectory "$APPDATA\hk.edu.keilong.wiseman-ai-launcher"
  Delete "$APPDATA\hk.edu.keilong.wiseman-ai-launcher\setup-complete.flag"
  FileOpen $0 "$APPDATA\hk.edu.keilong.wiseman-ai-launcher\setup-required.flag" w
  FileWrite $0 "setup-required-v4$\r$\n"
  FileClose $0
!macroend

!macro NSIS_HOOK_POSTINSTALL
  ; Reassert the marker after installation in case an older running build changed AppData.
  CreateDirectory "$APPDATA\hk.edu.keilong.wiseman-ai-launcher"
  FileOpen $0 "$APPDATA\hk.edu.keilong.wiseman-ai-launcher\setup-required.flag" w
  FileWrite $0 "setup-required-v4$\r$\n"
  FileClose $0
!macroend
