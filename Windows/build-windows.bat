@echo off
rem ======================================================================
rem  bVNC - versao Windows (agente + janela) -> dist\bvnc-windows-<versao>.exe
rem
rem  1a vez: o codigo Windows ainda nao existe. Este script abre o Claude Code
rem          com a tarefa descrita em Windows\CLAUDE.md.
rem  Depois: cria o ambiente Python, roda os testes e gera o .exe.
rem  Requisitos: Python 3.10+ (python.org ou "winget install Python.Python.3.12")
rem              Claude Code (https://claude.com/claude-code), so para a 1a etapa
rem ======================================================================
setlocal
set "ROOT=%~dp0.."
rem Versao lida de agent\agent.py (VERSION = "x.y.z"), a mesma do Ubuntu e do .deb
for /f tokens^=2^ delims^=^" %%v in ('findstr /b /c:"VERSION = " "%ROOT%\agent\agent.py"') do set "VERSION=%%v"
pushd "%ROOT%"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% --version >nul 2>nul || (
    echo [ERRO] Python nao encontrado. Instale: winget install Python.Python.3.12
    goto :fail
)

rem ---------------------------------------------------- etapa 1: implementar
if not exist "agent\gui_win.py" goto :implement
if not exist "agent\winscreen.py" goto :implement
goto :build

:implement
echo O codigo do agente Windows ainda nao existe.
where claude >nul 2>nul || (
    echo.
    echo Instale o Claude Code e rode este script de novo, ou abra o Claude Code
    echo na pasta do projeto e peca:
    echo   "Leia Windows\CLAUDE.md e implemente o agente Windows descrito la."
    goto :fail
)
echo Abrindo o Claude Code com a tarefa de Windows\CLAUDE.md ...
claude "Leia CLAUDE.md, ARQUITETO.md e Windows\CLAUDE.md. Implemente o agente Windows com janela exatamente como Windows\CLAUDE.md descreve, sem quebrar a versao Ubuntu. Quando os testes passarem, rode Windows\build-windows.bat para gerar o .exe."
popd
exit /b 0

rem ---------------------------------------------------- etapa 2: compilar
:build
if not exist "build\win-venv\Scripts\python.exe" (
    echo Criando ambiente Python em build\win-venv ...
    %PY% -m venv "build\win-venv" || goto :fail
)
set "VPY=build\win-venv\Scripts\python.exe"
"%VPY%" -m pip install --disable-pip-version-check -q -r "Windows\requirements.txt" || goto :fail

echo Rodando testes ...
"%VPY%" agent\test_gui.py || goto :fail
"%VPY%" agent\test_winscreen.py || goto :fail
"%VPY%" agent\test_prefs.py || goto :fail
"%VPY%" agent\test_update.py || goto :fail

echo Gerando executavel ...
"%VPY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name "bvnc-windows-%VERSION%" --paths "%CD%\agent" ^
    --distpath dist --workpath build\pyinstaller --specpath build ^
    agent\gui_win.py || goto :fail

echo.
echo Pronto: dist\bvnc-windows-%VERSION%.exe
popd
exit /b 0

:fail
echo.
echo [ERRO] Compilacao nao concluida.
popd
exit /b 1
