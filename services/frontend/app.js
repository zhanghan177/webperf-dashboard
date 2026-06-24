"use strict";

// API base is read at runtime from config.js (window.API_BASE), which the
// platform can override via a mounted volume without rebuilding the image.
const API_BASE = (window.API_BASE || "http://localhost:8000").replace(/\/+$/, "");

const els = {
  site: document.getElementById("site-select"),
  configBody: document.getElementById("config-body"),
  pagesBody: document.getElementById("pages-body"),
  pageSelect: document.getElementById("page-select"),
  trendStatus: document.getElementById("trend-status"),
  trendCanvas: document.getElementById("trend-chart"),
};

let trendChart = null;

// ---- helpers ---------------------------------------------------------------

async function apiGet(path) {
  const res = await fetch(API_BASE + path, { headers: { Accept: "application/json" } });
  if (!res.ok) {
    throw new Error("API returned " + res.status + " for " + path);
  }
  return res.json();
}

function fmtNumber(n) {
  if (n === null || n === undefined) return "—";
  return Number(n).toLocaleString();
}

function fmtMs(n) {
  if (n === null || n === undefined) return "—";
  return Math.round(Number(n)).toLocaleString() + " ms";
}

function fmtTime(ts) {
  if (!ts) return "—";
  const d = new Date(ts);
  if (isNaN(d.getTime())) return String(ts);
  return d.toLocaleString();
}

function setError(el, message) {
  el.innerHTML = "";
  const div = document.createElement("div");
  div.className = "error";
  div.textContent = message;
  el.appendChild(div);
}

// ---- config ----------------------------------------------------------------

async function loadConfig(siteId) {
  els.configBody.innerHTML = '<span class="muted">Loading…</span>';
  try {
    const cfg = await apiGet("/config/" + encodeURIComponent(siteId));
    renderConfig(cfg);
  } catch (err) {
    setError(els.configBody, "Could not load site configuration. " + err.message);
  }
}

function renderConfig(cfg) {
  const rate = cfg && cfg.sampling_rate != null ? cfg.sampling_rate : null;
  const experiments = (cfg && Array.isArray(cfg.experiments)) ? cfg.experiments : [];

  const wrap = document.createElement("div");

  const grid = document.createElement("div");
  grid.className = "config-grid";
  grid.innerHTML =
    '<div class="config-item"><span class="k">Sampling rate</span>' +
    '<span class="v">' + (rate != null ? rate : "—") + "</span></div>" +
    '<div class="config-item"><span class="k">Active experiments</span>' +
    '<span class="v">' + experiments.length + "</span></div>";
  wrap.appendChild(grid);

  if (experiments.length > 0) {
    const ul = document.createElement("ul");
    ul.className = "exp-list";
    experiments.forEach(function (e) {
      const li = document.createElement("li");
      const name = e.name || e.id || "(unnamed)";
      li.textContent = name;
      if (e.variant) {
        const span = document.createElement("span");
        span.className = "variant";
        span.textContent = e.variant;
        li.appendChild(span);
      }
      ul.appendChild(li);
    });
    wrap.appendChild(ul);
  } else {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = "No active experiments for this site.";
    wrap.appendChild(p);
  }

  els.configBody.innerHTML = "";
  els.configBody.appendChild(wrap);
}

// ---- pages -----------------------------------------------------------------

async function loadPages(siteId) {
  els.pagesBody.innerHTML = '<div class="muted">Loading…</div>';
  resetTrend("Select a page to view its LCP trend.");
  els.pageSelect.disabled = true;
  els.pageSelect.innerHTML = '<option value="">Select a page…</option>';

  try {
    const pages = await apiGet("/sites/" + encodeURIComponent(siteId) + "/pages?limit=10");
    renderPages(pages || []);
  } catch (err) {
    setError(els.pagesBody, "Could not load top pages. Is the API running? " + err.message);
  }
}

