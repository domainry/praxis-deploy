# praxis-deploy

Praxis Code 企业版的版本化部署入口。一个发布集合锁定 Console、Monitoring、Guard、Model、Usage、Secret、Control、Node、Relay 和 Runtime；Runtime 由 Node 按用户创建，不作为长期 Compose 或 Kubernetes Workload 启动。

当前仓库仍是开发集成部署，不是可直接交付的生产发行版。以下阻塞项完成前不能把 Compose/Helm 启动成功等同于生产可用：

- Protocol `3.2` 的 Runtime Lease/Control/Node/Relay 消费链尚未完成 Stage B 统一验收和正式版本发布；
- `praxis-identity` 已进入 Compose/Helm 改造范围，但生产 Workload Key、Trust Bundle 轮换与统一 Edge 尚未完成验收；
- Model、Usage、Secret、Guard 与 Control 已切到短期 Praxis Service Principal，但生产轮换和故障演练尚未完成；
- Remote Docker Runtime 已接入 Node 管理的默认拒绝 Egress Broker；Kubernetes 的等价 Egress、Metadata 防线和 Runtime Loopback Ingress 尚未完成；
- `versions.env` 使用开发标签而不是不可变镜像摘要。

## 强制信任边界

Node 是宿主 Docker 的受信控制器，但不是企业业务策略执行点。它只允许持有：

- Node 自己的状态；
- Docker Socket；
- 只用于首次注册的 Node Enrollment Key。

Node 不得挂载、读取或转发 Guard 私钥/Token、Usage、Secret、Notification、Code Event、Runtime Conversation、模型 Provider 或云厂商凭据。Control 管理的 Node 只额外挂载 Guard 的公开 Admission Trust Bundle，并把它只读传入 Runtime；没有该公开信任包时 Node 拒绝接入 Control。Usage/Secret 也不得保留面向 Node 的 caller token。Runtime 只得到用户维度的 Workspace、非敏感 Provider 路由元数据、短期 Runtime 访问事实和公开验签材料，不能取得平台 Service Credential、其他用户 Secret、LLM Token 或云身份。

Control 当前 Go 入口负责租户内 Runtime/Workspace 管理读取和期望状态边界，只接受 Praxis Identity Human Bearer，并从已验证 Principal 派生 Tenant。Control 会持有自己的 Workload 私钥和 Node Enrollment 校验材料：前者只用于换取精确 Audience/Grant 的短期 Service Principal，后者只验证 Node 注册；两者都不得进入 Node、Runtime、Console 或浏览器。Control 不持有 Console Context HMAC、Model Token、Runtime Conversation 私钥或 Relay HMAC。

Relay 是低信任数据面，只持有 Identity 公钥 Trust Bundle，并验证 `praxis-connection+jwt`。Relay 不持有共享 HMAC、签票私钥、Runtime 密钥、Prompt、代码、Provider Token 或用户 Secret。当前 Control 尚未接入正式 Connection Ticket 签发，因此 Relay 服务可以独立验票启动，但不能宣称端到端可用。

Console 是企业壳：负责登录、权限上下文、签名菜单目录和精确 Audience Fetch Broker。页面与 DTO 归各 Source Owner 微服务，Console 不持有 Control 页面、业务授权事实或 Runtime 全局 Code Event Credential。服务端调用凭据不能进入浏览器、Node 或 Runtime。

Tenant 是 Secret 的绝对边界。Tenant-owned Secret 仅表示同一租户内的组织级 Owner，不表示多个租户共享；部署系统也不得提供平台管理员跨 Tenant 读取、复制或重新授权 Secret Value 的捷径。

## PostgreSQL

Console、Identity、Control、Monitoring、Guard、Model Gateway、Usage、Secret 和 Git Broker 各使用独立 PostgreSQL 数据库和最小权限角色。Compose 从对应服务的 DSN 环境变量注入，Helm 从对应服务的 Secret 读取。

