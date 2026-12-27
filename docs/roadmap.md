# AppDials product roadmap

English · [简体中文](roadmap.zh-CN.md) · [Project overview](../README.md)

**Proposal · December 27, 2026**

Baseline [0.4.0 · 81ddc41](https://github.com/TNT-Likely/AppDials/tree/81ddc414e3764f83662df3265dae656954224068). Versions and effort estimates indicate the proposed order. No dates are committed. The [issue tracker](https://github.com/TNT-Likely/AppDials/issues) provided too little evidence to prioritize later features by demand.

## What should a developer be able to decide?

**After shipping an update, what changed, what evidence can I trust, and what should I investigate next?** AppDials should answer that question on the developer’s own server, using store reports and GitHub snapshots without an in-app SDK.

The current product has 11 collectors and 16 dashboards across three platforms. Developers can already read what needs attention across all apps, compare apps, review seven days on either side of a release, schedule reports, receive alerts and a daily brief, and verify backups. Keep single-app navigation simple, support English and Simplified Chinese on desktop and mobile, and build on the existing dashboards.

| Proposed milestone | Outcome | Estimated effort |
| --- | --- | --- |
| 0.4.1 · P0 | Trust collection results and purchase comparisons | 3–5 days |
| 0.4.2 · P0 | Trust release dates, review counts and app selection | 3–5 days |
| 0.5.0 · P1 | Try a working example, then connect a real app | 5–8 days |
| 0.6.0 · P1 | Follow a rollout and investigate changes | 8–12 days |
| 0.7.0 · P1 | See what needs attention across all apps | Done |
| 0.7.x · Candidate | Triage reviews and control alerts | Validate demand |
| 0.8.x · Candidate | Explain purchase and acquisition changes | Validate source data |
| 0.9.x → 1.0 · Candidate | Repair, upgrade, restore and share with confidence | Scope after recovery trials |

One developer familiar with the codebase would need roughly **11–18 working days through 0.5.0** or **19–30 through 0.6.0**. Estimates include implementation, regression tests, localization and deployment checks. Platform processing, permissions and external pilots add calendar time.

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

**Not in this release.** A review inbox with tags and fix versions, per-app thresholds and quiet hours, and acknowledging alerts. iOS crash spikes are not detected yet: few installations have the App Crashes report, so there is no real sample to set a threshold by.

## Later milestones

**0.7.x · Review inbox and alert controls.** Build on the All apps page and the daily brief. Merge store reviews into a searchable inbox with local tags, status, fix versions and redacted issue drafts. Keep store replies distinct from local actions. Add per-app thresholds, minimum volumes, quiet hours and routing, and let alerts be acknowledged. A mixed iOS, Play and GitHub installation must group related alerts while keeping identical review IDs and versions isolated by app and platform. Detect iOS crash spikes once real reports show a safe threshold.

**0.8.x · Revenue and acquisition.** Begin with Apple purchases, sales, proceeds, adjustments and CSV export. Rebuild daily product totals from source reports. Keep future transactions out of earlier reports. Explain changes by territory or source without adding overlapping breakdowns. For Play, validate [estimated sales and earnings](https://support.google.com/googleplay/android-developer/answer/6135870/download-and-export-monthly-reports) separately with sanitized samples. Preserve currencies and distinguish refunds and fees. Require lifecycle data before calculating recurring revenue or churn.

**0.9.x · Operations and sharing.** Extend [Data health](../web/src/boards/Health.tsx) with a coverage calendar, scoped retries and offline replay previews. Introduce expiring, individually revocable shares and optional release images with hidden totals. Exclude revenue, review text and private notes by default. Provide a transition for old links and per-app CSV or JSON export. Keep annotations and alert history independent of derived dashboards. Profile SQLite queries before adding reporting tables.

**1.0 · Reliability checks.** Run public synthetic fixtures, browser interactions and upgrade tests for both architectures. Restore the database, original reports and separately held master key into an empty instance and reconcile key totals. Verify rollback using a copy of a 0.4.0 volume. Exercise outages, restarts, late data, partial refreshes and failed backups over a 30-day pilot. Check for silent loss and duplicate alerts.

## How to change the order

- Start with five volunteer testers. If fewer than four complete the demo and GitHub setup unaided, fix the most common blocker.
- Follow three developers through two releases each. If fewer than two use the release review again on their own, simplify the workflow before adding platforms.
- Move Apple revenue ahead of the review inbox if at least three testers reconcile it manually each week and rarely switch apps. Repeated export requests would justify a read-only CLI or API.
- Use locally timed tasks and voluntary feedback. These thresholds are pilot targets. Do not enable telemetry by default.

[Appfigures](https://news.appfigures.com/) covers multi-app analytics, [Appbot](https://appbot.co/features/) organizes feedback and [RevenueCat](https://www.revenuecat.com/docs/dashboard-and-metrics/charts/monthly-recurring-revenue-movement-chart) analyzes subscription movements. AppDials should connect store reports, GitHub releases and a developer’s own timeline on their server. Defer a general dashboard builder, multi-tenancy, keyword scraping, native clients and automatic replies. Revisit AI summaries when users can control data sharing and trace each statement back to evidence.
