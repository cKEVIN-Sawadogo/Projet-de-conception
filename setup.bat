@echo off
rem Prépare l'environnement virtuel du projet (Python 3.13, Windows 64 bits).
rem Usage : setup.bat          installe les dépendances d'exécution
rem         setup.bat dev      installe aussi les outils de test (pytest, ruff)

setlocal
cd /d "%~dp0"

py -3.13 --version >nul 2>&1
if errorlevel 1 (
    echo Python 3.13 est introuvable. Installez-le depuis python.org, puis relancez setup.bat.
    exit /b 1
)

if not exist .venv (
    py -3.13 -m venv .venv || exit /b 1
)

call .venv\Scripts\activate.bat || exit /b 1
python -m pip install --upgrade pip || exit /b 1

if /i "%~1"=="dev" (
    pip install -r requirements-dev.txt || exit /b 1
) else (
    pip install -r requirements.txt || exit /b 1
)

if not exist config.toml copy config.exemple.toml config.toml >nul
if not exist .env copy .env.example .env >nul

python -c "import videosurveillance; print('videosurveillance', videosurveillance.__version__, 'pret')" || exit /b 1
echo Environnement pret. Activez-le avec : .venv\Scripts\activate
endlocal
