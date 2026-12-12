@echo off
REM Respaldo de la base de datos. Prográmalo en el "Programador de tareas" de Windows para que corra cada día.
cd /d "%~dp0"
venv\Scripts\python manage.py respaldar --conservar 30
