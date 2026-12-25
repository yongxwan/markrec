<#
    MarkRec MSI 打包脚本（Windows）

    用法：
        powershell -ExecutionPolicy Bypass -File installer\build-msi.ps1
        powershell -ExecutionPolicy Bypass -File installer\build-msi.ps1 -Version 0.2.1

    前置：
        - Python 3.10+ 在 PATH
        - .NET SDK / Runtime（脚本会在缺失时尝试 dotnet tool install WiX）

    产物：
        MarkRec-<版本>-x64.msi
#>
param(
    [string]$Version = "0.3.25",
    # 指定解释器（虚拟环境 / 多版本并存时用），默认走 PATH 里的 python
    [string]$Python = "python",
    [switch]$SkipDeps,
    [switch]$SkipPyInstaller,
    # 精简版：不打包 ffmpeg（靠系统 PATH / MARKREC_FFMPEG 变量），并去掉软件 OpenGL 兜底
    [switch]$Lite
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# dotnet 走用户目录安装时（dotnet-install.ps1），wix 在 ~\.dotnet\tools 下，
# 新开的会话不一定会带上这段 PATH，这里手动补上。
$env:PATH = "$env:USERPROFILE\.dotnet;$env:USERPROFILE\.dotnet\tools;$env:PATH"

function Step($text) { Write-Host "`n=== $text ===" -ForegroundColor Cyan }

Step "0/5 检查图标与向导位图"
# 每次都重出：位图（品牌栏、横幅）是烘死的资源，只在图标缺失时才生成的话，
# 版本号/文案改了安装包还是老图。脚本很快（<1 秒）。
& $Python installer\make_assets.py

Step "1/5 安装 Python 依赖"
if (-not $SkipDeps) {
    & $Python -m pip install --upgrade pip | Out-Null
    & $Python -m pip install -r requirements.txt
    & $Python -m pip install --upgrade pyinstaller
}

Step "2/5 PyInstaller 打包程序目录"
if (-not $SkipPyInstaller) {
    & $Python -m PyInstaller --noconfirm --clean --windowed --name MarkRec `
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
}
if (-not (Test-Path "dist\MarkRec\MarkRec.exe")) {
    throw "找不到 dist\MarkRec\MarkRec.exe，PyInstaller 没有正常产出。"
}

Step "2.5/5 裁剪用不上的运行时文件"
# PyInstaller 的 PySide6 hook 会把整包 Qt 都带进来（QML / PDF / 虚拟键盘 / 各语言翻译），
# 我们用不到。--exclude-module 管不到这些「package data」，所以在产物目录里点名删。
$internal = "dist\MarkRec\_internal"
$dead = @(
    "PySide6\Qt6Qml.dll", "PySide6\Qt6QmlMeta.dll", "PySide6\Qt6QmlModels.dll",
    "PySide6\Qt6QmlWorkerScript.dll", "PySide6\Qt6Quick.dll",
    "PySide6\Qt6Pdf.dll", "PySide6\Qt6VirtualKeyboard.dll",
    "PySide6\plugins\platforminputcontexts",      # 只有虚拟键盘插件
    "PySide6\plugins\imageformats\qpdf.dll",
    "PIL\_avif.cp313-win_amd64.pyd",               # 只存 PNG/JPEG，AVIF 解码器用不上
    # 我们不用 QOpenGLWidget / RHI，Qt 的软件 OpenGL 兜底（19.7 MB）纯属白占体积，
    # 还会让杀软在启动时多扫 20 MB
    "PySide6\opengl32sw.dll"
)
if ($Lite) {
    $dead += @("imageio_ffmpeg")
}
$before = (Get-ChildItem "dist\MarkRec" -Recurse -File | Measure-Object Length -Sum).Sum
foreach ($rel in $dead) {
    $path = Join-Path $internal $rel
    if (Test-Path $path) { Remove-Item $path -Recurse -Force }
}
# 翻译文件只留简体中文（Qt 自带对话框才会用到）
$tr = Join-Path $internal "PySide6\translations"
if (Test-Path $tr) {
    Get-ChildItem $tr -File | Where-Object { $_.Name -notlike "*zh_CN*" } | Remove-Item -Force
}
# 一堆 license 目录，占了近 1 MB，用户不会去翻
Get-ChildItem $internal -Directory | Where-Object { $_.Name -like "*.dist-info" } | ForEach-Object {
    $lic = Join-Path $_.FullName "licenses"
    if (Test-Path $lic) { Remove-Item $lic -Recurse -Force }
}
$after = (Get-ChildItem "dist\MarkRec" -Recurse -File | Measure-Object Length -Sum).Sum
Write-Host ("程序目录：{0:N1} MB -> {1:N1} MB" -f ($before/1MB), ($after/1MB))

Step "3/5 准备 WiX 工具链"
if (-not (Get-Command wix -ErrorAction SilentlyContinue)) {
    Write-Host "未检测到 wix，尝试通过 dotnet tool 安装 WiX v5 ..."
    # 必须锁 5.*：从 WiX v7 起需要先接受 OSMF 商业许可协议，
    # 直接装最新版会在编译时被 WIX7015 拦下。
    dotnet tool install --global wix --version 5.*
    $env:PATH = "$env:PATH;$env:USERPROFILE\.dotnet\tools"
    if (-not (Get-Command wix -ErrorAction SilentlyContinue)) {
        throw "wix 安装失败。请安装 .NET SDK 后重试：https://dotnet.microsoft.com/download"
    }
}
$wixVersion = (wix --version) -split '\+' | Select-Object -First 1
Write-Host "WiX 版本：$wixVersion"
# 向导是手写的，不再依赖 WixToolset.UI.wixext；只有自己改回内置 WixUI 时才需要：
#   wix extension add -g "WixToolset.UI.wixext/$wixVersion"

Step "4/5 生成文件清单"
# WiX v4 起 heat.exe 已被移除，官方替代是 Heat 扩展的 <Files>；
# 这里用自己的 python 脚本扫目录，产物完全可预期，CI 上也不用额外装扩展。
if (Test-Path "installer\AppFiles.wxs") { Remove-Item "installer\AppFiles.wxs" }
& $Python installer\harvest.py
if (-not (Test-Path "installer\AppFiles.wxs")) {
    throw "harvest 没有生成 installer\AppFiles.wxs。"
}

Step "5/5 编译 MSI"
$msi = "MarkRec-$Version-x64.msi"
# 先删掉旧产物：wix build 失败时旧文件还在，后面的 Test-Path 会误报成功
if (Test-Path $msi) { Remove-Item $msi -Force }
wix build "installer\MarkRec.wxs" "installer\AppFiles.wxs" `
    -arch x64 `
    -d Version=$Version `
    -o $msi
if ($LASTEXITCODE -ne 0) { throw "wix build 失败（exit $LASTEXITCODE），看上面的报错。" }

if (Test-Path $msi) {
    $size = [math]::Round((Get-Item $msi).Length / 1MB, 1)
    Write-Host "`n完成：$msi（$size MB）" -ForegroundColor Green
    Write-Host "安装测试建议在干净环境（或虚拟机）里跑一遍：安装 → 勾选/取消复选框 → 卸载检查残留。"
} else {
    throw "MSI 未生成，请查看上面的 wix build 报错。"
}
