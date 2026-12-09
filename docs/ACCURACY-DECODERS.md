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

证据共享收益小，且边界与复杂和弦指标有升有降，保留现有默认引擎。80% Major/Minor WCSR 验收线仍未达到。复查时 ChordFormer 官方仓库仍指向 `77bec5136503c406e34f223f2c9b013f24c80862`，公开文件树和 Releases 没有 README 列出的五个检查点，也未找到覆盖即用权重的发布许可。[ChordFormer 官方仓库](https://github.com/mwaseemrandhawa/ChordFormer) · [MIREX 2026 结果](https://futuremirex.com/mirex/wiki/2026%3AAudio_Chord_Estimation_Results)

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

### 复现 MIDI 对照

从发布者下载并准备 SMD v2 后复用前面的 PowerShell 环境变量。`sample_clock` 和 `strong_onsets` 分别对应后端 `general` 和 `piano`。评估复用同一批 ONNX 激活，因此各方案差异来自解码器。

```powershell
.\.venv\Scripts\python.exe evaluation/fetch_smd.py benchmark-local/smd-v2
.\.venv\Scripts\python.exe evaluation/midi_decoder.py benchmark-local/smd-v2 --split development --profiles legacy sample_clock short_notes release_045 release_055 strong_onsets --output benchmark-local/midi-decoder-dev.json
.\.venv\Scripts\python.exe evaluation/midi_decoder.py benchmark-local/smd-v2 --split held-out --profiles legacy sample_clock strong_onsets --output benchmark-local/midi-decoder-held-out.json
.\.venv\Scripts\python.exe evaluation/midi_decoder.py benchmark-local --source guitarset --split held-out --profiles legacy sample_clock strong_onsets --output benchmark-local/midi-decoder-guitar.json
```
