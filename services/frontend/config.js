// Runtime configuration for the dashboard.
//
// API_BASE is read by app.js at runtime. The platform can override this file
// by mounting a replacement config.js over /usr/share/nginx/html/config.js
// WITHOUT rebuilding the image.
window.API_BASE = "http://localhost:8000";
