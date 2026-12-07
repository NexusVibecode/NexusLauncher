@echo off
chcp 65001 >nul
echo === Установка зависимостей ===
py -m pip install -r requirements.txt pyinstaller
echo === Создание иконки ===
py make_icon.py
echo === Сборка NexusLauncher.exe ===
py -m PyInstaller --noconfirm --onefile --windowed --name NexusLauncher --icon logo.ico --add-data "logo.svg;." main.py
echo.
echo Готово! Файл: dist\NexusLauncher.exe
pause
