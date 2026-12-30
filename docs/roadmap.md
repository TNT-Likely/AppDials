# AppDials product roadmap

English · [简体中文](roadmap.zh-CN.md) · [Project overview](../README.md)

**Updated December 30, 2026 · AppDials 0.12.0**

## What should a developer be able to decide?

**After shipping an update, what changed, what evidence can I trust, and what should I investigate next?** AppDials brings store reports and GitHub snapshots together on the developer’s server, without an in-app SDK.

| Version | Outcome |
| --- | --- |
| 0.6.0 | Try the demo, connect an app, track a rollout and inspect the evidence |
| 0.7.0 | Compare apps over a common week and receive a daily brief |
| 0.8.0 | Investigate revenue and acquisition, triage reviews, repair missing data, export rows and control report access |
| 0.9.0 | Try the dashboard online, import reports locally, investigate acquisition changes and share recaps, profiles and badges |
| 0.9.1 | Create a yearly, monthly or milestone recap straight from local store reports |
| 0.10.0 | Widescreen 12-column dashboards, zero-flash skeleton loading, consolidated navigation and drawer-based controls |
| 0.10.1 | Fix RecapPage render loop on local/dashboard recaps and refresh v0.10 widescreen screenshots & site positioning |
| 0.11.0 | 100% live metrics (retire static baselines), store review replies & GitHub issues, per-app alert rules, Play revenue/vitals, Apple subscriptions/finance/diagnostics, GitHub traffic archive & iOS phased release controls |
| 0.12.0 | Cross-app commercial cockpit & badges, Apple subscriber renewal cohorts & fee reconciliation, ASO keyword/chart tracker & CPP/PPO/In-App Events, Play staged rollout controls & Vitals thresholds, GitHub OS asset breakdown & global launch attribution |
| 0.13.x · Candidate | External zero-SDK providers: Apple Search Ads ROAS, Web/Direct checkout (Stripe / Paddle / Lemon Squeezy / RevenueCat), landing page analytics (Umami / Plausible / Cloudflare) & package mirrors (Homebrew / Flathub / Docker Hub / PyPI / npm) |
| 1.0 · Candidate | Verify upgrades, recovery and sustained operation across both supported architectures |

## 0.12.0 · Commercial cockpit, subscriber retention, ASO & dual-store rollout controls

- **Cross-app commercial integration.** Surfaced live 30-day USD proceeds, active paid subscribers, trial pool, live WAU/MAU and 14-day GitHub traffic across **All apps** (`Portfolio`), weekly/monthly **Reports**, **Daily brief**, opt-in **Public profiles / dynamic SVG badges** (`play_proceeds`, `active_subs`, `github_views`), and **Growth recap PNGs**.
- **Deep subscription cohorts & monthly fee reconciliation.** Added privacy-preserving Apple `SUBSCRIBER` detailed cohort retention matrices (Month 0–12 paid renewals and trial conversion with in-memory SHA-256 hashing; raw subscriber IDs never stored), Offer Code redemptions, and honest per-currency monthly reconciliation comparing daily estimated sales/proceeds against official settlements with implied commission % (flagging ~15% Small Business vs ~30% Standard) for both Apple and Google Play.
- **ASO rankings, storefront experiments & on-demand diagnostic stack logs.** Added a zero-auth daily ASO keyword & Top Free/Paid chart tracker (`apple.aso` + `/api/aso/*`), Apple Custom Product Pages (CPP), Product Page Optimization A/B tests (PPO), In-App Events (auto-surfaced on release timelines), Pre-Order velocity, and an on-demand Xcode diagnostic call-stack drawer (`GET /api/releases/diagnostic-logs`).
- **Dual-store rollout controls, Vitals thresholds & multi-platform distribution.** Added Google Play `play.tracks` staged rollout collection and live **Halt / Resume / Update % / Complete 100%** controls (`POST /api/releases/play-rollout`), parsed Play per-country storefront conversion (`store_performance_country`), 7-day buyers (`buyers_7d`), and per-country subscriptions, expanded Android Vitals with battery/memory metrics (`excessiveWakeup`, `stuckWakelock`, `lmk`), official Google **Bad Behavior thresholds**, and `anomalies`. Split GitHub Release downloads by OS/platform (`macOS`, `Windows`, `Linux`, `Android APK`, `iOS`) with lightweight community pulse metrics.
- **Global marketing & launch attribution.** Promoted timeline annotations to app-wide events (`source: "all"`, including `launch` & `featured`) with automatic, coverage-honest **+3d / +7d lift attribution** across iOS downloads, Play installs, proceeds and GitHub views (`GET /api/releases/events`).

