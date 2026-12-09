# 后端准确率实验

2026-12-09。所有评估都使用实际录音和对应标注。生产模型权重未参与本轮训练。评估音频、标注源文件和模型下载仅保存在本地。

## 和弦识别

以在线标准模式的 BTC 和 BTC-CL INT8 融合为基线。第一组实验把同根、同核心三和弦的七和弦与扩展和弦证据加权共享，然后使用原有的 Viterbi 解码。输出仍使用完整词表，原模型的置信度分数保留。第二组实验把 CQT 特征分别升降两个半音，反向对齐输出根音，再与原始结果融合。这一方案需要两次额外的 BTC 推理。

在 GuitarSet 演奏者 00 的全部 30 条伴奏上比较三种证据权重。基线的 Major/Minor WCSR 为 86.84%，权重 0.35、0.70、1.00 分别得到 86.95%、86.65%、86.55%。半音移位集成得到 86.74%，因此在开发集结束该方案。随后只对照基线和已选定的 0.35 配置。GuitarSet 留出仍使用演奏者 01–05 的全部伴奏；SWD 采用两个完整演出版本；两者沿用历史评估划分。MIREX 的两首 2026 年 10 月发布作品是补充的真实混音测试。

| 留出或外部测试 | 录音数 | 基线 WCSR | 证据共享 WCSR | 基线 → 候选复杂和弦完整标签 |
| --- | ---: | ---: | ---: | ---: |
| GuitarSet 伴奏 | 150 | 77.37% | 77.39% | 34.45% → 34.52% |
| Schubert Winterreise 声乐与钢琴 | 48 | 74.23% | 74.34% | 19.85% → 19.90% |
| MIREX 2026 公开混音 | 2 | 71.19% | 71.18% | 5.37% → 5.22% |

GuitarSet 的边界召回率从 61.60% 变为 61.43%。SWD 的转位完整标签仍为 0.04%。MIREX 单曲基线 WCSR 分别为《Electra Glider》57.52% 和《You were a puppet master》91.53%。两首歌风格不同，样本量不足以概括流行或电子音乐。各数据集的完整标签、七和弦、转位、边界、未识别时长及覆盖率见 [汇总 JSON](../evaluation/results/chord-decoders.json) 和 [逐曲 CSV](../evaluation/results/chord-decoders.csv)。

