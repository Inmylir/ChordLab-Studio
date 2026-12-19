# 和弦与 MIDI 评估

2026-12-08 在 Windows 主机上运行。CPU 为 Intel Core i7-14700HX，内存约 31.7 GiB，模型配置单线程。服务器耗时另见 [性能报告](docs/PERFORMANCE.md)。

## 评估数据

[GuitarSet v1 · Zenodo 3371780](https://zenodo.org/records/3371780) 的 360 份单麦克风录音和配套 JAMS 通过发布者 MD5 校验。和弦实验使用全部 180 段伴奏录音。开发集固定为演奏者 00 的 30 段，873.105 秒。独立评估使用演奏者 01–05 的全部 150 段，4,570.183 秒。没有根据识别效果筛选歌曲。和弦参考为套件随录音对齐的演奏指令，可能与演奏中实际采用的附加音或替代和弦不同。BTC 公开训练来源中的 Isophonics、Robbie Williams、UsPop2002 均不含 GuitarSet。

使用 mir_eval 0.8.2 按参考和预测边界合并并按秒加权。Major/Minor WCSR 的 4,365.523 秒分母来自该标准指标定义；完整标签及覆盖率覆盖 4,570.183 秒。复杂和弦包含扩展和其他非纯大/小三和弦，完整标签要求音高集合、根音和低音一致。边界匹配容差 150 ms，且一对一匹配。

| 候选 | 开发集 WCSR | 留出集 WCSR |
| --- | ---: | ---: |
| Chroma STFT 快速模式 v1.0 | 36.89% | — |
| Chroma CQT 标准模式 v1.0 | 43.02% | 40.16% |
| Chroma CQT + HPSS v1.0 | 41.15% | — |
| Chordino / NNLS Chroma 1.0.0 | 76.50% | 69.98% |
| BTC 大小三和弦 | 82.82% | 74.71% |
| BTC 大词表，原始 PyTorch | 84.92% | 75.92% |
| BTC 大词表 ONNX + 低音候选 | — | **75.92%** |

ChordFormer 源码可获取。核对的提交 `77bec5136503c406e34f223f2c9b013f24c80862` 无 README 所述检查点与明确的仓库许可，因此未能进行推理。BTC 大词表部署版通过 NP 数值容差与 argmax 对照，实际留出集的根音/和弦结果复核与原始 PyTorch 一致；低音字段可能经推断。

| 部署版留出集指标 | 结果 |
| --- | ---: |
| 根音准确率 | 80.14% |
| Major/Minor/Bass | 75.92% |
| Sevenths / Sevenths + bass | 64.58% / 64.58% |
| MIREX 共同音指标 | 74.80% |
| 完整标签准确率 | 62.17% |
| 复杂和弦完整标签准确率 | 30.59%（613.981 秒参考） |
| 转位和弦完整标签准确率 | 无可评分的独立转位标签 |
| 边界精确率 / 召回率 | 37.89% / 57.20% |
| 有效覆盖率 | 96.57% |
| 有参考和弦的未识别时长 | 156.570 秒（3.43%） |

风格子集见 [逐个录音数据](evaluation/results/chords.csv)。该数据覆盖独奏吉他演奏者的伴奏录音及题材风格练习，缺少商业混音、节奏自由或氛围录音、游戏原声和单独的真实转位基准。**Major/Minor WCSR 未达到 80% 的正式验收线。** 后续更换或融合模型时需使用新的、合法可用且包含复杂和弦和转位人工标注的独立测试集。留出集不用于模型调参。

## MIDI 转录

同一 150 段录音上的 Basic Pitch ONNX 诊断结果。参考为 GuitarSet 的逐弦 note_midi 标注，估计与参考按 50 ms 起音容差和 50 cents 音高容差匹配，起止匹配还使用 mir_eval 默认音长比例容差。F1 按歌曲求宏平均。这是含训练数据来源的诊断，未验证该发布权重与每个演奏者划分的重叠情况，不能作为 MIDI 独立泛化分数。

| 指标 | 结果 |
| --- | ---: |
| 音高 + 起音 F1 | 72.93% |
| 音高 + 起音 + 结束 F1 | 44.35% |
| 音高 + 起音精确率 / 召回率 | 72.55% / 76.01% |
| 参考 / 预测音符 | 35,506 / 37,786 |
| 漏检 / 误检数 | 8,979 / 11,259 |

[逐个录音转录指标](evaluation/results/midi.csv)。对真实混音或钢琴演奏的独立 MIDI 标注评估待补。

## 复现

完整下载发布版本的 `annotation.zip` 和 `audio_mono-mic.zip` 后解压至同一数据目录，校验 MD5 分别为 `b39b78e63d3446f2e54ddb7a54df9b10` 和 `275966d6610ac34999b58426beb119c3`。先安装项目开发依赖和模型。用 `npm ci --prefix evaluation` 安装 Chordino 比较器。

```bash
bash scripts/benchmark.sh /path/to/GuitarSet --split held-out --models btc-onnx --midi --output report.json
```

复测原始 BTC 还需上游固定提交、CPU Torch 与 PyYAML，运行时只使用 ONNX。测量时禁用同机的其他批量分析任务，再单独报告真实服务器的端到端队列开销。

## v0.1.3–0.1.4 准确率升级

数据划分及评分定义与上文一致。先在 30 段开发录音上确定算法配置，再用 150 段留出录音复测。0.1.3 的默认配置使用 BTC 大词表和 Viterbi。0.1.4 加入 BTC 与 BTC-CL INT8 在同一帧网格上的 logits 融合，分别保留原始帧级解码和后处理结果。引擎可在工作台设置选择。

| 配置 | 开发集 WCSR | 留出 WCSR | 留出根音 | 留出七和弦 | 留出复杂完整标签 | 边界精确率 / 召回率 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| BTC ONNX 基线 | 84.92% | 75.92% | 80.14% | 64.58% | 30.59% | 37.89% / 57.20% |
| BTC + 50% 重叠窗口 | 86.63% | 76.53% | 81.21% | 64.61% | 33.88% | 40.38% / 59.83% |
| 再加入显式调音估计 | 86.68% | 76.61% | 81.22% | 64.73% | 33.68% | 40.65% / 60.23% |
| 再加入节拍与调性约束的 Viterbi | 86.70% | 76.85% | 81.37% | 65.03% | 33.80% | 49.44% / 58.34% |
| ChordMini BTC-CL FP32 | 85.58% | — | — | — | — | — |
| ChordMini BTC-CL INT8 | 85.53% | 76.81% | 81.91% | 62.56% | 33.92% | 55.22% / 63.43% |
| ChordMini ChordNet 2E1D FP32 | 81.52% | — | — | — | — | — |
| ChordMini ChordNet 2E1D INT8 | 81.39% | 68.39% | 71.89% | 56.80% | 23.27% | 34.81% / 63.31% |
| ChordMini INT8 融合 0.55 / 0.45 | 85.76% | 75.53% | 80.01% | 61.97% | 30.54% | 53.23% / 64.00% |
| BTC + BTC-CL INT8 融合 0.55 / 0.45 | **86.84%** | **77.37%** | 81.95% | 64.71% | 34.45% | 52.84% / 61.60% |

新版融合的完整标签准确率为 62.39%，MIREX 为 76.58%。覆盖率为 97.26%，有参考和弦的未识别比例为 2.74%。单独使用时序 BTC 的对应结果为 62.62%、75.89%、97.28% 和 2.72%。融合提高了 WCSR 和边界指标，时序 BTC 保有较高的七和弦与完整标签准确率。转位仍缺可以独立评分的参考标签。高精度模式的 HPSS 和 Basic Pitch 低音推断进行了功能验证，准确率表采用标准模式，未测定二者对转位的净收益。模型置信度是未经校准的分数。

两种 ChordMini FP32 图在转换探针中与 PyTorch 的 top-1 一致率为 100%。转为动态 INT8 后，与对应 FP32 图的探针 top-1 一致率为 99.07%（BTC-CL）和 99.38%（ChordNet）。探针的一致率仅用于检查转换，音乐录音表现见上表。动态 INT8 模型体积约为 9.65 MB 和 2.86 MB，默认 BTC 图约 13 MB。两款 ChordMini 模型公开列出的训练数据源不含 GuitarSet。[ChordMini 仓库](https://github.com/ptnghia-j/ChordMini) · [论文训练数据部分](https://arxiv.org/html/2602.19778#S4.SS1)

生产融合路径复测了 30 段开发录音与全部 150 段留出录音，复现了候选实验中每段录音的评分。

**独立 GuitarSet 升至 77.37%，距 80% 正式验收线还有 2.63 个百分点。** GuitarSet 评价以吉他伴奏录音为主。新的真实混音、键盘、游戏音乐、复杂转位验证仍需合法音频及相应标注。

用应用的 Python 环境执行下列 Linux 命令。候选模型安装见 README。附有[逐录音 WCSR](evaluation/results/accuracy-upgrade-tracks.csv) 和[开发集](evaluation/results/accuracy-upgrade-development.json)和[留出集](evaluation/results/accuracy-upgrade-held-out.json)的分风格汇总。

```bash
bash scripts/benchmark.sh /path/to/GuitarSet --split development \
  --models btc-onnx btc-overlap btc-tuned btc-temporal \
  btc-cl btc-cl-int8 chordnet-2e1d chordnet-2e1d-int8 ensemble btc-fusion --output dev.json
bash scripts/benchmark.sh /path/to/GuitarSet --split held-out \
  --models btc-onnx btc-overlap btc-tuned btc-temporal \
  btc-cl-int8 chordnet-2e1d-int8 ensemble btc-fusion --output held-out.json
```

## 独立古典声乐和钢琴和弦测试

使用 Schubert Winterreise Dataset v2.1 附带的 Hugo Wolf Society（HU33）及 Randall Scarlata 和 Jeremy Denk（SC06）录音，覆盖 24 首作品、48 条完整演出、8,123.51 秒。采用发布的音频对齐和弦标注，绝对低音转换成相对音级。曲首、曲尾及标注间空隙按无和弦计入，没有移除困难区段。此数据未用于本项目调参。权重上游没有提供足以排除所有音频重叠的逐曲训练清单。[数据与许可](https://zenodo.org/records/10839767)

| 指标 | BTC 基线 | BTC + BTC-CL INT8 |
| --- | ---: | ---: |
| Major/Minor WCSR | 72.18% | 74.23% |
| HU33 Major/Minor WCSR | 72.74% | 74.95% |
| SC06 Major/Minor WCSR | 71.59% | 73.50% |
| 根音 | 73.25% | 75.14% |
| Major/Minor/Bass | 57.42% | 59.24% |
| 七和弦 | 64.69% | 67.40% |
| 完整标签 | 46.08% | 48.12% |
| 复杂和弦完整标签 | 18.54% | 19.85% |
| 转位完整标签 | 0.03% | 0.04% |
| 150 ms 边界精确率 / 召回率 | 42.39% / 56.13% | 54.68% / 52.27% |
| 有声标签输出覆盖率 | 92.59% | 93.27% |
| 有参考和弦却输出 N | 5.69% | 4.99% |

转位完整标签在 2,299.18 秒有标注转位或斜杠低音的区间内评分。两种标准模式在该类录音上的精确低音识别均很弱。融合模型在该集依然低于 80% 验收线。两套独立报告应分别解读，范围仍缺游戏及电子录音的大规模人工标注。

```bash
PYTHONPATH=backend OPENBLAS_NUM_THREADS=1 CHORDLAB_MODEL_THREADS=1 \
  python evaluation/swd_chords.py /path/to/Schubert_Winterreise_Dataset_v2-1.zip \
  --output evaluation/results/swd-chords.json
```

[逐条录音及分演出指标](evaluation/results/swd-chords.json)


## 独立钢琴 MIDI 转录测试

Saarland Music Data v2 发布的 50 首 Disklavier 演出，共 16,996.54 秒，保留全部原始时长。标签采用同步 MIDI 的实际 Note Off，未应用踏板延音。模型为 Basic Pitch 0.4.0 ICASSP 2022 ONNX。作者论文列出的训练语料未包含 SMD v2。每曲通过 mir_eval 0.8.2 计分后取算术平均。起音容差 50 ms，音高容差 50 cents，音末容差取 50 ms 或参考音长的 20%，以较大者为准。音高帧指标为每 10 ms 音高集合的交并比，跨曲平均。[SMD v2](https://zenodo.org/records/13753319) · [Basic Pitch 论文](https://arxiv.org/abs/2203.09893)

| 指标 | 实测 |
| --- | ---: |
| Note Onset F1 | 73.49% |
| Note Onset + Offset F1 | 15.49% |
| Note Onset 精确率 / 召回率 | 74.10% / 74.73% |
| 10 ms 音高集合交并比 | 42.81% |
| 参考音符 / 估计音符 | 151,206 / 139,531 |
| 漏检 / 误检 | 49,286 / 37,611 |

Basic Pitch 在这套真钢琴数据上更擅长定位起音。严格起止匹配依然较弱，成品 MIDI 在精细演奏编辑前应核对时值。有踏板录音里，声学尾音可能持续到物理琴键松开之后。上述测试未估计踏板对差异的贡献。开发机 CPU 完成这批转录和指标计算用时 399.51 秒。

```bash
python evaluation/fetch_smd.py /path/to/smd-v2
PYTHONPATH=backend OPENBLAS_NUM_THREADS=1 CHORDLAB_MODEL_THREADS=1 \
  python evaluation/smd_midi.py /path/to/smd-v2 --profile legacy --output evaluation/results/smd-midi.json
```

[逐曲 CSV](evaluation/results/smd-midi.csv) · [汇总与模型校验](evaluation/results/smd-midi.json)

### 真实 MIDI 导入

MuseScore Studio 4.7.8 对一份真实视频分析导出的 Type 1 MIDI 执行导入，生成 282,340 字节的 MusicXML。输入包含 518 个 Note On，输出乐谱包含一声部和 598 个带音高的记谱元素。XML 元素可拆分同一个跨拍音，因此两项计数分别报告。未在仓库提交媒体或导出文件。

REAPER 7.86 实际导入同一份 Type 1 文件，识别 1 个 MIDI 媒体项和全部 518 个音符，并保存了 RPP 工程。


### 高精度预设补测

在同一套完整 SWD 录音上运行已上线的高精度预设（BTC 时序、HPSS 和 Basic Pitch 低音覆盖）。Major/Minor WCSR 为 73.14%，根音为 74.15%，七和弦为 65.72%，复杂和弦完整标签为 18.02%，转位完整标签为 2.28%，覆盖率为 94.40%。高精度预设的转位表现有提升，整体 WCSR 仍低于标准融合的 74.23%。保留标准融合为默认引擎。

在运行标准 SWD 评估的命令中加入 `--high-only` 并指定单独的输出路径，可复算[高精度逐曲指标](evaluation/results/swd-high-chords.json)。

## 后端解码消融

2026-12-09 在开发机上复测，沿用 ONNX 模型校验、单线程和 mir_eval 0.8.2。新增报告见 [后端准确率实验](docs/ACCURACY-DECODERS.md)。

电子音乐七和弦增强在 24 段合成电子留出、150 段 GuitarSet 留出和两首 MIREX 混音上与标准融合成对比较。完整指标和复现方法见 [电子音乐七和弦识别](docs/ELECTRONIC-CHORDS.md)。

四首带作者工程或乐谱的完整电子编配增加了第二轮留出对照。属七候选在合成留出集改善，两项主要指标在完整编配上持平或下降，未部署。[整曲结果、参考覆盖率与复现](docs/PRODUCER-DOMINANT-SEVENTHS.md)

18 首 mshoxxDB 原始电子混音的首轮独立测试中，整体三和弦误报率从 13.09% 降至 11.77%，属七召回率从 56.01% 降至 55.25%。完整混音共 61 分钟，MIDI 推导标签覆盖 22.90%。[分根音结果与后续诊断](docs/MSHOXX-SEVENTHS.md)

## v0.2.13 多窗口融合

2026-12-17。在 GuitarSet 演奏者 00 的 30 条伴奏上比较低音、和弦模板、升降调、时间反转、窗口偏移、密集窗口和调音修正。以开发集 Major/Minor WCSR 选择 dense（86.84% → 87.26%）。两个分类器各自在 108 帧长的上下文上，以 54 和 18 帧为步长执行加权重叠，等权平均两种输出。共享相同输入窗口的推理。沿用 BTC 与 BTC-CL INT8 的融合权重。时序平滑开启时，同根且三和弦核心一致的标签共享 0.35 倍的证据增量。分数保留原融合输出的未校准 softmax。

| 数据 | 条数 | WCSR 原版 → 多窗口 | 完整标签原版 → 多窗口 | 三和弦误报七和弦原版 → 多窗口 |
|---|---:|---:|---:|---:|
| GuitarSet 01–05 伴奏 | 150 | 77.37% → 77.51% | 62.390% → 62.392% | 13.43% → 13.63% |
| SWD 两版声乐与钢琴 | 48 | 74.23% → 74.52% | 48.12% → 48.26% | 5.96% → 6.02% |
| MIREX 混音 | 2 | 71.19% → 71.27% | 39.26% → 39.28% | 3.14% → 3.44% |
| 作者编配 | 4 | 80.92% → 81.00% | 63.95% → 64.02% | 1.92% → 1.92% |
| mshoxxDB | 18 | 87.05% → 87.11% | 66.01% → 66.13% | 6.09% → 5.91% |
| 电子合成留出 | 24 | 98.608% → 98.605% | 62.79% → 62.99% | 7.39% → 7.54% |

同一批音频逐曲对照，未删除片段。作者编配与 mshoxxDB 的参考覆盖率分别为 56.82% 与 22.90%，未标注区间为 X。mshoxxDB 属七严格召回从 32.15% 降到 28.91%。这些历史划分用于回归，不能证明首次独立验收达到 80%。另取 GuitarSet 全部 180 段独奏录音做缺失伴奏压力测试，以预定和弦为参照，WCSR 12.44% → 12.62%。独奏实际可能仅包含单音，和伴奏共享曲目，单列报告。保留默认融合引擎。开发机同一 22.32 秒录音上预热后一次和弦推理耗时约 0.62 秒和 0.83 秒，不代表生产耗时。

[逐曲指标](evaluation/results/multiview.csv) 和 [分子、分母、模型校验及其他候选](evaluation/results/multiview.json)。标准模式、平滑开启。沿用原数据目录、依赖与清单，设置 PYTHONPATH=backend，运行下列命令。split 可取 held-out、winterreise、mirex、producer、electronic-held-out 或 solo。solo 目录须包含 GuitarSet 的 audio_mono-mic.zip 和 annotation.zip。producer 输入为对应语料的清单文件。

```bash
PYTHONPATH=backend OPENBLAS_NUM_THREADS=1 CHORDLAB_MODEL_THREADS=1 python evaluation/chord_decoder.py "$dataset" --split "$split" --profiles baseline dense --output "benchmark-local/recheck-$split.json"
```

## v0.2.15 相似乐段实验

参考 [Mauch 等人对重复段落的研究](https://webspace.eecs.qmul.ac.uk/s.e.dixon/pub/2009/ISMIR2009-Mauch-PS2-7.pdf)，在单首音乐内检索相似的音高序列。实现使用色度与低音特征的三个上下文窗口，排除前后约 1.5 秒，在最多 8 个近邻上按相似度加权。按 96 帧分块限制临时矩阵大小，时间复杂度仍为平方级。没有在不同歌曲之间共享特征。

基线 55-0 是标准模式多窗口融合，在可选的 MIDI 低音校正之前评分。与之前 multiview 的 dense 在六套回归数据上的 WCSR、根音、完整标签和七和弦得分逐项吻合。GuitarSet 00 和 12 段电子合成音乐用于开发。以下为已有数据的重复回归，不能替代新的独立验收。按时长加权，表中单位均为 %，空缺代表分母为零。

第一轮将近邻对所有和弦标签的影响限制到 25%（55-25）。mshoxxDB 的完整标签从 66.13 提高至 67.10，三和弦误报七和弦从 5.91 降至 4.57，但属七召回从 28.91 降至 27.54。Winterreise 属七召回也从 51.22 降至 48.55。另对照了 0.96 相似度阈值和 BTC-large 占 75% 的混合方式，详见原始分数。

第二轮仅借用相似乐段修正根音，保留同根音各类和弦的原始分差（55-25r）。后续 Viterbi、低音和边界仍会影响最终标签。以下对照当前默认引擎与该候选。

| 数据和数量 | 大小调 WCSR | 完整标签 | 属七召回 | 三和弦误报为七和弦 |
| --- | ---: | ---: | ---: | ---: |
| GuitarSet 伴奏 150 | 77.51 → 77.49 | 62.39 → 62.41 | 44.98 → 44.98 | 13.63 → 13.66 |
| Winterreise 48 | 74.52 → 74.90 | 48.26 → 48.52 | 51.22 → 51.06 | 6.02 → 5.73 |
| MIREX 混音 2 | 71.27 → 72.17 | 39.28 → 39.32 | — | 3.44 → 2.68 |
| 作者编配 4 | 81.00 → 81.19 | 64.02 → 63.95 | 90.40 → 90.40 | 1.92 → 1.92 |
| mshoxxDB 18 | 87.11 → 87.13 | 66.13 → 66.27 | 28.91 → 28.91 | 5.91 → 5.82 |
| 电子合成 24 | 98.61 → 98.61 | 62.99 → 63.11 | 48.60 → 48.60 | 7.54 → 7.54 |

作者编配和 mshoxxDB 仅有 56.82%、22.90% 参考覆盖，MIDI 推导标签与全曲人工标注有差别。Mauiwowi 中 G7 参考时长约 1.17647 秒，五组回归配置均未命中。保持线上引擎不变。下一步需要独立的多根音短属七、同根三和弦配对录音，单独检验七度音与泛音的区分能力。

[逐曲指标](evaluation/results/recurrence.csv) · [模型 SHA-256、各指标分子分母与分根音统计](evaluation/results/recurrence.json)。空值表示指标无参考。沿用前节数据入口和环境。参数依次为主模型权重、相似乐段占比、可选的相似度下限（默认 86），均以百分数表示，后缀 r 代表仅根音。示例命令适用于 Git Bash。

```bash
export PYTHONPATH=backend OPENBLAS_NUM_THREADS=1 NUMBA_NUM_THREADS=1
python evaluation/recurrence.py benchmark-local development dev.json 55-0 55-25 55-50 35-0 35-25 75-0 75-25 55-25r 55-25-96r
python evaluation/recurrence.py benchmark-local held-out guitar.json 55-0 55-25 55-25-96 75-0 55-25r
python evaluation/recurrence.py benchmark-local/mshoxx/manifest.json producer edm.json 55-0 55-25 55-25-96 75-0 55-25r
```
