# 免费代码签名：SignPath Foundation 申请与接入

MarkRec 是 MIT 开源项目，符合 [SignPath Foundation](https://signpath.org/) 的免费签名条件。
免费计划的特点是：**证书签发给 SignPath Foundation，而不是个人**，用户看到的发布者是
`SignPath Foundation`；私钥存在对方的 HSM 里，每次发版由维护者人工批准一次。

代价是硬性的：**只能签由 CI（GitHub 托管的 runner）从仓库源码编出来的产物**，
本地编的 exe 不能拿去签。仓库里的 `.github/workflows/build.yml` 已经按这个要求组织好了。

---

## 一、申请（把下面英文原文填进 signpath.org 的表单）

入口：<https://signpath.org/> → *Apply for Free Code Signing*。

需要填的三类信息：仓库地址、下载页地址、项目说明。项目说明建议直接用这段：

> **Project name:** MarkRec
>
> **Repository:** https://github.com/yongxwan/markrec
>
> **Download page:** https://github.com/yongxwan/markrec/releases
>
> **License:** MIT (OSI-approved, no commercial dual-licensing, no proprietary components)
>
> **Description:**
> MarkRec is a lightweight screen recorder and screenshot tool for Windows, written in
> Python with PySide6. It provides a small always-on-top floating toolbar for starting a
> recording, taking screenshots, and drawing annotations; recordings are produced with
> ffmpeg (H.264/AAC MP4) and can include the microphone and system audio. It also supports
> scrolling capture (stitching several frames into one long screenshot), window capture,
> and a built-in image editor.
>
> **Distribution form:** two artifacts, both built by our GitHub Actions workflow from the
> public repository — an MSI installer (WiX) and a portable single-file EXE (PyInstaller).
>
> **Data collection:** none. There is no telemetry, no analytics, no account and no
> auto-update channel. The only network access is a read-only request to
> `https://api.github.com/repos/yongxwan/markrec/releases/latest`, sent **only** when the
> user explicitly clicks "Check for updates" in the settings window, in order to display
> the latest version number and open the release page in the browser. Nothing is
> downloaded or installed automatically, no user or machine identifier is transmitted,
> and the application is fully offline at all other times.
>
> **System changes:** the MSI installs to `C:\Program Files\MarkRec`, creates a Start Menu
> shortcut and an optional desktop shortcut, and registers an uninstaller in
> *Apps & features*. The portable EXE writes nothing outside its own folder and the user's
> chosen output directory.
>
> **Uninstallation:** through Windows *Apps & features* / *Add or remove programs*, or
> `msiexec /x` with the product code; no leftovers in the registry or ProgramData.
>
> **Not a hacking tool:** it contains no vulnerability scanners, no privilege escalation,
> no anti-forensics, and no background networking (see the update-check note above).
>
> **Build pipeline:** every release is built by GitHub Actions on `windows-latest`
> (`.github/workflows/build.yml`), and signing will be integrated through the official
> `signpath/github-action-submit-signing-request` action with the artifact configurations
> in `installer/signpath/`.

如果表单问「whether your project is already released」：是，Releases 页面已有 v0.3.x 系列。
问「project maintainer」：填 yongxwan / 1486826256@qq.com。

审核一般几个工作日，通过后会收到组织邀请和一个 organization ID。

---

## 二、批准之后在 SignPath 后台做的事

1. **建项目**：slug 填 `markrec`（要和 workflow 里一致）。
2. **建 signing policy**：slug 填 `release-signing`，类型选 release signing，
   打开人工审批（默认就是每次签名要批准一次）。
3. **建两个 artifact configuration**：
   - slug `portable-exe`，内容用 `installer/signpath/portable-exe.xml`
   - slug `msi`，内容用 `installer/signpath/msi.xml`

   也可以先上传一份现有产物当样本，让它自动生成配置，再对照这两份文件改。
4. **装 SignPath GitHub App**，授权访问 `yongxwan/markrec`（免费 OSS 计划要求能核对
   "产物确实由该仓库的 workflow 编出来"）。
5. **发 API token**：在个人设置里生成，给 submitter 权限。

## 三、配到 GitHub 仓库里

```powershell
# 用 gh CLI 配，仓库根目录执行
gh secret set SIGNPATH_API_TOKEN --body "<SignPath 后台生成的 token>"
gh variable set SIGNPATH_ORGANIZATION_ID --body "<SignPath 组织 ID>"
```

两个值一配上，`.github/workflows/build.yml` 里的签名步骤就会自动启用（没配就自动跳过，
所以现在推代码不会因为缺配置而失败）。之后：

```powershell
git tag v0.3.17
git push origin v0.3.17
```

流程是：CI 编出 exe 和 MSI → 上传为未签名 artifact → 向 SignPath 提签名请求 →
你在 SignPath 后台（或邮件里的链接）点批准 → 签好的文件回到 workflow →
`Get-AuthenticodeSignature` 逐个校验 → 连同 `SHA256SUMS.txt` 一起传到 Release。

## 四、怎么验证签名成功

任意一台 Windows 上：

```powershell
Get-AuthenticodeSignature .\MarkRec-0.3.17-x64.msi | Format-List Status, StatusMessage, SignerCertificate
```

`Status` 为 `Valid`、`SignerCertificate.Subject` 里出现 `CN=SignPath Foundation` 即为成功。
GUI 里则是：文件属性 → 数字签名 → 看到签名者；安装时 UAC 弹窗显示 `SignPath Foundation`
而不是「未知发布者」。

## 五、几个必须提前知道的坑

- **签了名不等于立刻没有 SmartScreen 提示。** 新证书的声誉从零开始，前几十到上百次下载
  仍可能出现「Windows 已保护你的电脑」，要靠下载量和使用时长养。过渡期把
  `SHA256SUMS.txt` 一起发出来，并在 README 里写一句"如何校验"，能有效降低对方的顾虑。
- **不能签本地构建。** SignPath 只签它流水线里产生的产物，这是它保证"二进制来自该仓库"
  的方式；想改代码就推 tag 重新走 CI，别想着手动补签。
- **同一 tag 不要重跑签名**，除非你在 SignPath 的 pipeline policy 里允许 rerun；默认策略
  会给重新运行加限制。
- **证书主体不是你的名字。** 想要「发布者显示 yongxwan」就得走 Certum Open Source
  （约 €49/年，仅限个人非商业用途）或 Azure Trusted Signing（约 $10/月）。
  SignPath 免费档显示的是 `SignPath Foundation`。
- **以后要深度签名 MSI 内部文件**（MarkRec.exe、_internal 下的 DLL）：在 SignPath 后台上传
  一份 MSI 样本让它生成带目录结构的配置，再把文件清单换成通配符，不用手写 170 多个条目。
  当前只签外壳，已足够消除「未知发布者」。
