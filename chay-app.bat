@echo off
rem Bấm đúp để mở DSSchina (không hiện cửa sổ đen)
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m app
