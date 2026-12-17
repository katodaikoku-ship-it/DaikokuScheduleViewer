param(
    [string]$Date = "",
    [switch]$Push
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$ExtractScript = Join-Path $ScriptDir "extract_schedule.py"

function Resolve-PythonCommand {
    foreach ($candidate in @("python", "py")) {
        if (Get-Command $candidate -ErrorAction SilentlyContinue) {
            return $candidate
        }
    }
    $fallback = Join-Path $env:LOCALAPPDATA "Programs\Python\Python314\python.exe"
    if (Test-Path $fallback) {
        return $fallback
    }
    throw "Python が見つかりません。PATH または Python 3.14 のインストール先を確認してください。"
}

$PythonExe = Resolve-PythonCommand
$ArgsList = @($ExtractScript)
if ($Date -ne "") {
    $ArgsList += @("--date", $Date)
}

Write-Host "スケジュール抽出を実行しています..."
& $PythonExe @ArgsList
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

if ($Push) {
    Push-Location $ProjectRoot
    try {
        git add "pwa/data/schedule.json"
        $diff = git diff --cached --name-only
        if (-not $diff) {
            Write-Host "schedule.json に変更はありませんでした。"
            exit 0
        }
        $commitDate = if ($Date -ne "") { $Date } else { Get-Date -Format "yyyy-MM-dd" }
        git commit -m "Update schedule data ($commitDate)"
        git push
        Write-Host "GitHub へ push しました。"
    } finally {
        Pop-Location
    }
}
