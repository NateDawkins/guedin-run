@echo off
setlocal
echo Sillage - maquette locale : http://127.0.0.1:8765
echo Gardez ce terminal ouvert. Ctrl+C pour arreter.
"%~dp0.venv\Scripts\python.exe" -m http.server 8765 --bind 127.0.0.1 --directory "%~dp0web"
