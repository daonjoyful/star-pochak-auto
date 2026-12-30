# star.pochak (엔터 포착) Windows 작업 스케줄러 자동 등록 스크립트
# Orca 앱이 꺼져 있거나 PC/서버가 재시작돼도 OS 레벨에서 독립 실행됩니다.
# 등록 항목:
#   1) StarPochak-SlotWatch  : 매일 11:55 / 16:55 / 20:55 릴스 슬롯 미전달 감시 + 최신 이슈 TOP 5 텔레그램 알림
#   2) StarPochak-Insights   : 매 6시간마다 인스타 성과·팔로워 자동 수집 (insights.mjs --if-older 350)
#   3) StarPochak-PublishDue : 매 10분마다 예약 대기건 확인 (현재 100% 텔레그램 전달 모드에서는 대기 없음)

$ErrorActionPreference = "Stop"
$projDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$nodeExe = (Get-Command node).Source

function Register-IntervalTask($name, $scriptArgs, $intervalMinutes) {
    $action = New-ScheduledTaskAction -Execute $nodeExe -Argument $scriptArgs -WorkingDirectory $projDir
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $intervalMinutes) -RepetitionDuration (New-TimeSpan -Days 3650)
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
    Write-Output "REGISTERED: $name (every ${intervalMinutes}m) -> node $scriptArgs"
}

function Register-DailyMultiTimeTask($name, $scriptArgs, $times) {
    $action = New-ScheduledTaskAction -Execute $nodeExe -Argument $scriptArgs -WorkingDirectory $projDir
    $triggers = @()
    foreach ($t in $times) {
        $triggers += (New-ScheduledTaskTrigger -Daily -At $t)
    }
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 10)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $triggers -Settings $settings -Force | Out-Null
    Write-Output ("REGISTERED: $name (daily at " + ($times -join ", ") + ") -> node $scriptArgs")
}

Register-DailyMultiTimeTask "StarPochak-SlotWatch" "scripts/slot-watch.mjs" @("11:55", "16:55", "20:55")
Register-IntervalTask "StarPochak-Insights" "scripts/insights.mjs --if-older 350" 360
Register-IntervalTask "StarPochak-PublishDue" "scripts/publish.mjs --due" 10
Write-Output "ALL TASKS REGISTERED."