## 0.11.0 · 100% live telemetry, store actions and deep revenue & stability

- **Retire frozen baselines & activate live metrics.** Automatically purges legacy `apple:*:baseline` and `play:*:baseline` snapshots on startup (plus a one-click cleanup action in Data health), removes unmaintainable MAU guesses and static peer benchmarks, and wires 100% live Apple WAU/MAU (`sessions_period`), same-month DAU/MAU stickiness, 90-day territory active devices, live crashes by day/version, real weighted Cohort D1–D28 retention curves, install performance/channels, and web preview engagement. Fixes the `App Sessions Context` collector failure, anonymous >500-star GitHub rate-limit trap, and false 0-review Apple warning.
- **Review workbench & GitHub traffic archive.** Reply directly to App Store and Google Play reviews from the Inbox with reusable reply templates, draft or directly create anonymized GitHub issues from reviews, and permanently archive GitHub daily views, clones, referrers and popular paths beyond GitHub's 14-day rolling limit.
- **Per-app alert rules & quiet hours.** Configure independent alert thresholds per app (low-rating stars, instant review alerts, crash rate %, download drop %, rating drop, late-report alerts), channel overrides, global quiet hours, and 24h / 7d / permanent alert acknowledgments.
- **Revenue, stability & phased release controls.** Added Google Play Revenue (`PlayRevenue`) from GCS sales/earnings/subscriptions preserving original currencies without fake FX, official Android Vitals curves & top error clusters, Apple `SUBSCRIPTION` / `SUBSCRIPTION_EVENT` and monthly `financeReports`, Apple Xcode Power/Performance & Diagnostic Signatures, and live iOS Phased Release rollout anchors with Pause / Resume / Release-to-all controls.

## 0.10.0 · Widescreen clarity and smooth loading

- **Zero-flash loading.** Moved lazy route suspense inside the workspace shell, added structured skeletons and a top progress bar, enabled hover prefetching, and preserved previous views during filter, period, app and pagination updates. Fixed initial empty-state flashes across all admin pages.
- **Widescreen layout.** Expanded the workspace container up to `1920px` with a 12-column grid, proportional chart heights on large monitors, and a unified sidebar shell for Settings.
- **Focused pages.** Consolidated sidebar platform links with in-page sub-navigation tabs while preserving every existing URL, decluttered Overview and Releases (single toolbar, tabbed evidence, slide-over drawers for rollout settings and events), split Data health and Subscriptions into clear tabs, and moved verbose methodology notes into compact info popovers.

## 0.9.1 · From a store file to a shareable image