Docker Node 使用独立的数据库和角色。Compose 通过 `PRAXIS_NODE_DATABASE_DSN_FILE` 挂载 Node 私有 DSN。Remote Docker Helm 需要在每台 Node 预置 `/run/praxis-node-postgres/<节点名>/dsn`，每个文件采用 `0600`，每台 Node 只放自己的 DSN。生产连接使用 `verify-full`，连接证书需与 DSN 主机名匹配。Node 的数据库权限不能延伸到其它服务。出口代理运行时使用脱敏缓冲区。

托管 Coding Runtime 在每个用户自己的容器内启动一个 PostgreSQL，只监听私有 Unix Socket，数据库随该用户的存储卷持久化。开发机 CLI 可使用私有 DSN 文件连接开发 PostgreSQL。Relay 保持无数据库。

## 机器门禁

每次修改 Compose 或 Helm 后必须运行：

```bash
./verify-runtime-boundaries.sh
```

门禁同时渲染并检查两种部署目标，至少保证：

- Node 不出现企业平台端点、caller token 或 Runtime 注入凭据；
- Runtime Host Port 只能绑定 Node Loopback；
- Control 不出现 Console HMAC、Node Enrollment、Conversation 或 Relay 密钥；
- Relay 只使用 Identity Issuer 与公钥 Trust Bundle；
- Console 使用 Praxis Control 配置且没有 Runtime 全局应用凭据；
- Usage/Secret 不再声明 Node caller。

其他静态验证：

```bash
./verify-go-repository-layouts.sh
./verify-source-dependencies.sh
./verify-management-write-routes.sh
docker compose --file compose.yaml config --no-interpolate --quiet
helm lint helm/praxis-code
docker buildx bake --file docker-bake.hcl --print
```

`verify-go-repository-layouts.sh` 只覆盖本发布集合中的 Go Source Owner/服务与两个独立 SDK。它要求业务服务只有根目录 `backend/` 下的单一 Go Module 和 `cmd/runtime`，禁止根目录旧 Module、`go.work`、Vendor、`replace`、第二 Module 和未声明命令；`praxis-identity-sdk`、`praxis-sdk` 作为独立发布包保留根 Module。其他同名前缀产品仓库不属于 Praxis Code 发布集合，不能被该脚本误改或误判。

`verify-source-dependencies.sh` 覆盖同一发布集合的 Go 与 Rust 仓库：Go Module 禁止 `replace/go.work/root vendor`；Cargo `path` 只允许解析到当前仓库内部的 Workspace Crate，拒绝跨仓路径、绝对逃逸和 `file:` Git 依赖。Git 依赖必须使用规范 HTTPS URL 和完整 40 位 Commit，并在 `release-git-dependencies.tsv` 登记 Source Owner、替换计划与到期日；Tag、Branch、短 Commit、未登记或过期记录都会阻断发布。源码中的普通资源目录或 Hermit/Cargo 缓存不会因名字含 `vendor` 被误判成依赖 Vendor。

`management-write-route-matrix.psv` 逐项登记 77 条 Human 管理提交/Action 路由的公开 Method/Path、Source Policy、租户范围、执行器和源码锚点。`verify-management-write-routes.sh` 校验清单数量、唯一性与源码归属。Node 和 Relay 在清单中标记为 N/A。

## 本地开发部署

本地开发固定账号为 `admin@example.com`，密码为 `Domainry!123`，并设置 `must_change_password=false`。这些凭据只能用于使用独立 PostgreSQL 数据库和最小权限角色的本机开发环境，不能进入生产 Secret。

Control 不再使用本地 Context Key；它必须连接 Praxis Identity。使用标准库生成一套互不复用的开发密钥、Identity JWKS、最小权限 Workload 注册文件和 Compose 环境文件：

```bash
go run ./tools/generate-development-identity.go -output .local/identity
```

