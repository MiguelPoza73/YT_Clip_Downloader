@echo off
rem Abre Clips de YouTube. La primera vez lo prepara todo en .venv, dentro de esta carpeta.
chcp 65001 >nul
title Clips de YouTube
cd /d "%~dp0" || goto parar

set "falta="
set "preparar="

rem yt-dlp necesita Node siempre, no solo al instalar.
call node --version >nul 2>nul || set "falta=1"
if defined falta echo Falta Node.js. Instala la versión LTS desde https://nodejs.org

call :preparado || set "preparar=1"
if not defined preparar goto comprobado
rem El alias de Microsoft Store también se llama python, pero solo da un error.
call python -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>nul
if not errorlevel 1 goto comprobado
set "falta=1"
echo Falta Python 3.11 o más nuevo. Instálalo desde https://www.python.org/downloads/
echo y marca la casilla "Add python.exe to PATH" al empezar la instalación.

:comprobado
if not defined falta goto instalar
echo Cuando termines, vuelve a abrir iniciar.bat.
goto parar

:instalar
if not defined preparar goto abrir
rem Mientras dura la llamada, este archivo abierto impide que otra ventana haga lo mismo.
set "estado=ocupado"
call :preparar 9>.venv.lock
del .venv.lock >nul 2>nul
if %estado%==ocupado echo Otra ventana está preparando o actualizando el programa. Espera a que termine.
if not %estado%==listo goto parar

:abrir
".venv\Scripts\python" -m clips || goto parar
exit /b 0

:parar
echo.
pause
exit /b 1


rem Sin error si la instalación terminó, es la de este requirements.txt y su Python funciona.
:preparado
fc /b requirements.txt ".venv\instalado.txt" >nul 2>nul || exit /b 1
".venv\Scripts\python" -c "" >nul 2>nul
exit /b


:preparar
set "estado=error"
call python -c "import os, sys; sys.exit(len(os.getcwd()) > 120)"
if not errorlevel 1 goto borrar
echo La ruta de esta carpeta es demasiado larga.
echo Muévela a otra más corta, por ejemplo dentro de Documentos, y vuelve a abrir iniciar.bat.
exit /b

:borrar
if not exist .venv goto crear
rem Si .venv es un enlace a otra carpeta, esto quita solo el enlace; si no, no hace nada.
rmdir .venv 2>nul
rem Con el programa abierto, Windows no deja borrar su python.exe: así no se toca nada más.
del /f /q ".venv\Scripts\python.exe" >nul 2>nul
if not exist ".venv\Scripts\python.exe" rmdir /s /q .venv 2>nul
if not exist .venv goto crear
echo Hay que volver a preparar el programa, pero sus archivos están en uso.
echo Si Clips de YouTube está abierto, cierra su ventana y vuelve a abrir iniciar.bat.
exit /b

:crear
echo Preparando el programa. Puede tardar varios minutos, pero solo hace falta esta vez.
echo No cierres esta ventana.
call python -m venv .venv || goto fallo
".venv\Scripts\python" -m pip install -q --disable-pip-version-check -r requirements.txt || goto fallo
rem Se escribe al final: sin este archivo, una instalación a medias se repite desde cero.
copy /y requirements.txt ".venv\instalado.txt" >nul || goto fallo
set "estado=listo"
exit /b

:fallo
echo.
echo No se ha podido preparar el programa. Revisa la conexión a internet y el espacio
echo libre en el disco, y vuelve a abrir iniciar.bat.
exit /b