[Choose a report or sample](https://tnt-likely.github.io/AppDials/#/demo/import) and export a bilingual recap without signing in or saving the file. The preview and saved history stay separate until you choose to merge them. Cards show the actual dates, skip missing days and use the last observed active device count. [Coverage and comparison tests](../web/src/recap/local.test.mjs)

## 0.9.0 · From a first chart to a public update

- **Try and connect.** Open the [website](https://tnt-likely.github.io/AppDials/), [explore four sample apps](https://tnt-likely.github.io/AppDials/#/demo/overview) and follow the [guide](https://tnt-likely.github.io/AppDials/#/guide) to deploy. The setup wizard accepts a public GitHub repository or a listing link from either store.
- **Local reports.** Drop in Apple daily sales or Google Play installs overview reports. Check trends and overlapping dates for each app before saving in the browser, separately from server collections. [Importer tests](../web/src/importer/parse.test.mjs)
- **Acquisition insights.** Compare adjacent periods of equal length and identify the days and apps that moved most. Follow coverage links when reports are late or incomplete. [Insight tests](../web/src/insights/rules.test.mjs)
- **Sharing.** Export a recap PNG with an English or Chinese caption and optional exact figures. Publish a live profile on your server, embed metric badges and revoke access when needed. [Profile tests](../tests/api/test_public_profiles.py)

## 0.8.0 · Revenue, reviews and data management

- **Revenue and acquisition.** Compare equal windows of App Store sales and proceeds. Drill down to product, refund and adjustment rows, or inspect a change in downloads by territory or source. Show incomplete periods explicitly. [Commerce tests](../tests/providers/test_commerce.py)
- **Review inbox.** Follow a low-rating alert, search both stores, tag a review, record its fix version or bring it back tomorrow. Local status and store replies have separate histories. [Inbox tests](../tests/api/test_inbox.py)
- **Repair and export.** Select gaps in Apple sales reports by month, prefer local originals and replay saved Analytics reports offline. Export daily metrics or product rows for one app and period as CSV or JSON. [Data management tests](../tests/api/test_data_tools.py)
- **Controlled sharing.** Preview selected sections and share a bilingual, expiring snapshot. Revoke one link at a time. Existing links have an adjustable 30-day transition. [Report tests](../tests/services/test_report.py)
- **Interface.** Use the same keyboard-accessible selectors, date and time fields, number inputs and confirmation dialogs throughout the dashboard, onboarding and settings. [Shared controls](../web/src/components/controls.tsx)

## Next candidates

**0.13.x · External zero-SDK providers (Priority 3, deferred by design).** Keep all external providers strictly optional, read-only, and zero-third-party-dependency inside `packages/appdials_providers`:
- **Paid acquisition ROAS (`apple_search_ads`):** Apple Search Ads Campaign Management API v5 (daily spend, CPT, CPA, keyword & country conversion) joined with App Store proceeds to calculate net revenue after ad spend.
- **Web & desktop direct checkout (`stripe`, `paddle`, `lemonsqueezy`, `revenuecat`):** Unify App Store, Google Play and direct web/macOS checkout into one multi-channel MRR & cashflow view while preserving raw per-currency ledgers.
- **Landing page top-of-funnel (`umami`, `plausible`, `cloudflare`):** Connect cookie-free site analytics to trace `Website Visitors → Store Badge Clicks → Store Page Views → Actual Installs`.
- **Open-source & package distribution mirrors (`packages`, zero-auth public JSON APIs):** Archive download/install trends from Homebrew Cask/Formula, Flathub, Snapcraft, F-Droid, Docker Hub, PyPI, npm and crates.io alongside GitHub Releases.

**1.0 · Recovery and reliability.** Automate browser checks and upgrade trials for both architectures. Restore a database, original reports and a separately held key into an empty instance and reconcile the results. Verify rollback with a copy of a 0.4.0 volume. Exercise outages, restarts, delayed reports, partial updates and failed backups in a 30-day pilot.

Prioritize the next milestone using voluntary feedback. Observe five first-time installations, then follow three developers through two releases each. Record which actions require help, which data they reconcile manually and which features they return to.

## Earlier design notes

The following sections preserve the original regression scenarios and design targets, starting from [0.4.0](https://github.com/TNT-Likely/AppDials/tree/81ddc414e3764f83662df3265dae656954224068). The work originally planned for 0.4.x and 0.5.0 was grouped into the 0.6.0 milestone.

## 0.4.x · Close known reporting gaps

These are observations from synthetic inputs and an isolated SQLite database at the baseline commit. Each row is a proposed regression test.

### 0.4.1 · Collection and purchases

| Scenario | Observed | Acceptance |
| --- | --- | --- |
| Apple splits 8 and 12 sessions for the same date across two segments of one instance | Only 12 survive | Count 20. A later complete restatement of 22 replaces 20. Keep the previous complete batch while a segment is missing |
| Two linked repos have 10 and 90 stars. Refreshing the second fails later that day | Collection and rebuild both succeed, replacing 100 with 10 in history | Retain the last complete snapshot, flag the stale repo and withhold incomplete totals. Cover partial failure, full failure, recovery and unlinking |
| One purchase and $2 in proceeds per day. Only five days of the second week have arrived | Purchases fall 28.6% and proceeds drop $4. Both changes vanish on completion | Show five purchases and $10 as provisional. Compare only once both weeks are complete. Test confirmed zero separately |
| Twelve Apple rows each show one paying user | The UI reports 12 lifetime payers | Remove this aggregate. Keep purchases, proceeds and refund adjustments, including negative amounts with zero purchases |

Track completeness per report, granularity, instance and segment. Merge the [segments of one instance](https://developer.apple.com/documentation/analytics-reports/) before applying [Apple’s correction rules](https://developer.apple.com/documentation/analytics-reports/data-completeness-corrections). Assess sparse purchase data from delivery metadata. A day with no purchase rows alone cannot establish whether that day was reported. [Apple defines paying users per row](https://developer.apple.com/documentation/analytics-reports/app-store-purchase).

Start in the [Apple parser](../packages/appdials_providers/src/appdials_providers/apple/parse.py) and [GitHub collector](../packages/appdials_providers/src/appdials_providers/github/collectors.py). Carry completeness through [run status](../src/services/runner.py), [dashboards](../src/services/dashboard/build.py) and [reports](../src/services/report.py). Replay available originals on a copy, compare changed totals and suppress historical alerts. Preserve unknown dates when evidence is missing.

### 0.4.2 · Apps, releases and feedback

| Scenario | Observed | Acceptance |
| --- | --- | --- |
| iOS version still being prepared for submission | Its creation date yields a comparison of 70 vs. 77 downloads | Exclude unreleased versions from live comparisons and overlap checks. Preserve previously published versions and label uncertain dates |
| Three `3F` and two `7F` units | Five updates | Report three redownloads and two updates. Keep unknown codes separate per [Apple’s product types](https://developer.apple.com/help/app-store-connect/reference/reporting/product-type-identifiers/) |
| Seven daily rows of 10 across eight dates | A seven-day moving average of 10 spans a missing date | Use calendar windows. Keep gaps visible and retain confirmed zeroes across views and exports |
| Twenty-five new, unanswered one-star reviews | The badge counts 20. Only 10 reach alert evaluation | Count 25, paginate the list and group all 25 into one alert without duplicates on retry. Keep separate rating thresholds for replies and alerts |
| One app receives two Apple IDs | Both are accepted. Only the first is read | Support one active Apple ID and one Play package per app initially. Offer to split or rebind existing conflicts, preserving history. Keep multiple GitHub repos |

Coordinate [binding validation](../src/routers/apps.py), [selection](../src/services/dashboard/reader.py), [release and review summaries](../src/services/dashboard/insights.py) and [alert evaluation](../src/services/automation.py). Limit the preview independently of totals. Move the [purchase details](../web/src/boards/Community.tsx) into App Store navigation so an Apple-only installation can reach them. Keep the existing summary and periodic reports.

## 0.5.0 · First useful chart

- **Install.** Build on the [release workflow](../.github/workflows/release.yml) to offer pinned amd64 and arm64 images, a minimal Compose example, upgrade and rollback instructions, and the source build. Verify a clean start, sign-in, upgrade and recovery on both architectures.
- **Try.** Generate an offline, read-only demo with a release, a delayed report and a cluster of negative reviews. Opening it must create no live connections or jobs and leave real dashboards, alerts and backups untouched.
- **Connect.** Accept a public repository URL, let users select apps from the existing [Apple discovery results](../web/src/admin/ConnectionsPage.tsx), and validate a Play bucket and package. Allow new or existing app bindings. Retrying must reuse successful steps. With GitHub quota available, target five minutes from first sign-in to a real chart.
- **Diagnose.** Distinguish an empty review list, missing permissions, delayed reports and rate limits. Show the next retry and let users retry failed steps. [Apple distinguishes requesting new reports from reading existing ones](https://developer.apple.com/documentation/appstoreconnectapi/analytics). Offer a read-existing mode and explain when the [collector](../packages/appdials_providers/src/appdials_providers/apple/collectors.py) needs to create a request.

Provide bilingual setup guides, redacted issue templates and redistributable fixtures. Measure store processing time separately from hands-on setup.

## 0.6.0 · Follow a release

Imagine rolling out Orbit Notes on Wednesday and replacing the store screenshots on Friday. Three days into the rollout, several reviews mention sync. The developer needs to find out which reviews mention the new build, which metrics are late and which other changes overlap.

1. **Confirm the rollout.** Extend [Releases](../web/src/boards/Releases.tsx) with local date and time zone overrides. Keep the original observation, timestamp source and notes across rebuilds. Annotate phased releases, price changes, store assets, campaigns and rollbacks. Consider [Apple state notifications](https://developer.apple.com/documentation/appstoreconnectapi/configuring-webhook-notifications/) later. A private LAN deployment must still work.
2. **Compare equal periods.** At days 1, 3, 7 and 14 compare with the same elapsed time on the previous release and with the preceding window. Label weekday shifts, overlapping releases, low volume and incomplete coverage for each metric.
3. **Inspect evidence.** Separate version-specific events, app-wide metrics and coincident activity. Trace changes to impressions, conversion, regions, crashes and feedback with deep links preserving the selection. Mark unclassified contributions. Avoid attributing a change to a release based only on timing.
4. **Notify once.** Use existing channels to send an opted-in checkpoint summary. Optionally send one update as missing reports arrive. Rebuilds, retries and restarts must not repeat delivery. Deep links open the authenticated release view.

The Apple allowlist includes App Crashes, while the dashboard still reads a manual baseline for crashes by version. Parse [available version-level reports](https://developer.apple.com/documentation/analytics-reports/app-crashes) and display sample limits. Present [Play Vitals user crash rates](https://developers.google.com/play/developer/reporting/reference/rest/v1beta1/vitals.crashrate) separately from crashes per active device. Use counts alone when the denominator is missing.

Test a single launch, two patches in 48 hours, a promotion and a delayed report. Moving the start date must update comparisons and notifications. Within 60 seconds a tester should identify a change, its supporting evidence and one limit on interpretation.

## 0.7.0 · All apps and the daily brief

**One screen before the first board.** Notes released 2.4.0 three days ago and has collected three low ratings, two of them on that build. Tracker’s bulk reports are twenty days late. Library’s repository collector keeps failing. The developer opens AppDials on what needs a reply first, then sees which of Tracker’s feeds are late and where to look.

1. **One detector.** [signals.py](../src/services/signals.py) finds what is true now: collectors that failed twice in a row, failed rebuilds and backups, crash and volume changes over the latest complete week, low ratings of the last seven days, and reports later than their platform promises. The instant alerts, the All apps page and the daily brief all read it, so they cannot disagree.
2. **Read, then open the evidence.** The digest groups lines by collection, backups, crashes, low ratings, delayed data and changes. Low ratings since a release link to that release’s review evidence, a late feed to the app’s Data health page, a failing collector to its filtered run history. One cause is one line: an expired key fails several collectors and one late report delays several feeds, while each part stays reachable.
3. **Compare like with like.** Each app shows its own latest reported week, because stores publish at different speeds. Sorting by downloads, installs or ratings compares one platform only and, for weekly metrics, the latest week that every ranked app reported in full. Apps without data, with gaps, or more than fourteen days behind are left out, and the reason is shown.
4. **One push a day.** [brief_sender.py](../src/services/brief_sender.py) sends the digest once the configured time has passed in the server time zone. A failed delivery is retried on later checks, at most four times a day. A delivered brief is not repeated. A line that is still there on later days says how long it has lasted. “Only when needed” keeps quiet days silent.

**Checks.** [Tests](../tests/services/test_portfolio.py) cover an App Store app, a Play-only app, a GitHub-only app and an app on both stores. The two store apps share a version name and review IDs without mixing. Ten similar reviews become one line that still lists each review. Delays are judged on the UTC day, as the dashboards judge them. Replaying 266 days of a real installation through the detector produced low-rating lines on sixteen days and nothing else.
