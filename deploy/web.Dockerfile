# Builds one web app and serves it with nginx, proxying /api, /webhooks and /health to the API.
# Build context: ./web   --build-arg APP=desk | student
FROM node:22-slim AS build
# Caps the build's memory so it fits a small server (Coolify can override it as a build variable).
ARG NODE_OPTIONS=--max-old-space-size=1536
ARG APP
RUN corepack enable && corepack prepare pnpm@10.18.0 --activate
WORKDIR /web
COPY ${APP}/package.json ${APP}/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY ${APP}/ ./
RUN pnpm build

FROM nginx:1.27-alpine
COPY --from=build /web/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY 40-site-gate.sh /docker-entrypoint.d/40-site-gate.sh
EXPOSE 80
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1/healthz || exit 1
