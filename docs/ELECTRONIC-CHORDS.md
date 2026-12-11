# 电子音乐七和弦识别

「电子音乐 · 七和弦增强」使用 BTC 和 BTC-CL INT8 融合，以及经五帧中值滤波的音高类别能量。以同根三和弦各音的平均能量为参照，给持续出现的七度音补充证据。时序解码只能改写同根同核心三和弦的标签，保留已识别的根音、大小调性质、挂留和无和弦状态。七度音参与改写时，工作台标注「七度音辅助推断」，原始结果保留模型直接输出。分数仍为未经校准的原模型分数。

开发集包含 12 段合成编配，用于比较证据阈值、权重、欠缺音的惩罚和泛音抑制。选择了相对能量阈值 0.38、权重 4、同根同三和弦约束和仅正向加分。留出集包含 24 段、389.48 秒音频，使用不同的合成器谐波、进程、调号和随机种子。编配包含底鼓、踩镲、低音、轻微失谐、侧链式音量和短经过音，参考标签来自生成前设定的和弦序列。实际录音使用来自两个公开许可数据源的固定标注。[GuitarSet](https://zenodo.org/records/3371780) · [MIREX 2026 混音与参考标注](https://futuremirex.com/demos/audio-chord-estimation-2026/)

| 测试集 | 大小调 WCSR | mir_eval 七和弦 | 严格七和弦召回率 | 严格七和弦精确率 | 三和弦被误报为七和弦 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 合成电子留出 24 段 | 98.61% → 98.61% | 65.35% → 68.73% | 47.84% → 55.94% | 86.56% → 83.66% | 7.39% → 13.75% |
| GuitarSet 留出 150 段 | 77.37% → 77.37% | 64.71% → 60.28% | 34.45% → 36.84% | 25.91% → 19.94% | 13.43% → 20.57% |
| MIREX 两首真实混音 | 71.19% → 71.19% | 43.15% → 47.79% | 7.17% → 21.08% | 25.80% → 39.82% | 3.14% → 8.95% |

严格七和弦指标要求根音和七和弦类型同时匹配，按时长加权。合成留出集的大七和弦从 44.54% 到 63.01%，小七从 55.35% 到 61.84%，属七从 48.07% 到 48.96%。半减七和减七分别为 42.16% 和 24.26%，两者持平。留出集没有小大七参考区间。MIREX 的提升来自《Electra Glider》的大七区间，另一首混音的完整标签匹配率下降。电子乐结论目前限于合成留出集，仍需更多完整真实电子曲目和对齐标注。GuitarSet 的误报上升，因此「自动」设置继续使用原融合引擎。[指标分母、分类型统计与耗时](../evaluation/results/electronic-sevenths.json)

相同的模型及特征只计算一次。开发机单线程上，150 段吉他录音的解码总耗时从 0.340 秒到 0.685 秒，批次包含音频预处理和推理共用时 105.50 秒。

## 复现

在 PowerShell 7 中使用应用环境和已校验的 BTC、BTC-CL INT8 权重。命令输出 CSV 可从 `tracks` 字段生成，JSON 包含逐曲的成功时长和总时长。

```powershell
$env:PYTHONPATH='backend'
$env:OPENBLAS_NUM_THREADS='1'
$env:NUMBA_NUM_THREADS='1'
$env:CHORDLAB_MODEL_THREADS='1'
.\.venv\Scripts\python.exe evaluation/chord_decoder.py . --split electronic-dev --profiles baseline electronic --output benchmark-local/sevenths-electronic-dev.json
.\.venv\Scripts\python.exe evaluation/chord_decoder.py . --split electronic-held-out --profiles baseline electronic --output benchmark-local/sevenths-electronic-held-out.json
.\.venv\Scripts\python.exe evaluation/chord_decoder.py benchmark-local --split held-out --profiles baseline electronic --output benchmark-local/sevenths-guitar-held-out.json
.\.venv\Scripts\python.exe evaluation/chord_decoder.py benchmark-local/mirex-demo --split mirex --profiles baseline electronic --output benchmark-local/sevenths-mirex.json
```

MIREX 数据准备见 [原混音下载与校验说明](ACCURACY-DECODERS.md#复现和弦实验)。
