# 打一个 MSI 安装包（含「创建桌面快捷方式」复选框）

MarkRec 的 MSI 用 **WiX Toolset v5** 手写：向导是自己画的（9 个对话框，全中文，含已安装时的维护页），
安装完成页带一个「创建桌面快捷方式」复选框，默认勾选。

```
installer/
├── MarkRec.wxs        # 主安装工程：目录、快捷方式、全部对话框、自定义动作
├── harvest.py         # 扫 dist\MarkRec 生成 AppFiles.wxs（代替 WiX v4 起移除的 heat）
├── make_assets.py     # 生成 icon.ico 与向导背景 dialog.jpg（位图里不画版本号，版本由 MSI 运行时绘制）
├── build-msi.ps1      # 一键构建：PyInstaller → harvest → wix build
└── assets/
    ├── banner.bmp     # 1479×174（3 倍超采样，即 493×58 @3x）
    └── dialog.jpg     # 1479×936（3 倍超采样，即 493×312 @3x）
```

## 构建

在 Windows 上（需要 Python 3.10+ 和 .NET SDK），**在仓库根目录**执行：

```powershell
powershell -ExecutionPolicy Bypass -File installer\build-msi.ps1
# 产物：MarkRec-0.3.2-x64.msi（约 74 MB，程序目录 232 MB）
# 精简版：powershell -ExecutionPolicy Bypass -File installer\build-msi.ps1 -Lite（约 40 MB）
```

