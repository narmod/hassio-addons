#!/bin/sh
# Counterpoint gateway: Home Assistant ingress -> Counterpoint server (on the NAS).
set -e
URL=$(jq -r '.url // "http://192.168.3.91:8780"' /data/options.json)
URL=${URL%/}
echo "Counterpoint gateway -> ${URL}"

cat > /tmp/nginx.conf <<CONF
worker_processes 1;
pid /tmp/nginx.pid;
error_log /dev/stderr warn;
events { worker_connections 256; }
http {
  access_log off;
  client_max_body_size 20m;
  client_body_temp_path /tmp/body;
  proxy_temp_path /tmp/proxy;
  server {
    listen 8099;
    # Only Home Assistant's ingress may connect.
    allow 172.30.32.2;
    deny all;
    location / {
      proxy_pass ${URL};
      proxy_http_version 1.1;
      proxy_set_header Host \$proxy_host;
      proxy_set_header Connection "";
      # Who is signed in to Home Assistant: Counterpoint keeps one profile per user.
      proxy_set_header X-Remote-User-Id \$http_x_remote_user_id;
      proxy_set_header X-Remote-User-Name \$http_x_remote_user_name;
      proxy_set_header X-Remote-User-Display-Name \$http_x_remote_user_display_name;
      proxy_set_header X-Ingress-Path \$http_x_ingress_path;
      proxy_buffering off;
      proxy_read_timeout 300s;
      proxy_connect_timeout 10s;
    }
  }
}
CONF
exec nginx -c /tmp/nginx.conf -g 'daemon off;'