证据共享收益小，且边界与复杂和弦指标有升有降，保留现有默认引擎。80% Major/Minor WCSR 验收线仍未达到。ChordFormer 官方仓库复查仍指向 `77bec5136503c406e34f223f2c9b013f24c80862`。五个同名检查点可在第三方分叉的文件树看到。官方仓库和该分叉均缺少明确的权重发布许可，目前无法确认该套权重的部署授权。[ChordFormer 官方仓库](https://github.com/mwaseemrandhawa/ChordFormer) · [第三方检查点目录](https://github.com/Trucabulles/ChordFormer-Artificial-Dataset-Benchmarking/tree/main/cache_data) · [MIREX 2026 结果](https://futuremirex.com/mirex/wiki/2026%3AAudio_Chord_Estimation_Results)

### 复现和弦实验

在 PowerShell 7 中设置 `$env:PYTHONPATH='backend'`、`$env:OPENBLAS_NUM_THREADS='1'`、`$env:CHORDLAB_MODEL_THREADS='1'`。使用已安装开发依赖和已校验的 ONNX 权重。

```powershell
.\.venv\Scripts\python.exe evaluation/chord_decoder.py benchmark-local --split development --profiles baseline pool_035 pool_070 pool_100 pitch_vote --output benchmark-local/chord-decoder-dev.json
.\.venv\Scripts\python.exe evaluation/chord_decoder.py benchmark-local --split held-out --profiles baseline pool_035 --output benchmark-local/chord-decoder-held-out.json
.\.venv\Scripts\python.exe evaluation/chord_decoder.py benchmark-local/Schubert_Winterreise_Dataset_v2-1.zip --split winterreise --profiles baseline pool_035 --output benchmark-local/chord-decoder-swd.json
```

MIREX 的两首完整音频和 Junyan Jiang 的对齐参考均按 CC BY-NC 4.0 用于本地评估。测试前校验公开演示文件的 SHA-256。原录音为 Martijn de Boer (NiGiD) 的《Electra Glider》和 Stefan Kartenberg 与 ScOmBer、Scomberella 的《You were a puppet master》。[MIREX 演示和参考来源](https://futuremirex.com/demos/audio-chord-estimation-2026/) · [Electra Glider](https://ccmixter.org/files/NiGiD/71255) · [You were a puppet master](https://ccmixter.org/files/JeffSpeed68/71274)

```powershell
$demo = 'https://futuremirex.com/demos/audio-chord-estimation-2026/'
$dest = New-Item -ItemType Directory -Force -Path benchmark-local/mirex-demo
foreach ($track in 'electra_glider', 'puppet_master') {
    Invoke-WebRequest "${demo}data/${track}.json" -OutFile (Join-Path $dest.FullName "$track.json")
    Invoke-WebRequest "${demo}audio/${track}.mp3" -OutFile (Join-Path $dest.FullName "$track.mp3")
}
.\.venv\Scripts\python.exe evaluation/chord_decoder.py $dest.FullName --split mirex --profiles baseline pool_035 --output benchmark-local/chord-decoder-mirex.json
```

## MIDI 转录

Basic Pitch 每个输入窗口输出 172 帧，裁掉重叠后实际保留 142 帧。音频窗口每 36,164 个采样点推进一次，窗口内每 256 个采样点取一帧。新解码器直接用这两个整数恢复起止时间，从而避免沿用未裁剪帧数产生的窗口内时间偏差。通用配置继续使用原有阈值，钢琴配置提高起音与帧激活阈值，并缩短最小音长与允许的激活缺口。

SMD v2 有 50 首 Disklavier 演出。把文件名中的作曲者和作品号拼接，移除作品号末尾的乐章序号，计算 SHA-256。首字节除以 3 余 0 的作品组分到开发集，其余为留出。开发集 13 首，留出 37 首。完整数据曾用于报告历史基线，本轮阈值决策只读取开发集结果。沿用历史 MIDI Note Off 标注和 mir_eval 容差。钢琴配置为单独的后端选项。对混音和其他乐器仍采用通用配置。[SMD v2 数据来源](https://zenodo.org/records/13753319) · [Basic Pitch 官方实现](https://github.com/spotify/basic-pitch)

| 开发集解码配置 | Note Onset F1 | Note Onset + Offset F1 |
| --- | ---: | ---: |
| 旧版 | 75.90% | 21.89% |
| 只修正采样时间轴 | 75.94% | 22.03% |
| 放宽短音 | 77.26% | 25.18% |
| 放宽短音并提高帧阈值至 0.45 | 77.15% | 31.46% |
| 放宽短音并提高帧阈值至 0.55 | 72.93% | 32.19% |
| 钢琴配置 | 79.70% | 32.47% |

37 首留出曲目共 11,761.26 秒、103,555 个参考音符。以曲目为单位计算宏平均。

| 留出集解码配置 | Note Onset F1 | Note Onset + Offset F1 | 起音精确率 | 起音召回率 | 帧音高交并比 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 旧版 | 72.64% | 13.25% | 73.59% | 73.77% | 41.06% |
| 通用配置，只修正时间轴 | 72.68% | 13.31% | 73.62% | 73.83% | 41.20% |
| 钢琴配置 | 75.83% | 24.21% | 81.89% | 72.34% | 42.82% |

钢琴配置减少 10,565 个误检，同时增加 1,190 个漏检。它保留了起音和起止指标的整体收益，音符结束时刻仍是主要误差。`models.midi_decoder` 随后端任务保存以便追溯所用配置。[开发集 JSON](../evaluation/results/midi-decoders-development.json) · [开发集逐曲 CSV](../evaluation/results/midi-decoders-development.csv) · [留出集 JSON](../evaluation/results/midi-decoders-held-out.json) · [留出集逐曲 CSV](../evaluation/results/midi-decoders-held-out.csv)

在 150 段 GuitarSet 伴奏上做跨乐器诊断。只修正时间轴时，起音 F1 从 72.93% 到 73.14%，起止 F1 从 44.35% 到 44.73%。钢琴配置的起音 F1 为 75.81%，起止 F1 降到 40.60%。这个结果支持让钢琴配置只用于适合的输入。Basic Pitch 的公开训练来源包含 GuitarSet，此处用于发现解码设置的跨乐器副作用。[吉他数据汇总](../evaluation/results/midi-decoders-guitar.json) · [吉他逐曲 CSV](../evaluation/results/midi-decoders-guitar.csv) · [Basic Pitch 论文](https://arxiv.org/abs/2203.09893)

### 复现 MIDI 对照

从发布者下载并准备 SMD v2 后复用前面的 PowerShell 环境变量。`sample_clock` 和 `strong_onsets` 分别对应后端 `general` 和 `piano`。评估复用同一批 ONNX 激活，因此各方案差异来自解码器。

```powershell
.\.venv\Scripts\python.exe evaluation/fetch_smd.py benchmark-local/smd-v2
.\.venv\Scripts\python.exe evaluation/midi_decoder.py benchmark-local/smd-v2 --split development --profiles legacy sample_clock short_notes release_045 release_055 strong_onsets --output benchmark-local/midi-decoder-dev.json
.\.venv\Scripts\python.exe evaluation/midi_decoder.py benchmark-local/smd-v2 --split held-out --profiles legacy sample_clock strong_onsets --output benchmark-local/midi-decoder-held-out.json
.\.venv\Scripts\python.exe evaluation/midi_decoder.py benchmark-local --source guitarset --split held-out --profiles legacy sample_clock strong_onsets --output benchmark-local/midi-decoder-guitar.json
```

可加 `--jobs 5` 在开发机并行处理整曲。整数 MIDI 的音符匹配按音高拆分，以缩小匹配矩阵。37 首 SMD 留出录音的三组配置在串行原版评分和并行按音高评分中的各项指标一致，本轮两次运行分别用时 1,389.07 和 298.21 秒。GuitarSet 含有带微分音的原始标注，评分保留小数音高并使用 mir_eval 完整的 50 cents 容差匹配。帧音高交并比按最接近的 MIDI 整数音高计算。两套留出语料的旧版解码指标逐曲复现了历史记录。

### 离线钢琴专用模型探针

选择留出集中时长最短的三首、每位作曲者最多一首，比较当前 Basic Pitch 钢琴配置与 Kong 等人的起音、结束时间和踏板回归模型。按全部录音评分。PyTorch CPU 2 线程与 Basic Pitch ONNX CPU 1 线程的时间用于衡量各自的实际运行成本。该探针使用独立的可选依赖和官方校验权重。[论文](https://arxiv.org/abs/2010.01815) · [MIT 推理代码](https://github.com/qiuqiangkong/piano_transcription_inference) · [CC BY 4.0 权重](https://doi.org/10.5281/zenodo.4034264)

| 3 首完整钢琴录音，共 311 秒 | Note Onset F1 | Note Onset + Offset F1 | 总转录耗时 |
| --- | ---: | ---: | ---: |
| Basic Pitch 钢琴配置 | 81.44% | 31.28% | 34.44 秒 |
| Kong 钢琴专用模型 | 98.28% | 42.02% | 792.43 秒 |

Kong 权重加载耗时 4.70 秒，整个对照进程的峰值工作集约 1,079 MiB。该时延是在开发机上测得，样本量为 3，仅作钢琴专用模型可行性探针。Kong 保留为离线候选，服务端继续使用轻量的 ONNX 转录路径。[三首逐曲指标、耗时及峰值记录](../evaluation/results/piano-specialist-probe.json)

在独立评估环境中安装 `torch==2.10.0` CPU 构建、`piano-transcription-inference==0.0.6`、`torchlibrosa==0.1.0` 和项目开发依赖。评估使用 Matplotlib 3.10.8 兼容上游导入。下载官方权重后使用以下命令，脚本会检查发布者公布的 MD5。

```powershell
$weights = 'benchmark-local/kong-note-pedal.pth'
curl.exe -fSL --max-time 600 'https://zenodo.org/api/records/4034264/files/CRNN_note_F1=0.9677_pedal_F1=0.9186.pth/content' -o $weights
.\.venv\Scripts\python.exe evaluation/piano_specialist.py benchmark-local/smd-v2 $weights --output benchmark-local/piano-specialist.json
```
