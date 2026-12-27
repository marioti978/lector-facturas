; Instalador de Asiento para Windows (NSIS 3). Lo genera scripts/instalador_windows.py, que deja lo que se instala en ${ORIGEN}.
; Se instala para la persona que lo instala (sin permisos de administrador), en %LOCALAPPDATA%\Programs\Asiento. Los datos de los
; clientes están en sus carpetas y no se tocan al instalar, actualizar ni desinstalar.

Unicode true
!include "MUI2.nsh"

Name "Asiento ${VERSION}"
OutFile "${SALIDA}"
InstallDir "$LOCALAPPDATA\Programs\Asiento"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "Asiento ${VERSION}"

; dibujados con scripts/icono_windows.py
!define MUI_ICON "${DIBUJOS}/asiento.ico"
!define MUI_UNICON "${DIBUJOS}/asiento.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${DIBUJOS}/lado.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "${DIBUJOS}/lado.bmp"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION abrir ; por su acceso: minimizado y con su icono, como se abrirá siempre
!define MUI_FINISHPAGE_RUN_TEXT "Abrir Asiento"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Spanish"

Function abrir
  ExecShell "" "$SMPROGRAMS\Asiento\Asiento.lnk"
FunctionEnd

!define CLAVE "Software\Microsoft\Windows\CurrentVersion\Uninstall\Asiento"

; Con el programa abierto, Windows no deja cambiar ni borrar lo suyo: quedaría una mezcla de dos versiones, o restos al desinstalar. Se pide cerrarlo.
!macro CERRADO
  !define SIGUE ${__LINE__}
  mira${SIGUE}:
  IfFileExists "$INSTDIR\python\python.exe" 0 cerrado${SIGUE}
  ClearErrors
  FileOpen $0 "$INSTDIR\python\python.exe" a
  IfErrors 0 suelto${SIGUE}
  MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Asiento está abierto. Ciérralo (la ventana minimizada «Asiento» de la barra de tareas) y pulsa Reintentar." /SD IDCANCEL IDRETRY mira${SIGUE}
  SetErrorLevel 2
  Quit
  suelto${SIGUE}:
  FileClose $0
  cerrado${SIGUE}:
  !undef SIGUE
!macroend

Section "Asiento"
  !insertmacro CERRADO
  ; una versión anterior se sustituye entera (el programa; los datos no están aquí)
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\programa"
  RMDir /r "$INSTDIR\herramientas"
  RMDir /r "$INSTDIR\docs"
  SetOutPath "$INSTDIR"
  File /r "${ORIGEN}\*.*"
  WriteUninstaller "$INSTDIR\Desinstalar.exe"
  ; los accesos se abren en la carpeta de temporales: el navegador se queda en la de quien lo abre (con su debug.log), y la del programa no se podía quitar
  SetOutPath "$TEMP"
  CreateDirectory "$SMPROGRAMS\Asiento"
  CreateShortcut "$SMPROGRAMS\Asiento\Asiento.lnk" "$INSTDIR\Asiento.cmd" "" "$INSTDIR\asiento.ico" 0 SW_SHOWMINIMIZED
  CreateShortcut "$SMPROGRAMS\Asiento\Desinstalar Asiento.lnk" "$INSTDIR\Desinstalar.exe"
  CreateShortcut "$DESKTOP\Asiento.lnk" "$INSTDIR\Asiento.cmd" "" "$INSTDIR\asiento.ico" 0 SW_SHOWMINIMIZED
  WriteRegStr HKCU "${CLAVE}" "DisplayName" "Asiento"
  WriteRegStr HKCU "${CLAVE}" "DisplayIcon" "$INSTDIR\asiento.ico"
  WriteRegStr HKCU "${CLAVE}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${CLAVE}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${CLAVE}" "UninstallString" '"$INSTDIR\Desinstalar.exe"'
  WriteRegDWORD HKCU "${CLAVE}" "NoModify" 1
  WriteRegDWORD HKCU "${CLAVE}" "NoRepair" 1
SectionEnd

Section "Uninstall"
  !insertmacro CERRADO
  ; solo el programa: las carpetas de los clientes y la configuración del despacho se quedan
  RMDir /r "$INSTDIR\python"
  RMDir /r "$INSTDIR\programa"
  RMDir /r "$INSTDIR\herramientas"
  RMDir /r "$INSTDIR\licencias"
  RMDir /r "$INSTDIR\docs"
  Delete "$INSTDIR\Asiento.cmd"
  Delete "$INSTDIR\LEEME.txt"
  Delete "$INSTDIR\asiento.ico"
  Delete "$INSTDIR\debug.log" ; lo dejaba el navegador al abrirse desde aquí (hasta la 0.2)
  Delete "$INSTDIR\Desinstalar.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\Asiento\Asiento.lnk"
  Delete "$SMPROGRAMS\Asiento\Desinstalar Asiento.lnk"
  RMDir "$SMPROGRAMS\Asiento"
  Delete "$DESKTOP\Asiento.lnk"
  DeleteRegKey HKCU "${CLAVE}"
SectionEnd
