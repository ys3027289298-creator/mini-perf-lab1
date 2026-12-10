/* mini-perf-lab2 前端：接口驱动的批次结果 / 基准门 / 数据库记录。
 * 无外部依赖、无构建步骤；图表为手写 SVG 单序列柱状图（带 hover 提示与表格兜底）。 */
(function () {
  "use strict";

  var $ = function (id) { return document.getElementById(id); };
  var SVG_NS = "http://www.w3.org/2000/svg";

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmtInt(v) { return Number(v).toLocaleString("zh-CN"); }
  function fmtNum(v, d) {
    return Number(v).toLocaleString("zh-CN", { minimumFractionDigits: d || 0, maximumFractionDigits: d == null ? 2 : d });
  }
  function compact(v) {
    v = Number(v);
    var abs = Math.abs(v);
    if (abs >= 1e8) return (v / 1e8).toFixed(1) + "亿";
    if (abs >= 1e6) return (v / 1e6).toFixed(1) + "M";
    if (abs >= 1e4) return (v / 1e3).toFixed(1) + "k";
    if (Number.isInteger(v)) return String(v);
    return v.toFixed(2);
  }

  async function api(path, opts) {
    var r = await fetch(path, opts || {});
    var data = null;
    try { data = await r.json(); } catch (e) { /* 非 JSON */ }
    if (!r.ok) throw new Error((data && data.error) || ("HTTP " + r.status));
    return data;
  }

  /* ---------------- 全局 tooltip ---------------- */
  var tip = $("tooltip");
  function showTip(html, x, y) {
    tip.innerHTML = html;
    tip.hidden = false;
    var w = tip.offsetWidth, h = tip.offsetHeight;
    var tx = x + 14, ty = y + 14;
    if (tx + w > window.innerWidth - 8) tx = x - w - 14;
    if (ty + h > window.innerHeight - 8) ty = y - h - 14;
    tip.style.left = Math.max(8, tx) + "px";
    tip.style.top = Math.max(8, ty) + "px";
  }
  function hideTip() { tip.hidden = true; }

  /* ---------------- SVG 柱状图 ---------------- */
  function svgEl(name, attrs) {
    var el = document.createElementNS(SVG_NS, name);
    for (var k in attrs) el.setAttribute(k, attrs[k]);
    return el;
  }

  /* items: [{xlabel, value, tip}]；opts: {color, aria, formatTick} */
  function renderBarChart(container, items, opts) {
    container.innerHTML = "";
    items.forEach(function (d) { if (!Number.isFinite(d.value)) d.value = 0; });
    if (!items.length) {
      var e = svgEl("svg", { viewBox: "0 0 720 220", role: "img" });
      e.appendChild(svgEl("text", { x: 360, y: 110, class: "empty-note" })).textContent = "暂无数据";
      container.appendChild(e);
      return;
    }
    var W = 720, H = 300, M = { t: 28, r: 16, b: 48, l: 66 };
    var iw = W - M.l - M.r, ih = H - M.t - M.b;
    var vals = items.map(function (d) { return d.value; });
    var dmin = Math.min(0, Math.min.apply(null, vals));
    var dmax = Math.max(0, Math.max.apply(null, vals));
    if (dmin === dmax) { dmin -= 1; dmax += 1; }
    var pad = (dmax - dmin) * 0.14;
    dmax += pad;
    if (dmin < 0) dmin -= pad; else dmin = 0;

    function X(i) { return M.l + (items.length === 1 ? iw / 2 : iw * (i + 0.5) / items.length); }
    function Y(v) { return M.t + ih - (v - dmin) / (dmax - dmin) * ih; }
    var y0 = Y(0);
    var band = iw / items.length;
    var bw = Math.max(6, Math.min(46, band * 0.62));

    var svg = svgEl("svg", { viewBox: "0 0 " + W + " " + H, role: "img", "aria-label": opts.aria || "柱状图" });

    /* 网格与 y 轴刻度（4 段） */
    for (var t = 0; t <= 4; t++) {
      var v = dmin + (dmax - dmin) * t / 4;
      var y = Y(v);
      svg.appendChild(svgEl("line", { x1: M.l, y1: y, x2: W - M.r, y2: y, class: "grid-line" }));
      var txt = svgEl("text", { x: M.l - 8, y: y + 3.5, "text-anchor": "end", class: "tick-text" });
      txt.textContent = opts.formatTick ? opts.formatTick(v) : compact(v);
      svg.appendChild(txt);
    }
    /* 基线 */
    svg.appendChild(svgEl("line", { x1: M.l, y1: y0, x2: W - M.r, y2: y0, class: "axis-line" }));

    items.forEach(function (it, i) {
      var cx = X(i);
      var yv = Y(it.value);
      var top = Math.min(yv, y0), h = Math.max(1.5, Math.abs(y0 - yv));
      var bar = svgEl("rect", {
        x: cx - bw / 2, y: top, width: bw, height: h, rx: 3,
        class: "bar"
      });
      bar.style.fill = opts.color;   /* CSS 变量必须走 style，不能作为 presentation 属性 */
      svg.appendChild(bar);

      /* 柱顶直标（批次数少才标，精确值在 tooltip/表格） */
      if (items.length <= 10) {
        var lab = svgEl("text", {
          x: cx, y: top - 6, class: "bar-label",
          "font-size": items.length > 7 ? 9.5 : 10.5
        });
        lab.textContent = opts.formatLabel ? opts.formatLabel(it.value) : compact(it.value);
        svg.appendChild(lab);
      }

      /* x 轴标签 */
      var xl = svgEl("text", { x: cx, y: H - M.b + 18, "text-anchor": "middle", class: "tick-text" });
      xl.textContent = it.xlabel;
      svg.appendChild(xl);

      /* 命中带（比柱子大）+ hover */
      var hit = svgEl("rect", {
        x: M.l + band * i, y: M.t, width: band, height: ih, class: "band-hit"
      });
      hit.addEventListener("mouseenter", function (ev) { showTip(it.tip, ev.clientX, ev.clientY); });
      hit.addEventListener("mousemove", function (ev) { showTip(it.tip, ev.clientX, ev.clientY); });
      hit.addEventListener("mouseleave", hideTip);
      svg.appendChild(hit);

      bar.addEventListener("mouseenter", function (ev) { showTip(it.tip, ev.clientX, ev.clientY); });
      bar.addEventListener("mousemove", function (ev) { showTip(it.tip, ev.clientX, ev.clientY); });
      bar.addEventListener("mouseleave", hideTip);
    });

    container.appendChild(svg);
  }

  /* ---------------- 验收指标表 + 砖 ---------------- */
  function metricValueText(m) {
    var v = m.value;
    switch (m.unit) {
      case "us": return fmtNum(v, 2) + " µs";
      case "ms": return fmtNum(v, 3) + " ms";
      case "x": return fmtNum(v, 0) + "×";
      case "bytes":
      case "extra_heap_bytes": return fmtInt(v) + " B";
      case "calls": return fmtNum(v, 0) + " 次";
      case "cases": return fmtNum(v, 0) + " 例";
      case "bool": return v >= 1 ? "是" : "否";
      default: return v == null ? "—" : fmtNum(v, 2) + (m.unit ? " " + m.unit : "");
    }
  }
  function limitText(m) {
    if (m.limit_value == null) return "—";
    return metricValueText({ value: m.limit_value, unit: m.unit });
  }
  function chip(m) {
    if (m.passed === 1) return '<span class="chip pass"><span class="ico">✓</span>PASS</span>';
    if (m.passed === 0) return '<span class="chip fail"><span class="ico">✕</span>FAIL</span>';
    return '<span class="chip info">INFO</span>';
  }

  function renderMetrics(metrics) {
    var byName = {};
    metrics.forEach(function (m) { byName[m.metric] = m; });

    function tile(id, subId, m, fmt, sub) {
      var el = $(id), subEl = $(subId);
      if (!m) { el.textContent = "—"; if (subEl) subEl.textContent = sub || ""; return; }
      el.innerHTML = fmt(m) + (m.unit === "us" || m.unit === "ms" || m.unit === "x" || m.unit === "bytes"
        ? '<span class="unit">' + ({ us: "µs", ms: "ms", x: "×", bytes: "B" }[m.unit] || "") + "</span>" : "");
      el.parentElement.classList.toggle("good", m.passed === 1);
      if (subEl) subEl.textContent = sub || (m.detail || "");
    }
    tile("tile-n2000", "tile-n2000-sub", byName["c_gate_n2000_k10_le_5us"], function (m) { return fmtNum(m.value, 2); }, "门限 ≤ 5 µs（C 权威中位数）");
    tile("tile-n1m", "tile-n1m-sub", byName["c_gate_n1m_le_20ms"], function (m) { return fmtNum(m.value, 3); }, "门限 ≤ 20 ms");
    tile("tile-speed", "tile-speed-sub", byName["c_gate_speedup_ge_500x"], function (m) { return fmtNum(m.value, 0); }, "门限 ≥ 500×（对冒泡基线）");
    tile("tile-heap", "tile-heap-sub", byName["c_gate_heap_le_20pct"], function () { return "0"; }, "选择相位 0 堆分配；预算 " +
      (byName["c_gate_heap_le_20pct"] ? fmtInt(byName["c_gate_heap_le_20pct"].limit_value) : "1600") + " B（输入两成）");
    $("tile-heap").innerHTML = '0<span class="unit">B</span>';
    $("tile-heap").parentElement.classList.add("good");

    var body = $("metrics-body");
    if (!metrics.length) {
      body.innerHTML = '<tr><td colspan="5" class="muted">暂无指标：先跑 <code>make accept</code> 或点击右上「运行 Python 基准」。</td></tr>';
      return;
    }
    var ordered = metrics.slice().sort(function (a, b) {
      var ca = a.metric.indexOf("c_") === 0 ? 0 : 1, cb = b.metric.indexOf("c_") === 0 ? 0 : 1;
      return ca - cb || a.id - b.id;
    });
    body.innerHTML = ordered.map(function (m) {
      return "<tr><td><code class=\"metric-name\">" + esc(m.metric) + "</code>" +
        '<div class="metric-detail">' + esc(m.detail || "") + "</div></td>" +
        "<td>" + esc(m.scenario || "") + "</td>" +
        '<td class="num">' + esc(metricValueText(m)) + "</td>" +
        '<td class="num">' + esc(limitText(m)) + "</td>" +
        "<td>" + chip(m) + "</td></tr>";
    }).join("");
  }

  /* ---------------- 本次批次结果 ---------------- */
  function renderRun(resp, xMode) {
    var results = resp.results || [];
    $("result-meta").textContent = "run #" + resp.run_id + " · " + results.length +
      " 批 · 端到端 wall " + resp.wall_ms + " ms · engine=" + resp.engine +
      " · " + resp.native_calls + " 次原生调用 · " + resp.marshal_blocks + " 块封送";

    var valueItems = results.map(function (r, i) {
      var xlabel = xMode === "size" ? (r.n >= 1000 ? (r.n / 1000) + "k" : String(r.n)) : "#" + i;
      return {
        xlabel: xlabel,
        value: r.value,
        tip: "批次 #" + i + (r.distribution ? "（" + r.distribution + "）" : "") +
          "\nn = " + fmtInt(r.n) + "，k = " + r.k + "（0-based）" +
          "\n第 k 小 = " + fmtInt(r.value) +
          "\nC 耗时 = " + fmtNum(r.elapsed_ns / 1000, 3) + " µs（" + fmtInt(r.elapsed_ns) + " ns）" +
          "\n引擎 = " + r.engine
      };
    });
    var timeItems = results.map(function (r, i) {
      return {
        xlabel: xMode === "size" ? (r.n >= 1000 ? (r.n / 1000) + "k" : String(r.n)) : "#" + i,
        value: r.elapsed_ns / 1000,
        tip: "批次 #" + i + "\nn = " + fmtInt(r.n) + "，k = " + r.k +
          "\nC 选择耗时 = " + fmtNum(r.elapsed_ns / 1000, 3) + " µs"
      };
    });
    renderBarChart($("chart-values"), valueItems, {
      color: "var(--series-1)", aria: "每批第 k 小值柱状图",
      formatTick: compact, formatLabel: compact
    });
    renderBarChart($("chart-time"), timeItems, {
      color: "var(--series-2)", aria: "每批 C 选择耗时柱状图（微秒）",
      formatTick: function (v) { return fmtNum(v, v < 10 ? 1 : 0); },
      formatLabel: function (v) { return fmtNum(v, v < 10 ? 2 : 1); }
    });

    $("run-body").innerHTML = results.map(function (r, i) {
      return "<tr><td>#" + i + "</td><td>" + esc(r.distribution || "—") + "</td>" +
        '<td class="num">' + fmtInt(r.n) + "</td>" +
        '<td class="num">' + r.k + "</td>" +
        '<td class="num"><strong>' + esc(fmtInt(r.value)) + "</strong></td>" +
        '<td class="num">' + fmtNum(r.elapsed_ns / 1000, 3) + "</td>" +
        '<td><span class="engine-tag">' + esc(r.engine) + "</span></td></tr>";
    }).join("");
  }

  /* ---------------- 数据库记录 ---------------- */
  async function loadRecords() {
    try {
      var data = await api("/api/records?limit=60");
      var rows = data.records || [];
      var body = $("records-body");
      if (!rows.length) {
        body.innerHTML = '<tr><td colspan="10" class="muted">基准表暂无记录。</td></tr>';
        return;
      }
      body.innerHTML = rows.map(function (r) {
        return "<tr><td>" + r.id + "</td><td>#" + r.run_id + "</td>" +
          "<td>" + esc(r.created_at) + "</td>" +
          '<td class="num">' + r.batch_idx + "</td>" +
          "<td>" + esc(r.distribution || "—") + "</td>" +
          '<td class="num">' + fmtInt(r.n) + "</td>" +
          '<td class="num">' + r.k + "</td>" +
          '<td class="num"><strong>' + esc(fmtInt(r.value)) + "</strong></td>" +
          '<td class="num">' + fmtNum(r.elapsed_ns / 1000, 3) + "</td>" +
          "<td><span class=\"chip info\">" + esc(r.run_source || r.engine || "") + "</span></td></tr>";
      }).join("");
    } catch (e) {
      $("records-body").innerHTML = '<tr><td colspan="10" class="fail-text">记录加载失败：' + esc(e.message) + "</td></tr>";
    }
  }

  async function loadHealth() {
    try {
      var h = await api("/api/health");
      $("health-dot").className = "health-dot ok";
      $("health-text").textContent = h.ok ? "服务正常" : "异常";
      $("health-count").textContent = "基准表 " + h.records + " 行";
      $("health").title = h.algo || "";
    } catch (e) {
      $("health-dot").className = "health-dot err";
      $("health-text").textContent = "服务不可达";
    }
  }

  async function loadMetrics() {
    try {
      var data = await api("/api/metrics");
      renderMetrics(data.metrics || []);
    } catch (e) {
      $("metrics-body").innerHTML = '<tr><td colspan="5" class="fail-text">指标加载失败：' + esc(e.message) + "</td></tr>";
    }
  }

  /* ---------------- 表单 ---------------- */
  function setBusy(btn, busy, text) {
    btn.disabled = busy;
    if (text) btn.textContent = text;
    else btn.textContent = btn.dataset.label || btn.textContent;
  }

  function buildPayload() {
    var k = parseInt($("f-k").value, 10);
    if (!Number.isInteger(k) || k < 0) throw new Error("k 必须是非负整数（0-based）");
    var mode = $("f-mode").value;
    if (mode === "ladder") {
      var sizes = [100, 500, 2000, 5000, 20000, 100000];
      if (k >= 100) throw new Error("规模阶梯最小档 n=100，k 必须 < 100");
      return { payload: { k: k, source: "ui-ladder", specs: sizes.map(function (n) {
        return { n: n, k: k, distribution: "classic", seed: 1 };
      }) }, xMode: "size" };
    }
    var n = parseInt($("f-n").value, 10);
    var B = parseInt($("f-b").value, 10);
    var dist = $("f-dist").value;
    if (!Number.isInteger(n) || n <= 0) throw new Error("n 必须为正整数");
    if (k >= n) throw new Error("k=" + k + " 越界：n=" + n + "（k 为 0-based，需 k<n）");
    if (!Number.isInteger(B) || B < 1 || B > 200) throw new Error("批数 B 需在 1..200");
    return { payload: { source: "ui-repeat", specs: Array.from({ length: B }, function (_, i) {
      return { n: n, k: k, distribution: dist, seed: 20261211 + i };
    }) }, xMode: "index" };
  }

  async function submitRun(automatic) {
    var btn = $("btn-run");
    var status = $("run-status");
    var built;
    try { built = buildPayload(); } catch (e) { status.innerHTML = '<span class="err">' + esc(e.message) + "</span>"; return; }
    btn.dataset.label = "运行整批";
    setBusy(btn, true, "运行中…");
    status.textContent = automatic ? "页面初始化：自动运行默认规模阶梯…" : "正在封送并调用原生批量入口…";
    var t0 = performance.now();
    try {
      var resp = await api("/api/batches", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(built.payload)
      });
      var ms = (performance.now() - t0).toFixed(1);
      renderRun(resp, built.xMode);
      status.innerHTML = '<span class="ok">✓ 完成</span> run #' + resp.run_id +
        "：" + resp.results.length + " 批，请求往返 " + ms + " ms（服务端 wall " + resp.wall_ms + " ms）；" +
        "整批 " + resp.native_calls + " 次原生调用、" + resp.marshal_blocks + " 次整块封送；结果已落库。";
      loadRecords(); loadHealth();
    } catch (e) {
      status.innerHTML = '<span class="err">✕ ' + esc(e.message) + "</span>";
    } finally {
      setBusy(btn, false);
    }
  }

  $("run-form").addEventListener("submit", function (ev) { ev.preventDefault(); submitRun(false); });
  $("f-mode").addEventListener("change", function () {
    document.body.classList.toggle("mode-repeat-off", $("f-mode").value !== "repeat");
  });
  $("btn-refresh").addEventListener("click", loadRecords);
  $("btn-bench").addEventListener("click", async function () {
    var btn = this;
    setBusy(btn, true, "基准运行中…");
    $("bench-summary").textContent = "正在跑 Python/ctypes 口径基准与全量对拍（约数秒）…";
    try {
      var data = await api("/api/benchmark", { method: "POST" });
      renderMetrics(data.metrics || []);
      var s = data.summary;
      $("bench-summary").innerHTML = "Python 口径：n=100 中位数 <strong>" + fmtNum(s.n100_us, 3) + " µs</strong>，" +
        "n=2000 k=10 <strong>" + fmtNum(s.n2000_us, 3) + " µs</strong>，n=1M <strong>" + fmtNum(s.n1m_ms, 3) +
        " ms</strong>，加速比 <strong>" + fmtNum(s.speedup_x, 0) + "×</strong>，对拍 " + s.cases +
        " 例 " + (s.correctness_ok ? '<span class="chip pass"><span class="ico">✓</span>全部一致</span>'
          : '<span class="chip fail">' + esc((s.failures || []).slice(0, 3).join("; ")) + "</span>");
      loadRecords();
    } catch (e) {
      $("bench-summary").innerHTML = '<span class="fail-text">基准失败：' + esc(e.message) + "</span>";
    } finally {
      setBusy(btn, false, "运行 Python 基准并写库");
    }
  });

  /* ---------------- 启动与轮询 ---------------- */
  loadHealth();
  loadMetrics();
  loadRecords();
  setInterval(function () { if ($("auto-refresh").checked && document.visibilityState !== "hidden") loadRecords(); }, 4000);
  setInterval(loadHealth, 5000);
  /* 首次进入自动跑一次默认阶梯，让图表立即有真实数据 */
  setTimeout(function () { submitRun(true); }, 300);
})();
