# 视频链接分析

在工作台粘贴 YouTube 单视频、哔哩哔哩单视频（含常用 b23.tv 分享链接），Wikimedia Commons 的 File 页面／原始媒体链接，或 Blender Video 的公开播放页。请选择有权处理且无需登录即可播放的音频。选择分析模式后，服务端提取音轨并启动和弦、调性、节拍和可选 MIDI 转录。平台可用性取决于视频及服务器所在地区。

链接音频存放在服务器。每条链接音频保留 6 小时，定期清理时会跳过待分析或正在分析的记录。到期清理后仍可查看和弦、节拍、钢琴卷帘和下载分析文件。若需要重新提取音频，重新提交原链接。

访客可查看公开最近识别的标题、来源、调性、BPM 和时间。链接分析可在提交时关闭公开，并可在项目中切换。上传音频的项目默认私有，可手动公开摘要。公开列表中的来源指向平台原页面，分析项目的音频、文件、访问权限仍由账户控制。

## 运维

- 默认全站链接音频配额为 512 MiB。管理员可在设置中实时调整，也可在初始环境设置 `CHORDLAB_VIDEO_STORAGE_MB`。设为 0 即暂停抓取。
- 每项导入预留最多 192 MiB，覆盖下载原文件最高 96 MiB、提取音轨和播放副本各最高约 48 MiB。抓取完成后，配额按服务器上暂存音频的实际字节计算。
- 限额不足时新链接导入收到 `VIDEO_STORAGE_FULL`。清理释放空间后自动接收新任务。文件上传和已有结果访问按原有账户限额运作。
- `CHORDLAB_FETCH_URL=` 禁用链接导入。API 仅将经过校验的链接提交给后台任务。提取器在独立容器运行，通过出站代理访问支持的平台及媒体域。提取器与代理均无宿主机公开端口。
- 服务使用 FFmpeg 规范化音轨，通过原来的分析任务队列处理。定时清理每 5 分钟检查已超过 6 小时的音频。容器出站请求与失败重试受大小、时长和资源限制。

## 上游来源

核对 DownVid 的 MIT 许可及 `app/internal/download/ytdlp_args.go` 后，采用其 yt-dlp 优先选音轨和 FFmpeg 提取音频的方式。ChordLab 使用独立实现约束服务器网络访问、任务状态和存储。[DownVid 源码](https://github.com/Downvid/downvid/tree/f1aae927c9e28e250fce5a5d5dcc13fbeb83e4cd) · [DownVid MIT 许可](https://github.com/Downvid/downvid/blob/main/LICENSE) · [yt-dlp](https://github.com/yt-dlp/yt-dlp)


## 腾讯云来源实测

Blender Video 的公开影片完成了提取、识别和导出链路。同一腾讯云出口请求哔哩哔哩样本时收到 412，YouTube 样本要求登录验证，Wikimedia 样本触发限流。哔哩哔哩与 Wikimedia 样本在本地的真实解析已通过。系统在显示来源状态后回收失败抓取的临时文件，文件上传仍可继续。

2026-12-09 用 v0.2.2 在腾讯云重新提交用户指定的公开视频，得到 `VIDEO_PROVIDER_BLOCKED`。该视频已在 Windows 本地完成完整分析与 MIDI 下载。

## 平台登录与作品文件

当来源要求登录、拒绝服务器访问或限流时，任务页给出平台状态，并在支持的平台显示官方创作后台入口。用户可在平台官网完成登录。自有作品可使用原文件，或在平台提供导出时下载后上传 MP4。网站分析文件的第一条音轨。账号登录及媒体处理权限应分别遵守平台提供的授权范围。

哔哩哔哩公开开发者文档列出账号授权、稿件查询和投稿接口。当前未查到供本站以用户授权读取音轨的接口。YouTube API 的账号授权也不授予音视频下载与分离权限。其官方创作后台支持下载本人上传的视频。[哔哩哔哩开放平台](https://open.bilibili.com/doc/) · [YouTube API 政策](https://developers.google.com/youtube/terms/developer-policies) · [YouTube 本人作品下载](https://support.google.com/youtube/answer/56100)
