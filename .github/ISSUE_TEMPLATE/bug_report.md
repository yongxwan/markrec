---
name: Bug report
about: 录制失败、画面异常、音频不同步等问题
title: "[Bug] "
labels: bug
assignees: ""
---

## 现象

<!-- 一句话说清楚：点了开始录制之后发生了什么 -->

## 复现步骤

1.
2.
3.

## 环境

- 系统：Windows 10 / 11（版本号，`winver` 可见）
- 显示器数量与分辨率 / 缩放比例：
- MarkRec 版本：v0.1.0
- 运行方式：源码运行 / Release 里的 exe
- ffmpeg 来源：PATH / imageio-ffmpeg / 自己指定

## 诊断信息

```bash
python -c "import markrec.ffmpeg_utils as f; print('ffmpeg =', f.find_ffmpeg())"
python -c "import markrec.devices as d; print(d.list_monitors()); print(d.list_microphones())"
```

粘贴输出：

```
```

## 其他

<!-- 截图、日志、生成的 MP4 属性（可用 ffprobe）都可以贴在这里 -->
