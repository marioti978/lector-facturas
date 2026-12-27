@echo off
rem Abre Asiento. Sin nada detrás, la puerta del programa en el navegador; con algo, la orden (por ejemplo: Asiento.cmd comprobar).
rem Mientras el programa está abierto, esta ventana también: cerrarla lo cierra.
setlocal
set "RAIZ=%~dp0"
set "PATH=%RAIZ%herramientas\poppler;%RAIZ%herramientas\openssl;%PATH%"
if not defined FACTURAS_MAQUINA set "FACTURAS_MAQUINA=%LOCALAPPDATA%\Asiento"
title Asiento: cierra esta ventana para salir del programa
"%RAIZ%python\python.exe" -X utf8 -m facturas %*
