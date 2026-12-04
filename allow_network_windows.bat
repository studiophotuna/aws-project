@echo off
REM Lets colleagues on the office network reach AWS Project on this computer (port 5000).
REM Right-click this file and choose "Run as administrator". Only needed once.
REM Your company may manage the firewall centrally - if this is refused, ask IT to allow inbound TCP port 5000.
net session >nul 2>&1
if errorlevel 1 (
  echo Please right-click allow_network_windows.bat and choose "Run as administrator".
  pause
  exit /b 1
)
netsh advfirewall firewall delete rule name="AWS Project (port 5000)" >nul 2>&1
netsh advfirewall firewall add rule name="AWS Project (port 5000)" dir=in action=allow protocol=TCP localport=5000 profile=domain,private
if errorlevel 1 (
  echo Could not add the firewall rule. Ask IT to allow inbound TCP port 5000 on this computer.
) else (
  echo Done. Colleagues on the office network can now open the address shown when AWS Project starts.
)
pause
