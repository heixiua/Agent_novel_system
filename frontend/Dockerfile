# ============================================================
# 墨案 · 前端 (React + Vite)
# 多阶段构建：node 构建静态包 → nginx 托管 + 反代 /api
# ============================================================
FROM node:22-alpine AS builder

WORKDIR /build

# 依赖层单独缓存（package.json 不变就不重装）
COPY package.json pnpm-lock.yaml* .npmrc* ./
RUN corepack enable && corepack prepare pnpm@latest --activate \
    && pnpm install --frozen-lockfile || pnpm install

COPY . .
RUN pnpm run build

# ============================================================
FROM nginx:1.27-alpine AS runtime

# 用自定义配置反代 /api 到后端
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /build/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -q -O /dev/null http://127.0.0.1/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
