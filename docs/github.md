# 把 MarkRec 发布到 GitHub：完整操作手册

写给“有 GitHub 账号、但没发布过开源项目”的情况。按顺序做，全程大约 30 分钟，其中大半时间是在等 MSI/exe 上传。

---

## 0. 先看现状：已经准备好的和还差的

仓库里已经有这些东西，不用再补：

| 文件 | 作用 |
| --- | --- |
| `LICENSE` | MIT 许可，GitHub 会自动在仓库首页识别成 “MIT license” |
| `README.md` | 项目介绍、功能表、构建方式、许可说明 |
| `CONTRIBUTING.md` | 别人怎么跑起来、怎么自检、怎么提 PR |
| `.gitignore` | 已经挡掉 `build/`、`dist/`、`*.msi`、`*.exe`、`*.mp4`、`*.zip`、`settings.json` 等 |
| `.github/ISSUE_TEMPLATE/bug_report.md` | 提 issue 的模板 |
| `.github/workflows/build.yml` | 推 tag 时自动在 GitHub 的 Windows 机器上构建 exe 和 MSI，并挂到 Release |

还没做的只有三件事：**建远程仓库、把代码推上去、发第一个 Release**。

本地已经 `git init` 过（分支 `main`），跟踪 92 个文件、约 4.2 MB，构建产物一个都没进仓库。下面从“首次提交”接着做。

---

## 1. 配好身份，做第一次提交

Git 需要知道提交是谁写的。用户名建议和 GitHub 用户名一致；邮箱用 GitHub 账号里那个（或用 GitHub 提供的匿名邮箱 `12345678+用户名@users.noreply.github.com`，在 GitHub 的 Settings → Emails 里能看到）。

```powershell
cd "C:\Users\admin\Doubao\chats\2026-12-14\new-chat-1\markrec"

# 只对这个仓库生效（推荐），也可以用 --global 设成全局
git config user.name  "你的GitHub用户名"
git config user.email "你的邮箱"

# 确认要提交的东西里没有私人内容
git status --short

git commit -m "feat: MarkRec v0.3.11 — 悬浮工具条录屏 + 截图 + 录制中标注"
```

提交前顺手检查三件事，一旦推到公开仓库就收不回来：

1. `git status` 里不该出现 `*.mp4`、`MarkRec_*.png`（录屏和截图里常有客户名、内部系统界面）。
2. 代码里没有写死的个人路径、内网地址、密钥。
3. 没有 `settings.json`（它在 `%APPDATA%\MarkRec`，本来也不在仓库里）。

想确认某个文件为什么被忽略，用：

```powershell
git check-ignore -v 文件名
```

---

## 2. 在网页上建一个空仓库

1. 打开 https://github.com/new 。
2. **Repository name** 填 `markrec`。
3. **Description** 填一句简介，推荐：
   `FastStone 风格的 Windows 录屏 + 截图工具，支持录制中标注、滚动长截图。`
4. 选 **Public**（要开源就必须公开）。
5. **三个初始化选项全部不要勾**：不勾 Add a README file、不勾 Add .gitignore、不勾 Choose a license。仓库里已经有这些文件，勾了会立刻产生一次提交，跟你本地历史冲突。
6. 点 **Create repository**。

建好后页面会显示一串地址，形如 `https://github.com/你的用户名/markrec.git`，下一步要用。

---

## 3. 选一种认证方式，让本机能推上去

GitHub 早就关闭了“账号密码推送”，必须用 **PAT（个人访问令牌）** 或 **SSH 密钥**。二选一即可。

### 方案 A：PAT + HTTPS（最省事，适合只推一两次）

1. 网页右上角头像 → **Settings**。
2. 左侧最下面 → **Developer settings**。
3. **Personal access tokens** → **Tokens (classic)** → 右上 **Generate new token (classic)**。
4. Note 填 `markrec-push`；Expiration 选 90 days（或 No expiration，方便但要小心保管）。
5. 勾选权限：只勾 **`repo`**（整块）就够了，别全勾。
6. 点 **Generate token**，页面上会出现 `ghp_xxxxxxxx...`。**只显示这一次**，复制下来存好。

