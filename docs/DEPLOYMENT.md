# 部署、备份与恢复

## 腾讯云 Linux

部署需要 Docker Engine 与 Compose，浏览器流量通过独立 Tunnel 接入。建议先运行 `bash scripts/preflight.sh` 检查资源和现有服务。在新目录 `/opt/chordlab` 解压应用和已校验的 BTC ONNX 归档，或在另外一台机器用下载脚本生成权重。运行：

```bash
cd /opt/chordlab
bash scripts/setup.sh https://chord.example.com
bash scripts/deploy.sh
docker compose exec api python -m app.cli create-admin studio-admin
```

管理员密码在交互式终端设定两次，未授予邀请的用户无法自行注册。默认持久化卷是 `chordlab_studio`，运行 SQLite WAL 队列和一个推理 Worker。PostgreSQL 可选，适合可用内存更大的服务器。在新实例使用 `CHORDLAB_POSTGRES=1` 和独立的 `.env` 数据库参数。现有数据库切换需要单独迁移与验证。

## Cloudflare

在控制台中单独建立 ChordLab Tunnel。Published application route 使用对应子域名和 `http://web:8080`。Docker 依靠 `edge` 网络连接 web 服务。将连接器 Token 保存到 `secrets/tunnel-token`，追加 `COMPOSE_PROFILES=tunnel`，运行 `docker compose up -d --wait`。Token 文件需要允许容器运行 UID 读取，可用原子文件操作设置专属 UID 65532、权限 0400。HTTPS 在 Cloudflare 终止。检查子域名下 `/api/` 的缓存绕过规则和 `206` 响应。反向代理只在宿主机回环地址监听，无需修改现有防火墙端口。

默认允许访客直接进入工作台。可以为该独立子域名增加 Cloudflare Access 邮箱名单，将部署限制在指定人群。若区域 Zone 已配置全域缓存规则，增加一个精确主机名和 `/api/` 路径匹配的 Bypass Cache。不要将缓存 TTL 覆盖为忽略源站的 `private, no-store`。自带 API 频率限制，默认 4 MiB 请求分片。Cloudflare 连接超时不影响后台推理。

## 运维

- `bash scripts/healthcheck.sh` 检查数据库、任务 Worker 和服务状态。
- `bash scripts/backup.sh` 短暂停止 ChordLab 写入，在 `backups/` 保存数据快照和校验值。SQLite 使用备份接口生成一致性数据库副本。运行中的任务在恢复后根据租约重新调度。将备份保存到独立位置，限制访问权限。
- `bash scripts/restore.sh --replace-chordlab-data /path/to/backup` 会先保存当前实例，再替换 ChordLab 数据。只在维护窗口执行。恢复测试应先使用隔离实例。
- Git 发布可用 `bash scripts/update.sh <commit-or-tag>` 更新，`bash scripts/rollback.sh` 恢复上次代码。两者复用持久卷。任意有状态 schema 迁移应在发布前单独实施和验证。
- 通过测试用户和有权使用的录音运行 `python scripts/smoke.py --target https://chord.example.com --user studio-admin --audio /path/to/file.wav`。默认从终端交互读取密码。

## 使用归档发布

腾讯云实例使用独立归档发布。先核对新归档 SHA-256，保存现有版本归档并运行备份。将已验证的新归档解压到 `/opt/chordlab`，保留实例的 `.env` 和 `secrets/`，再运行 `bash scripts/deploy.sh`。要回滚代码，使用相同流程解压上一次验证通过的发布归档并重建。若发布涉及 schema 迁移，在隔离环境验证数据恢复后再按恢复流程处理。

## 已上线实例

公网入口为 [ChordLab Studio](https://chord.inmylirtorikka.space/)。专用 `chordlab-studio` Tunnel 连接 `http://web:8080`。Cloudflare DNS 使用代理 CNAME，缓存规则仅匹配此主机名及 `/api/`。访客可直接上传、分析和导出，并能浏览已公开摘要。访客文件与各自浏览器会话隔离。会话有效 24 小时，单会话最多一条活跃分析及 512 MiB 源文件，共享访客容量 2 GiB，访客队列最多六条。已有账号在设置中登录。当前应用的登录节流包含账号级限额。来自 Tunnel 的请求共用源代理的网络地址，因此应用按源 IP 统计的登录限额在该代理的访客之间共享。

公网验收可用两位独立的受邀用户和合法的 4 MiB 以上已有音乐文件执行。密码由脚本在终端交互读取。

```bash
python scripts/acceptance-public.py --target https://chord.inmylirtorikka.space \
  --owner acceptance-owner --other acceptance-guest --audio /path/to/sample.flac
```

## 可选分轨

生产低内存配置默认不安装 Demucs，保留标准复调 MIDI。可在内存和磁盘充足的 Linux 环境先执行 `bash scripts/download-demucs.sh` 将校验过的权重写入数据卷。在 `.env` 设置 `CHORDLAB_WITH_DEMUCS=1`、`CHORDLAB_DEMUCS_CHECKPOINT=/data/models/955717e8-8726e21a.th`，并按实测提高 `CHORDLAB_WORKER_MEMORY` 后重新构建和启动服务。当前实现把 600 秒音频分轨设为上限。分轨任务失败时原分析可继续使用。保留期内，分轨音频和原始音频同样要求访问权限。

## 清理旧版镜像

在安装目录运行 `bash scripts/cleanup-old-images.sh` 核对预览，确认后用 `bash scripts/cleanup-old-images.sh --apply`。脚本检查运行中服务的镜像版本，仅处理 ChordLab 后端和前端的旧版本标签，跳过有容器引用的镜像及当前和回滚版本。实际释放量以清理前后的 `df -h .` 为准。

## 从 v0.2.14 升级至 v0.2.15

在 /opt/chordlab 运行已校验的 `bash scripts/release-0.2.15.sh deploy`。脚本仅接受预期旧文件或已安装的新版本。先确认分析队列空闲，备份受影响源码与环境文件到仅管理员可读的 backups/studio-v0215-*，构建后重启 api、worker 和 web。新增媒体策略仅用于本机预听，不需要更改 Tunnel、数据库或 DNS。若报告源码不匹配，先检查本机差异。

紧急回退可运行 `bash scripts/release-0.2.15.sh rollback`。保留 v0.2.14 镜像与该次备份。回退只还原版本和更新过的原文件，新增的未引用前端文件保留，不会回滚用户数据。

## 从 v0.2.15 升级到 v0.2.16

在 /opt/chordlab 中执行已核对的 `bash scripts/release-0.2.16.sh deploy`，保持 v0.2.15 镜像和 backups/engines-v0216-* 备份以便 `bash scripts/release-0.2.16.sh rollback`。网页终端可在后台运行并保存日志，防止会话断开。无需数据库迁移。脚本检查模型文件、默认选择和全部可选引擎，按 Worker、API、网页的顺序更新容器。
