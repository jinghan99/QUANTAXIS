FROM node:26.12.0-bookworm-slim AS build
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
COPY deploy/navigation/environments/ /src/deploy/navigation/environments/
RUN npm run build && node --input-type=module -e '\
import fs from "node:fs"; \
const p=JSON.parse(fs.readFileSync("../deploy/navigation/environments/prod.json","utf8")); \
if(p.environment!=="prod" || p.funnel_upstream!==null || p.vpa_upstream!==null) throw Error("Production strategy enablement requires separate release approval"); \
const strategies=Object.fromEntries(["funnel","vpa"].map(k=>[k,{enabled:false,reason:"本环境未配置该策略服务；研究能力尚未正式发布"}])); \
fs.writeFileSync("dist/portal-config.json",JSON.stringify({environment:p.environment,label:p.label,strategies}));'

FROM nginx:1.31.8-alpine
COPY --from=build /src/frontend/dist/ /usr/share/nginx/html/
COPY deploy/35/portal.nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
HEALTHCHECK --interval=15s --timeout=5s --retries=3 CMD wget -q -O /dev/null http://127.0.0.1/portal-config.json || exit 1
