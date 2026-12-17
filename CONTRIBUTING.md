# 参与贡献

## 跑起来

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
pip install -r requirements.txt
python -m markrec
```

## 提交前自检

```bash
python -m compileall markrec          # 语法检查
ruff check . --line-length 110        # 风格（可选）
```

手工验证清单：

- [ ] 开始录制 → 主窗口自动让开，悬浮条出现
- [ ] 片头标题帧正常、时长约 1.5 秒、没有残影
- [ ] 录制中开画笔能画、右键能清空、Esc 能退出
- [ ] 停止后 MP4 能播、音画同步、时长与实际一致
- [ ] 截图 PNG 里包含标注，剪贴板能直接粘贴

## 代码约定

- 所有颜色、圆角、间距只写在 `markrec/theme.py`，界面代码不准出现硬编码色值。
- 抓帧/编码逻辑留在 `recorder.py`，Qt 控件里不写 `time.sleep`、不做 IO。
- 新增依赖请同时更新 `requirements.txt` 与 `pyproject.toml`，并确认许可证与 MIT 兼容。
- 提交信息用 Conventional Commits：`feat:` / `fix:` / `docs:` / `refactor:` / `chore:`。

## 提交 PR

1. Fork 并从 `main` 拉分支：`git checkout -b feat/pause-resume`
2. 一个 PR 只做一件事，描述里写清楚「改了什么、怎么验证的」。
3. 截屏或录一小段演示附在 PR 里，评审会快很多。
4. 提交即表示你同意以本项目的 MIT 许可证分发你的贡献。
