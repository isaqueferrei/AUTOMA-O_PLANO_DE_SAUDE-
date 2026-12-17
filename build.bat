@echo off
chcp 65001 >nul
title PS_AUTOMACAO - Build
cd /d "%~dp0"

echo ===============================================
echo   PS_AUTOMACAO  -  gerando executavel (.exe)
echo ===============================================

rem Localiza o Python: o launcher "py" funciona mesmo sem Python no PATH.
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo [ERRO] Python nao encontrado. Instale o Python 3.10+ ^(python.org^) marcando "Add Python to PATH".
  pause & exit /b 1
)
for /f "tokens=*" %%v in ('%PY% --version 2^>^&1') do echo Usando %%v  ^(%PY%^)

if not exist .venv (
  echo Criando ambiente virtual...
  %PY% -m venv .venv || (echo [ERRO] falha ao criar venv & pause & exit /b 1)
)
call .venv\Scripts\activate.bat || (echo [ERRO] falha ao ativar o venv & pause & exit /b 1)

echo Instalando dependencias...
python -m pip install --upgrade pip >nul
pip install -r requirements.txt || (echo [ERRO] falha ao instalar dependencias & pause & exit /b 1)

echo Empacotando com PyInstaller...
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name PS_AUTOMACAO ^
  --icon assets\ps_automacao.ico ^
  --add-data "assets;assets" ^
  --collect-all customtkinter ^
  --collect-all selenium ^
  --hidden-import keyring.backends.Windows ^
  --hidden-import win32ctypes.core ^
  PS_AUTOMACAO.py || (echo [ERRO] falha no PyInstaller & pause & exit /b 1)

echo.
echo [OK] Executavel gerado em: dist\PS_AUTOMACAO.exe

rem Procura o compilador do Inno Setup. A instalacao "somente para mim" nao vai
rem para Program Files, entao os tres caminhos possiveis sao testados.
set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if defined ISCC (
  echo Gerando instalador com Inno Setup...
  "%ISCC%" installer.iss && echo [OK] Instalador gerado em: installer_output\PS_AUTOMACAO_Setup.exe
) else (
  echo (Opcional) Instale o Inno Setup 6 para gerar tambem o instalador: https://jrsoftware.org/isdl.php
)
echo.
pause
