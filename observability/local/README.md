# 本地监控

仅用于 tenant-default 单租户开发环境。复用同一 Compose 项目的 PostgreSQL 服务 postgres:5432。请先启动 PostgreSQL。

1. 在 praxis-deploy 根目录运行 `python3 observability/local/prepare.py`。首次运行前设置环境变量 `LOCAL_POSTGRES_CONTAINER` 和 `LOCAL_GRAFANA_PASSWORD`。脚本通过容器内的 praxis_admin 创建独立数据库和角色 praxis_grafana，并将随机数据库密码和本地管理员凭据保存到 .local/observability/grafana.env。请保留该文件，不要提交。
2. 默认读取 edge/Caddyfile 和相邻 praxis-monitoring 仓库中的告警规则。自定义配置可设置 `LOCAL_EDGE_CONFIG` 和 `LOCAL_MONITORING_RULES`。修改后重新运行脚本并重建相关容器。
3. 在现有 Compose 文件列表末尾追加 `-f observability/local/compose.yaml`，沿用原项目名执行 up -d。重建 monitoring 时同步重建 monitoring-loopback，两者共享网络。
4. 在浏览器打开 http://127.0.0.1:3300/login，选择 **Sign in with Praxis**。也可从企业控制台「请求追踪与日志」生成链接。登录成功后 Grafana 恢复原查询。

## Grafana 登录

使用 Grafana 原生 Generic OAuth。Praxis 提供授权码流程，强制 S256 PKCE。控制台负责用户登录，服务端通过当前企业会话验证租户、强制改密状态和监控权限。Grafana 读取姓名和登录邮箱，按稳定的企业用户标识绑定独立 Viewer。已关闭密码和匿名登录，初始化密码仅用于内部启动账号。可以打开 Explore，无法保存仪表盘。仅限本地单租户环境，授权用户能查询全部本地数据源。

准备脚本生成 .local/observability/clients.json，默认只注册 grafana，使用精确回调 http://127.0.0.1:3300/login/generic_oauth、tenant-default 和 monitoring.expert_link.read。每个客户端需独立保管随机密钥。更新注册表后依次重建 telemetry-init、identity 和 grafana。OAuth 路由由现有 Identity 进程在 31810 端口提供，控制台需包含 ApplicationLogin。

授权请求走 /oauth2/authorize，令牌和个人资料分别走 /oauth2/token 和 /oauth2/userinfo。仅支持 profile email 范围和机密客户端。授权请求、一次性授权码、用户信息访问令牌的有效期分别为 5 分钟、1 分钟和 2 分钟。所有 Identity 实例须共用同一 PostgreSQL 库、控制台地址和客户端配置。凭证仅存 SHA-256 摘要，数据库按自身时钟判定过期，Identity 启动时和每分钟清理过期记录。Grafana 登录后管理自己的会话。本地网关在退出控制台时清除同一浏览器的 Grafana 会话 Cookie，不会撤销其他设备上的会话。

Prometheus 向本地 Alertmanager 发送告警，默认不发邮件或外部通知。网关通过 UDP 转发筛选后的 API 访问事件，edge-events 生成入口跨度和对应日志，经 OpenTelemetry Collector 写入 Tempo 和 Loki，保留 7 天。UDP 事件可能丢失。可按同一请求编号核对两条记录。此配置不采集服务内部跨度和应用日志。

## 本地就绪检查

准备脚本需要 Go，默认按本机架构构建静态 Linux 探针，跨架构时设置 GOARCH。首次启动或更新探针时先重建 telemetry-init，再启动业务容器。探针存放在 Docker 卷 local-probes 中，仅访问容器自身 127.0.0.1 的 /ready，2 秒内返回 2xx 才通过，不跟随跳转。Docker 的 6 秒外层时限包含进程调度和退出。可在 probe 目录执行 `GOWORK=off go test main.go main_test.go`。

本机复现记录（Docker Desktop，编译并行运行）：旧 Identity --healthcheck 从 macOS 挂载目录执行耗时 1.57–3.46 秒，同一二进制复制进 Linux 文件系统后耗时 0.50–1.10 秒，相邻的直接 HTTP 请求耗时 15–236 毫秒。最慢一次未做分段计时。后续用同一固定 204 响应对照，挂载版本每次出现 283–300 次主缺页，内存盘版本为 0，独立探针总耗时 8–30 毫秒。以上为单机样本。排查复发时先对照 Docker 健康日志及直接 HTTP 请求，再用 GODEBUG=inittrace=1 检查业务二进制进入 main 前的初始化成本，同时查看虚拟机 /proc/pressure 下的 CPU、I/O 与内存等待。

## 节点和工作区采集

设置 LOCAL_NODE_API_TOKEN_FILE 指向 Node 的 node-api-token，PRAXIS_RELAY_MONITORING_TOKEN_FILE 指向 Relay 的监控凭据。使用包含 /internal/monitoring/v2/runtime-metrics 的 Node 镜像。重建 Node 时同时重建 relay、node-metrics，它们共用网络。不要发布 31989 到宿主机。Prometheus 仅挂载独立采集凭据，桥接容器从回环地址读取三个固定目标。Runtime 仅采集 Ready 实例，按匿名实例标识区分。检查 praxis_runtime_expected 和 praxis_runtime_scrape_success 可识别部分实例采集失败。无就绪实例时不应触发缺失告警。

