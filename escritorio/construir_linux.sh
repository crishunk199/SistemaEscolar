#!/bin/sh
# Para las PC con Linux (Debian/Ubuntu): sudo apt install python3-tk
cd "$(dirname "$0")"
python3 -m pip install --user pyinstaller
python3 -m PyInstaller --noconfirm --onefile --windowed --name CapturaCalificaciones app_maestros.py
echo "Listo: dist/CapturaCalificaciones"
