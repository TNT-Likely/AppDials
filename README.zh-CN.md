<p align="center">
  <img src="docs/images/appdials.png" width="68" height="68" alt="">
</p>
<h1 align="center">AppDials</h1>
<p align="center"><strong>自托管的应用数据看板，支持 App Store、Google Play 和 GitHub</strong></p>
<p align="center">
  <a href="README.md">English</a> · 简体中文 · <a href="https://tnt-likely.github.io/AppDials/">官网</a> · <a href="https://tnt-likely.github.io/AppDials/#/demo/overview">在线演示</a> · <a href="https://tnt-likely.github.io/AppDials/#/guide">使用指南</a> · <a href="#快速开始">快速开始</a> · <a href="docs/roadmap.zh-CN.md">路线图</a> · <a href="LICENSE">AGPL-3.0-only</a>
</p>

新版本上线后，下载量、转化率和崩溃次数有什么变化？AppDials 把应用商店报表和 GitHub 数据汇集到自己的服务器上，接入平台账号即可使用，应用里无需集成 SDK。

**[免费生成年度应用成绩单](https://tnt-likely.github.io/AppDials/#/demo/import)**。可以用自己的商店报表，也可以先试样例。无需注册或部署，文件仅在本机浏览器中处理。

[![AppDials 中文总览，展示下载趋势、获客来源、版本复盘和各渠道下载量](docs/images/overview-zh.png)](docs/images/overview-zh.png)

*演示应用 Orbit Notes 为虚构应用，图中使用 220 天合成数据。* [观看操作动图](docs/images/demo.gif)

## 为什么选择 AppDials？

| | AppDials | 仅看官方后台 | 第三方 SDK / 商业 SaaS |
| --- | --- | --- | --- |
| **应用内 SDK 与隐私审核** | 无需集成（直接读取官方商店报表与 GitHub） | 无需集成 | 需要集成 SDK 并补充隐私申报 |
| **历史数据留存** | 不限时长，本地 SQLite 与原始报表保存在自己的磁盘 | Apple 会在 365 天后删除销售日报 | 视付费档位而定，托管在外部服务器 |
| **发版归因与数据口径** | 并排对照发版后 1/3/7/14 天，明确标出数据覆盖与版本重叠 | 需在各商店后台间手动切换比对 | 常在统计窗口未齐时直接对比 |
| **成本与部署前试用** | 免费自托管 Docker（AGPL-3.0），支持浏览器离线生成成绩单 | 免费，但分散在各平台后台 | 按月订阅或按收入分成 |

## 先用自己的报表试试

打开[在线演示](https://tnt-likely.github.io/AppDials/#/demo/overview)，可以免登录切换四款示例应用，查看每次发版前后的趋势。「获客洞察」会标出下载或安装变化最大的一天。遇到迟报或缺失日期时，点进「数据健康」核对两个周期的覆盖情况。

1. 打开[本地导入](https://tnt-likely.github.io/AppDials/#/demo/import)，拖入 Apple 销售日报（TSV、TXT 或 gzip）或 Google Play 安装概览（CSV），每批解压后最多 16 MB。
2. 选好应用，点击**生成成绩单**。预览只统计本次文件。要合并历史数据，先核对重叠日期，保存当前应用，再从已保存的报表生成。
3. 检查统计日期和覆盖天数，按需隐藏应用名称或具体数值，下载 PNG 并复制配套文案。导出图片无需保存报表。

文件在浏览器中解析。保存后，当前浏览器会保留应用名称、标识和每日汇总。演示站和自托管看板分别保存这些数据，清除网站数据会删除对应的本地记录。请保留原件。需要自动采集时，按[使用指南](https://tnt-likely.github.io/AppDials/#/guide)部署并连接账号。

## 快速开始

### Docker Compose

把下面的内容保存为 `compose.yml`，在同一目录运行 `docker compose up -d`。镜像支持 Linux amd64 和 arm64。

```yaml
services:
  appdials:
    image: ghcr.io/tnt-likely/appdials:0.13.0
    ports:
      - "${APPDIALS_BIND:-127.0.0.1}:${APPDIALS_PORT:-8080}:8080"
    environment:
      TZ: ${TZ:-Asia/Shanghai}
      APPDIALS_REPORT_LANG: ${APPDIALS_REPORT_LANG:-en}
      APPDIALS_ADMIN_PASSWORD: ${APPDIALS_ADMIN_PASSWORD:-}
      APPDIALS_SECRET_KEY: ${APPDIALS_SECRET_KEY:-}
    volumes:
      - ./data:/app/data
    restart: unless-stopped
```

```sh
docker compose up -d
docker compose logs appdials
```

同一个镜像也发布在 Docker Hub：`sunxiao0721/appdials:0.13.0`。服务器访问 Docker Hub 更方便时，把 `image` 一行换成它即可。每个[版本](https://github.com/TNT-Likely/AppDials/releases/latest)的发布页也会附带固定版本的 `compose.yml`。

不用 Compose 时：

```sh
docker run -d --name appdials -p 127.0.0.1:8080:8080 -e TZ=Asia/Shanghai -v appdials-data:/app/data --restart unless-stopped ghcr.io/tnt-likely/appdials:0.13.0
```

### 一键部署

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/TNT-Likely/AppDials)

按钮读取仓库里的 [`render.yaml`](render.yaml)：使用已发布的镜像，挂载 1 GB 数据盘到 `/app/data`，并配置健康检查。AppDials 需要常驻运行并保留数据盘，因此 Render 需要付费实例。免费实例会在无人访问时休眠，也无法保存数据库。

打开 [localhost:8080](http://localhost:8080)，点击「中文」，再点击「体验演示」即可离线查看合成数据。要接入自己的数据，从首次启动日志或 `data/.initial_admin_password` 获取管理员密码，登录后在「管理 → 系统」修改密码。

接入向导支持直接粘贴 App Store 或 Google Play 详情页链接，也可输入数字 Apple ID 或 Android 包名。要从公开项目开始，粘贴 GitHub 仓库地址，例如 `https://github.com/TNT-Likely/AppDials`。公开仓库支持匿名请求。

如果 GitHub 提示匿名请求已达上限，可以等额度重置，或在连接里添加 Token 后重新运行采集器。

## 接入自己的应用

先为各个平台创建连接。打开「管理 → 应用」，把同一款应用的各平台标识添加为目标。系统会自动创建采集任务，可以在「采集器」里调整时间。

| 平台 | 账号配置 | 目标 | 可查看的指标 |
| --- | --- | --- | --- |
| App Store Connect | Issuer ID、Key ID、`.p8` 私钥、Vendor Number | 数字 Apple App ID | 下载、更新、实测 WAU/MAU 与留存曲线、匿名订户续费 Cohort 与优惠码、月度预估与结算抽成对账、ASO 关键词/榜单追踪、商店实验（CPP/PPO/App 内活动）、按需诊断堆栈、分阶段放量与评论直回 |
| Google Play | 服务账号 JSON、Play Console 批量报告存储桶 | Android 包名 | 安装、活跃设备、分国家商店转化率、7 日买家与原币种收入/对账、Android Vitals 降权红线与异动、灰度放量控制、评分与评论直回 |
| GitHub | 公开仓库可选填 Token | `owner/repo` | Star、Fork、社区脉搏、Release 安装包按系统拆解（macOS/Win/Linux/APK）、永久流量归档（突破 14 天限制）及评论一键转 Issue |

「数据总览」支持最近 7、30、90 天与上一周期对比。点指标卡切换趋势，点柱子查看逐日明细。每项指标按自身最新的数据日期计算，「数据健康」会标出更新延迟的报告。

## 收入与获客分析

[![App Store 近 30 天销售额、开发者收益及各商品的购买和退款明细](docs/images/revenue-zh.png)](docs/images/revenue-zh.png)

「App Store → 收入分析」展示 Apple 购买报表中的销售额与开发者收益，金额为美元估算值。可选择近 7、30、90 天或自定义区间。展开商品可查看每天的净购买笔数、全额退款、部分退款和其他负调整。两个周期的报表都齐全后显示环比变化。

在「App Store → 获客」里，可以分别查看首次下载、重新下载和更新，按地区或来源追查变化。旧版用户可以在「数据健康」中离线重算已保存的 Apple Analytics 原件，补齐商品与获客明细。

## 版本复盘

[![iOS 放量时间轴及带数据覆盖标记的七天对照](docs/images/release-review.png)](docs/images/release-review.png)

「版本复盘」可比较发版前后 1、3、7 或 14 天。确认放量日期，标注同期推广或商店改动，并查看每项变化对应的逐日数据。页面会标明平台估计日期、版本重叠和数据缺口。在「放量日期与提醒」中可订阅各观察点。

## 分享成绩单和公开主页

[![使用样例商店报表生成的 Orbit Notes 年度回顾](docs/images/recap-zh.png)](https://tnt-likely.github.io/AppDials/#/demo/import)

[本地成绩单](https://tnt-likely.github.io/AppDials/#/demo/import)支持年度、月度和里程碑。图片标注实际报表起止日期，缺报处留空，活跃设备取最近一次上报的数量。可选择中英文和四种图片比例。

[看板成绩单](https://tnt-likely.github.io/AppDials/#/demo/recap)还可以回顾某次发版、开源项目或名下全部应用。若要展示 iOS 收益，请在自托管实例接入 App Store Connect，再在生成时勾选收益。

希望读者持续关注应用进展时，可以先[预览公开主页](https://tnt-likely.github.io/AppDials/#/demo/profile)。在自托管实例里勾选要公开的指标和近期版本，检查访客视图后发布。持有链接的人可以看到所选数据及后续更新。复制动态徽章的 Markdown 即可放进项目 README，服务器需能被外网访问。撤销发布会停用主页和徽章，第三方缓存可能暂时保留旧图。

## 分享周报和月报

在「周报月报 → 分享报告」里勾选要展示的内容，预览收件人实际看到的报告。收入、评分和引荐来源默认隐藏。每个链接对应一款应用、一个周期的只读快照，支持中英文切换。持有链接的人可以免登录查看，直到链接过期或你在「有效链接」中撤销它。

手动创建的链接可选 1、7、30 或 90 天。订阅推送中的周报链接有效期为 7 天，月报为 30 天。升级至 0.8.0 后，旧链接默认保留 30 天的精简汇总访问权限，可在「有效链接」中调整期限或立即停用全部旧链接。

## 全部应用与每日简报

[![四款样例应用的今日简报、商店指标与 GitHub 数据](docs/images/all-apps-zh.png)](docs/images/all-apps-zh.png)

同时管理多款应用时，「全部应用」是首页。顶部的摘要列出各应用需要处理的事：采集失败、崩溃异常、新增低分评论、数据延迟和明显变化。每一行都能点到对应依据，例如发版后收到的评论，或者迟到的数据线。只接入一款应用时，仍直接进入它的总览。

表格默认显示各应用最近一周的数据。按下载或安装排序时，系统选择同一平台上所有参排应用都有完整数据的一周。评分和 Star 使用最近一次采集的数值。未参与排名的应用会单列原因。

从导航或低分提醒进入「收件箱」，可以跨应用搜索 App Store 和 Google Play 评论，按版本、星级、语言、回复状态或标签筛选。可记录修复版本、留到明天处理或标记已处理。操作保存在本地，商店回复状态随评论单独同步。

「每日简报」每天把这份摘要推送一次到 Telegram、Bark、飞书、钉钉、企业微信或 Webhook，并附上页面链接。之后几天仍然存在的事项会标注已经持续的天数。发送时间、渠道，以及没有事项时是否保持安静，都在「管理 → 订阅推送」里设置。

## 历史补采与数据导出

「数据健康 → 数据目录」集中展示 App Store、Google Play、GitHub 的最近采集时间、报表截止日和权限状态，可以刷新单项数据、查询明细并导入或导出汇总。Webhook、RTDN 和交易查询的设置见 [三渠道数据目录使用说明](docs/platform-data.zh-CN.md)。

在「数据健康 → 历史补采」按月检查 Apple 账号的销售日报，一次可选最多 31 个缺报日期。系统优先恢复本地原件，再向 Apple 请求仍可下载的缺报。销售日报按账号提供，补采会同步更新同一连接下受影响的应用。可在「管理 → 执行记录」查看结果。

在「数据健康 → 导出数据」中选择应用和日期范围，下载 CSV 或 JSON 格式的每日指标、App Store 商品明细。缺失值在 CSV 中留空，在 JSON 中为 `null`。迁移整个实例时请使用完整备份。

## 部署配置

Compose 默认监听 `127.0.0.1:8080`。如果要从源码构建，克隆仓库后在项目目录运行 `docker compose up -d --build`。两种安装方式都可以将 [`.env.example`](.env.example) 复制为 `.env`，按需修改后运行 `docker compose up -d`。在按仓库或镜像部署的平台上，请把一个持久化数据卷挂载到 `/app/data`，端口设为 8080，并只运行一个实例。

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

升级前保留已验证的备份和当前版本的 Compose 文件或镜像标签。使用新版 Compose 文件执行 `docker compose pull` 和 `docker compose up -d`。如果需要回退数据库迁移，用原主密钥恢复升级前的备份，再为旧版本挂载恢复后的数据卷。

### 从已下载的报表重算 Apple Analytics

升级后可用 `data/` 中的原始报表重算指定应用的 Apple Analytics 指标。执行完成后可以在「执行记录」查看结果。

```sh
docker compose exec appdials python cli.py replay-apple --app your-app-key
```

## 本地开发

准备 Python 3.12、OpenSSL、Node.js 20+ 和 pnpm 9，在项目根目录执行以下命令。

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
pnpm --dir web install --frozen-lockfile
make dev-api
```

另开一个终端执行 `make dev-web`，打开 [localhost:5273](http://localhost:5273)。Vite 会把 API 请求转发到 8080 端口。运行 `make test` 执行后端测试，运行 `pnpm --dir web build` 检查前端类型并构建。

想看多款应用时的界面，可以生成虚构的样例数据，并在另一个端口启动。登录密码为 `sample-only`。样例不会访问任何平台。

```sh
.venv/bin/python scripts/seed_sample.py --data-dir .cache/sample --serve 8091
```

## 许可

AppDials 使用 [GNU Affero General Public License v3.0 only](LICENSE)。随项目分发的 DM Sans 字体使用 [SIL Open Font License 1.1](web/public/fonts/dm-sans.txt)。