生成器拒绝覆盖既有目录；所有私钥、Guard Admission Signing Key、Node Enrollment Key、Relay 本机监控 Token 和 `monitoring-targets.json` 都是独立 `0600` 文件，目录为 `0700`。Relay Token 是无换行的 48-byte 随机值，只挂载到 Relay；它不是 Tenant Credential，也不能登记进 Monitoring Tenant Target Registry。Target Registry 只含精确 Endpoint、Audience、显式开发网络范围和逐 Target 的 `metrics_enabled` 决策，不含 Token。中央 Monitoring 使用 `praxis-monitoring` Workload Key 只换取 Tenant-bound `monitoring.snapshot/read` 短期 Token；独立的无监听 `praxis-prometheus-scraper` 进程使用另一把 Workload Key，只能为 `metrics_enabled=true` 的 Target 换取精确 `monitoring.metrics/read` 短期 Token 并原子写入内存卷。Prometheus 只读轮换后的 Token 文件，永远不挂载任何 Workload 私钥。Guard 的 `guard-admission-trust-bundle.json` 只含 Ed25519 公钥，供 Node/Runtime 验签；私钥只挂载给 Guard。

`service-workloads.json` 只含公钥和最小授权：Control 的 Runtime Bootstrap/Introspection、Guard Evaluate/Consume/Trust Bundle Read、Gateway 的 Workspace Resolve/Secret Use/Usage Admit/Settle/权限目录、Git Broker 的 Repository Resolve/Secret Use、Secret 的 Workspace/Repository 独立复核、Monitoring 自己的权限目录发布及七个 Source Owner 的 `monitoring.snapshot/read`，以及 Prometheus Scraper 仅对 Control、Console、Identity、Gateway、Secret、Usage 与 Guard 的 `monitoring.metrics/read`。它不包含私钥、静态 Bearer Token 或跨租户授权。

企业角色编辑器的权限目录由 Identity 从 Control、Monitoring 的实际动作注册表读取。Identity 的工作负载公钥需要分别对 `praxis-control` 和 `praxis-monitoring` 获得精确的 `permission_usage/read`，使用与 Control 相同的安装目录租户。Docker Compose 直连内部服务。Helm 的 `monitoring.permissionUsageHTTPSOrigin` 配置内网可达、受 Identity 信任的 Monitoring HTTPS 入口，该入口仅向 Identity 转发 `POST /internal/iam/v1/permission-usages`。公开 Console Edge 不转发此路径。未配置或无法验证的服务权限不会进入角色编辑器。

Control `/metrics` 只聚合全安装 Runtime、命令队列、Node Freshness、Driver、Placement 和 SLO，不发布 Tenant/User/Runtime/Node/Workspace 标识；Console 的 `/metrics` 已与 Tenant Snapshot 分离并聚合为无 Tenant/User 标签的安装级事实；Identity 的 Domainry Source Provider 原生发布进程级 Session、Lockout、Rate、DB Pool、Permission Publication 与 Dependency，Praxis 只补封闭 HTTP Outcome；Gateway `/metrics` 只读取跨 Tenant 求和且不带 Tenant/User/Provider/Model/Route 标识的安装级 SQL 与依赖聚合；Secret `/metrics` 只合并无 Secret/Key/Value/Ciphertext/Token 标识的封闭 Tenant 摘要事件桶；Usage `/metrics` 只合并无 Tenant/User/Request/Provider/Model/Token Evidence 标识的操作事件，并聚合 Invocation Outcome 与已提交 Ledger Entry 数；Guard `/metrics` 只合并 Admission/Fail-closed/模型依赖封闭事件，并聚合不含 Decision、Finding、Review、Tenant 或正文列的 Review Queue 数量与年龄。七者都不含 Tenant/User Label，所以开发 allowlist 只允许这七个 Owner。Control、Console、Gateway、Secret、Usage 与 Guard Snapshot 继续按已验签令牌 Tenant 隔离。Console 只接收固定 `kind + outcome` 浏览器事实，不接收模块名、URL、路由、错误文本或 Token；Gateway Usage/Secret 依赖事实、Secret 操作事实、Usage 操作事实及 Guard Admission/模型依赖事实都按 Tenant 摘要独立分桶，安装级输出只在读取时求和；Guard 的 Tenant Review Queue SQL 带精确 Tenant 条件，安装查询只输出无标识聚合，Prompt、Context、Finding、Decision、Review、模型 Release、Endpoint 和原始错误不进入快照或指标。Usage 的共享数据库连接池容量在租户 Snapshot 与安装级 Metrics 中都保持 `not_configured`，避免把共享活动通过连接数侧信道暴露；该容量必须由平台级 Monitoring 身份在中央基础设施层观测。