然后推送时用户名填 GitHub 用户名，密码处粘贴这个 token。Windows 会把凭据存进“凭据管理器”，下次不用再输。

> 如果之前存过错密码导致一直 403，先清掉：控制面板 → 凭据管理器 → Windows 凭据 → 删除 `git:https://github.com`，再推一次。

### 方案 B：SSH 密钥（一次配好，长期免密）

```powershell
ssh-keygen -t ed25519 -C "你的邮箱"      # 一路回车，密码可留空
Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub | Set-Clipboard
```

复制到的公钥贴到 GitHub：头像 → **Settings** → **SSH and GPG keys** → **New SSH key** → 粘贴 → Add。

验证：

```powershell
ssh -T git@github.com
# 看到 "Hi 用户名! You've successfully authenticated" 就成了
```

---

## 4. 关联远程仓库并推送

```powershell
cd "C:\Users\admin\Doubao\chats\2026-12-14\new-chat-1\markrec"

# 方案 A（HTTPS）
git remote add origin https://github.com/你的用户名/markrec.git

# 方案 B（SSH）
# git remote add origin git@github.com:你的用户名/markrec.git

git push -u origin main
```

第一次推 4.2 MB，几秒钟。推送完成后刷新网页，应该能看到 92 个文件、README 正常渲染、右侧显示 “MIT license”。

几个常见拦路虎：

| 报错 | 原因与处理 |
| --- | --- |
| `remote origin already exists` | 已经加过地址，改用 `git remote set-url origin <新地址>` |
| `Support for password authentication was removed` | 用了账号密码，改成 PAT 或 SSH |
| `failed to push some refs / non-fast-forward` | 远程有提交（多半是建仓库时勾了 README），`git pull --rebase origin main` 再推 |
| `RPC failed; HTTP 413` | 单次推送太大，本项目不会遇到；真遇到就 `git config http.postBuffer 524288000` |
| 中文文件名显示成 `\344\275\277...` | 只是显示转义，`git config core.quotepath false` 即可恢复正常显示 |

---

## 5. 仓库“装修”五项（10 分钟，决定别人第一眼的观感）

进入仓库页面，逐个做：

1. **About（右侧齿轮）**
   - Description：同建仓库那句。
   - Website：可以先留空，有主页再填。
   - Topics 填：`screen-recorder`、`screenshot`、`windows`、`pyside6`、`ffmpeg`、`annotation`、`faststone`。
2. **Social preview**：Settings → General → Social preview 上传一张 1280×640 的图（工具条截图 + 标题拼一张即可），分享链接时的缩略图就是它。
3. **Features**：Settings → General → Features，确认 **Issues** 打开，**Discussions** 可选开。
4. **Releases**：见第 6 步。
5. **README 加徽章**（可选但好看），在 `README.md` 标题下面加：

```markdown
![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0067C0)
![license](https://img.shields.io/badge/license-MIT-green)
![version](https://img.shields.io/badge/version-0.3.11-0067C0)
```

---

## 6. 发第一个 Release（v0.3.11）

Release 是“给用户下载的成品”，MSI 和 exe 都挂在这里，**不要提交进 Git 历史**（`.gitignore` 已经排除）。

本地这两个文件已经构建好了：

| 文件 | 体积 | 说明 |
| --- | --- | --- |
| `MarkRec-0.3.11-x64.msi` | 66.8 MB | 安装版，安装完成页有“创建桌面快捷方式”复选框 |
| `MarkRec-Portable-0.3.11-x64.exe` | 104 MB | 免安装版，双击即用 |

操作：

1. 仓库页右侧 **Releases** → **Create a new release**。
2. **Choose a tag** 输入 `v0.3.11` → 点 **Create new tag: v0.3.11 on publish**。
3. **Release title** 填 `MarkRec v0.3.11`。
4. **Describe this release** 粘贴下面这段（按需改）：

