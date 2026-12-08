FROM python:3.12-slim AS build
WORKDIR /src
COPY web web
ARG SITE_URL=http://localhost:8080
RUN SITE_URL=$SITE_URL python web/build.py

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY infra/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /src/site /usr/share/nginx/html
HEALTHCHECK CMD wget -qO- http://127.0.0.1:8080/ >/dev/null || exit 1
