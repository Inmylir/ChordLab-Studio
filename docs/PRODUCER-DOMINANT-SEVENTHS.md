# 完整电子编配属七评估

2026-12-12。候选 `dominant-focus` 未通过整曲发布门槛。与线上 v0.2.12 的「电子音乐 · 七和弦增强」相比，属七召回率持平，三和弦误报略有上升。

## 留出曲目与标注

| 曲目 | 参考来源及许可 | 全长 | 有明确参考的时长 | 属七参考时长 |
| --- | --- | ---: | ---: | ---: |
| Some House You Got There · Winwon | 作者工程，`Bass 2`，Artistic 2.0。[LMMS](https://lmms.io/lsp/3630) | 55.68 秒 | 40.32 秒 | 0 秒 |
| Mauiwowi · Alf42red | LMMS 1.2.2 随附作者工程，第 0 轨，CC BY-SA。[LMMS](https://lmms.io/lsp/819) · [随附许可](https://github.com/LMMS/lmms/blob/949c48b8373937ee05d53fe3996847af1f826515/data/projects/demos/LICENSES.TXT) | 98.82 秒 | 74.12 秒 | 1.18 秒 |
| Krem Kaakkuja (Second Flight Remix) · Greippi | 作者工程，`Triangle chords var 2`，CC BY。[LMMS](https://lmms.io/lsp/6337) | 267.27 秒 | 105.91 秒 | 0 秒 |
| Rainy Window · LoopCraft | 随附完整 Lo-Fi 编配和源码内明确标注的进行，MIT 或 Apache-2.0。[固定版本的乐谱定义](https://github.com/storytold/loopcraft/blob/97ed422dda02680114f545d55e74675bebdf097a/crates/engine/src/songs.rs#L324) | 44.65 秒 | 44.65 秒 | 11.16 秒 |

四首作品均输入整曲立体声混音，包含弱奏、鼓、贝斯和尾部。前三首用作者工程中指定和声轨的同时发声 MIDI 音集合生成和弦标签。无法从所选轨确定标签的区间标为 `X`，保留在模型输入中，并单独报告。最后一首根据作者注明的 86 BPM、16 小节及循环进行生成标注。四首共 466.41 秒，有明确参考的时长占 56.82%。这些参考来自作者工程与乐谱，覆盖率和和弦类型以所选声部为限。准确的转位标签未独立核对。

没有使用上述作品挑选参数。以 12 段合成编配及 30 段 GuitarSet 为开发集，比较 36 组规则后，固定属七证据阈值 0.25、权重 6。其他七和弦的阈值与权重分别为 0.55 和 2.4。线上增强规则相应为 0.38 和 4。三个对照共用 BTC 大词表 ONNX 及 BTC-CL INT8 的 0.55 / 0.45 融合、时序解码和低音判定。[BTC 配置](../model-configs/btc-large.json) · [BTC-CL 配置](../model-configs/btc-cl-int8.json)

## 整曲结果

| 时长加权指标 | 标准融合 | 线上电子增强 | 候选属七增强 |
| --- | ---: | ---: | ---: |
| 属七严格召回率 | 90.40% | 90.40% | 90.40% |
| 三和弦误判为任意七和弦 | 1.92% | 5.74% | 5.86% |
| 三和弦误判为属七 | 0.00% | 0.25% | 2.62% |
| 所有七和弦严格精确率 | 93.00% | 83.88% | 80.75% |
| 所有七和弦严格召回率 | 48.77% | 53.25% | 50.92% |
| Major/Minor WCSR | 80.92% | 80.92% | 80.92% |

严格指标要求根音和七和弦类型同时匹配。三和弦误报分母是 147.41 秒的纯大、小或减三和弦。属七召回的分母仅为 12.34 秒，其中 11.16 秒是同一首 Lo-Fi 编配中反复出现的 G7。Major/Minor WCSR 的分母是 mir_eval 允许参与此项评分的 263.82 秒。覆盖率、各曲分子分母及复杂标签、边界等指标可以在结果文件中核对。[逐曲原始指标与校验清单](../evaluation/results/producer-dominant-sevenths.json)

《Mauiwowi》7.059–8.235 秒的 G7 对三种方案均为漏检，三者输出 G 大三和弦。在所选和声轨的单独渲染中，频谱可核对到 G、B、D、F。F 在整曲混音的同一窗口中相对不突出，同根七度加分未能改变解码结果。《Krem Kaakkuja》则有 3.86 秒三和弦被候选写为属七，线上增强为 0.37 秒。《Some House You Got There》的七和弦误报有所降低，但不足以抵消前者。

## 控制集与发布判定

| 数据 | 线上 → 候选属七召回率 | 线上 → 候选三和弦误报率 |
| --- | ---: | ---: |
| 24 段合成电子留出 | 48.96% → 57.79% | 13.75% → 10.73% |
| GuitarSet 150 段留出 | 48.47% → 50.51% | 20.57% → 19.75% |
| MIREX 两首有标注混音 | 无属七参考 | 8.95% → 6.69% |

发布要求在同一整曲留出集上提高严格属七召回率并降低三和弦误报率，同时保持 Major/Minor WCSR。候选只满足 WCSR 一项。曲目数和属七参考的多样性也不足以据此通过项目原有的通用 80% 验收。保留候选供离线复现，未更新线上引擎。下一轮需要引入含多个不同属七根音、不同编配，以及相似无七度三和弦的完整曲目。可据本轮把同根漏判和新引入的属七误报分别用于开发诊断，再用新增曲目独立验收。

## 复现

使用已安装推理依赖与权重的项目环境。按结果 JSON 的 `producer_manifest` 放置 WAV、LAB 与清单。LMMS 1.2.2 将三个完整工程以 44.1 kHz WAV 离线渲染，清单保存了输入工程、输出 WAV 和 LAB 的 SHA-256。其他 OS 或合成器版本重新渲染可能产生不同字节，复测时应为完整新渲染另建清单并记录差异。

以下以《Some House You Got There》为例生成参考，另外两首使用各自工程和零起始索引 0、19。`Rainy Window` 以 LoopCraft 固定版本导出 44.1 kHz WAV、无尾部延长，每个 4/4 小节 `240 / 86` 秒，按上述源码进行对齐。评分输入的 `.lab` 必须覆盖整曲，未确定区间写 `X`。

```powershell
$env:PYTHONPATH = 'backend;evaluation'
.\.venv\Scripts\python.exe evaluation/lmms_reference.py benchmark-local/producer-edm/winwon.mmpz benchmark-local/producer-edm/winwon.wav --tracks 1 --output benchmark-local/producer-edm/winwon.lab
.\.venv\Scripts\python.exe evaluation/chord_decoder.py benchmark-local/producer-edm/held-out.json --split producer --profiles baseline electronic dominant-focus --output benchmark-local/producer-reevaluation.json
```

可向同一评估入口输入 `--split electronic-held-out`、`--split held-out` 或 `--split mirex` 重测控制集。数据准备参见既有报告。[电子音乐七和弦识别](ELECTRONIC-CHORDS.md)
