@echo off
rem Roda o servidor de ID e repetidor no Windows (precisa de Python 3.10+).
rem Libere a porta 22116/TCP no Firewall do Windows e no roteador.
setlocal
set "ROOT=%~dp0.."
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% "%ROOT%\server\server.py" --db "%ROOT%\server\devices.db" %*
endlocal
