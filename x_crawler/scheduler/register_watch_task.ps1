# Windows 로그인 때 WSL의 크롤러 감시 프로그램(x_crawler/watch.py)을 띄우는 작업을 등록한다.
# Windows PowerShell에서 실행(관리자 권한 불필요):
#   powershell -ExecutionPolicy Bypass -File \\wsl$\Ubuntu\home\son\mixxtopia\x_crawler\scheduler\register_watch_task.ps1
# 지우기: Unregister-ScheduledTask -TaskName mixxtopia-x-crawler-watch -Confirm:$false
#
# - 크롤러는 브라우저 창(WSLg)을 띄우므로 "로그인한 상태에서만 실행"으로 등록한다.
# - conhost --headless로 실행해 콘솔 창이 뜨지 않게 한다(Windows 10 1809+/11).
# - 감시 프로그램은 하나만 돈다(watch.py가 잠금 파일로 중복 실행을 막음).
param(
  [string]$Distro = "Ubuntu",
  [string]$RepoPath = "/home/son/mixxtopia",
  [string]$TaskName = "mixxtopia-x-crawler-watch"
)

$command = "cd $RepoPath && exec x_crawler/.venv/bin/python -m x_crawler.watch"
$action = New-ScheduledTaskAction -Execute "conhost.exe" `
  -Argument "--headless wsl.exe -d $Distro -- bash -lc `"$command`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
  -StartWhenAvailable `
  -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit ([TimeSpan]::Zero) `
  -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) `
  -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
  -Settings $settings -Principal $principal `
  -Description "mixxtopia X 크롤러 감시(휴대폰 알림 실행 요청 + 3시간 보조 실행)" -Force | Out-Null

Start-ScheduledTask -TaskName $TaskName
Write-Host "등록하고 바로 시작했습니다: $TaskName"
Write-Host "로그: $RepoPath/x_crawler/data/logs/watch.log (WSL 안)"
