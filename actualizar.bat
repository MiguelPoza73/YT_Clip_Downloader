@echo off
rem Pone al día yt-dlp, el componente que se entiende con YouTube, dentro de .venv.
chcp 65001 >nul
title Actualizar Clips de YouTube
cd /d "%~dp0" || goto fin

rem El mismo archivo que usa iniciar.bat: nunca trabajan los dos a la vez.
set "estado=ocupado"
call :actualizar 9>.venv.lock
del .venv.lock >nul 2>nul
if %estado%==ocupado (
    echo Otra ventana está preparando o actualizando el programa, o no se puede escribir en
    echo esta carpeta. Si hay otra ventana, espera a que termine; si no, mueve la carpeta a
    echo otro sitio, por ejemplo dentro de Documentos.
)

:fin
echo.
pause
if "%estado%"=="listo" exit /b 0
exit /b 1


:actualizar
set "estado=error"
if not exist ".venv\instalado.txt" (
    echo El programa todavía no está preparado. Abre primero iniciar.bat.
    exit /b
)
echo Actualizando. Puede tardar un minuto; no cierres esta ventana.
rem Sin conexión, "pip install -U" da por buena la versión que ya está: antes hay que mirar.
".venv\Scripts\python" -m pip index versions yt-dlp --disable-pip-version-check >nul 2>nul || goto fallo
rem Sin instalado.txt, si esto se corta a medias, iniciar.bat lo instala todo de nuevo.
move /y ".venv\instalado.txt" ".venv\actualizando.txt" >nul || goto fallo
".venv\Scripts\python" -m pip install -q --disable-pip-version-check -U "yt-dlp[default]"
if errorlevel 1 goto fallo
move /y ".venv\actualizando.txt" ".venv\instalado.txt" >nul
echo Actualización terminada. Si el programa estaba abierto, cierra su ventana y vuelve a
echo abrir iniciar.bat para que use la versión nueva.
set "estado=listo"
exit /b

:fallo
echo.
".venv\Scripts\python" -c "import yt_dlp.extractor.extractors, yt_dlp_ejs" >nul 2>nul
if errorlevel 1 (
    del ".venv\instalado.txt" >nul 2>nul
    echo La actualización ha fallado a medias. Abre iniciar.bat: volverá a instalarlo todo.
    exit /b
)
if exist ".venv\actualizando.txt" move /y ".venv\actualizando.txt" ".venv\instalado.txt" >nul
echo No se ha podido actualizar; la versión que tenías sigue funcionando.
echo Revisa tu conexión a internet y vuelve a intentarlo.
exit /b
