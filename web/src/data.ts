import { t, locale } from "./i18n";
import { createContext, useContext } from "react";
import { get } from "./api";
import type { BoardApp, Metrics } from "./types";

export const MetricsContext = createContext<Metrics | null>(null);
export const RefreshBoardContext = createContext<() => void>(() => {});

export function useMetrics(): Metrics {
  const value = useContext(MetricsContext);
  if (!value) throw new Error(t("useMetrics must be used inside MetricsContext", "useMetrics 必须在 MetricsContext 内使用"));
  return value;
}

export const AppsContext = createContext<BoardApp[]>([]);

// 只复用同一应用、同一次重建的分片，切换页面时不会把旧响应写入新页面。
const boardCache = new Map<string, { revision: string; request: Promise<Metrics>; value?: Metrics }>();

function boardUrl(boardKey: string, app: BoardApp) {
  const params = new URLSearchParams({ app: app.key, include_meta: "true" });
  return `/api/boards/${boardKey}?${params}`;
}

export function peekBoard(boardKey: string, app: BoardApp): Metrics | null {
  const cached = boardCache.get(boardUrl(boardKey, app));
  if (cached && cached.revision === app.built_at && cached.value) return cached.value;
  return null;
}

export function loadBoard(boardKey: string, app: BoardApp) {
  const url = boardUrl(boardKey, app);
  const cached = boardCache.get(url);
  if (cached && cached.revision === app.built_at) return cached.request;
  const entry: { revision: string; request: Promise<Metrics>; value?: Metrics } = {
    revision: app.built_at ?? "",
    request: get<Metrics>(url),
  };
  entry.request = entry.request.then(value => {
    entry.value = value;
    return value;
  });
  if (app.built_at) boardCache.set(url, entry);
  entry.request.catch(() => {
    if (boardCache.get(url)?.request === entry.request) boardCache.delete(url);
  });
  return entry.request;
}

export function prefetchBoard(boardKey: string, app?: BoardApp) {
  if (!app?.built_at) return;
  void loadBoard(boardKey, app).catch(() => {});
}

export function invalidateBoards() {
  boardCache.clear();
}

export const fmt = (n: number | null | undefined): string =>
  n === null || n === undefined ? "—" : n.toLocaleString(locale);

export const pct = (n: number | null | undefined): string =>
  n === null || n === undefined ? "—" : `${n}%`;

/** 保留 n 位小数但不补零：4.77083 → 4.77，4.5 → 4.5 */
export const round = (n: number | null | undefined, digits = 2): number | null =>
  n === null || n === undefined ? null : Number(n.toFixed(digits));
