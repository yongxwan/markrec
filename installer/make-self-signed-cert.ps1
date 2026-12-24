<#
    生成一张自签名代码签名证书（CN=MarkRec），导出 pfx（私钥，自己收好）和 cer（公钥，可公开分发）。
    只在第一次搭签名时跑一次；证书有效期 10 年，装进证书存储后 installer\sign-local.ps1 直接取用。

    用法：
        pwsh -File installer\make-self-signed-cert.ps1
        pwsh -File installer\make-self-signed-cert.ps1 -Password "换成你自己的口令"

    New-SelfSignedCertificate 在个别机器上会报 CertEnroll 0x80090017，所以这里用 .NET 的
    CertificateRequest 直接签发，不依赖 CertEnroll。
#>
param(
    [string]$Subject = "CN=MarkRec, O=MarkRec, C=CN",
    [string]$Password = "MarkRec-2026",
    [int]$Years = 10,
    [string]$OutDir = "$env:USERPROFILE\MarkRec-signing"
)

$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$rsa = [System.Security.Cryptography.RSA]::Create(2048)
$req = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new(
    $Subject,
    $rsa,
    [System.Security.Cryptography.HashAlgorithmName]::SHA256,
    [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)

$req.CertificateExtensions.Add(
    [System.Security.Cryptography.X509Certificates.X509BasicConstraintsExtension]::new([bool]$false, [bool]$false, [int]0, [bool]$true))
$req.CertificateExtensions.Add(
    [System.Security.Cryptography.X509Certificates.X509KeyUsageExtension]::new(
        [System.Security.Cryptography.X509Certificates.X509KeyUsageFlags]::DigitalSignature, [bool]$true))
$oids = [System.Security.Cryptography.OidCollection]::new()
$oids.Add([System.Security.Cryptography.Oid]::new("1.3.6.1.5.5.7.3.3")) | Out-Null    # Code Signing
$req.CertificateExtensions.Add(
    [System.Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]::new($oids, [bool]$false))
$req.CertificateExtensions.Add(
    [System.Security.Cryptography.X509Certificates.X509SubjectKeyIdentifierExtension]::new($req.PublicKey, [bool]$false))

$cert = $req.CreateSelfSigned(
    [DateTimeOffset]::Now.AddDays(-1),
    [DateTimeOffset]::Now.AddYears($Years))

$pfxPath = Join-Path $OutDir "MarkRec-codesign.pfx"
$cerPath = Join-Path $OutDir "MarkRec-codesign.cer"
[IO.File]::WriteAllBytes($pfxPath, $cert.Export(
    [System.Security.Cryptography.X509Certificates.X509ContentType]::Pfx, $Password))
[IO.File]::WriteAllBytes($cerPath, $cert.Export(
    [System.Security.Cryptography.X509Certificates.X509ContentType]::Cert))

$secure = ConvertTo-SecureString -String $Password -Force -AsPlainText
$imported = Import-PfxCertificate -FilePath $pfxPath -CertStoreLocation Cert:\CurrentUser\My -Password $secure

Write-Host "证书主题：$($imported.Subject)"
Write-Host "指纹    ：$($imported.Thumbprint)"
Write-Host "有效期至：$($imported.NotAfter.ToString('yyyy-MM-dd'))"
Write-Host "pfx（私钥，切勿提交到仓库）：$pfxPath"
Write-Host "cer（公钥，可分发给使用者）：$cerPath"
Write-Host "`n下一步：复制 cer 到 installer\certs\MarkRec-codesign.cer，然后跑 installer\sign-local.ps1"