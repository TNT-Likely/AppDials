<p align="center">
  <img src="docs/images/appdials.png" width="68" height="68" alt="">
</p>
<h1 align="center">AppDials</h1>
<p align="center"><strong>Self-hosted app analytics for the App Store, Google Play and GitHub</strong></p>
<p align="center">
  English · <a href="README.zh-CN.md">简体中文</a> · <a href="https://tnt-likely.github.io/AppDials/">Website</a> · <a href="https://tnt-likely.github.io/AppDials/#/demo/overview">Live demo</a> · <a href="https://tnt-likely.github.io/AppDials/#/guide">Guide</a> · <a href="#quick-start">Quick start</a> · <a href="docs/roadmap.md">Roadmap</a> · <a href="LICENSE">AGPL-3.0-only</a>
</p>

Did the last release change downloads, conversion or crash counts? AppDials brings store reports and GitHub activity into one dashboard. It runs on your own server and reads the accounts you connect. You can get started without adding an SDK to your app.

**[Create a free yearly recap](https://tnt-likely.github.io/AppDials/#/demo/import)** from your store reports or try a sample. No account or server needed. Your files stay in your browser.

[![AppDials showing download trends, daily comparisons, acquisition sources and dark mode](docs/images/demo.gif)](docs/images/overview.png)

*Orbit Notes is a fictional app. The demo uses 220 days of synthetic data.* [Full-resolution dashboard](docs/images/overview.png)

## Why AppDials?

| | AppDials | Store consoles only | Third-party SDK / SaaS |
| --- | --- | --- | --- |
| **In-app SDK & privacy review** | None (reads official store reports and GitHub) | None | Requires SDK integration and privacy disclosures |
| **History retention** | Unlimited local SQLite and raw files on your disk | Apple deletes daily sales reports after 365 days | Varies by paid plan; hosted externally |
| **Release attribution & data honesty** | Side-by-side 1/3/7/14-day rollout reviews with explicit coverage and overlap flags | Manual tab switching across stores | Often compares incomplete windows silently |
| **Cost & try-before-hosting** | Free self-hosted Docker (AGPL-3.0) and browser-only offline recap generator | Free, split across portals | Monthly subscription or revenue share |

## Try it with your own data

[Explore four sample apps](https://tnt-likely.github.io/AppDials/#/demo/overview) without signing in. Open a release to compare trends before and after rollout. **Acquisition insights** highlights the day with the biggest change in downloads or installs. For late or incomplete reports, follow the link to **Data health** to check coverage.

1. [Open the local importer](https://tnt-likely.github.io/AppDials/#/demo/import). Drop in Apple daily sales reports (TSV, TXT or gzip) or Google Play installs overview files (CSV), up to 16 MB per batch after decompression.
2. Choose an app and select **Create recap**. The preview uses just the selected files. To include earlier imports, check overlapping dates, save the app, then use its saved report.
3. Review the dates and coverage, hide the app name or exact figures if you like, then download a PNG and copy the caption. You can export without saving.

Files stay on your device. Saving keeps the app name, identifier and daily totals in this browser profile. The demo and your own dashboard store results separately. Keep the originals, since clearing site data removes local results. For scheduled collection, follow the [setup guide](https://tnt-likely.github.io/AppDials/#/guide) to deploy AppDials and connect an account.

## Quick start

### Docker Compose

Save this as `compose.yml` and run `docker compose up -d` in the same folder. The image supports Linux amd64 and arm64.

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

The same image is on Docker Hub as `sunxiao0721/appdials:0.13.0`. Use it in the `image` line when Docker Hub is easier to reach from your server. Each [release](https://github.com/TNT-Likely/AppDials/releases/latest) also attaches a `compose.yml` with that version pinned.

Without Compose:

```sh
docker run -d --name appdials -p 127.0.0.1:8080:8080 -e TZ=Asia/Shanghai -v appdials-data:/app/data --restart unless-stopped ghcr.io/tnt-likely/appdials:0.13.0
```

### Deploy with one click

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/TNT-Likely/AppDials)

The button reads [`render.yaml`](render.yaml): the published image, a 1 GB disk mounted at `/app/data` and a health check. AppDials has to stay awake and keep its disk, so Render needs a paid instance. The free tier sleeps between requests and cannot store the database.

Open [localhost:8080](http://localhost:8080) and choose **Try demo** to explore synthetic data offline. To connect your own data, sign in with the generated password from the first startup logs or `data/.initial_admin_password`, then change it in **Settings → System**.

The setup wizard accepts App Store and Google Play listing links, numeric Apple IDs and Android package names. To start with a public project, paste a GitHub repository URL such as `https://github.com/TNT-Likely/AppDials`. Public repositories can use anonymous requests.

If GitHub reports a rate limit, wait for the quota to reset or add a token to the connection and run the collector again.

## Connect your apps

One app can link to multiple platforms. Create a connection for each platform, then add the corresponding targets under **Settings → Apps**. The collectors run on a schedule you can edit.

| Source | Connection | Target | What you can track |
| --- | --- | --- | --- |
| App Store Connect | Issuer ID, key ID, private key (`.p8`), vendor number | Numeric Apple app ID | Downloads, updates, live WAU/MAU & cohort retention, subscriber renewal cohorts & offer codes, monthly fee reconciliation, ASO keyword/chart rankings, CPP/PPO/In-App Events, on-demand diagnostic stack logs, phased releases and review replies |
| Google Play | Service account JSON and the Play Console bulk reports bucket | Android package name | Installs, active devices, per-country conversion, 7d buyers & multi-currency revenue/reconciliation, Android Vitals bad-behavior thresholds & anomalies, staged rollout controls, ratings and review replies |
| GitHub | Optional token for public repositories | `owner/repo` | Stars, forks, issues/community pulse, release asset downloads split by OS (macOS/Windows/Linux/APK), permanent traffic archive (>14d) and issue creation from reviews |

The **Overview** compares the last 7, 30 or 90 days with the preceding period. Pick a metric, then select a bar to inspect the underlying days. Each feed has its own latest date. **Data health** shows which reports are late.

## Track revenue and acquisition

[![App Store sales and developer proceeds over 30 days, with purchases and refunds by product](docs/images/revenue.png)](docs/images/revenue.png)

**App Store → Revenue** shows estimated sales and developer proceeds in USD from App Store Purchases. Choose 7, 30 or 90 days or set a custom range. Expand a product to see its daily net purchases, full refunds, partial refunds and other negative adjustments. Period changes appear when both windows have complete coverage.

Use **App Store → Acquisition** to see which territories or sources drove a change. Switch between first-time downloads, redownloads and updates. Older installations can recover product and source details by replaying saved Apple Analytics reports in **Data health**.

## Review a release

[![AppDials displaying an iOS rollout timeline and seven-day comparison with partial report coverage](docs/images/release-review.png)](docs/images/release-review.png)

**Releases** compares 1, 3, 7, or 14 days at the same stage of a rollout. Confirm the start date, mark a campaign or store change on the timeline, and inspect the daily reports behind each metric. AppDials labels platform date estimates, overlapping releases, and missing data. Set optional checkpoint reminders under **Rollout date and reminders**.

## Share a recap or publish a profile

[![Year in review for Orbit Notes using sample store reports](docs/images/recap.png)](https://tnt-likely.github.io/AppDials/#/demo/import)

[Local recaps](https://tnt-likely.github.io/AppDials/#/demo/import) cover a year, month or milestone. Missing reports leave gaps. The card shows the actual dates, and active devices use the latest reported count. Choose English or Simplified Chinese and one of four image sizes.

The [dashboard templates](https://tnt-likely.github.io/AppDials/#/demo/recap) also cover releases, open-source projects and your portfolio. To share iOS proceeds, connect App Store Connect on your own instance and opt in when creating the card.

For ongoing updates, [preview a public profile](https://tnt-likely.github.io/AppDials/#/demo/profile). On your own instance, choose the metrics and recent releases you want to show, check the visitor view and publish. Anyone with the link can see the selected data and future updates. Copy live badge Markdown into your README using a publicly reachable server. Unpublishing disables the page and badges, though external sites may cache older images.

## Share a weekly or monthly report

In **Reports → Share report**, choose the sections and preview exactly what a reader will see. Revenue, ratings and referrals are hidden by default. Each link opens a read-only snapshot of one app and period, in English or Simplified Chinese. Anyone with the link can view it until it expires or you revoke it under **Active links**.

Choose 1, 7, 30 or 90 days for a new link. Scheduled weekly links last 7 days and monthly links last 30 days. After upgrading to 0.8.0, older links have a 30-day grace period with reduced detail. You can change the window or disable all older links under **Active links**.

## All apps and the daily brief

[![Today's brief and the latest store and GitHub metrics for four sample apps](docs/images/all-apps.png)](docs/images/all-apps.png)

**All apps** is the home screen when you track more than one app. Its digest lists what needs attention across every app: failing collectors, crash spikes, new low ratings, delayed reports and notable changes. Each line opens its evidence, such as the reviews that followed a release or the feeds that are late. One installation with a single app goes straight to its overview.

The table shows each app’s latest reported week. Sort by downloads or installs to compare apps on one platform over a shared week with complete reports. Ratings and stars use the latest available values. The table explains any exclusions.

Open **Inbox** from the navigation or a low-rating alert to search App Store and Google Play reviews across apps. Filter by version, rating, language, reply status or tag. Add a fix version, bring a review back tomorrow or mark it done. AppDials saves these actions locally and tracks store replies separately.

A **daily brief** sends the digest once a day to Telegram, Bark, Feishu, DingTalk, WeCom or a webhook, with a link to the page. Lines that are still there on later days say how long they have lasted. Set the time, the channel and whether quiet days stay silent under **Settings → Subscriptions**.

## Fill gaps and export data

Open **Data health → Data catalog** for report dates, collector status and drill-downs across the App Store, Google Play and GitHub. Refresh a single source, import aggregate reports or export archived rows. See the [platform data setup guide (Chinese)](docs/platform-data.zh-CN.md) for webhooks, RTDN and transaction lookup.

Open **Data health → Repair history** to check an Apple sales account by month. Select up to 31 missing days. AppDials uses saved originals first and requests eligible missing reports from Apple. Sales reports cover the account, so a repair can refresh other apps on the same connection. **Settings → Run history** shows the outcome.

In **Data health → Export data**, select an app and a date range to download daily metrics or App Store product rows as CSV or JSON. Missing values stay blank in CSV and `null` in JSON. Use a full backup to move the installation.

## Run it on your server

The Compose file binds to `127.0.0.1:8080`. To build from source, clone the repository and run `docker compose up -d --build` from the checkout. To customize either installation, copy [`.env.example`](.env.example) to `.env` and run `docker compose up -d` after editing. On platforms that deploy from a repository or an image, mount one persistent volume at `/app/data`, set the port to 8080 and keep a single instance running.

| Setting | Default | Purpose |
| --- | --- | --- |
| `APPDIALS_BIND` | `127.0.0.1` | Host address. Set it to your server's LAN IP for local network access. |
| `APPDIALS_PORT` | `8080` | Host port |
| `TZ` | `Asia/Shanghai` | Collection and delivery schedules |
| `APPDIALS_REPORT_LANG` | `en` | Scheduled reports and alerts. Set `zh` for Simplified Chinese. |

The dashboard starts in English. Use the language switch on the sign-in page or in the navigation menu to change it for your browser.

### Data and backups

Compose mounts `./data` at `/app/data`. It holds the SQLite database, raw reports and the generated master key. AppDials encrypts saved provider credentials. Keep the key with you when moving an installation.

Export a backup in **Settings → System**, or run these commands to create and verify a snapshot.

```sh
docker compose exec appdials python cli.py export --out /app/data/backup.tar.gz
docker compose exec appdials python cli.py verify-archive /app/data/backup.tar.gz
```

Back up `data/.master_key` separately. Standard exports exclude it. If you supplied `APPDIALS_SECRET_KEY`, preserve that value instead. You can also schedule verified backups to a mounted directory or a configured rclone remote.

Before upgrading, keep a verified backup and the Compose file or image tag of the running version. Apply the new release file with `docker compose pull` and `docker compose up -d`. To roll back a database migration, restore the pre-upgrade backup with its original key and start the old version against that restored volume.

### Rebuild Apple Analytics from downloaded reports

After an upgrade, you can reprocess previously downloaded Apple Analytics reports for an app. This uses the raw files under `data/` and records the outcome in **Run history**.

```sh
docker compose exec appdials python cli.py replay-apple --app your-app-key
```

## Development

Use Python 3.12, OpenSSL, Node.js 20+ and pnpm 9. From the project root, install the dependencies and start the API.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
pnpm --dir web install --frozen-lockfile
make dev-api
```

In a second terminal, run `make dev-web` and open [localhost:5273](http://localhost:5273). Vite forwards API requests to port 8080. Run `make test` for the backend and `pnpm --dir web build` to type-check and build the frontend.

To see AppDials with several apps, generate fictional sample data and serve it on another port. Sign in with `sample-only`. The sample never contacts a platform.

```sh
.venv/bin/python scripts/seed_sample.py --data-dir .cache/sample --serve 8091
```

## License

AppDials is licensed under the [GNU Affero General Public License v3.0 only](LICENSE). The bundled DM Sans font is distributed under the [SIL Open Font License 1.1](web/public/fonts/dm-sans.txt).