Relay、Gateway、Usage 和 Secret 只接受生成的 Identity 公钥 Trust Bundle；Identity 只挂载自己的 Runtime Signing Private Key 和公开 Workload 注册文件。启动命令同时加载版本与生成环境：

```bash
docker compose \
  --env-file versions.env \
  --env-file .local/identity/development.env \
  up -d
```

启动前还必须把 `PRAXIS_RUNTIME_EGRESS_BROKER_IMAGE` 设置为 Node 镜像的不可变
`reference@sha256:...`；Node 不接受标签充当 Egress Broker 身份。本地 Native Model
链路只把显式命名的 `praxis-model-development` Gateway 接入每个 Runtime 的独立内部网络，
并在 Runtime 内固定使用 `http://praxis-model:31940`。该 HTTP 例外不会进入生产 Helm：
生产 Runtime 只接受 HTTPS Gateway，并通过 Node 的目标域名白名单 Egress Broker 连接。

`identity-jwks.json` 只能包含公钥，必须以原子替换方式轮换，不得 group/world 可写。不要再创建或设置以下已删除材料：

- `DOMAINRY_RELAY_SHARED_SECRET`；
- Runtime Conversation Signing/Public Key；
- Runtime Code Event Credential；
- Runtime Notification/Guard 注入文件；
- Secret/Usage Node Token。

Guard 的 Workload Identity 私钥与 Admission Signing Key 是两把独立的 `0600` 密钥：前者只换取最小权限 Service Principal，后者只签发 Runtime Admission Artifact。二者不能复用，也不能进入 Console、Node 或 Runtime；Node/Runtime 只能拿到公开 Trust Bundle。`compose.yaml` 中的 `${NAME:?set NAME}` 是当前剩余变量的事实来源。

这只能验证当前开发服务能启动，不能绕过上面的生产阻塞项，也不能作为 Relay、Egress 或跨服务 Service Identity 已完成的证据。

## Kubernetes

Chart 固定位于 `helm/praxis-code`，服务自有 Repository、Binary、环境变量、镜像和 Kubernetes Resource 统一使用 `praxis-` / `PRAXIS_` 前缀；`github.com/domainry/...` 仅是组织坐标，`domainry-*` 只允许指向正式框架包。部署前至少创建以下 Secret：

```bash
kubectl create secret generic praxis-node-enrollment-key \
  --from-file=key=./praxis-node-enrollment-key
kubectl create secret generic praxis-control-tls \
  --from-file=tls.crt=./praxis-control.crt \
  --from-file=tls.key=./praxis-control.key \
  --from-file=ca.crt=./praxis-control-ca.crt
kubectl create configmap praxis-control-public-ca \
  --from-file=ca.crt=./praxis-control-ca.crt
kubectl create secret generic praxis-identity-control-workload \
  --from-file=private-key=./praxis-identity-control-workload.key
kubectl create secret generic praxis-identity-runtime-jwks \
  --from-file=identity-jwks.json=./identity-jwks.json
kubectl create secret generic praxis-relay-monitoring-token \
  --from-file=token=./relay-monitoring-token
kubectl create secret generic praxis-llm-guard-admission-signing-key \
  --from-file=key=./guard-admission-signing.key
kubectl create secret generic praxis-llm-guard-browser-identity \
  --from-file=credential=./praxis-llm-guard-browser-credential
kubectl create configmap praxis-llm-guard-admission-trust-bundle \
  --from-file=admission-trust-bundle.json=./guard-admission-trust-bundle.json
kubectl create secret generic praxis-monitoring-browser-identity \
  --from-file=credential=./praxis-monitoring-browser-credential
kubectl create secret generic praxis-monitoring-workload-identity \
  --from-file=private-key=./praxis-monitoring-workload.key
kubectl create secret generic praxis-prometheus-scraper-workload-identity \
  --from-file=private-key=./praxis-prometheus-scraper-workload.key
```

