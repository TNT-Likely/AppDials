import { t, LanguageSwitch, SourceLink } from "./i18n";
/** 登录态与登录页。JWT 在 httpOnly cookie 里，前端只知道「在/不在」。 */

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { invalidateBoards } from "./data";
import { get, post, setUnauthorizedHandler } from "./api";

type Status = "checking" | "in" | "out";

const AuthContext = createContext<{
  status: Status;
  login: (password: string) => Promise<void>;
  logout: () => Promise<void>;
} | null>(null);

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error(t("useAuth must be used inside AuthProvider", "useAuth 必须在 AuthProvider 内使用"));
  return value;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    setUnauthorizedHandler(() => { invalidateBoards(); setStatus("out"); });
    get("/api/auth/me").then(
      () => setStatus("in"),
      () => setStatus("out"),
    );
  }, []);

  const login = async (password: string) => {
    await post("/api/auth/login", { password });
    setStatus("in");
  };
  const logout = async () => {
    await post("/api/auth/logout");
    invalidateBoards();
    setStatus("out");
  };

  return <AuthContext value={{ status, login, logout }}>{children}</AuthContext>;
}

export function LoginPage() {
  const { login } = useAuth();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(password);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("Sign-in failed", "登录失败"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-wrap">
      <form className="login-card" onSubmit={submit}>
        <h1 className="brand"><span className="dial-mark" />AppDials</h1>
        <p className="login-hint">
          {t("Find the initial password in the startup logs or in ", "自托管的应用运营数据仓库。初始密码在首次启动的日志里 （")}<code>data/.initial_admin_password</code>{t(".", "）。")}
        </p>
        <input
          type="password"
          autoFocus
          autoComplete="current-password"
          aria-label={t("Admin password", "管理员密码")}
          placeholder={t("Admin password", "管理员密码")}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        {error && <p className="login-error">{error}</p>}
        <button type="submit" disabled={busy || !password}>
          {busy ? t("Signing in…", "登录中…") : t("Sign in", "登录")}
        </button>
        <Link className="login-demo" to="/demo/overview">{t("Try demo", "体验演示")}</Link>
        <div className="login-links"><SourceLink /><span>v{__APP_VERSION__}</span><LanguageSwitch /></div>
      </form>
    </div>
  );
}
