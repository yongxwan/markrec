<#
    用本机自签名证书给 MarkRec 的产物打 Authenticode 签名。

    用法（在仓库根目录）：
        pwsh -File installer\sign-local.ps1
        pwsh -File installer\sign-local.ps1 -Path MarkRec-0.3.22-x64.msi,MarkRec-Portable-0.3.22-x64.exe

    证书从哪来（按顺序找）：
        1) -Pfx 指定的 pfx 文件（临时导入当前用户「个人」存储）
        2) 当前用户 / 本机「个人」存储里 Subject 含 "CN=MarkRec" 的代码签名证书

    注意：私钥就是身份。pfx 不要进仓库、不要发给下载者，
    对外只发 installer\certs\MarkRec-codesign.cer（公钥证书）。
#>
param(
    [string[]]$Path = @(),
    [string]$Pfx = "",
    [string]$PfxPassword = "",
    [string]$Subject = "CN=MarkRec"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
if (-not $Path -or $Path.Count -eq 0) {
    $Path = Get-ChildItem $root -File -Filter "MarkRec-*" |
        Where-Object { $_.Extension -in ".msi", ".exe" } |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 2 -ExpandProperty FullName
}

function Get-SigningCert {
    if ($Pfx) {
        $secure = ConvertTo-SecureString -String $PfxPassword -Force -AsPlainText
        return Import-PfxCertificate -FilePath $Pfx -CertStoreLocation Cert:\CurrentUser\My -Password $secure
    }
    foreach ($store in @("Cert:\CurrentUser\My", "Cert:\LocalMachine\My")) {
        $found = Get-ChildItem $store -CodeSigningCert -ErrorAction SilentlyContinue |
            Where-Object { $_.Subject -like "*$Subject*" -and $_.HasPrivateKey } |
            Sort-Object NotAfter -Descending |
            Select-Object -First 1
        if ($found) { return $found }
    }
    throw "没找到可用的代码签名证书（$Subject）。先跑 installer\make-self-signed-cert.ps1，或用 -Pfx 指定。"
}

$cert = Get-SigningCert
Write-Host "签名证书：$($cert.Subject)"
Write-Host "指纹：$($cert.Thumbprint)  有效期至：$($cert.NotAfter.ToString('yyyy-MM-dd'))`n"

$failed = 0
foreach ($file in $Path) {
    if (-not (Test-Path -LiteralPath $file)) {
        Write-Host "跳过（不存在）：$file" -ForegroundColor Yellow
        $failed++
        continue
    }
    $result = Set-AuthenticodeSignature -FilePath $file -Certificate $cert -HashAlgorithm SHA256
    $sig = Get-AuthenticodeSignature -FilePath $file
    $name = Split-Path -Leaf $file
    if (-not $sig.SignerCertificate) {
        Write-Host "$name  ->  签名失败：$($result.StatusMessage)" -ForegroundColor Red
        $failed++
        continue
    }
    # 证书没进系统信任根时，Get-AuthenticodeSignature 会报「不受信任的根」；
    # 这里用「把这张自签证书当根」的自定义链单独验证签名本身是否完好
    $chain = [System.Security.Cryptography.X509Certificates.X509Chain]::new()
    $chain.ChainPolicy.RevocationMode = "NoCheck"
    $chain.ChainPolicy.TrustMode = "CustomRootTrust"
    $chain.ChainPolicy.CustomTrustStore.Add($sig.SignerCertificate) | Out-Null
    $chainOk = $chain.Build($sig.SignerCertificate)
    Write-Host ("{0}  ->  签名者 {1}  自签校验 {2}  系统状态 {3}" -f $name, $sig.SignerCertificate.Subject, $chainOk, $sig.Status)
}

if ($failed -gt 0) { exit 1 }
Write-Host "`n完成。别人第一次运行仍可能提示「未知发布者」，把 installer\certs\MarkRec-codesign.cer 装进「受信任的根证书颁发机构」后就不会再提示。"