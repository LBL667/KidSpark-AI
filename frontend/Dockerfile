FROM nginx:alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html /usr/share/nginx/html/index.html
# 液态玻璃导航独立演示页（纯 HTML+CSS+JS，零依赖）
COPY liquid-glass-nav-vanilla.html /usr/share/nginx/html/liquid-glass-nav-vanilla.html
COPY shared /usr/share/nginx/html/shared
COPY modules /usr/share/nginx/html/modules
COPY assets /usr/share/nginx/html/assets

EXPOSE 80