脚本做六件事：检查图标/位图 → 装 Python 依赖 → PyInstaller 出 `dist\MarkRec\` →
**裁剪用不上的运行时（2.5/5）** → `python installer\harvest.py` 把程序目录拍成
`installer\AppFiles.wxs` → `wix build` 出 MSI。

常用开关：`-SkipDeps`（依赖已装好）、`-SkipPyInstaller`（`dist\` 已是最新，只重打 MSI）、
`-Lite`（不打包 ffmpeg、不带软件 OpenGL 兜底，体积减半但要求系统里已有 ffmpeg）。

## 体积构成与裁剪

MSI 用 `MediaTemplate CompressionLevel="high"`（LZX:20）压 cab，比默认 MSZIP 小一大截，
这是免费的。剩下的靠「裁剪」，写在 `build-msi.ps1` 的 `2.5/5` 步：

| 项 | 裁剪前 | 处理 |
| --- | --- | --- |
| `ffmpeg-win-x86_64-v9.0.2.exe` | 100.5 MB | 默认保留；`-Lite` 时删除（`find_ffmpeg()` 已支持系统 PATH / `MARKREC_FFMPEG`） |
| `opengl32sw.dll` | 19.7 MB | 默认保留（无 GPU 驱动/RDP 环境的兜底）；`-Lite` 时删除 |
| `libscipy_openblas64_*.dll` | 19.6 MB | 保留（numpy 依赖，删了 import 就崩） |
| `Qt6Qml*/Qt6Quick/Qt6Pdf/Qt6VirtualKeyboard` | 19.7 MB | 删除（纯 Widgets 应用，用不到） |
| `PySide6/translations/*.qm` | 6.8 MB | 只留简体中文 |
| `PIL/_avif*.pyd` | 7.5 MB | 删除（只存 PNG/JPEG） |
| 各 `*.dist-info/licenses` | ~1 MB | 删除 |

注意 **`--exclude-module PySide6.QtQml` 这类参数对 Qt 的 DLL 无效**：这些是 PySide6 包数据，
由 hook 整包收集，不走模块图。只能在产物目录里点名删，所以裁剪做在 PyInstaller 之后、
harvest 之前（否则清单里会残留已删文件导致 `wix build` 报 ICE30）。

想改版本号：`-Version 0.3.2`，同时把 `markrec/__init__.py`、`pyproject.toml`、
`MarkRec.wxs` 里的 `<?define Version?>` 一起改。向导上的版本号由 MSI 运行时按
`$(var.Version)` 画，位图里没有版本号，不会再出现「装的是新版、向导写着旧版」。

不想装环境也可以：推到 GitHub 打 tag，`.github/workflows/build.yml` 的 `msi` job 会在
`windows-latest` 上构建 MSI 并挂到 Release。

## 安装包行为

| 项 | 行为 |
| --- | --- |
| 安装范围 | `perMachine`，装到 `C:\Program Files\MarkRec`，需要管理员授权 |
| 开始菜单 | 自动创建 `MarkRec` 目录与快捷方式，卸载时删除 |
| 桌面快捷方式 | **安装完成页勾选才创建**，默认勾选；卸载时由 `RemoveFile` 清理 |
| 升级 | `MajorUpgrade`：装新版本会自动卸旧版本；降级会被拒绝并提示 |
| 已安装时再双击安装包 | 进维护页 `AlreadyInstalledDlg`：修复 / 卸载 / 取消，不再「窗口一闪而逝」 |
| 修复/修改 | 修复可用（`ARPNOREPAIR` 已去掉，「应用和功能」里能点修复）；修改仍由 `ARPNOMODIFY` 关闭 |
| 向导上的版本号 | 位图里不再烘版本号，`VersionText` 控件取 `$(var.Version)` 运行时绘制 |

## 向导有哪几页

| 对话框 | 作用 |
| --- | --- |
| `WelcomeDlg` | 欢迎页 |
| `InstallDirDlg` | 安装位置（`PathEdit` 绑 `WIXUI_INSTALLDIR`，可直接改路径） |
| `ProgressDlg` | 无模式进度页，保留控件名 `ActionText` 自动显示当前步骤 |
| `ExitDialog` | 完成页，含「创建桌面快捷方式」复选框 |
| `AlreadyInstalledDlg` | 已安装时的维护页：修复（`REINSTALL=ALL`）/ 卸载（`REMOVE=ALL`）/ 取消 |
| `MaintenanceExitDlg` | 维护结束页（修复或卸载后的「完成」） |
| `CancelDlg` / `UserExit` / `FatalError` | 取消确认 / 用户取消 / 失败提示 |

顺序由 `<InstallUISequence>` 的 `Show` 决定：`WelcomeDlg`（首次安装）或
`AlreadyInstalledDlg`（已安装且没有 `REINSTALL` / `REMOVE`）→ `ProgressDlg` → `ExecuteAction`，
成功走 `ExitDialog` 或 `MaintenanceExitDlg`，取消走 `UserExit`，失败走 `FatalError`。
`Show` 在 WiX v4+ 里要用 `Condition` 属性写条件，不能写成元素内文本。

## 完成页复选框是怎么实现的

MSI 的常规写法（组件 + `Condition`）在安装完成页已经来不及了——那时 `InstallFinalize` 早跑完，
改属性不会再触发一次安装。所以把动作放到点「完成」这一下：

1. `ExitDialog` 里一个 `CheckBox` 控件，绑定属性 `CREATEDESKTOPSHORTCUT`（默认 `1`，所以首次显示就是勾选状态）。
2. 「完成」按钮挂两条 `Publish`：
   - `DoAction CreateDesktopShortcut`，条件是 `CREATEDESKTOPSHORTCUT="1"`；
   - `EndDialog Return`。
3. `CreateDesktopShortcut` 是 Type 34 自定义动作（`Directory` + `ExeCommand`），直接调系统 PowerShell 生成 `.lnk`：

   ```powershell
   $s=(New-Object -ComObject WScript.Shell).CreateShortcut('[DesktopFolder]MarkRec.lnk')
   $s.TargetPath='[INSTALLFOLDER]MarkRec.exe'
   $s.Save()
   ```

   `Return="ignore"`：快捷方式创建失败（比如桌面被重定向到网络路径）不会让安装报错。
   **命令必须压到 255 字符以内**——MSI 的 `CustomAction.Target` 列有长度上限（ICE03 会警告），
   超了会被截断，动作静默失败。
4. 这条快捷方式不是 MSI「登记」的，卸载不会自动删，所以在开始菜单组件里挂一条
   `RemoveFile Directory="DesktopFolder" Name="MarkRec.lnk" On="uninstall"` 兜底。

## 构建时的坑（都踩过）

1. **必须锁 WiX v5**。`dotnet tool install --global wix` 现在默认装 v7，v7 起要求接受
   OSMF 商业许可，没接受就报 `WIX7015`。脚本固定 `--version 5.*`。
2. **WiX v4 起没有 `heat.exe` 了**。官方替代是 Heat 扩展的 `<Files>`；这里干脆用
   `installer/harvest.py` 自己扫目录，产物完全可预期，CI 上也少装一个扩展。
   注意 `File/@Source` 是按**当前工作目录**解析的，所以脚本里先 `Set-Location` 到仓库根，
   harvest 生成的路径也是相对仓库根的 `dist/MarkRec/...`。
3. **内置 WixUI 不能再用 `<UIRef Id="WixUI_InstallDir" />`**。WiX v4+ 要么写
   `<ui:WixUI Id="WixUI_InstallDir" InstallDirectory="..." />`，要么彻底自己写对话框。
   用老的 `UIRef` 会得到 `WIX0094: The identifier 'WixUI:WixUI_InstallDir' is inaccessible`——
   这条报错跟平台无关，Linux/Windows 都一样。
4. **同名对话框覆盖不了扩展里的 `ExitDialog`**（`WIX0091: Duplicate Control`）。
   想改完成页就得自己写整套 UI，这也是本工程最终手写向导的原因。
5. **XML 注释里不能出现 `--`**，写 `<!-- ---------- 目录 ---------- -->` 会直接报 `WIX0104`。

## 已知行为与取舍

- 桌面快捷方式写在 `[DesktopFolder]`。perMachine 安装时它解析成「所有用户桌面」
  （`C:\Users\Public\Desktop`），所以任何账号都能看到。
- `wix msi validate` 会报几条 ICE：
  - `ICE17`（`WixUIBackgroundBmp` 不在 Property 表）：WixUI 官方位图也是这么绑的，属正常。
  - `ICE20`（缺 `FilesInUse` / `ErrorDialog`）：本工程没做文件占用提示和自定义错误框，
    真遇到占用时 MSI 会走「计划重启」的默认路径。
  - `ICE38/43/57`（用户配置目录 + HKLM keypath）：这几条假设的是 per-user 安装；
    perMachine 下开始菜单/桌面本来就是「所有用户」位置，属误报。
- MSI 未签名，首次运行会弹 SmartScreen「未知发布者」。

## 测试清单（建议在干净虚拟机里跑）

- [ ] 双击 MSI → 欢迎页 → 选择安装目录 → 安装 → 完成页
- [ ] 完成页复选框默认是勾选的
- [ ] 勾选后点完成：桌面出现 MarkRec 快捷方式，双击能启动
- [ ] 重装并取消勾选：桌面**没有**新快捷方式；开始菜单里仍然有
- [ ] 卸载：程序目录、开始菜单项、桌面快捷方式都消失
- [ ] 装 0.2.x 后再装 0.3.x：旧版本自动卸载，只剩一份
- [ ] 事件查看器「应用程序」里没有 MsiInstaller 错误

## 0.3.1 修掉的四个坑（都很容易再踩）

1. **「路径 INSTALLFOLDER 无效，请指定有效路径」**
   `InstallDirDlg` 的「安装」按钮上写的是
   `<Publish Event="SetTargetPath" Value="WIXUI_INSTALLDIR" />`，不带方括号时 MSI 把
   `WIXUI_INSTALLDIR` 的值（目录 id 字面量 `INSTALLFOLDER`）当成路径去校验，必然失败。
   正确写法是 `Value="[WIXUI_INSTALLDIR]"`（格式化后才是真实路径）。
   另外 `PathEdit` 控件上不要写 `Text="[WIXUI_INSTALLDIR]"`，`Indirect="yes"` 已经会自己显示目录。

2. **格式化字符串会把 `[Environment]` 吃掉**
   MSI 的格式化规则是「方括号里必须是属性名」，`$d=[Environment]::GetFolderPath('Desktop')`
   里的 `[Environment]` 会被替换成空字符串，PowerShell 直接语法报错。
   同一个坑还有：`[System64Folder]`、`[INSTALLFOLDER]` 这类目录属性**自带结尾反斜杠**，
   拼路径时别再手动补一个（补了也能跑，但别指望它是无斜杠的）。

3. **完成页复选框建不出桌面快捷方式**
   这个自定义动作由「完成」按钮触发，跑在 **UI 进程（未提权）**，
   写 `[DesktopFolder]`（= `C:\Users\Public\Desktop`）会被拒绝访问，
   而 `Return="ignore"` 把错误吞掉，看起来就是「勾了没反应」。
   改成写当前用户桌面：`$w.SpecialFolders('Desktop')`（`WScript.Shell` 提供，
   能正确处理 OneDrive 重定向的桌面）。卸载时再删 `Desktop` 和 `AllUsersDesktop` 两处。

4. **同版本重打包会装出两份**
   每次 `wix build` 都会生成新的 ProductCode，而版本号没变时升级规则不认，
   于是「应用和功能」里出现两条记录。加上
   `<MajorUpgrade AllowSameVersionUpgrades="yes" />` 即可。
   （`ARPINSTALLLOCATION` 也不能直接写成 `[INSTALLFOLDER]`，会报 `WIX1077`，
   要用 Type 51 自定义动作在 `CostFinalize` 之后再塞进去。）


## 代码签名（可选，但对外发布强烈建议）

未签名的 MSI 第一次运行会被 SmartScreen 拦一次「未知发布者」。有证书后：

```powershell
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a MarkRec-0.3.2-x64.msi
```

个人开源项目也可以先只签 exe，或者接受「更多信息 → 仍要运行」的提示，README 里写清楚即可。

## 常见报错

| 报错 | 原因 |
| --- | --- |
| `WIX0094: ... 'WixUI:WixUI_InstallDir' is inaccessible` | 用了 v3 时代的 `UIRef`，改成 `ui:WixUI` 或手写对话框 |
| `WIX0091: Duplicate Control / Duplicate Dialog` | 想同名覆盖扩展里的对话框，v4+ 不允许 |
| `WIX0400: The Show element contains illegal inner text` | `Show` 的条件要写在 `Condition` 属性里 |
| `WIX0103: Cannot find the File file '..\dist\...'` | 不在仓库根执行，或先跑 PyInstaller / harvest |
| `WIX0118: Additional argument 'heat' was unexpected` | WiX v5 没有 `heat` 命令，用 `harvest.py` |
| `WIX0104: An XML comment cannot contain '--'` | `.wxs` 注释里有连续短横线 |
| `WIX7015: You must accept the OSMF EULA` | 用的是 WiX v7+，锁回 `5.*` |
| `WIX1076 ICE03: String overflow ... CustomAction, Column: Target` | 自定义动作命令行超过 255 字符，要压缩 |

## 为什么位图是 3 倍尺寸

MSI 的 Bitmap 控件尺寸写在 DLU 里（这里的对话框是 493×312 DLU），换到像素时按系统 DPI 放大：
100% DPI 约 1.54 px/单位，200% DPI 约 3.08 px/单位。原来只画 493×312 像素的位图，
在 200% 屏幕上会被**放大三倍**，logo 和「MarkRec」自然糊。

所以 `make_assets.py` 现在按 `SUPERSAMPLE = 3` 出图：1479×936。200% DPI 下几乎 1:1，
100% DPI 下是缩小（缩小比放大干净得多）。位图未压缩 4.1 MB，进 cab 用 LZX 压完只多几百 KB。

## 免安装单文件 exe

```powershell
powershell -ExecutionPolicy Bypass -File installer\build-exe.ps1
# 产物：MarkRec-Portable-0.3.2-x64.exe（约 95 MB）
```

PyInstaller `--onefile`：全部依赖（含约 100 MB 的 ffmpeg）打进一个 exe，启动时解包到
`%TEMP%\_MEIxxxx`，所以首次启动慢 2–5 秒——这是 onefile 的固有代价，不是 bug。
产物写到 `dist-exe\` / `build-exe\`，与 MSI 用的 `dist\MarkRec\` 互不覆盖，谁先构建都行。

分发建议：能装就发 MSI（有卸载项、有桌面快捷方式、启动快）；exe 给「下载完就想试一下」的场景。

## 自己不入镜的实现

`SetWindowDisplayAffinity(hwnd, 0x11)`（`WDA_EXCLUDEFROMCAPTURE`）对 GDI BitBlt 抓屏是有效的：
被设置的窗口不会出现在抓到的画面里。工具条、录制控制条、提示气泡、标注覆盖层都用了它，
所以录屏和截图都不会把 MarkRec 自己的界面拍进去。

一个实测坑：**验证时要先关掉已经安装的旧实例**。旧实例的工具条也在屏幕上，
而它没有（或来不及）被排除，很容易让人误判「排除没生效」。

## 全局热键为什么不用 `keyboard` 包

0.3.2 及更早用的是第三方 `keyboard` 库，`hotkeys.install()` 在缺包时静默 `return False`，
`toolbar._setup_hotkeys()` 只是把 `self.hotkeys_ok = False` 存起来、不做任何提示——
结果就是界面上写着「F7 画笔」，按下去却毫无反应，用户会以为标注功能坏了。

0.3.3 改成 `ctypes` 直接调 `RegisterHotKey` + 独占线程跑消息泵（`markrec/hotkeys.py`）：

- 零依赖，不会因为漏打包而静默失效；
- 只在录制期间注册、停止即注销，不长期占用 F7（Word 里 F7 是拼写检查）；
- 注册失败（被别的程序独占）会明确提示「快捷键被占用，请用控制条按钮」；
- 覆盖层自己也在 `keyPressEvent` 里处理 F7 / Esc，即使全局热键被占用，进入标注态后仍可退出。

排查经验：判断标注是否真的进片，别靠肉眼看屏幕，直接抽帧——

```powershell
ffmpeg -ss 2 -i out.mp4 -frames:v 1 frame.png
```
