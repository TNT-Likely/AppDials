import { isEnglish } from "../i18n";
import type { FieldSpec } from "./types";

// Only translate display metadata. Keys, saved credentials and placeholders come from the API.
const fields: Record<string, Pick<FieldSpec, "label" | "help">> = {
  ASC_ISSUER_ID: {
    label: "Issuer ID",
    help: "Find your team’s Issuer ID at the top of Users and Access → Integrations in App Store Connect.",
  },
  ASC_KEY_ID: {
    label: "Key ID",
    help: "Copy the ID for your key from the Team Keys list.",
  },
  ASC_P8: {
    label: "Private key (.p8)",
    help: "Choose the Admin role for Sales and Trends and Analytics access. The App Manager role may return a 403 error. You can download the key only once. A role change requires a new key.",
  },
  ASC_VENDOR_NUMBER: {
    label: "Vendor number",
    help: "In Sales and Trends, copy the digits after the vendor name (e.g. 12345678). Using the team or provider ID from the account menu returns PARAMETER_ERROR.",
  },
  PLAY_SA_JSON: {
    label: "Service account key (JSON)",
    help: "Create a service account in Google Cloud and download its JSON key. In Play Console → Users and permissions, invite its email address and grant “View app information and download bulk reports”. Storage permissions can take up to 24 hours to sync.",
  },
  PLAY_GCS_BUCKET: {
    label: "Cloud Storage bucket",
    help: "Find the bucket name under Download reports in Play Console. It starts with pubsite_prod_ followed by digits.",
  },
  GITHUB_TOKEN: {
    label: "GitHub token (optional)",
    help: "Public repositories allow 60 unauthenticated requests per hour. Use a classic or fine-grained token for higher limits. Grant read access to the repository. Traffic data such as views and clones requires push access.",
  },
  "apple.external_id": {
    label: "Apple App ID",
    help: "Use the numeric ID from the app’s URL in App Store Connect or the apps listed after testing your connection.",
  },
  "play.external_id": {
    label: "Package name",
    help: "Enter the application ID, e.g. com.example.app.",
  },
  "github.external_id": {
    label: "Repository",
    help: "Use owner/repo. You can link multiple repositories and mark one as primary.",
  },
  bot_token: {
    label: "Bot token",
    help: "Enter the token from @BotFather for your Telegram bot.",
  },
  chat_id: {
    label: "Chat ID",
    help: "Message @userinfobot for your numeric user ID. Group chat IDs are negative.",
  },
  device_key: {
    label: "Device key",
    help: "Copy the key from the home screen of the Bark app.",
  },
  server: {
    label: "Server URL",
    help: "Enter your self-hosted Bark server URL or leave blank to use https://api.day.app.",
  },
  "feishu.webhook_url": {
    label: "Webhook URL",
    help: "Go to Group settings → Bots → Custom bot. If you enable keyword verification, include a keyword from the report title, such as your app name.",
  },
  "dingtalk.webhook_url": {
    label: "Webhook URL",
    help: "Under Security settings, choose Custom keywords and add a term from your report title, such as your app name. This channel supports keyword verification only.",
  },
  "wecom.webhook_url": {
    label: "Webhook URL",
    help: "Right-click the group and choose Add group bot.",
  },
  url: {
    label: "URL",
    help: "AppDials sends a JSON POST with title, body and url fields to ntfy or your own endpoint.",
  },
};

export function localField(field: FieldSpec, type: string): FieldSpec {
  if (!isEnglish) return field;
  const copy = fields[`${type}.${field.key}`] ?? fields[field.key];
  return copy ? { ...field, ...copy } : field;
}

const channelNames: Record<string, string> = {
  bark: "Bark (iOS)",
  feishu: "Feishu group bot",
  dingtalk: "DingTalk group bot",
  wecom: "WeCom group bot",
  webhook: "Webhook",
};

export function channelLabel(key: string, original: string): string {
  return isEnglish ? channelNames[key] ?? original : original;
}

const collectorNames: Record<string, string> = {
  "apple.sales": "Daily sales reports",
  "apple.sales_periodic": "Weekly, monthly and annual sales",
  "apple.analytics": "Analytics reports",
  "apple.reviews": "Reviews",
  "apple.ratings": "Ratings by country",
  "apple.versions": "Release history",
  "play.public_listing": "Public store listing",
  "play.gcs_reports": "Bulk reports (GCS)",
  "play.vitals": "Android vitals",
  "play.reviews": "Reviews",
  "github.repos": "Repository snapshots",
};

export function collectorLabel(key: string, original: string): string {
  return isEnglish ? collectorNames[key] ?? original : original;
}
