# 依赖及模型许可证

| 组件 | 许可证和来源 |
| --- | --- |
| BTC 及仓库附带的检查点 | 上游仓库 MIT。转换过程固定提交 `2682317be668032e6e4b269ded36adaa2ad57df0`，检查原始 SHA-256 并生成 ONNX 校验文件。[BTC](https://github.com/jayg996/BTC-ISMIR19) |
| Basic Pitch Python 软件及 ICASSP 2022 权重 | Apache-2.0。固定 0.4.0 wheel，运行前校验随包发布的 ONNX。[GitHub](https://github.com/spotify/basic-pitch) · [模型卡](https://huggingface.co/spotify/basic-pitch) |
| Chordino/NNLS Chroma | GPL-2.0-or-later。仅以 audiojs 上游 npm 包参与评估。[Chordino](https://github.com/c4dm/nnls-chroma) · [JS 实现](https://github.com/audiojs/mir) |
| ChordFormer | 上游 README 描述了五个检查点。本次检查的提交缺少检查点目录与仓库许可证文件，未引入运行环境。[ChordFormer](https://github.com/mwaseemrandhawa/ChordFormer) |
| Demucs | Meta 上游 MIT，仓库已归档。可选依赖固定 4.0.1，使用上游下载源和固定 SHA-256 获取 htdemucs 检查点。当前生产默认镜像不包含此依赖。[Demucs](https://github.com/facebookresearch/demucs) |
| librosa / NumPy / SciPy / mir_eval | ISC / BSD-3-Clause / BSD-3-Clause / MIT。[librosa](https://github.com/librosa/librosa) · [mir_eval](https://github.com/mir-evaluation/mir_eval) |
| FastAPI、SQLAlchemy、ONNX Runtime、React、Vite、hash-wasm | MIT。Lucide 使用 ISC，Mido 使用 MIT，argon2-cffi 使用 MIT。[ONNX Runtime](https://github.com/microsoft/onnxruntime) · [Lucide](https://github.com/lucide-icons/lucide) |
| FFmpeg | 运行镜像使用 Debian 提供的编译构建，具体启用组件与版权清单随系统包分发。[Debian FFmpeg](https://packages.debian.org/bookworm/ffmpeg) |
| PyCA cryptography | Apache-2.0 或 BSD-3-Clause。运行环境固定 51.0.1，用于解开 NCM 容器的音轨密钥区。[PyCA cryptography](https://github.com/pyca/cryptography) |
| NCM 文件结构参考 | 本项目在 Python 中实现音轨提取，部署只使用 PyCA cryptography 和现有 FFmpeg。[yoki123/ncmdump](https://github.com/yoki123/ncmdump) · [ncmdump-go](https://github.com/taurusxin/ncmdump-go) |
| GuitarSet | CC BY 4.0。Qingyang Xi 等，`10.5281/zenodo.3371780`。仅用于测试。Git 不包含测试音频和标注归档。[GuitarSet](https://zenodo.org/records/3371780) |

| ChordMini BTC-CL 与 ChordNet 2E1D | 固定 MIT 上游提交 `aa6e3a8d7b017f082fd2aaff9329d5c26af49c03`，原始权重和 ONNX 校验值存于模型 JSON。重新制作的 ONNX 与上游 MIT 声明一同分发。[上游](https://github.com/ptnghia-j/ChordMini) · [许可证副本](../model-configs/ChordMini-LICENSE.txt) |

| DownVid 提取工作流参考 | MIT。根据其音频提取工作流独立实现服务器集成。[DownVid 许可证](https://github.com/Downvid/downvid/blob/main/LICENSE) |
| yt-dlp / yt-dlp-ejs | 使用官方 PyPI 分发，分别固定为 2026.12.6 与 0.9.0。yt-dlp wheel 采用 Unlicense。EJS 使用 Unlicense、MIT、ISC。[yt-dlp](https://pypi.org/project/yt-dlp/2026.12.6/) · [EJS](https://pypi.org/project/yt-dlp-ejs/0.9.0/) |

| PyTorch / torchaudio（可选 Demucs 容器） | BSD-3-Clause。固定到 2.10.0 CPU wheel。[PyTorch](https://github.com/pytorch/pytorch) · [torchaudio](https://github.com/pytorch/audio) |
| SWD v2.1 | 数据集说明为 CC BY 3.0，SC06 录音的改编文件禁止再分发，HU33 演出为公共领域。仅提交指标及脚本。[SWD](https://zenodo.org/records/10839767) |
| SMD v2 | CC BY-NC-SA 3.0，仅用于隔离环境独立评估，未将录音或 MIDI 原始标注写入仓库。[SMD v2](https://zenodo.org/records/13753319) |
