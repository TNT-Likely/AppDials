import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
// 版本号从 package.json 打进 bundle：镜像里前后端同一次构建，展示它 = 展示镜像版本。
// 走 /api/system/version 也行，但那个要登录才能调，而「NAS 到底更没更新」
// 恰恰要在登录页就看得到。（直 import 避免引 node:fs——工程没装 @types/node）
import pkg from "./package.json";

export default defineConfig({
  plugins: [react()],
  define: { __APP_VERSION__: JSON.stringify(pkg.version) },
  // 相对路径，产物放到任意目录/子路径下都能打开
  base: "./",
  server: {
    port: 5273,
    host: "127.0.0.1",
    open: false,
    // 开发期同源代理到后端，无 CORS 负担；生产由 FastAPI 直接托管 dist
    proxy: { "/api": "http://127.0.0.1:8080", "/healthz": "http://127.0.0.1:8080" },
  },
  preview: { port: 5274, host: "127.0.0.1" },
  build: { outDir: "dist", emptyOutDir: true, sourcemap: false },
});
