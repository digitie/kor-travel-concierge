# Kor Travel Concierge 웹 이미지. 실행에 필요한 파일만 담고 root가 아닌 사용자로 실행한다.
FROM node:26.15.1-trixie-slim@sha256:a74d637856659a6f5bb7e8e815a0c9c0be1901711ae0d0279c1e8a53e8d0c27e AS base
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1

FROM base AS dependencies
RUN npm install --global npm@12.2.3
COPY package.json package-lock.json .npmrc ./
COPY vendor ./vendor
RUN npm ci --engine-strict

FROM dependencies AS builder
# NEXT_PUBLIC 값만 client build 입력이다. server-only 인증값은 ARG로 전달하지 않는다.
# 브라우저 지도용 VWorld 키는 build 입력이 아니다 — UI 서버가 실행 시 KTC_VWORLD_BROWSER_KEY를 읽는다(T-212).
ARG NEXT_PUBLIC_API_BASE_URL=""
ENV NEXT_PUBLIC_API_BASE_URL=${NEXT_PUBLIC_API_BASE_URL}
COPY . .
RUN npm run build

FROM base AS runner
# Compose 상태 점검이 점검마다 Node를 띄우지 않고 curl을 부른다.
COPY deploy/healthcheck-curl/install.sh /tmp/install-healthcheck-curl.sh
RUN sh /tmp/install-healthcheck-curl.sh && rm /tmp/install-healthcheck-curl.sh
# Docker가 HOSTNAME에 컨테이너 ID를 넣으므로 주소를 지정한다.
ENV NODE_ENV=production \
    HOSTNAME=0.0.0.0 \
    PORT=3000
COPY --from=builder --chown=node:node /app/.next/standalone ./
# standalone에는 public과 정적 파일이 없다. public에는 prebuild가 복사한 MapLibre worker가 있다.
COPY --from=builder --chown=node:node /app/public ./public
COPY --from=builder --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