使用 Kubernetes Runtime Driver 时，在 `control.runtime.kubernetes.namespace` 也创建名为 `praxis-llm-guard-admission-trust-bundle` 的 ConfigMap，键为 `admission-trust-bundle.json`。Runtime 仅只读挂载该公开验签文件，并在用户自己的 PVC 下保存 PostgreSQL 数据。Guard 签名私钥仍只挂载给 Guard。

Identity 的 `global-browser-credentials` 文件必须分别登记 `praxis-monitoring`、`praxis-llm-gateway` 与 `praxis-llm-guard` 的浏览器凭据；Gateway 与 Guard 的对应值分别只读挂载到独享的 `praxis-llm-gateway-browser-identity`、`praxis-llm-guard-browser-identity` Secret，不能相互复用，也不能与 Console、Usage、Secret 或 Monitoring 复用。`service-workloads.json` 必须分别登记两个最小权限应用：`praxis-monitoring` 公钥只持有 `permission_catalog/read|reconcile` 与每个启用 Target 的精确 `monitoring.snapshot/read`，`praxis-prometheus-scraper` 公钥只持有 `metrics_enabled=true` Target 的精确 `monitoring.metrics/read`。两把私钥不得复用：前者只挂载给 Monitoring，后者只挂载给 Scraper Sidecar，Prometheus 容器只能看到内存卷中的短期 Token 文件。任何私钥都不能写进 ConfigMap、Target Registry、Console Module Catalog 或浏览器。Chart 默认只为 Control、经统一 Edge 的 Console `/console`、Identity、Gateway、Secret、Usage 与 Guard 开启 Metrics；增加其他 Target 时必须先把该 Owner 的 `/metrics` 拆成无 Tenant/User 维度的安装级事实，再同时提供独立 Audience Grant、TLS Endpoint 和 NetworkPolicy，不能用 HTTP、宽泛跨租户凭据或主 Monitoring 私钥凑通。

启用生产 NetworkPolicy 和 Prometheus 时必须配置 `networkPolicy.prometheusHTTPSPeers`，只列出 Identity、各 Metrics Target 或企业 Egress Gateway 的精确 `ipBlock`/Pod Peer；Chart 将它们固定为 TCP 443，并另行只放行集群 DNS。空列表、`0.0.0.0/0` 与 `::/0` 会拒绝渲染，防止 Prometheus 或 Scraper 访问云元数据、任意外网和未授权服务。标准 Kubernetes NetworkPolicy 不识别 FQDN；负载均衡地址会变化时应把流量收敛到固定企业 Egress Gateway，或使用经过审计的 CNI FQDN Policy，不能为省事开放整个 Internet。Compose 只用于本机开发，不能作为云主机上的生产隔离边界。

### 中央告警投递

租户侧告警读取、监控流水线状态和 Grafana 下钻分别由 `monitoring.tenantRegistries.alertmanager`、`prometheus`、`grafana` 启用。`monitoring.tenantRegistries.existingSecret` 指向同命名空间的租户配置 Secret，启用项对应 `alertmanager.json`、`prometheus.json`、`grafana.json` 键。容器启动时复制启用项到内存卷并设为 `0600`。Alertmanager 和 Prometheus 的租户配置必须指向校验租户及用途的 HTTPS 网关。中央 Prometheus 的告警投递凭证和这里的租户读取凭证独立配置。

