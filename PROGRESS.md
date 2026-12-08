# 开发进度

## 2026-12-08

- 初始化 PowerShell 7 / Python 3.11 / Node 本地项目，添加 FFmpeg 解码与音频分片。
- 在 GuitarSet 开发分区比较 Chroma、Chordino、BTC 两种词表配置。标准模式采用 BTC 大词表 ONNX，复调 MIDI 使用 Basic Pitch。
- 发布工作台的上传、任务状态、波形和弦、调性 / 节拍、编辑、试听、历史与导出。保留原始模型结果和用户编辑版本。
- SQLite 任务租约支持排队、重启恢复、取消和重试。API 对文件所有权、请求来源、邀请和配额执行检查。
- 实际 GuitarSet 音频通过 Chromium、Firefox、WebKit（iPad 横屏）和移动 Chromium 端到端测试。主要流程包括上传、显示、播放、编辑、保存、下载。
- 独立 GuitarSet 150 段的部署模型 WCSR 为 75.92%，低于 80% 验收标准。MIDI 起音 F1 72.93%，起音与结束 F1 44.35%，为含训练数据来源的诊断。详见评估报告。
- 建立私有 GitHub 仓库与开发日志。确认腾讯云 Debian 12 可连接 Docker，按 2 GB 内存实例采用单 Worker 与 SQL 队列。
