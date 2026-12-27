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
export const BoardLinkPrefix = createContext("");

export function useBoardLinkPrefix() {
  return useContext(BoardLinkPrefix);
}

// 只复用同一应用、同一次重建的分片，切换页面时不会把旧响应写入新页面。
const boardCache = new Map<string, { revision: string; request: Promise<Metrics> }>();

export function loadBoard(boardKey: string, app: BoardApp) {
  const params = new URLSearchParams({ app: app.key, include_meta: "true" });
  const url = `/api/boards/${boardKey}?${params}`;
  const cached = boardCache.get(url);
  if (cached && cached.revision === app.built_at) return cached.request;
  const request = get<Metrics>(url);
  if (app.built_at) boardCache.set(url, { revision: app.built_at, request });
  request.catch(() => {
    if (boardCache.get(url)?.request === request) boardCache.delete(url);
  });
  return request;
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
