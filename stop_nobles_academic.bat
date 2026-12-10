@echo off
setlocal
powershell -NoProfile -Command "$listener = Get-NetTCPConnection -LocalPort 8519 -State Listen -ErrorAction SilentlyContinue; if ($listener) { Stop-Process -Id $listener.OwningProcess -Force; Write-Output 'Nobles Academic Suite stopped.' } else { Write-Output 'Nobles Academic Suite is not running.' }; Read-Host 'Press Enter to close'"
