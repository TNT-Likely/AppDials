import { ApiError } from "../api";
import { t } from "../i18n";

type Identity = { id: string; app: string; source: string; external_id: string };
type Decision = {
  revision: number;
  state: "open" | "later" | "done";
  snoozed_until: string | null;
  fixed_in: string;
  tags: string[];
};
type Review = Identity & Decision & {
  date: string; title: string; text: string; language: string; version: string;
  build: string; rating: number | null; responded: boolean;
};

const edits = new Map<string, Decision>();
const identity = (row: Identity) => JSON.stringify([row.app, row.source, row.external_id, row.id]);

function editReview(rows: Review[], today: string, edit: Identity & Decision) {
  const key = identity(edit);
  const current = rows.find(row => identity(row) === key);
  if (!current) throw new ApiError(404, t("Review not found.", "找不到这条评论。"));
  if (edit.state === "later" && (!edit.snoozed_until || edit.snoozed_until <= today)) {
    throw new ApiError(400, t("Choose a future date.", "请选择未来的日期。"));
  }
  const next = {
    state: edit.state,
    tags: [...new Set(edit.tags.map(tag => tag.trim()))],
    fixed_in: edit.fixed_in.trim(),
    snoozed_until: edit.state === "later" ? edit.snoozed_until : null,
  };
  if (current.state === next.state && current.fixed_in === next.fixed_in &&
      current.snoozed_until === next.snoozed_until && JSON.stringify(current.tags) === JSON.stringify(next.tags)) {
    return { ...next, revision: current.revision };
  }
  if (current.revision !== edit.revision) throw new ApiError(409, t("Review changed. Refresh to retry.", "评论已变化，请刷新重试。"));
  const saved = { ...next, revision: current.revision + 1 };
  edits.set(key, saved);
  return saved;
}

export function demoInbox(data: { today: string; items: Review[] }, url: URL, init?: RequestInit) {
  init?.signal?.throwIfAborted();
  // The fixture is already sorted newest first. Keep overlays local to this tab.
  const rows = data.items.map(row => ({ ...row, ...edits.get(identity(row)) }));
  if (init?.method === "PUT") return editReview(rows, data.today, JSON.parse(String(init.body)));

  const query = url.searchParams;
  const app = query.get("app");
  const source = query.get("source");
  const state = query.get("state") || "open";
  const language = query.get("language");
  const version = query.get("version");
  const tag = query.get("tag");
  const rating = query.get("rating");
  const reply = query.get("reply");
  const search = query.get("q")?.trim().toLowerCase();
  const days = Number(query.get("days"));
  const start = days ? new Date(Date.parse(data.today) - (days - 1) * 86_400_000).toISOString().slice(0, 10) : "";
  const offset = Number(query.get("offset"));
  const limit = Number(query.get("limit") || 20);
  const counts = { open: 0, later: 0, done: 0, all: 0 };
  const scope = rows.filter(row => (!app || row.app === app) && (!source || row.source === source));
  const matches = scope.filter(row => {
    if (start && (row.date < start || row.date > data.today)) return false;
    if (rating === "low" ? row.rating !== 1 && row.rating !== 2 : rating && String(row.rating) !== rating) return false;
    if (reply && row.responded !== (reply === "yes")) return false;
    if (language && row.language !== language) return false;
    if (version && row.version !== version && row.build !== version) return false;
    if (tag && !row.tags.includes(tag)) return false;
    if (search && ![row.title, row.text, row.fixed_in, ...row.tags].join(" ").toLowerCase().includes(search)) return false;
    counts.all++;
    counts[row.state]++;
    return state === "all" || state === row.state;
  });
  const options = (values: string[]) => [...new Set(values.filter(Boolean))].sort();
  return {
    today: data.today, counts, items: matches.slice(offset, offset + limit),
    languages: options(scope.map(row => row.language)),
    versions: options(scope.map(row => row.version)).reverse(),
    tags: options(scope.flatMap(row => row.tags)),
  };
}
