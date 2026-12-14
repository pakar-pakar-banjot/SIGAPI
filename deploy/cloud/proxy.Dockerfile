# Proxy HTTPS SIGAPI (C-P7-002, ADR-003 §1): build produksi web/ disajikan Caddy sebagai berkas statis.
# Konteks build = web/ (lihat docker-compose.cloud.yml); Caddyfile dari konteks tambahan `cloud`.
# Tag image eksplisit (NFR-30). Node sama dengan CI dan docker-compose.yml (ADR-001).

FROM node:24.14.1-slim AS build
WORKDIR /web
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
# Mock API mati di build produksi; API dipanggil di origin yang sama (VITE_API_BASE_URL kosong).
ENV VITE_USE_MOCK=false
RUN npm run build

FROM caddy:2.11.9-alpine
COPY --from=cloud Caddyfile /etc/caddy/Caddyfile
COPY --from=build /web/dist /srv