Helm 可以接入安装环境已有的 Alertmanager。填入 `monitoring.prometheus.alertmanager.endpoint`，使用仅含 DNS 主机名的 HTTPS 源，端口为 443。`existingSecret` 引用同命名空间的 Secret，`tokenKey` 默认为 `token`。使用私有 CA 时，将证书以 `ca.crt` 键放进 ConfigMap，并填写 `caConfigMap`。生产 NetworkPolicy 需要在 `prometheusHTTPSPeers` 中包含接入地址对应的精确 Peer。

为 Prometheus 配置专用 Bearer 凭证，入口只授予 `POST /api/v2/alerts` 和 `GET /metrics`。凭证由 Prometheus 容器只读挂载。值班凭据和接收路由由中央 Alertmanager 保管。启用 `send_resolved` 后，使用同一个告警实例核对值班渠道的触发和恢复回执。租户管理页继续通过各租户的 Monitoring Gateway 查询告警。留空时 Helm 和本机 Compose 只评估规则，值班渠道没有通知投递。

Control 证书必须包含 `praxis-control`（以及实际使用的完整 Service DNS）SAN。生产 Control 只监听 TLS 1.3：Node 和 Edge 只信任 `praxis-control-tls` 中显式挂载的 CA，不允许跳过证书验证；Node 不得使用 `--development`。本地 Compose 明文 HTTP 只由显式开发模式开放。快照对象写入 Control PVC 的 `/var/lib/praxis-control/artifacts`，Node 不挂载该目录，也不接收对象存储或云厂商凭据。

资源委托的工作区归属检查通过 `https://praxis-control:31900`。Identity 只挂载 Control 的公开 CA 和自己调用 Control 用的专用 Workload 私钥。部署时按 `identity.controlWorkload.keyID` 注册 `praxis-identity` 的公钥并授权 `praxis-control / resource_delegation_workspace:verify`。Control 自己的工作负载需要 `praxis-identity / resource_delegation:introspect`，向 Identity 实时验证已签发的委托票据。两个授权均在对应租户的 `identity.serviceWorkloads` 配置中声明。更新 CA 或工作负载凭据后滚动重启使用这些文件的服务。

Chart 不再接受 Control Context HMAC、Runtime Conversation Key、Relay Shared Secret、Runtime Code Event Credential、Secret Node Token 或 Usage Node Token。`control.identityEndpoint`、`control.identityIssuer` 和 `control.managementOrigins` 是显式配置；其他 Source Owner Secret 仍是当前开发合同的一部分，后续由 Service Identity 改造删除。

生产 Console 的账号密码、JWT、Identity 数据加密、Operations、Audit 和 Integration 密钥必须彼此独立，并通过现有 Kubernetes Secret 文件挂载。Knowledge 原件使用 S3 时优先使用 Pod/Workload Identity；只有基础设施不支持工作负载身份时才挂载专用静态凭据，而且该身份只能访问精确 Bucket/Prefix。

Node DaemonSet 因控制宿主 Docker Socket 以 root 运行。该能力等同宿主机高权限，只能调度到专用、加固的企业 Node；普通业务 Pod、Runtime 和租户代码不能取得该 ServiceAccount、Socket 或宿主路径。Chart 通过 `node.hostNodeSelectorKey/Value` 与 `node.hostTolerationKey/Value` 强制 Node 和独立宿主防火墙只落到同一专用、带 `NoSchedule` 污点的 Docker Runtime Host 节点池，默认值为 `praxis.io/docker-runtime-host=dedicated`。部署前必须为目标节点设置同名 Label 与 Taint，不能删除选择器让高权限组件回到通用节点池。Node 的 NetworkPolicy、Runtime 专属 Internal Bridge、宿主 nftables 和 Egress Broker 是四层独立边界，不能互相替代。

Runtime 发布端口强制绑定宿主 Loopback。Kubernetes Control 目前通过 Host IP 访问 Runtime 的路径与 Loopback 绑定不兼容，因此 Chart 还不是完整 Runtime 闭环；不得为了“先跑通”改回 `0.0.0.0`，应由后续受信 Ingress Broker/Node Proxy 解决。

