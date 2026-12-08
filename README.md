# ChordLab Studio

邀请制音乐分析工作站。上传音频后，在同一时间轴查看波形、和弦、调性、节拍与复调 MIDI，编辑后导出 MIDI、JSON、CSV、LAB、TXT、MusicXML 或 ZIP。

## 启动

生产环境使用 Docker Compose。局域网部署、HTTPS、管理员初始化和更新恢复见 [部署文档](docs/DEPLOYMENT.md)。网站用法见 [工作台手册](docs/USER.md)，API 与错误码见 [API 文档](docs/API.md)。

Windows 本地开发请使用 PowerShell 7、Python 3.11、Node.js 22+。先在仓库根目录运行：

```powershell
py -3.11 -m venv .venv
& .venv/Scripts/python.exe -m pip install -r backend/requirements-dev.txt
& .venv/Scripts/python.exe -m pip install --no-deps -r backend/requirements-runtime-model.txt
$env:PYTHONPATH = 'backend'
& .venv/Scripts/python.exe -m app.cli create-admin studio-admin
npm.cmd --prefix frontend ci
```

在三个 PowerShell 7 终端分别启动 API、Worker 和前端。运行 Python 命令的终端都需设置 `$env:PYTHONPATH = 'backend'`。

```powershell
& .venv/Scripts/python.exe -m uvicorn app.main:app --port 8765
& .venv/Scripts/python.exe -m app.worker
npm.cmd --prefix frontend run dev
```

访问 [本地工作台](http://127.0.0.1:5173)。标准和高精度模式的 BTC ONNX 需要先生成权重。Linux 运行 `bash scripts/download-models.sh`；Windows 上在独立 3.11 环境安装 CPU Torch 2.10、PyYAML 6.0.3 和 ONNX 1.20.1，通过 `CHORDLAB_BTC_SOURCE` 指向上游固定提交的本地克隆，再运行 `evaluation/export_btc.py model-configs`。纯本地缺少 BTC 时可使用 Chroma 后备识别，结果包含缺权重状态。

## 评估与进度

- [模型评估](BENCHMARK.md)
- [架构](ARCHITECTURE.md)
- [阶段进度](PROGRESS.md)与[功能清单](TASKS.md)
- [第三方许可证](docs/LICENSES.md)
