@echo off
rem Abre o CCA (Claude Code Acessivel) sem deixar janela de console aberta.
rem Procura o Python 3.10 ou mais novo (primeiro o 3.13 desta maquina, depois o
rem inicializador "py", depois o que estiver no PATH, por fim a copia propria do
rem CCA em %LOCALAPPDATA%\CCA\python). Se nao houver Python, ou se faltarem o
rem wxPython ou o claude-agent-sdk, abre uma janela (lib\janela-instalacao.ps1) com o botao
rem Instalar. Para testes: CCA_PASTA troca a pasta da copia propria e
rem CCA_SEM_PYTHON=1 ignora os Python do sistema.
if not defined CCA_FILHO (
    rem Reabre este arquivo com o console minimizado, para ele nao tomar o foco das janelas do CCA.
    rem Tem de ser "cmd /c": o start sozinho abre o .cmd com "cmd /K", e o console ficava aberto no fim.
    set "CCA_FILHO=1"
    start "" /min cmd /c ""%~f0""
    exit /b
)
cd /d "%~dp0"
set "PASTA=%LOCALAPPDATA%\CCA"
if defined CCA_PASTA set "PASTA=%CCA_PASTA%"
set "PROPRIO=%PASTA%\python\python.exe"
set "PYEXE="

if defined CCA_SEM_PYTHON goto propria
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PYEXE (
    where py >nul 2>nul
    if not errorlevel 1 for /f "delims=" %%i in ('py -3 -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%i"
)
if not defined PYEXE (
    where python >nul 2>nul
    if not errorlevel 1 for /f "delims=" %%i in ('python -c "import sys;print(sys.executable)" 2^>nul') do set "PYEXE=%%i"
)
if defined PYEXE (
    "%PYEXE%" -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
    if errorlevel 1 set "PYEXE="
)

:propria
if not defined PYEXE if exist "%PROPRIO%" set "PYEXE=%PROPRIO%"
if not defined PYEXE goto sem_python

"%PYEXE%" -c "import wx, claude_agent_sdk" >nul 2>nul
if errorlevel 1 goto faltam_pacotes

:abrir
if /i "%PYEXE%"=="%PROPRIO%" call :ajustar_pth
call :atualizar_sdk
for %%i in ("%PYEXE%") do set "PYWEXE=%%~dpipythonw.exe"
if not exist "%PYWEXE%" set "PYWEXE=%PYEXE%"
start "" "%PYWEXE%" app.py
exit /b

:sem_python
rem Sem Python: janela com o botao Instalar (baixa uma copia do Python so para o CCA).
powershell -NoProfile -ExecutionPolicy Bypass -STA -File "%~dp0lib\janela-instalacao.ps1" -Modo python -Pasta "%PASTA%"
if errorlevel 1 exit /b 1
set "PYEXE=%PROPRIO%"
goto abrir

:faltam_pacotes
powershell -NoProfile -ExecutionPolicy Bypass -STA -File "%~dp0lib\janela-instalacao.ps1" -Modo pacotes -PythonExe "%PYEXE%" -Pasta "%PASTA%"
if errorlevel 1 exit /b 1
goto abrir

:ajustar_pth
rem O Python embutido ignora a pasta do script; lista a pasta do app no arquivo ._pth
rem (reescrito a cada abertura, assim o CCA pode ser movido de pasta).
for %%f in ("%PASTA%\python\python*._pth") do call :gravar_pth "%%f" "%%~nf"
exit /b

:gravar_pth
> "%~1" echo %~2.zip
>> "%~1" echo .
>> "%~1" echo %~dp0
>> "%~1" echo import site
exit /b

:atualizar_sdk
rem Uma vez por dia atualiza o claude-agent-sdk: e ele que traz o Claude Code embutido, e
rem a lista de modelos (Opus, Sonnet...) so conhece os modelos que esse Claude Code conhece.
rem Falha de rede ou de gravacao e ignorada; o CCA abre do mesmo jeito.
set "ULTIMO="
if exist "%PASTA%\sdk-verificado.txt" set /p ULTIMO=<"%PASTA%\sdk-verificado.txt"
if "%ULTIMO%"=="%DATE%" exit /b
"%PYEXE%" -m pip install -U -q --disable-pip-version-check claude-agent-sdk >nul 2>nul
if errorlevel 1 exit /b
if not exist "%PASTA%" mkdir "%PASTA%"
> "%PASTA%\sdk-verificado.txt" echo %DATE%
exit /b
