@echo off
REM ============================================================
REM  Backup Maximus - gera os dois formatos de distribuicao
REM
REM    dist\BackupMaximus.exe        arquivo unico, para copiar
REM    dist\BackupMaximus\           pasta com as DLLs do Qt a vista
REM
REM  A pasta nao e opcional: a LGPLv3 da PySide6/Qt exige que o
REM  usuario possa substituir a biblioteca Qt, o que o executavel
REM  unico impede. Publique as duas nas releases.
REM
REM  Toda a configuracao esta em BackupMaximus.spec - este arquivo
REM  so o invoca. Nao acrescente flags aqui: duas listas de opcao
REM  divergindo foi como a PyQt6 quase entrou no pacote.
REM
REM  Antes de gerar, para embutir 7-Zip e rclone:
REM      python vendor\baixar_ferramentas.py
REM ============================================================
setlocal
cd /d "%~dp0"

rem Ambiente do projeto (.venv) antes do Python do PATH: pacote
rem instalado aqui nunca vai para o interpretador global.
set "PY=python"
if exist "%~dp0.venv\Scripts\python.exe" set "PY=%~dp0.venv\Scripts\python.exe"
"%PY%" --version >nul 2>&1
if errorlevel 1 (echo [ERRO] Python nao encontrado no PATH. & exit /b 1)

"%PY%" -c "import PySide6" >nul 2>&1
if errorlevel 1 (echo [ERRO] PySide6 nao instalado. Rode: pip install PySide6 & exit /b 1)

"%PY%" -c "import PyInstaller" >nul 2>&1
if errorlevel 1 (
  echo Instalando PyInstaller...
  "%PY%" -m pip install --quiet pyinstaller
  if errorlevel 1 (echo [ERRO] falha ao instalar o PyInstaller & exit /b 1)
)

echo [1/7] Compilando formularios do Qt Designer...
call "%~dp0build_ui.bat" >nul
if errorlevel 1 (echo [ERRO] falha ao compilar os .ui & exit /b 1)

echo [2/7] Verificando ferramentas de terceiros...
"%PY%" vendor\conferir.py
if errorlevel 1 (echo [ERRO] falha ao conferir vendor & exit /b 1)

echo [3/7] Empacotando arquivo unico...
set "BM_ONEDIR="
"%PY%" -m PyInstaller --noconfirm --clean BackupMaximus.spec
if errorlevel 1 (echo [ERRO] compilacao falhou & exit /b 1)

echo [4/7] Empacotando pasta (exigencia da LGPL do Qt)...
set "BM_ONEDIR=1"
"%PY%" -m PyInstaller --noconfirm --distpath dist BackupMaximus.spec
if errorlevel 1 (echo [ERRO] compilacao em pasta falhou & exit /b 1)
set "BM_ONEDIR="

echo [5/7] Auditando o pacote...
"%PY%" vendor\auditar_pacote.py
if errorlevel 1 (echo [ERRO] auditoria reprovou o pacote & exit /b 1)

echo [6/7] Testando se o pacote abre...
REM Auditar o conteudo nao responde "o programa funciona?". A 2.2.0 foi
REM empacotada, auditada e instalada, e nao abria: os formularios sao
REM carregados por importlib e o PyInstaller nao segue import dinamico.
"%PY%" vendor\testar_pacote.py
if errorlevel 1 (echo [ERRO] o pacote nao abre & exit /b 1)

echo [7/7] Gerando o instalador...
REM Nao e fatal aqui: a maquina de desenvolvimento pode nao ter o Inno Setup.
REM No GitHub Actions o passo e obrigatorio e a release falha sem ele.
"%PY%" installer\gerar_instalador.py
if errorlevel 1 (
  echo   [aviso] instalador nao gerado; veja a mensagem acima.
)

echo.
echo OK
echo   dist\BackupMaximus.exe    para instalar na maquina do cliente
echo   dist\BackupMaximus\       publique junto, para cumprir a LGPL
echo.
echo Proximos passos:
echo   1. Copie dist\BackupMaximus.exe para a pasta definitiva (ex.: C:\BackupMaximus\)
echo   2. Execute uma vez para definir a senha e configurar os conjuntos
echo   3. Na aba Configuracoes, clique em "Criar atalho na area de trabalho"
endlocal
