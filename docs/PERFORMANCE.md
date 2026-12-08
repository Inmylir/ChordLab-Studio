# 性能与资源记录

## 开发主机

Intel Core i7-14700HX（20 核 / 28 线程），约 31.7 GiB 内存，Windows、Python 3.11.14、ONNX Runtime 1.24.2。仅 CPU，限制分析线程为 1。150 条独立 GuitarSet 录音的平均前端特征加 BTC 推理用时 0.179 秒，单首最大 1.419 秒。评估进程观测到的最大驻留内存约 258 MiB。该结果不包含任务排队、播放 AAC 转码、MIDI 转录或网络上传。

## 腾讯云

Debian 12，x86_64，2 vCPU，约 1.9 GiB 可见内存，预检时约 810 MiB 可用，无 Swap，磁盘剩余约 35 GB。Docker 29.9.3 与 Compose 5.7.1 可用。根据空闲内存配置为 SQLite、单分析 Worker、模型线程数 1。保留现有服务。完整生产负载、长音频及恢复测试状态见开发进度。
