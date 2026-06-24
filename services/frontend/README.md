# Frontend — Web Performance Dashboard

Static dashboard for the web-performance-monitoring platform. Plain HTML +
vanilla JS + minimal CSS, with [Chart.js](https://www.chartjs.org/) **vendored
locally** (`chart.umd.min.js`). No build step, no SPA framework. Served by
`nginx:alpine`.

## What it shows

It calls the API's read endpoints (see `docs/contracts.md`) and renders:

1. **Site selector** — `acme` / `globex` (the seeded sites).
2. **Top pages by event volume** — `GET /sites/{site_id}/pages?limit=10`, a table
   of `page_url`, `event_count`, `p75_lcp_ms`, `last_seen`.
3. **p75 LCP trend** — `GET /sites/{site_id}/trend?page_url=...` for the selected
   page, drawn as a Chart.js line chart over the minute `bucket_ts` values.
   (The top page is auto-selected on load; use the Page dropdown to switch.)
4. **Site config** — `GET /config/{site_id}`: sampling rate and active experiments.

Empty and error states are handled: if there is no data yet, or the API is down,
the dashboard shows a friendly message instead of blank-screening.

## API base URL configuration (no rebuild required)

The API base URL is read **at runtime** from `window.API_BASE`, defined in
`config.js`:

```js
window.API_BASE = "http://localhost:8000"; // default
```

`config.js` is loaded as a separate script before `app.js`. To point the
dashboard at a different API **without rebuilding the image**, mount a
replacement `config.js` over the one in the image, e.g. in compose:

```yaml
frontend:
  image: frontend
  volumes:
    - ./config.js:/usr/share/nginx/html/config.js:ro
```

nginx serves `config.js` with `Cache-Control: no-store` so overrides take effect
immediately on reload.

## Build & run

```sh
# Build
docker build -t frontend services/frontend

# Run (serves on http://localhost:8080)
docker run --rm -p 8080:80 frontend
```

Then open <http://localhost:8080>. By default it expects the API at
`http://localhost:8000`. Override per the section above as needed.

`GET /healthz` returns `200 ok` for platform liveness checks.

## Files

- `index.html` — markup and section layout.
- `styles.css` — minimal styling.
- `app.js` — data fetching, rendering, Chart.js wiring, error/empty states.
- `config.js` — runtime config (`window.API_BASE`); overridable via volume.
- `chart.umd.min.js` — vendored Chart.js (no CDN at runtime).
- `nginx.conf` — server block (static serving, `/healthz`, no-cache config.js).
- `Dockerfile` — copies static assets into `nginx:alpine`.
