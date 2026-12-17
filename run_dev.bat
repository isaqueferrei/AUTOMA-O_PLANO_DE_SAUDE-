@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem Localiza o Python: o launcher "py" funciona mesmo sem Python no PATH.
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [ERRO] Python nao encontrado. Instale o Python 3.10+ ^(python.org^).
  pause & exit /b 1
)

if not exist .venv (
  echo Criando ambiente virtual...
  %PY% -m venv .venv || (echo [ERRO] falha ao criar venv & pause & exit /b 1)
  call .venv\Scripts\activate.bat
  pip install -r requirements.txt || (echo [ERRO] falha ao instalar dependencias & pause & exit /b 1)
) else (
  call .venv\Scripts\activate.bat
)

python PS_AUTOMACAO.py
if errorlevel 1 pause