采集目标 up 表示能读取指标。没有浏览器访问、企业登录、模型请求、密钥使用或工作区消息时，相关业务证据可能为 unknown。请结合请求计数判断，不能把无样本视作成功。Prometheus 规则执行错误与调度漏跑分别告警，漏跑时检查规则组耗时与主机资源竞争。

## 可选的本机告警推理

在部署库根目录执行 `sh observability/local/prepare-alert-model.sh`，然后在本地 Compose 文件列表末尾追加 `-f observability/local/alert-model.yaml`。重建 monitoring 时同步重建 monitoring-loopback 和 alert-model。仅供单租户开发环境。模型为 Qwen2.5-1.5B-Instruct Q4_K_M，权重约 1.1 GB，下载后校验 SHA-256，不提交到仓库。服务只在 monitoring 网络命名空间的 127.0.0.1 监听，不映射主机端口。

打开告警详情时按当前租户、告警指纹和开始时间重新核对事件，并读取实时指标。不把原始告警正文、日志、凭据或用户备注送入模型。复测重新查询指标，相同证据的模型建议可缓存 90 秒。模型输出只作参考，无法获取时标明预设指引。此通道不计入企业网关账单，切换正式网关时移除本地推理覆盖文件并配置授权的网关工作区与路由。

## Prometheus 规则调度

使用 `docker build -f deploy/prometheus/Containerfile -t praxis-prometheus:local-clock deploy/prometheus` 构建并将本地 prometheus 服务镜像设为该标签。3.17.0 的两个计时循环都用墙钟计算跳过的间隔数。30 秒周期若实际经过 29.997 秒，整数除法会得到 0，原算法让逻辑时间戳停留在上一轮，下一次又误报漏跑。构建补丁将跳过的间隔数下限设为零，真实休眠或过载跨过完整周期时仍累加漏跑。更新上游版本时核对两处代码，若上游已修复则删除补丁。验证时对照两个规则组的 iterations_missed_total、iterations_total、求值错误与实际记录时间序列。

本机使用 `network_mode: service:node` 时，在部署仓库根目录运行 `python3 observability/local/node_network.py update "${compose_args[@]}"`。数组包含本机原有的 Compose 项目参数、环境文件和覆盖文件。脚本使用已构建镜像更新 Node，并按实际容器 ID 检查共享网络。将 update 换成 check 仅检查，换成 repair 仅重建已脱离当前 Node 或未运行的共享服务。直接执行 `docker compose up --no-deps node` 会绕过此检查。网络绑定通过后还需验证工作区请求。

## 本地 Console 前端发布

适用于已初始化的 `.local/console-acceptance` 环境。首次应用本地网关配置时，按上面的步骤生成 Caddyfile 并重建 edge。网关运行后，在各仓库完成前端构建，再从 praxis-deploy 根目录执行以下命令。

```sh
python3 tools/publish-local-console.py deploy
python3 tools/publish-local-console.py verify
```

发布器从当前目录清单读取模块列表，使用各服务构建产物生成带 SHA-256 的独立地址并重新签名。它先通过本地网关验证所有模块，再替换文件并重建 Console。启动失败或容器挂载、网关校验失败时会尝试恢复上一版。已发布的模块文件保留给打开中的页面，开发环境会随构建次数增加占用磁盘。

仅在组合部署脚本中使用 `package` 子命令。它只准备并校验发布文件，调用方还需重建 Console 后运行 `verify`。同版本更新无需改 Caddy 路由或手动复制 JS。

## Prometheus 本地配置发布与恢复

日常只修改仓库中的 [基础采集配置](../prometheus/prometheus.yml)、[本地采集配置](prometheus-extra.yaml)、[本地规则](local-rules.yaml) 和相邻 praxis-monitoring 仓库的 deploy/observability/prometheus/praxis-monitoring-rules.yaml。禁止直接编辑 .local 生成物。完整 prepare.py 也会调用同一发布流程。

仅更新 Prometheus 时，在 praxis-deploy 根目录运行 `python3 observability/local/prepare_prometheus.py`。需要 Docker、Go 和支持 !override 的 Compose。promtool 使用固定摘要的 Prometheus 3.17.0 镜像。配置语法、两份规则校验和 Linux 启动程序编译都成功后，脚本才原子切换 .local/observability/prometheus 链接。生成阶段不读取凭据，真实凭据与目标可用性由运行验收确认。

沿用现有项目、镜像、环境文件和所有 Compose 覆盖参数，执行 `up -d --no-deps --force-recreate prometheus`。目录挂载须重建容器才能可靠切换，保留原数据卷。不要单独用本文件另起项目。若校验失败，修正源文件重试。若发布后启动失败，恢复上一版受控源文件再生成和重建。旧目录保留供排查，确认没有容器引用后再清理。

容器启动和健康检查都会核对三份 YAML 的 SHA-256，健康检查还要求 API 返回采集目标、规则组和 Alertmanager。等待两个采集周期后，从内部网络核对 /api/v1/targets、/api/v1/rules、/api/v1/alertmanagers 和 probe_success。容器 healthy 不保证每个业务目标都健康。回归命令为 `python3 -B observability/local/test_prepare_prometheus.py`，需要本地 praxis-prometheus:local-clock 镜像。测试故意提交错误 YAML，最终应显示 OK。

详见 [事故复盘及监控 TODO](../../PRAXIS_OBSERVABILITY_TODO.md)。
