@echo off
setlocal EnableExtensions
title Parar The Council 2.0

echo Encerrando servicos do The Council 2.0 (portas 8089, 8000, 3000)...
powershell -NoProfile -Command "$ports = @(8089, 8000, 3000); $pids = Get-NetTCPConnection -LocalPort $ports -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; if ($pids) { foreach ($p in $pids) { try { $proc = Get-Process -Id $p -ErrorAction SilentlyContinue; Write-Output ('Encerrando PID ' + $p + ' (' + $proc.ProcessName + ')'); Stop-Process -Id $p -Force -ErrorAction SilentlyContinue } catch {} } } else { Write-Output 'Nenhum servico ativo nas portas 8089, 8000 ou 3000.' }"
echo [OK] Servicos encerrados.
if /I not "%~1"=="--no-pause" ping -n 3 127.0.0.1 >nul
exit /b 0
