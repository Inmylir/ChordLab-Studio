# API v1

应用提供 `/api/v1/openapi.json`。本地后端可直接查看 `/api/v1/docs`。生产边缘启用内容安全策略，Swagger CDN 资源受限，可使用 OpenAPI JSON 导入自己的客户端。

所有写操作带站点的精确 `Origin`。会话使用 HttpOnly Cookie，HTTPS 时使用 Secure 和 Host 前缀。音频、历史、编辑与导出均检查所有权。响应默认 `Cache-Control: private, no-store`。音频支持 HTTP Range。

- `POST /auth/guest` 从同源创建或恢复浏览器访客会话。访客的 HttpOnly Cookie 默认保留 24 小时，后台定期清理过期访客数据。
- `POST /auth/login` 请求 `username`、`password`。管理员生成的单次邀请码通过 `POST /auth/register` 提交。
- `POST /uploads/init` 接收文件名、字节大小、客户端 SHA-256 恢复键。服务端返回 4 MiB 分片大小和已收到的分片索引。可上传含音轨的 MP4 或 NCM 容器。工作进程解码 MP4 第一条音轨，或提取 NCM 内的 FLAC 或 MP3。NCM 提取失败时，任务 `error` 为 `NCM_INVALID` 或 `NCM_AUDIO_UNSUPPORTED`。
- `PUT /uploads/{id}/parts/{index}` 发送指定分片原始字节，索引从 0 开始。完整分片原子替换，`GET /uploads/{id}` 查询恢复状态。
- `POST /uploads/{id}/complete` 服务端拼接、检查容器签名、计算 SHA-256、按账户去重。工作进程验证音频能解码并检查时长。
- `POST /analysis` 提交 `upload_id, mode, smooth, transcribe, engine`。轮询 `GET /analysis/{id}/status`。状态分为 queued、running、complete、failed 和 cancelled。阶段来自实际进度回报。
- `GET /analysis/{id}` 返回概要和理论结果。`/waveform` 返回峰值和采样间隔。`/chords`、`/keys`、`/beats`、`/structure`、`/notes` 返回具体数据。
- `PATCH /analysis/{id}/chords` 与 `/notes` 提交 `version` 和完整 `items`，并发版本冲突返回 409。`items: null` 恢复模型优化结果。
- `POST /analysis/{id}/transcribe` 新建或复用带复调转录的任务。可选请求体 `{"profile":"piano"}` 为独奏钢琴采用经过评估的阈值。`{"profile":"general"}` 恢复通用解码。空请求体沿用项目的配置，新建项目默认使用 `general`。结果的 `models.midi_decoder` 记录解码器版本与配置。
- `POST /analysis/{id}/separate` 在部署启用 Demucs 后接收 `source`（`all`、`accompaniment`、`vocals` 或 `bass`），返回新的分析任务。未启用时返回 501。所属用户可对 `GET /analysis/{id}/stems/{stem}` 发起 Range 请求。分离模式在 `GET /system/capabilities` 报告可用性和限长。
- `POST /analysis/{id}/export` 选择格式、原始/优化/编辑来源和 MIDI 类型。返回账户限定、1 小时有效的下载 URL。
- `GET /history` 适用偏移分页。`POST /analysis/{id}/cancel` 可取消等待或运行任务。`/retry` 启动独立重试。
- `GET /system/health` 分别报告数据库和 Worker 心跳。`/system/capabilities` 报告运行限制和可用的 `chord_engines`。v0.2.16 通过 `default_chord_engine` 公布默认选项 `multiview`，其余选项为 `electronic` 与 `electronic-short`，三种模式共用。兼容旧客户端传入的 auto 及六个退役标识，统一转为 multiview，未知值仍返回 422。权重不全时返回空选项和 null 默认项，实际降级模型见 `chord_engine`。电子音乐选项在启用 `smooth` 时补充七度音证据。受此步骤影响的优化和弦包含 `inferred_fields: ["quality"]`，也可能同时包含 `bass`。
- `POST /admin/invites`、`GET /admin/jobs`、`PATCH /admin/limits` 需要管理员权限。

常见错误使用 `detail` 代码。401 表示需要登录或凭据无效。403 包括来源检查失败、邀请码无效和缺少管理权限。跨账号资源一律返回 404。409 包括分片未完成、任务未就绪和编辑版本冲突。413 包括文件过大和用户存储配额超限。422 包括无效音频参数、无效和弦以及时间冲突。429 由登录、任务、API 或导出限额触发。507 表示服务器剩余空间不足。时长与解码错误出现在后台任务的 `error` 字段。

`DELETE /auth/data` 清除当前账户的全部上传和分析，保留账号与登录。任务处于排队或运行状态时返回 409。

## 视频链接和公开识别

- `POST /video-imports` 接收 `url, mode, smooth, publish`，支持已验证公开平台的单视频网址。返回 202 和抓取 ID。达到全站临时配额时返回 507 `VIDEO_STORAGE_FULL`。
- `GET /video-imports/{id}` 返回 queued、fetching、ready、failed 或取消状态。资源仅所属用户可读。ready 包含 `analysis_id`，随后轮询分析任务。可用 `DELETE /video-imports/{id}` 取消抓取。
- `GET /public/recent?offset=0` 可匿名分页读取公开记录。每页最多 25 条，响应包含 `has_more`，记录 `id` 可用于公开结果接口。
- `GET /public/analyses/{id}` 匿名返回公开摘要及已公开的模型识别结果。当前范围包括和弦、调性、节拍、段落及转录音符，原始音频、用户编辑和导出仍需所有者权限。旧版只公开摘要的记录继续只返回摘要。
- 新上传或默认设置的视频导入在分析完成后公开。`PATCH /analysis/{id}/visibility` 接收 `{"published": true}` 或 `{"published": false}`，已完成项目的访客或账号所有者可以发布或撤下。
- `PATCH /admin/limits` 可额外设置 `video_storage_mb`，取值为 0–20000 MiB。省略该字段时沿用现有链接音频配额。

## v0.2.15 搜索

GET `/api/v1/history` 与 GET `/api/v1/public/recent` 均支持可选的 `q`，最长 120 字符。前者仅查当前用户文件名，后者仅查公开列表标题。去掉首尾空格后进行包含匹配，百分号和下划线按字面匹配。在过滤后执行分页，改变搜索词时 offset 从 0 开始。
