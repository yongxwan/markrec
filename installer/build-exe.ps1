#requires -Version 5.1
<#
.SYNOPSIS
    打包免安装单文件版 MarkRec.exe（PyInstaller --onefile）。

.DESCRIPTION
    产出 dist\MarkRec-Portable-<版本>-x64.exe，双击即用、无需安装。
    MSI 仍是推荐的分发方式（有卸载项、有桌面快捷方式）；
    这个 exe 主要给「下载完就想马上试一下」的人，以及不想走安装流程的机器。

    注意：onefile 会把全部依赖（含约 100 MB 的 ffmpeg）打进单个 exe，
    每次启动要解包到 %TEMP% 下的临时目录，首次启动大约多等 2–5 秒，
    退出后临时目录自动清理。这不是 bug，是 onefile 的固有代价。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File installer\build-exe.ps1
    powershell -ExecutionPolicy Bypass -File installer\build-exe.ps1 -SkipDeps
#>
param(
    [switch]$SkipDeps,
    [string]$Version = "",
    # 指定解释器（虚拟环境 / 多版本并存时用），默认走 PATH 里的 python
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Step($text) { Write-Host "`n=== $text ===" -ForegroundColor Cyan }

# 版本号默认读代码里的 __version__，避免 exe 名字和程序自报版本不一致
if (-not $Version) {
    $line = Select-String -Path "markrec\__init__.py" -Pattern '__version__\s*=\s*"([^"]+)"'
    $Version = $line.Matches[0].Groups[1].Value
}

Step "0/3 检查图标"
if (-not (Test-Path "markrec\assets\icon.ico")) {
    & $Python installer\make_assets.py
}

Step "1/3 安装依赖"
if (-not $SkipDeps) {
    & $Python -m pip install --upgrade pip | Out-Null
    & $Python -m pip install -r requirements.txt
    & $Python -m pip install --upgrade pyinstaller
}

Step "2/3 PyInstaller onefile 打包"
# 单独用 dist-exe / build-exe，别覆盖 MSI 用的 dist\MarkRec 目录
& $Python -m PyInstaller --noconfirm --clean --onefile --windowed --name MarkRec `
    --distpath "dist-exe" --workpath "build-exe" --specpath "." `
    --icon "markrec\assets\icon.ico" `
    --add-data "markrec\assets;markrec\assets" `
    --hidden-import markrec.capture.scroller `
        --hidden-import mss `
        --collect-all mss `
    --hidden-import dxcam `
    --collect-all dxcam `
    --collect-all sounddevice `
    --collect-all soundcard `
    --exclude-module PySide6.QtQml `
    --exclude-module PySide6.QtQuick `
    --exclude-module PySide6.QtQuickWidgets `
    --exclude-module PySide6.QtQuickControls2 `
    --exclude-module PySide6.QtPdf `
    --exclude-module PySide6.QtPdfWidgets `
    --exclude-module PySide6.QtWebEngineCore `
    --exclude-module PySide6.QtWebEngineWidgets `
    --exclude-module PySide6.QtWebChannel `
    --exclude-module PySide6.QtMultimedia `
    --exclude-module PySide6.QtMultimediaWidgets `
    --exclude-module PySide6.QtCharts `
    --exclude-module PySide6.QtDataVisualization `
    --exclude-module PySide6.QtDesigner `
    --exclude-module PySide6.QtUiTools `
    --exclude-module PySide6.QtHelp `
    --exclude-module PySide6.QtTest `
    --exclude-module scipy `
    --exclude-module matplotlib `
    --exclude-module pandas `
    --exclude-module tkinter `
    run.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败（exit $LASTEXITCODE）" }

Step "3/3 命名产物"
$src = "dist-exe\MarkRec.exe"
if (-not (Test-Path $src)) { throw "没有找到 $src" }
$name = "MarkRec-Portable-$Version-x64.exe"
Copy-Item -LiteralPath $src -Destination $name -Force
# onefile 的中间产物（build 目录与 spec）留着无妨，MSI 构建还会复用 dist
$size = [math]::Round((Get-Item $name).Length / 1MB, 1)
Write-Host "`n完成：$name（$size MB）" -ForegroundColor Green