```markdown
第一个公开版本。

## 功能
- 悬浮小工具条：全屏 / 区域 / 窗口 / 滚动长截图，一键进标注编辑器
- 录制 MP4（H.264 + AAC），可只录麦克风，也可同时录电脑播放的声音
- 录制中直接在画面上画笔、拉强调框、打箭头，笔迹烧进成片
- 片头标题帧（1～3 秒），讲课题号、章节名直接写上去
- 鼠标品牌蓝光斑，观众一眼看到光标位置
- 三档画质，4K 静态讲解约 150～250 MB/小时

## 安装
- 安装版：下载 `MarkRec-0.3.11-x64.msi`，一路下一步；最后一页可勾选创建桌面快捷方式
- 免安装版：下载 `MarkRec-Portable-0.3.11-x64.exe`，双击运行

首次运行若被 SmartScreen 拦下，点“更多信息 → 仍要运行”（安装包没有代码签名证书）。
详细用法见仓库内 `docs/MarkRec-使用说明.pdf`。
```

5. **Attach binaries**：把 `MarkRec-0.3.11-x64.msi` 和 `MarkRec-Portable-0.3.11-x64.exe` 拖进附件框。104 MB 的文件上传要几分钟。
6. 勾不勾 “Set as the latest release” 都行（默认勾）。
7. 点 **Publish release**。

> 注意：推 tag 会触发第 7 步的 CI 自动构建一遍。已经手动传了成品的话，等 CI 跑完可能会替换同名附件；不想折腾就把 `.github/workflows/build.yml` 的触发条件临时改成只 `workflow_dispatch`。

---

## 7. CI 自动构建（可选项，配好很省事）

`.github/workflows/build.yml` 的逻辑：推 `v*` tag（或在 Actions 页面手动 Run workflow）时，在 `windows-latest` 上分别构建 exe 和 MSI，并自动挂到对应 Release。

第一次用必须先开权限，否则会报 403：

> 仓库 **Settings → Actions → General → Workflow permissions**，选 **Read and write permissions**，保存。

之后每次发版只要推 tag，成品自动产出。首次构建常见失败点：`build-exe.ps1` 如果写死了本地 Python 路径，在 CI 里会失败（那边是 setup-python 装的 3.12），看日志定位那一步即可。

---

## 8. 发布后自查清单

- [ ] 仓库首页 README 正常渲染，顶部图能显示
- [ ] 右侧显示 “MIT license”
- [ ] Topics、Description 已填
- [ ] Release 里 msi 和 exe 都能下载，大小正确
- [ ] 换无痕窗口打开仓库，确认未登录也能看到代码和下载
- [ ] Issue → New issue，模板正常出现
- [ ] `docs/MarkRec-使用说明.pdf` 能在网页上直接预览

---

## 9. 以后每次发版的固定动作

1. 改版本号，**四处同步**：`markrec/__init__.py`、`pyproject.toml`、`installer/MarkRec.wxs`、`installer/build-msi.ps1`。
2. 在 `CHANGELOG.md` 顶部加一段 `[0.3.12]`，写清改了什么。
3. 本地构建两个成品（仓库根目录）：

```powershell
$env:PATH = "$env:USERPROFILE\.dotnet;$env:USERPROFILE\.dotnet\tools;$env:PATH"
powershell -ExecutionPolicy Bypass -File installer\build-msi.ps1 -SkipDeps -Python "<你的python.exe>"
powershell -ExecutionPolicy Bypass -File installer\build-exe.ps1 -SkipDeps -Python "<你的python.exe>"
```

4. 提交并推代码：

```powershell
git add -A
git commit -m "chore: bump to 0.3.12"
git push
```

5. 打 tag 推上去（触发 CI 自动构建并发布）：

```powershell
git tag -a v0.3.12 -m "MarkRec 0.3.12"
git push origin v0.3.12
```

6. 到 Releases 页面润色 release notes（CI 生成的通常要手写补充）。

### 9.1 用 gh CLI 发版（本项目 v0.3.11 实际走的路）

网页上传附件对单文件有 2 GB 上限，用脚本/自动化上传时限制更低（64 MiB），而 `MarkRec-Portable-*.exe` 有 104 MB，网页这条路走不通。用 GitHub 官方 CLI 最省事：

