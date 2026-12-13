# Construit l'interface puis la sert avec Nginx (image non privilégiée : ports 8080/8443, utilisateur non root)
FROM node:22-alpine AS build
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine
COPY infrastructure/nginx/default.conf /etc/nginx/conf.d/default.conf
COPY infrastructure/nginx/proxy_backend.conf /etc/nginx/proxy_backend.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080 8443
