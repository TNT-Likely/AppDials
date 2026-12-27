import { demo, site } from "./demo/mode";
import { t, displayText } from "./i18n";
/**
 * API 访问层。cookie 鉴权（same-origin），统一解析后端的 error envelope。
 * 401 通过回调通知 AuthProvider——任何页面掉线都会回到登录页，不用各处自查。
 */

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let onUnauthorized: (() => void) | null = null;
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export async function api<T = unknown>(path: string, init?: RequestInit): Promise<T> {
  if (demo || site) {
    const { sampleRequest } = await import("./demo/sample");
    return await sampleRequest(path, init) as T;
  }
  const res = await fetch(path, {
    credentials: "same-origin",
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
    ...init,
  });
  if (res.status === 401) {
    if (path === "/api/auth/login") {
      throw new ApiError(401, t("Incorrect password.", "密码不正确"));
    }
    onUnauthorized?.();
    throw new ApiError(401, t("Sign in again to continue.", "未登录或会话已过期"));
  }
  if (!res.ok) {
    let message = `HTTP ${res.status}`;
    try {
      const body = await res.json();
      message = body?.error?.message ?? body?.detail ?? message;
    } catch {
      /* 保底用状态码 */
    }
    throw new ApiError(res.status, displayText(message));
  }
  const text = await res.text();
  return (text ? JSON.parse(text) : null) as T;
}

export const get = <T = unknown>(path: string) => api<T>(path);
export const post = <T = unknown>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
export const patch = <T = unknown>(path: string, body: unknown) =>
  api<T>(path, { method: "PATCH", body: JSON.stringify(body) });
export const put = <T = unknown>(path: string, body: unknown) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body) });
export const del = <T = unknown>(path: string) => api<T>(path, { method: "DELETE" });
