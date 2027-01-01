@echo off
rem La primera vez lo prepara todo en .venv, dentro de esta carpeta, crea los iconos del
rem escritorio y del menú Inicio y abre la ventana. Después, abre el programa en el navegador:
rem sirve de reserva si la ventana falla.
chcp 65001 >nul
title Clips de YouTube
cd /d "%~dp0" || goto parar

set "falta="
set "preparar="

rem yt-dlp necesita Node siempre, no solo al instalar. Si es anterior al 22, no lo usa y no avisa.
call node -e "process.exit(parseInt(process.versions.node) < 22 ? 1 : 0)" >nul 2>nul || set "falta=1"
if defined falta echo Falta Node.js 22 o más nuevo. Instala la versión LTS desde https://nodejs.org

call :preparado || set "preparar=1"
if not defined preparar goto comprobado
rem El alias de Microsoft Store también se llama python, pero solo da un error.
call python -c "import sys; sys.exit(sys.version_info < (3, 12))" >nul 2>nul
if not errorlevel 1 goto comprobado
set "falta=1"
echo Falta Python 3.12 o más nuevo. Instálalo desde https://www.python.org/downloads/
echo y marca la casilla "Add python.exe to PATH", si aparece.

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
if %estado%==ocupado (
    echo Otra ventana está preparando o actualizando el programa, o no se puede escribir en
    echo esta carpeta. Si hay otra ventana, espera a que termine; si no, mueve la carpeta a
    echo otro sitio, por ejemplo dentro de Documentos.
)
if not %estado%==listo goto parar
start "" ".venv\Scripts\pythonw" -m clips.ventana
exit /b 0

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
rem Con el programa abierto, Windows no deja borrar su ejecutable: así no se toca nada más.
rem El de la ventana es pythonw.exe; el del navegador, python.exe.
del /f /q ".venv\Scripts\pythonw.exe" >nul 2>nul
if exist ".venv\Scripts\pythonw.exe" goto en_uso
del /f /q ".venv\Scripts\python.exe" >nul 2>nul
if not exist ".venv\Scripts\python.exe" rmdir /s /q .venv 2>nul
if not exist .venv goto crear
:en_uso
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
echo.
".venv\Scripts\python" -m clips.accesos
if errorlevel 1 (echo No se han podido crear los iconos, pero el programa funciona.
) else echo Listo. A partir de ahora, ábrelo con el icono "Clips de YouTube y TikTok" del escritorio.
set "estado=listo"
exit /b

:fallo
echo.
echo No se ha podido preparar el programa. Revisa la conexión a internet y el espacio
echo libre en el disco, y vuelve a abrir iniciar.bat.
exit /b
