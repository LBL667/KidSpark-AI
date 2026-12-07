FROM nginx:alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html /usr/share/nginx/html/index.html
COPY shared /usr/share/nginx/html/shared
COPY modules /usr/share/nginx/html/modules
COPY assets /usr/share/nginx/html/assets

EXPOSE 80
