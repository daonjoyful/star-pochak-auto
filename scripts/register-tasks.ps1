# star.pochak (엔터 포착) Windows 작업 스케줄러 자동 등록 스크립트
# 등록 항목:
#   1) StarPochak-CloudDispatch : 매일 6회 (09:15 / 11:45 / 14:15 / 16:45 / 19:15 / 21:45) GitHub Actions 정시 즉시 기동
#   2) StarPochak-Insights      : 매 6시간마다 인스타 성과·팔로워 자동 수집 (insights.mjs --if-older 350)
#   3) StarPochak-PublishDue    : 매 10분마다 예약 대기건 확인 (현재 100% 텔레그램 전달 모드에서는 대기 없음)

$ErrorActionPreference = "Stop"
$projDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$nodeExe = (Get-Command node).Source
$ghExe = (Get-Command gh).Source

function Register-IntervalTask($name, $exe, $scriptArgs, $intervalMinutes) {
    $action = New-ScheduledTaskAction -Execute $exe -Argument $scriptArgs -WorkingDirectory $projDir
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $intervalMinutes) -RepetitionDuration (New-TimeSpan -Days 3650)
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Output "REGISTERED: $name (every ${intervalMinutes}m) -> $exe $scriptArgs"
}

function Register-DailyMultiTimeTask($name, $exe, $scriptArgs, $times) {
    $action = New-ScheduledTaskAction -Execute $exe -Argument $scriptArgs -WorkingDirectory $projDir
    $triggers = @()
    foreach ($t in $times) {
        $triggers += (New-ScheduledTaskTrigger -Daily -At $t)
    }
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Force | Out-Null
    Write-Output ("REGISTERED: $name (daily at " + ($times -join ", ") + ") -> $exe $scriptArgs")
}

Register-DailyMultiTimeTask "StarPochak-CloudDispatch" $ghExe "workflow run star-pochak-reels.yml --repo daonjoyful/star-pochak-auto -f dry_run=false" @("09:15", "11:45", "14:15", "16:45", "19:15", "21:45")
Register-IntervalTask "StarPochak-Insights" $nodeExe "scripts/insights.mjs --if-older 350" 360
Register-IntervalTask "StarPochak-PublishDue" $nodeExe "scripts/publish.mjs --due" 10
Write-Output "ALL TASKS REGISTERED."