function renderPages(pages) {
  if (!pages.length) {
    els.pagesBody.innerHTML =
      '<div class="muted">No page data yet for this site. Once events are ingested, top pages will appear here.</div>';
    return;
  }

  const table = document.createElement("table");
  table.innerHTML =
    "<thead><tr>" +
    "<th>Page URL</th>" +
    "<th>Events</th>" +
    "<th>p75 LCP</th>" +
    "<th>Last seen</th>" +
    "</tr></thead>";

  const tbody = document.createElement("tbody");
  pages.forEach(function (p) {
    const tr = document.createElement("tr");

    const tdUrl = document.createElement("td");
    tdUrl.textContent = p.page_url;

    const tdCount = document.createElement("td");
    tdCount.className = "num";
    tdCount.textContent = fmtNumber(p.event_count);

    const tdLcp = document.createElement("td");
    tdLcp.className = "num";
    tdLcp.textContent = fmtMs(p.p75_lcp_ms);

    const tdSeen = document.createElement("td");
    tdSeen.textContent = fmtTime(p.last_seen);

    tr.appendChild(tdUrl);
    tr.appendChild(tdCount);
    tr.appendChild(tdLcp);
    tr.appendChild(tdSeen);
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);

  els.pagesBody.innerHTML = "";
  els.pagesBody.appendChild(table);

  // Populate the page selector for the trend chart.
  els.pageSelect.innerHTML = '<option value="">Select a page…</option>';
  pages.forEach(function (p) {
    const opt = document.createElement("option");
    opt.value = p.page_url;
    opt.textContent = p.page_url;
    els.pageSelect.appendChild(opt);
  });
  els.pageSelect.disabled = false;

  // Auto-select the top page for convenience.
  if (pages[0]) {
    els.pageSelect.value = pages[0].page_url;
    loadTrend(els.site.value, pages[0].page_url);
  }
}

// ---- trend -----------------------------------------------------------------

function resetTrend(message) {
  els.trendStatus.textContent = message || "";
  els.trendStatus.className = "muted";
  if (trendChart) {
    trendChart.destroy();
    trendChart = null;
  }
}

async function loadTrend(siteId, pageUrl) {
  if (!pageUrl) {
    resetTrend("Select a page to view its LCP trend.");
    return;
  }
  els.trendStatus.textContent = "Loading trend for " + pageUrl + "…";
  els.trendStatus.className = "muted";

  try {
    const points = await apiGet(
      "/sites/" + encodeURIComponent(siteId) + "/trend?page_url=" + encodeURIComponent(pageUrl)
    );
    renderTrend(points || [], pageUrl);
  } catch (err) {
    resetTrend("");
    els.trendStatus.className = "error";
    els.trendStatus.textContent = "Could not load trend. " + err.message;
  }
}

function renderTrend(points, pageUrl) {
  if (!points.length) {
    resetTrend("No trend data yet for " + pageUrl + ".");
    return;
  }

  const labels = points.map(function (p) {
    const d = new Date(p.bucket_ts);
    return isNaN(d.getTime())
      ? String(p.bucket_ts)
      : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  });
  const data = points.map(function (p) { return p.p75_lcp_ms; });

  els.trendStatus.textContent = "p75 LCP (ms) over time — " + pageUrl;
  els.trendStatus.className = "muted";

  if (trendChart) trendChart.destroy();

  trendChart = new Chart(els.trendCanvas.getContext("2d"), {
    type: "line",
    data: {
      labels: labels,
      datasets: [{
        label: "p75 LCP (ms)",
        data: data,
        borderColor: "#2563eb",
        backgroundColor: "rgba(37, 99, 235, 0.1)",
        fill: true,
        tension: 0.25,
        pointRadius: 2,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        y: {
          beginAtZero: true,
          title: { display: true, text: "p75 LCP (ms)" },
        },
        x: {
          title: { display: true, text: "Minute bucket" },
        },
      },
      plugins: { legend: { display: false } },
    },
  });
}

// ---- wiring ----------------------------------------------------------------

function onSiteChange() {
  const siteId = els.site.value;
  loadConfig(siteId);
  loadPages(siteId);
}

els.site.addEventListener("change", onSiteChange);
els.pageSelect.addEventListener("change", function () {
  loadTrend(els.site.value, els.pageSelect.value);
});

// Initial load.
onSiteChange();
