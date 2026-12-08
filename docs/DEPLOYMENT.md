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

可以为该独立子域名增加 Cloudflare Access 邮箱名单，或使用邀请制登录作为私有访问门槛。若区域 Zone 已配置全域缓存规则，增加一个精确主机名和 `/api/` 路径匹配的 Bypass Cache。不要将缓存 TTL 覆盖为忽略源站的 `private, no-store`。自带 API 频率限制，默认 4 MiB 请求分片。Cloudflare 连接超时不影响后台推理。

## 运维

- `bash scripts/healthcheck.sh` 检查数据库、任务 Worker 和服务状态。
- `bash scripts/backup.sh` 短暂停止 ChordLab 写入，在 `backups/` 保存数据快照和校验值。SQLite 使用备份接口生成一致性数据库副本。运行中的任务在恢复后根据租约重新调度。将备份保存到独立位置，限制访问权限。
- `bash scripts/restore.sh --replace-chordlab-data /path/to/backup` 会先保存当前实例，再替换 ChordLab 数据。只在维护窗口执行。恢复测试应先使用隔离实例。
- Git 发布可用 `bash scripts/update.sh <commit-or-tag>` 更新，`bash scripts/rollback.sh` 恢复上次代码。两者复用持久卷。任意有状态 schema 迁移应在发布前单独实施和验证。
- 通过测试用户和有权使用的录音运行 `python scripts/smoke.py --target https://chord.example.com --user studio-admin --audio /path/to/file.wav`。默认从终端交互读取密码。

## 使用归档发布

腾讯云实例使用独立归档发布。先核对新归档 SHA-256，保存现有版本归档并运行备份。将已验证的新归档解压到 `/opt/chordlab`，保留实例的 `.env` 和 `secrets/`，再运行 `bash scripts/deploy.sh`。要回滚代码，使用相同流程解压上一次验证通过的发布归档并重建。若发布涉及 schema 迁移，在隔离环境验证数据恢复后再按恢复流程处理。
