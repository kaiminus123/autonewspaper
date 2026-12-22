@echo off
rem Double-clic : prepare l'environnement au premier lancement, genere le journal et l'ouvre.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Premiere utilisation : installation...
  python -m venv .venv || goto error
)
".venv\Scripts\python.exe" -c "import PIL" 2>nul || ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto error
".venv\Scripts\python.exe" -m journal --open %* || goto error
exit /b 0
:error
echo.
echo Le journal n'a pas pu etre genere (voir le message ci-dessus).
pause
exit /b 1