```powershell
# 1) 下载便携版，解包到 ~\gh（不需要管理员权限）
$ProgressPreference = 'SilentlyContinue'
Invoke-WebRequest 'https://github.com/cli/cli/releases/download/v2.108.0/gh_2.108.0_windows_amd64.zip' -OutFile "$env:TEMP\gh.zip"
Expand-Archive "$env:TEMP\gh.zip" -DestinationPath "$env:USERPROFILE\gh" -Force

# 2) 设备码登录：终端会打印形如 1F50-F4B8 的码，
#    浏览器打开 https://github.com/login/device 输入即可（不用密码、不用建 PAT）
& "$env:USERPROFILE\gh\bin\gh.exe" auth login -h github.com -p https -w
& "$env:USERPROFILE\gh\bin\gh.exe" auth status          # 应显示 Logged in ... account yongxwan

# 3) 建 release 并一次挂上两个附件（--latest 标成 latest）
& "$env:USERPROFILE\gh\bin\gh.exe" release create v0.3.11 --target main `
  --title "MarkRec v0.3.11" --notes-file notes.md --latest `
  MarkRec-0.3.11-x64.msi MarkRec-Portable-0.3.11-x64.exe
```

核对结果：

```powershell
& "$env:USERPROFILE\gh\bin\gh.exe" release view v0.3.11 --repo yongxwan/markrec
& "$env:USERPROFILE\gh\bin\gh.exe" api repos/yongxwan/markrec/releases/latest --jq '.assets[] | "\(.name) \(.size) \(.state)"'
```

两个附件都应是 `state=uploaded`，大小与本地一致（MSI 66.8 MB / 108.9 MB 的 exe）。

顺带把 CI 的写权限打开（否则 tag 触发的 workflow 建不了 release）：

```powershell
& "$env:USERPROFILE\gh\bin\gh.exe" api -X PUT repos/yongxwan/markrec/actions/permissions/workflow `
  -F default_workflow_permissions=write -F can_approve_pull_request_reviews=false
```

> 注意：网页（或 API）创建的 tag 不会触发 `push` 事件，所以用 `gh release create` 建 Release 不会让 CI 重复构建；要跑 CI 得用 `git push origin v0.3.12`。

---

## 10. 许可证与合规（开源后别踩的坑）

- **本项目代码**：MIT，已经在 `LICENSE`。别人可以商用、闭源分发，只需保留版权声明和许可文本，你不用再做别的。
- **PySide6 / Qt**：LGPLv3。打包分发时保留其许可文本、不修改 Qt 源码就合规。
- **ffmpeg**：随包分发的 `ffmpeg.exe` 若是 GPL 构建，整个分发物会被要求按 GPL 提供相应源码。稳妥做法是用 LGPL 构建，或在 Release 说明里注明 ffmpeg 版本、来源与许可，并附源码获取地址。
- **别把别人的东西传上来**：录屏样例、客户界面、字体文件（微软雅黑不可随包分发）都不要进仓库。
- 建议补一个 `THIRD-PARTY-NOTICES.md`，列出 Qt、ffmpeg、mss、soundcard 等依赖及其许可。

---

## 11. 报错对照表（保存备用）

| 现象 | 处理 |
| --- | --- |
| 推上去发现推了不该推的文件 | `git rm --cached 文件` → 提交 → 推送；历史里仍在，彻底清除要用 `git filter-repo` |
| 忘了 .gitignore 就提交了大文件 | 同上；项目刚起、历史很短时重建历史最省事 |
| `Permission denied (publickey)` | SSH 公钥没加到 GitHub，或用了错的 key：`ssh -vT git@github.com` 看实际用的是哪个 |
| 403 但 token 是对的 | token 没勾 `repo` 权限，或已过期 |
| Actions 报 `Resource not accessible by integration` | 第 7 步的 Workflow permissions 没开写权限 |
| Release 附件上传卡住 | 超过 2 GB 会失败；本项目远小于此，多为网络问题，重试即可 |

---

需要我把第 1～4 步直接跑完（提交、建远程、推送），只要告诉我 GitHub 用户名，以及用 PAT 还是 SSH；建仓库那一步也可以由我在浏览器里代做，你在弹窗里登录一次就行。
