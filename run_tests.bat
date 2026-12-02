@echo off
REM ============================================================
REM  Backup Maximus - suite de testes do nucleo (sem interface)
REM ============================================================
setlocal
cd /d "%~dp0"

rem Ambiente do projeto (.venv) antes do Python do PATH: pacote
rem instalado aqui nunca vai para o interpretador global.
set "PY=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
"%PY%" --version >nul 2>&1
if errorlevel 1 (
  echo [ERRO] Python nao encontrado no PATH.
  echo        Instale o Python 3.11 ou superior e reabra o terminal.
  exit /b 1
)

"%PY%" -m unittest discover -s tests -p "test_*.py" -v
set RC=%ERRORLEVEL%
echo.
if "%RC%"=="0" (echo TODOS OS TESTES PASSARAM) else (echo HOUVE FALHAS NOS TESTES)
exit /b %RC%