## Workspace 存储

Workspace 磁盘配额只能由支持硬配额的 Docker Volume Driver 承担。未配置 Driver 时，Node 只接受 `workspaceDiskBytes=0` 的本地开发 Workspace，不得把容器 writable layer 或软监控冒充硬配额。

Compose：

```bash
export PRAXIS_RUNTIME_VOLUME_DRIVER='your-enterprise-volume-driver'
export PRAXIS_RUNTIME_VOLUME_QUOTA_OPTION='size={bytes}'
export PRAXIS_RUNTIME_VOLUME_OPTIONS='["backend=runtime-owner-storage"]'
```

Helm 使用 `node.runtimeVolume.driver`、`quotaOption` 和 `options`。Control 只向报告硬配额能力的 Node 调度持久化 Runtime。Node 会核对 Volume Driver、Runtime Owner、Quota Bytes、配额模式以及 Docker 保存的全部驱动参数。已有卷不匹配时拒绝启动，复检发现漂移时停止该 Runtime。

## 构建、升级和离线包

十二个 Praxis 自研镜像必须由同一次 Bake 产生；Prometheus 是独立的第三方基础设施镜像，不参与 Bake，但必须以 `repository@sha256:...` 固定，并与同一发布集一起生成 SBOM、执行漏洞 Gate、写入 Release Manifest 和离线包：

```bash
docker buildx bake --file docker-bake.hcl --set '*.platform=linux/amd64,linux/arm64'
```

正式发布先执行 `verify-source-dependencies.sh`、`verify-release-boundaries.sh` 与 `verify-release-vulnerabilities.sh`：五个 Rust Lockfile 必须通过 Cargo Deny，全部 Go Module 必须通过 `govulncheck -scan=module`，全部 npm Lockfile 必须通过官方 Registry 的 Info 级起零容忍 Audit；任一扫描器缺失或任一扫描失败都不会开始镜像构建。随后把同一版本的十二个 Praxis 镜像加载到本机，先生成临时 CycloneDX SBOM 并要求 Grype 的漏洞匹配数严格为零，全部通过后才推送。推送完成后重新解析 Registry Digest，只从 `repository@sha256:...` 不可变引用拉取十三个制品（含固定 Digest 的 Prometheus），再次生成最终 SBOM 并执行零匹配 Gate；Unknown 严重度也不能绕过。发布脚本只推送十二个 Praxis 镜像，不重推第三方 Prometheus。发布机必须预装 `cargo-deny`、`govulncheck`、`npm`、`syft`、`grype`、`jq` 与 `shasum`：

```bash
PRAXIS_REGISTRY=registry.example.com/domainry ./release-images.sh
```

`dist/release-manifest-<version>.json` 与其中十三份 `*.cdx.json` 是升级和离线导出的完整发布输入。每份 SBOM 同时绑定唯一文件名、SHA-256 与对应的精确 Image Digest；Manifest 只有在全部绑定、固定 Runtime 参数和 CycloneDX 结构通过后才原子发布。升级会先验证完整发布集，再从 Manifest 单一生成环境变量并拉取固定镜像。离线导入还会逐字节核对包内 `versions.env`，并在 `docker load` 后确认十三个 Digest 引用均真实存在，防止离线镜像归档与 Manifest 分叉。Compose 更新失败时恢复上一份环境文件，Helm 使用 `--atomic --wait`：

```bash
./upgrade.sh dist/release-manifest-0.1.0.json compose
./rollback.sh compose

./upgrade.sh dist/release-manifest-0.1.0.json helm praxis-code
./rollback.sh helm praxis-code

./offline/export.sh dist/release-manifest-0.1.0.json praxis-code-0.1.0-offline.tar
./offline/import.sh praxis-code-0.1.0-offline.tar ./imported-release
```

仓库内 `versions.env` 只是开发占位，不满足不可变发布要求；没有真实 Digest、协议兼容验证和全部生产 Gate 时不得生成“已发布”结论。
