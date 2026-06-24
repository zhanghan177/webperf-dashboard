FROM nginx:alpine

# Site config (server block). Replaces the default to add /healthz, the
# try_files fallback, and the no-cache rule for the runtime-overridable config.js.
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Static assets (HTML, CSS, vanilla JS, vendored Chart.js, runtime config.js).
COPY index.html styles.css app.js config.js chart.umd.min.js /usr/share/nginx/html/

EXPOSE 80
