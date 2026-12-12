@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Creando el ejecutable del programa de maestros...
python -m pip install --upgrade pyinstaller || (echo Instala Python desde python.org marcando "Add to PATH" & pause & exit /b)
python -m PyInstaller --noconfirm --onefile --windowed --name "CapturaCalificaciones" app_maestros.py
echo.
echo Listo: el programa esta en  dist\CapturaCalificaciones.exe
echo Copialo a cada computadora de la escuela (no necesita instalar Python).
pause
