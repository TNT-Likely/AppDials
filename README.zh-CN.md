<p align="center">
  <img src="docs/images/appdials.png" width="68" height="68" alt="">
</p>
<h1 align="center">AppDials</h1>
<p align="center"><strong>自托管的应用数据看板，支持 App Store、Google Play 和 GitHub</strong></p>
<p align="center">
  <a href="README.md">English</a> · 简体中文 · <a href="#快速开始">快速开始</a> · <a href="LICENSE">AGPL-3.0-only</a>
</p>

新版本上线后，下载量、转化率和崩溃次数有什么变化？AppDials 把应用商店报表和 GitHub 数据汇集到自己的服务器上，接入平台账号即可使用，应用里无需集成 SDK。

[![AppDials 中文总览，展示下载趋势、获客来源、版本复盘和各渠道下载量](docs/images/overview-zh.png)](docs/images/overview-zh.png)

*演示应用 Orbit Notes 为虚构应用，图中使用 220 天合成数据。* [观看操作动图](docs/images/demo.gif)

## 快速开始

安装 Git 和 Docker Compose 后，在终端运行以下命令。

```sh
git clone https://github.com/TNT-Likely/AppDials.git
cd AppDials
docker compose up -d --build
docker compose logs appdials
```

打开 [localhost:8080](http://localhost:8080)，点击登录页的「中文」。首次启动时系统会生成管理员密码，可以从日志或 `data/.initial_admin_password` 获取。登录后在「管理 → 系统」修改密码。

**可以先用一个公开 GitHub 仓库体验。**

1. 打开「管理 → 连接」，添加 GitHub 连接并填写名称。公开仓库可以留空 Token。
2. 在「应用」里填写标识和显示名称，新建应用。点击「添加目标」，选中刚才的连接，填入 `TNT-Likely/AppDials` 或其他 `owner/repo`。
3. 在「采集器」里找到仓库快照，点击「立即运行」。在「执行记录」中确认成功后，返回看板并点击「GitHub」。

如果 GitHub 提示匿名请求已达上限，可以等额度重置，或在连接里添加 Token 后重新运行采集器。

## 接入自己的应用

先为各个平台创建连接。打开「管理 → 应用」，把同一款应用的各平台标识添加为目标。系统会自动创建采集任务，可以在「采集器」里调整时间。

| 平台 | 账号配置 | 目标 | 可查看的指标 |
| --- | --- | --- | --- |
| App Store Connect | Issuer ID、Key ID、`.p8` 私钥、Vendor Number | 数字 Apple App ID | 首次下载、更新、展示、会话、留存、内购、评论 |
| Google Play | 服务账号 JSON、Play Console 批量报告存储桶 | Android 包名 | 安装、活跃设备、获客、崩溃、ANR、评分 |
| GitHub | 公开仓库可选填 Token | `owner/repo` | Star、Fork、未关闭的 Issue、Release 附件下载 |

「数据总览」支持最近 7、30、90 天与上一周期对比。点指标卡切换趋势，点柱子查看逐日明细。每项指标按自身最新的数据日期计算，「数据健康」会标出更新延迟的报告。

## 版本复盘与报告

[![发版前后七天的下载量、转化率和更新次数对比](docs/images/release-review.png)](docs/images/release-review.png)

「版本复盘」比较起始日前 7 天和从起始日算起的 7 天。iOS 以版本记录创建日为起点，Google Play 以首次观测到该版本活跃设备的日期为起点。实际放量日期可能有偏差，页面会显示数据覆盖天数和相邻版本重叠提示。

「周报月报」可生成单个应用、单个周期的签名分享链接。拿到链接的人可以免登录查看该期汇总。也可以通过 Telegram、Bark、飞书、钉钉、企业微信或 Webhook 定时接收报告。

## 部署配置

Compose 默认从源码构建，监听 `127.0.0.1:8080`。可将 [`.env.example`](.env.example) 复制为 `.env`，按需修改下列配置后执行 `docker compose up -d`。

| 配置项 | 默认值 | 用途 |
| --- | --- | --- |
| `APPDIALS_BIND` | `127.0.0.1` | 监听地址，局域网访问时设为服务器的内网 IP |
| `APPDIALS_PORT` | `8080` | 宿主机端口 |
| `TZ` | `Asia/Shanghai` | 定时采集和推送的时区 |
| `APPDIALS_REPORT_LANG` | `en` | 定时报告和告警语言，设为 `zh` 使用简体中文 |

界面默认使用英文，可在登录页或导航菜单切换语言。浏览器会记住选择。

### 数据与备份

Compose 将宿主机的 `./data` 挂载到容器的 `/app/data`，其中包含 SQLite 数据库、原始报表和自动生成的主密钥。平台凭据加密保存，迁移时需要带上主密钥。

在「管理 → 系统」导出备份，或用下面的命令生成并校验快照。

```sh
docker compose exec appdials python cli.py export --out /app/data/backup.tar.gz
docker compose exec appdials python cli.py verify-archive /app/data/backup.tar.gz
```

常规导出默认排除主密钥，请单独备份 `data/.master_key`。若已设置 `APPDIALS_SECRET_KEY`，请单独保存该值。系统也支持定时将备份写入挂载目录或已配置的 rclone 远端，并回读校验。

## 本地开发

准备 Python 3.12、OpenSSL、Node.js 20+ 和 pnpm 9，在项目根目录执行以下命令。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
pnpm --dir web install --frozen-lockfile
make dev-api
```

另开一个终端执行 `make dev-web`，打开 [localhost:5273](http://localhost:5273)。Vite 会把 API 请求转发到 8080 端口。运行 `make test` 执行后端测试，运行 `pnpm --dir web build` 检查前端类型并构建。

## 许可

AppDials 使用 [GNU Affero General Public License v3.0 only](LICENSE)。随项目分发的 DM Sans 字体使用 [SIL Open Font License 1.1](web/public/fonts/dm-sans.txt)。
