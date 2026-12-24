<#
    把 MarkRec 的自签名证书装进当前用户的信任存储，这样本机就不会再提示「未知发布者」。
    只影响当前用户，不需要管理员权限（装根证书时 Windows 会弹一次安全警告，点「是」即可）。

    用法：
        pwsh -File installer\trust-cert.ps1
        pwsh -File installer\trust-cert.ps1 -Cer D:\下载\MarkRec-codesign.cer

    想撤销：
        从 certmgr.msc 的「受信任的根证书颁发机构 → 证书」里删掉 MarkRec 即可。
#>
param(
    [string]$Cer = ""
)

$ErrorActionPreference = "Stop"
if (-not $Cer) {
    $Cer = Join-Path $PSScriptRoot "certs\MarkRec-codesign.cer"
}
if (-not (Test-Path -LiteralPath $Cer)) {
    throw "找不到证书文件：$Cer"
}

Import-Certificate -FilePath $Cer -CertStoreLocation Cert:\CurrentUser\Root | Out-Null
Import-Certificate -FilePath $Cer -CertStoreLocation Cert:\CurrentUser\TrustedPublisher | Out-Null

Write-Host "已导入：$Cer"
Write-Host "位置：当前用户 \ 受信任的根证书颁发机构 + 受信任的发布者"
Write-Host "现在再双击安装包，发布者会显示为「MarkRec」。"