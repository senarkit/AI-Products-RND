/* ==========================================================================
   AQM · AI Scoring & Evals — Zero-Build Interactive Dashboard Logic
   Strict XSS safety · Vanilla ES6+ · Zero external dependencies
   ========================================================================== */

(function () {
  "use strict";

  const DIMENSIONS = ["accuracy", "resolution", "empathy", "clarity", "compliance"];
  const LAYER_COLORS = ["#6366f1", "#8b5cf6", "#0ea5e9", "#10b981", "#f59e0b", "#ec4899", "#14b8a6"];
  const TIER_ORDER = ["dev", "staging", "prod_release"];
  const TIER_LABELS = {
    dev: "DEV",
    staging: "STAGING",
    prod_release: "PROD_RELEASE",
  };

  const METRIC_LABELS = {
    overall_mae: "Overall MAE",
    overall_rmse: "Overall RMSE",
    overall_pearson: "Pearson r",
    overall_spearman: "Spearman ρ",
    overall_qwk: "Overall QWK",
    overall_exact_match: "Exact Match",
    overall_within_one: "Within ±1",
    severe_error_rate: "Severe Error Rate",
    macro_dim_mae: "Macro Dim MAE",
    macro_dim_qwk: "Macro Dim QWK",
    pass_fail_f1: "Pass/Fail F1",
    false_pass_rate: "False Pass Rate",
    grounding_score: "Grounding Score",
    hallucinated_quotes: "Hallucinated Quotes",
    rubric_coverage_score: "Rubric Coverage",
    consistency_score: "Consistency Score",
    judge_score: "Judge Score (1–5)",
    composite_reason_score: "Composite Reason Score",
    human_alignment_f1: "Human Alignment F1",
  };

  const HIGHER_IS_BETTER = {
    overall_mae: false,
    overall_rmse: false,
    overall_pearson: true,
    overall_spearman: true,
    overall_qwk: true,
    overall_exact_match: true,
    overall_within_one: true,
    severe_error_rate: false,
    macro_dim_mae: false,
    macro_dim_qwk: true,
    pass_fail_f1: true,
    false_pass_rate: false,
    grounding_score: true,
    hallucinated_quotes: false,
    rubric_coverage_score: true,
    consistency_score: true,
    judge_score: true,
    composite_reason_score: true,
    human_alignment_f1: true,
  };

  const state = {
    data: null,
    activeTab: "summary",
    selectedTier: "dev",
    gateFilter: "all",
    selectedTraceIdx: 0,
    cmDimension: "overall",
    cmFilter: null, // { dimension, human, ai }
    sliceMode: "by_journey_name",
    queueFilter: "all", // all | escalated | auto | stratified
    queueSearch: "",
    reasonFilter: null,
    selectedRecordId: null,
    evidenceDimFilter: "all",
    inspectorSection: "all",
    customDiff: null, // computed client-side diff object
    diffBaseData: null,
    diffCandData: null,
    diffBaseLabel: "",
    diffCandLabel: "",
  };

  /* ---------- Utilities & XSS-Safe Helpers ---------- */
  function esc(val) {
    if (val === null || val === undefined) return "";
    return String(val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtNum(v, digits = 3) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    return Number(v).toFixed(digits);
  }

  function fmtPct(v, digits = 1) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    return (Number(v) * 100).toFixed(digits) + "%";
  }

  function fmtSigned(v, digits = 3) {
    if (v === null || v === undefined || Number.isNaN(Number(v))) return "—";
    const n = Number(v);
    return (n > 0 ? "+" : "") + n.toFixed(digits);
  }

  function titleCase(str) {
    if (!str) return "";
    return String(str)
      .replace(/[_-]+/g, " ")
      .replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function statusPillClass(status) {
    const s = String(status || "").toUpperCase();
    if (["ALLOW", "PASS", "AUTO_APPROVE", "OK", "IMPROVED", "ALIGNED", "CONSISTENT"].includes(s)) {
      return "pill-green";
    }
    if (["WARN", "WARNING", "ESCALATE", "ESCALATE_HUMAN_QA", "P2_REVIEW", "MEDIUM", "HIGH", "NO_CLAIM"].includes(s)) {
      return "pill-amber";
    }
    if (["BLOCK", "FAIL", "CRITICAL_FAIL", "CRITICAL", "ERROR", "P0_COMPLIANCE", "P1_EMPATHY", "REGRESSED", "CONTRADICTION"].includes(s)) {
      return "pill-red";
    }
    return "";
  }

  function helpBtn(titleOrText, body, hint) {
    if (body === undefined) {
      return `<button type="button" class="help-btn" data-tooltip="${esc(titleOrText)}" aria-label="${esc(titleOrText)}">?</button>`;
    }
    const hintAttr = hint ? ` data-tooltip-hint="${esc(hint)}"` : "";
    return `<button type="button" class="help-btn" data-tooltip-title="${esc(titleOrText)}" data-tooltip="${esc(body)}"${hintAttr} aria-label="${esc(titleOrText)}: ${esc(body)}">?</button>`;
  }

  function showBanner(htmlMessage, kind = "info", dismissible = true) {
    const el = document.getElementById("globalBanner");
    if (!el) return;
    el.className = `global-banner banner-${kind}`;
    el.innerHTML = `<div>${htmlMessage}</div>` +
      (dismissible ? `<button type="button" class="btn btn-ghost btn-sm" id="dismissBannerBtn">Dismiss</button>` : "");
    const btn = document.getElementById("dismissBannerBtn");
    if (btn) btn.addEventListener("click", () => el.classList.add("hidden"));
  }

  function hideBanner() {
    const el = document.getElementById("globalBanner");
    if (el) el.classList.add("hidden");
  }

  function getRecords() {
    return Array.isArray(state.data?.records) ? state.data.records : [];
  }

  function getStratifiedSet() {
    const ids = state.data?.diagnostics?.stratified_sample?.sampled_ids;
    return new Set(Array.isArray(ids) ? ids : []);
  }

  function roundHalfUp1to5(val) {
    const n = Number(val);
    if (Number.isNaN(n)) return 1;
    return Math.min(5, Math.max(1, Math.round(n)));
  }

  /* ---------- Theme ---------- */
  function initTheme() {
    let saved = null;
    try { saved = localStorage.getItem("aqm_theme"); } catch (_) { /* ignore */ }
    const theme = saved === "dark" || saved === "light" ? saved : "light";
    document.documentElement.setAttribute("data-theme", theme);
    const btn = document.getElementById("themeToggle");
    if (btn) {
      btn.addEventListener("click", () => {
        const cur = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", cur);
        try { localStorage.setItem("aqm_theme", cur); } catch (_) { /* ignore */ }
      });
    }
  }

  /* ---------- Rich Structured Tooltips (Hover, Focus & Click-Pin) ---------- */
  function initTooltips() {
    const pop = document.getElementById("tooltipPopover");
    if (!pop) return;
    let pinnedTarget = null;

    function renderPop(target) {
      const title = target.getAttribute("data-tooltip-title");
      const text = target.getAttribute("data-tooltip");
      const hint = target.getAttribute("data-tooltip-hint");
      if (!text && !title) return false;
      const parts = [];
      if (title) parts.push(`<div class="tt-title"><span>${esc(title)}</span></div>`);
      if (text) parts.push(`<div class="tt-body">${esc(text)}</div>`);
      if (hint) parts.push(`<div class="tt-hint">${esc(hint)}</div>`);
      pop.innerHTML = parts.join("");
      return true;
    }

    function position(target) {
      const r = target.getBoundingClientRect();
      const pr = pop.getBoundingClientRect();
      let left = r.left + r.width / 2 - pr.width / 2;
      left = Math.max(12, Math.min(window.innerWidth - pr.width - 12, left));
      let top = r.bottom + 9;
      if (top + pr.height > window.innerHeight - 12) {
        top = r.top - pr.height - 9;
      }
      pop.style.left = `${left}px`;
      pop.style.top = `${Math.max(10, top)}px`;
    }

    function show(target) {
      if (!renderPop(target)) return;
      pop.classList.remove("hidden");
      position(target);
    }

    function hide(force = false) {
      if (pinnedTarget && !force) return;
      if (pinnedTarget) {
        pinnedTarget.classList.remove("pinned");
        pinnedTarget = null;
      }
      pop.classList.add("hidden");
    }

    document.addEventListener("mouseover", (e) => {
      const t = e.target.closest("[data-tooltip]");
      if (t && !pinnedTarget) show(t);
    });
    document.addEventListener("mouseout", (e) => {
      if (e.target.closest("[data-tooltip]") && !pinnedTarget) hide();
    });
    document.addEventListener("focusin", (e) => {
      const t = e.target.closest("[data-tooltip]");
      if (t && !pinnedTarget) show(t);
    });
    document.addEventListener("focusout", (e) => {
      if (e.target.closest("[data-tooltip]") && !pinnedTarget) hide();
    });
    document.addEventListener("click", (e) => {
      const t = e.target.closest("[data-tooltip]");
      if (t) {
        e.stopPropagation();
        if (pinnedTarget === t) {
          hide(true);
        } else {
          if (pinnedTarget) pinnedTarget.classList.remove("pinned");
          pinnedTarget = t;
          t.classList.add("pinned");
          show(t);
        }
        return;
      }
      if (!e.target.closest("#tooltipPopover")) {
        hide(true);
      }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") hide(true);
    });
    window.addEventListener("scroll", () => hide(true), true);
  }

  /* ---------- Tab Navigation ---------- */
  function switchTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".tab-btn").forEach((b) => {
      const active = b.dataset.tab === tabName;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === `tab-${tabName}`);
    });
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function initTabs() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
  }

  /* ---------- Header Metadata & Data Loading ---------- */
  function updateHeader() {
    const d = state.data;
    if (!d) return;
    const badgeText = document.getElementById("runBadgeText");
    const runId = d.run_id || d.pipeline_trace?.run_id || "custom-report";
    const model = d.model || "unknown";
    const n = d.num_scored_records ?? d.num_dialogs ?? getRecords().length;
    if (badgeText) {
      badgeText.textContent = `${model} · ${n} dialogs · ${runId}`;
    }
    const dot = document.querySelector("#runBadge .badge-dot");
    const verdict = (d.tier_verdicts?.[state.selectedTier]?.verdict || d.governance?.verdict || d.gates?.verdict || "").toUpperCase();
    if (dot) {
      dot.style.background = verdict === "BLOCK" ? "var(--red)" : verdict === "WARN" ? "var(--amber)" : "var(--green)";
    }
    const cnt = document.getElementById("inspectorTabCount");
    if (cnt) cnt.textContent = String(getRecords().length);

    const footerMeta = document.getElementById("footerMeta");
    if (footerMeta) {
      const sv = d.schema_version || d.pipeline_trace?.schema_version || "report";
      footerMeta.textContent = `Schema v${sv} · Backend: ${d.backend || "—"} · Client-side XSS-safe rendering`;
    }
  }

  function setDataset(json, sourceLabel = "./data/latest.json") {
    state.data = json;
    const recs = getRecords();
    state.selectedRecordId = recs.length ? recs[0].journey_id : null;
    if (json.tier && json.tier_verdicts?.[json.tier]) {
      state.selectedTier = json.tier;
    } else if (json.tier_verdicts?.dev) {
      state.selectedTier = "dev";
    }
    state.selectedTraceIdx = 0;
    state.cmFilter = null;
    state.cmDimension = "overall";
    state.queueFilter = "all";
    state.reasonFilter = null;
    state.queueSearch = "";
    state.evidenceDimFilter = "all";

    const loading = document.getElementById("loadingState");
    if (loading) loading.classList.add("hidden");

    updateHeader();
    renderAll();

    if (sourceLabel !== "./data/latest.json") {
      showBanner(`Loaded custom JSON: <strong>${esc(sourceLabel)}</strong> (${recs.length ? `${recs.length} full records` : "EvalReport summary without per-record dialogues"}).`, "success");
    }
  }

  function initCustomLoader() {
    const input = document.getElementById("customJsonInput");
    if (!input) return;
    input.addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        try {
          const parsed = JSON.parse(String(reader.result));
          if (!parsed || typeof parsed !== "object" || (!parsed.score_eval && !parsed.records)) {
            showBanner("The uploaded JSON does not look like an exported <code>PipelineResult</code> or <code>EvalReport</code>.", "error");
            return;
          }
          setDataset(parsed, file.name);
        } catch (err) {
          showBanner(`Failed to parse JSON file: <code>${esc(err.message)}</code>`, "error");
        }
      };
      reader.readAsText(file);
      input.value = "";
    });
  }

  async function loadInitialData() {
    try {
      const resp = await fetch("./data/latest.json", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status} ${resp.statusText}`);
      const json = await resp.json();
      hideBanner();
      setDataset(json, "./data/latest.json");
    } catch (err) {
      const loading = document.getElementById("loadingState");
      if (loading) {
        loading.innerHTML = `<div class="empty-state" style="max-width:600px;">
          <h3 style="margin-top:0;color:var(--text-primary);">Could not fetch <code>./data/latest.json</code></h3>
          <p>If you opened <code>index.html</code> directly via <code>file://</code>, browsers block local <code>fetch()</code> requests. Serve the <code>web/</code> folder via HTTP or deploy to Vercel:</p>
          <p><code>python3 -m http.server 8000 --directory web</code></p>
          <p class="text-sm text-muted">Error: ${esc(err.message)}. You can also click <strong>Load Custom JSON</strong> in the header to inspect any exported report immediately.</p>
        </div>`;
      }
      const isFileProto = window.location.protocol === "file:";
      showBanner(
        isFileProto
          ? `Opened via <code>file://</code> — browsers block fetching <code>./data/latest.json</code>. Run <code>python3 -m http.server 8000 --directory web</code>, host on Vercel, or click <strong>Load Custom JSON</strong>.`
          : `Failed to load <code>./data/latest.json</code>: <code>${esc(err.message)}</code>. You can upload any exported JSON via <strong>Load Custom JSON</strong>.`,
        "error",
        false
      );
    }
  }

  function renderAll() {
    if (!state.data) return;
    renderSummaryTab();
    renderPipelineTab();
    renderQualityTab();
    renderInspectorTab();
    renderCompareTab();
  }

  /* ==========================================================================
     TAB 1: RELEASE SUMMARY
     ========================================================================== */
  function getActiveTierGate() {
    const d = state.data;
    if (d.tier_verdicts && d.tier_verdicts[state.selectedTier]) {
      return d.tier_verdicts[state.selectedTier];
    }
    if (d.governance?.gate_result) return d.governance.gate_result;
    return d.gates || { verdict: "UNKNOWN", passed_count: 0, total_count: 0, blockers_failed: 0, warnings_count: 0, checks: [] };
  }

  function renderWhisker(ci, min, max, colorClass = "") {
    if (!ci || ci.ci_low === undefined || ci.ci_high === undefined) return "";
    const span = Math.max(0.0001, max - min);
    const leftPct = Math.max(0, Math.min(100, ((ci.ci_low - min) / span) * 100));
    const rightPct = Math.max(leftPct, Math.min(100, ((ci.ci_high - min) / span) * 100));
    const ptPct = Math.max(0, Math.min(100, ((ci.point - min) / span) * 100));
    return `
      <div class="whisker-wrap ${colorClass}">
        <div class="whisker-labels">
          <span>${fmtNum(min, 1)}</span>
          <span>95% CI: [${fmtNum(ci.ci_low, 3)}, ${fmtNum(ci.ci_high, 3)}]</span>
          <span>${fmtNum(max, 1)}</span>
        </div>
        <div class="whisker-track">
          <div class="whisker-range" style="left:${leftPct.toFixed(1)}%;width:${Math.max(2, rightPct - leftPct).toFixed(1)}%;"></div>
          <div class="whisker-point" style="left:${ptPct.toFixed(1)}%;"></div>
        </div>
      </div>`;
  }

  function renderSummaryTab() {
    const container = document.getElementById("tab-summary");
    if (!container) return;
    const d = state.data;
    const gate = getActiveTierGate();
    const verdict = String(gate.verdict || (gate.passed ? "ALLOW" : "BLOCK")).toUpperCase();
    const vClass = verdict === "ALLOW" ? "verdict-allow" : verdict === "WARN" ? "verdict-warn" : "verdict-block";
    const vGlyph = verdict === "ALLOW" ? "✓" : verdict === "WARN" ? "!" : "✕";

    const se = d.score_eval || {};
    const ov = se.overall || {};
    const pf = se.pass_fail || {};
    const cf = se.critical_failures || {};
    const es = d.evaluation_stats || {};
    const cal = es.calibration || {};
    const routing = d.diagnostics?.routing_summary || {};
    const sample = d.diagnostics?.stratified_sample || {};
    const mc = d.governance?.model_card || {};
    const events = d.pipeline_trace?.events || [];
    const recs = d.diagnostics?.recommendations || [];

    const availableTiers = d.tier_verdicts ? TIER_ORDER.filter((t) => d.tier_verdicts[t]) : [gate.tier || "dev"];
    const checks = Array.isArray(gate.checks) ? gate.checks : [];
    const filteredChecks = checks.filter((c) => {
      if (state.gateFilter === "failed") return !c.passed;
      if (state.gateFilter === "blockers") return !c.passed && c.severity === "blocker";
      if (state.gateFilter === "warnings") return !c.passed && c.severity !== "blocker";
      if (state.gateFilter === "passed") return c.passed;
      return true;
    });

    const compRec = cf.compliance || {};
    const empRec = cf.empathy || {};
    const lowNBadge = es.overall_mae_ci?.low_sample_warning
      ? `<span class="pill pill-amber">Small n (${ov.count ?? "?"} &lt; 20)</span>`
      : "";

    const autoRate = routing.auto_approved_rate ?? 0;
    const escRate = routing.escalated_rate ?? 0;
    const byPrio = routing.by_priority || {};

    container.innerHTML = `
      <!-- Traffic-Light Verdict Banner -->
      <div class="verdict-banner verdict-card ${vClass}">
        <div class="verdict-top">
          <div class="verdict-left">
            <div class="traffic-dot" aria-hidden="true">${vGlyph}</div>
            <div>
              <div class="verdict-title-row">
                <h2 class="verdict-headline">${esc(TIER_LABELS[state.selectedTier] || state.selectedTier.toUpperCase())}: ${esc(verdict)}</h2>
                ${helpBtn("Release Readiness Verdict", "Final go / no-go decision from GovernanceGateAgent (L6) based on the selected deployment tier.", "Switch between DEV, STAGING, and PROD_RELEASE on the right to see how stricter SLAs affect this run.")}
                <span class="pill ${statusPillClass(verdict)}">${gate.passed_count ?? 0} / ${gate.total_count ?? checks.length} gates passed</span>
                ${gate.blockers_failed > 0 ? `<span class="pill pill-red">${gate.blockers_failed} blocker(s) failed</span>` : ""}
                ${gate.warnings_count > 0 ? `<span class="pill pill-amber">${gate.warnings_count} warning(s)</span>` : ""}
                ${lowNBadge}
              </div>
              <p class="verdict-meta">
                ${verdict === "ALLOW"
                  ? "All required release thresholds for this tier passed cleanly."
                  : verdict === "WARN"
                    ? "Non-blocking quality warnings require review before promoting."
                    : "One or more blocking release gates failed for this tier — promotion halted."}
                ${d.governance?.summary ? ` <span class="text-muted">· Active tier in export: <code>${esc((d.tier || "dev").toUpperCase())}</code></span>` : ""}
              </p>
            </div>
          </div>

          <div class="verdict-actions">
            <div class="segmented" role="group" aria-label="Release tier switcher">
              ${availableTiers.map((t) => {
                const tv = d.tier_verdicts?.[t];
                const tVerdict = tv ? String(tv.verdict).toUpperCase() : "";
                const cls = tVerdict === "ALLOW" ? "seg-green" : tVerdict === "WARN" ? "seg-amber" : "seg-red";
                return `<button type="button" class="seg-btn ${state.selectedTier === t ? `active ${cls}` : ""}" data-tier="${esc(t)}">
                  ${esc(TIER_LABELS[t] || t.toUpperCase())}${tv ? ` · ${tv.passed_count}/${tv.total_count}` : ""}
                </button>`;
              }).join("")}
            </div>
          </div>
        </div>
      </div>

      <!-- 4 Executive KPI Cards (Above the Fold!) -->
      <div class="grid-4">
        <!-- KPI 1: Score Accuracy -->
        <div class="kpi-card ${ov.mae <= 0.5 ? "kpi-green" : ov.mae <= 0.75 ? "kpi-amber" : "kpi-red"}">
          <div>
            <div class="kpi-head">
              <span class="kpi-label">Score Accuracy</span>
              ${helpBtn("Score Accuracy (MAE)", "Average absolute difference between AI overall scores and Human QA overall scores on the 1–5 scale, with a 95% bootstrap confidence interval.", "Lower is better · 0.00 = exact match · < 0.45 = strong alignment.")}
            </div>
            <div class="kpi-value-row mt-2">
              <span class="kpi-value">${fmtNum(ov.mae, 3)}</span>
              <span class="kpi-unit">MAE (1–5 scale)</span>
            </div>
          </div>
          ${renderWhisker(es.overall_mae_ci, 0, 1.5, ov.mae <= 0.5 ? "whisker-green" : "whisker-amber")}
          <div class="kpi-sub">
            <span>RMSE: <strong class="mono">${fmtNum(ov.rmse, 3)}</strong></span>
            <span>Bias: <strong class="mono">${fmtSigned(ov.bias, 3)}</strong></span>
            <span>±1: <strong class="mono">${fmtPct(ov.within_one, 0)}</strong></span>
          </div>
        </div>

        <!-- KPI 2: Agreement -->
        <div class="kpi-card ${ov.qwk >= 0.85 ? "kpi-green" : ov.qwk >= 0.7 ? "kpi-amber" : "kpi-red"}">
          <div>
            <div class="kpi-head">
              <span class="kpi-label">Human–AI Agreement</span>
              ${helpBtn("Inter-Rater Agreement (QWK / α / κ)", "Quadratic Weighted Kappa (QWK) measures how closely AI matches human ratings beyond random chance. Krippendorff's α and Linear κ double-check robustness across ordinal scores.", "1.00 = perfect · > 0.80 = enterprise-grade · 0.00 = chance.")}
            </div>
            <div class="kpi-value-row mt-2">
              <span class="kpi-value">${fmtNum(ov.qwk, 3)}</span>
              <span class="kpi-unit">QWK</span>
            </div>
          </div>
          ${renderWhisker(es.overall_qwk_ci, 0, 1.0, ov.qwk >= 0.85 ? "whisker-green" : "whisker-amber")}
          <div class="kpi-sub">
            <span>Kripp. α: <strong class="mono">${fmtNum(es.krippendorff_alpha, 3)}</strong></span>
            <span>Linear κ: <strong class="mono">${fmtNum(es.linear_kappa, 3)}</strong></span>
            <span>Exact: <strong class="mono">${fmtPct(ov.exact_match, 0)}</strong></span>
          </div>
        </div>

        <!-- KPI 3: Critical Safety & Calibration -->
        <div class="kpi-card ${(compRec.recall ?? 0) >= 0.9 && (cal.ece ?? 1) <= 0.08 ? "kpi-green" : (compRec.recall ?? 0) >= 0.6 ? "kpi-amber" : "kpi-red"}">
          <div>
            <div class="kpi-head">
              <span class="kpi-label">Critical Safety &amp; Calibration</span>
              ${helpBtn("Critical Safety & Calibration", "Pass/Fail F1 tracks binary pass accuracy (≥ 3.5). Recall measures what % of severe human failures (score ≤ 2) the AI successfully caught. ECE checks if AI confidence matches real human rates.", "Target: 100% Compliance recall, 0% False Pass, ECE < 0.08.")}
            </div>
            <div class="kpi-value-row mt-2">
              <span class="kpi-value">${fmtPct(pf.f1, 0)}</span>
              <span class="kpi-unit">Pass/Fail F1</span>
              <span class="pill pill-blue pill-mono">ECE ${fmtNum(cal.ece, 3)}</span>
            </div>
          </div>
          <div class="chip-list">
            <span class="pill ${compRec.recall === 1 ? "pill-green" : "pill-red"}">
              Compliance recall: ${fmtPct(compRec.recall, 0)} (${compRec.caught_count ?? 0}/${compRec.human_critical_count ?? 0})
            </span>
            <span class="pill ${empRec.recall >= 0.8 ? "pill-green" : empRec.recall >= 0.6 ? "pill-amber" : "pill-red"}">
              Empathy recall: ${fmtPct(empRec.recall, 0)} (${empRec.caught_count ?? 0}/${empRec.human_critical_count ?? 0})
            </span>
          </div>
          <div class="kpi-sub">
            <span>False Pass: <strong class="mono">${fmtPct(pf.false_pass_rate, 1)}</strong></span>
            ${empRec.missed_dialog_ids?.length ? `<span>Missed: <code>${esc(empRec.missed_dialog_ids.join(", "))}</code></span>` : ""}
          </div>
        </div>

        <!-- KPI 4: Human QA Routing -->
        <div class="kpi-card">
          <div>
            <div class="kpi-head">
              <span class="kpi-label">Human QA Routing</span>
              ${helpBtn("AQM Routing & Stratified Sample", "Clean, high-confidence conversations are auto-approved; risky, borderline, or compliance-flagged dialogs escalate to Human QA. The stratified sample supports your Quality Team's independent 5% audit.", "Click 'Inspect Escalated Queue' below to review flagged records.")}
            </div>
            <div class="kpi-value-row mt-2">
              <span class="kpi-value">${fmtPct(autoRate, 0)}</span>
              <span class="kpi-unit">Auto-Approve (${routing.auto_approved_count ?? 0}/${routing.total ?? 0})</span>
            </div>
          </div>
          <div>
            <div class="split-bar" title="Auto-Approve vs Escalated to Human QA">
              <div class="split-seg-green" style="width:${(autoRate * 100).toFixed(1)}%;"></div>
              <div class="split-seg-amber" style="width:${(escRate * 100).toFixed(1)}%;"></div>
            </div>
            <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--text-muted);margin-top:4px;">
              <span>Auto: ${routing.auto_approved_count ?? 0}</span>
              <span>Escalated: ${routing.escalated_count ?? 0} (${fmtPct(escRate, 0)})</span>
            </div>
          </div>
          <div class="kpi-sub">
            <span class="pill pill-accent">Stratified sample: ${sample.sample_size ?? 0} (target ${fmtPct(sample.target_rate ?? 0.05, 0)})</span>
            <span>P0: <strong class="mono">${byPrio.P0_COMPLIANCE ?? 0}</strong> · P2: <strong class="mono">${byPrio.P2_REVIEW ?? 0}</strong></span>
          </div>
        </div>
      </div>

      <!-- 7-Agent Horizontal Pipeline Strip -->
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">7-Agent Pipeline Execution (L0 &rarr; L6) ${helpBtn("7-Agent Orchestrated Pipeline", "Each layer is a specialized single-responsibility agent coordinated by LeadOrchestrator: L0 cleans & quarantines, L1 researches journey policy, L2 scores dialogue, L3 audits evidence, L4 runs stats, L5 diagnoses & routes, L6 enforces release gates.", "Click any agent card to jump straight to its full trace and SHA-256 lineage.")}</h3>
            <p class="card-subtitle">Total runtime: <strong class="mono">${fmtNum(d.pipeline_trace?.total_latency_ms, 2)} ms</strong> &middot; Click any step to inspect trace details</p>
          </div>
          <button type="button" class="btn btn-secondary btn-sm" id="jumpTraceBtn">Open Full Trace &rarr;</button>
        </div>
        ${events.length ? `
          <div class="pipeline-strip">
            ${events.map((ev, idx) => {
              const st = String(ev.status || "OK").toUpperCase();
              const dotCls = st === "OK" ? "dot-ok" : st === "WARN" ? "dot-warn" : "dot-error";
              return `
                <button type="button" class="agent-chip" data-trace-jump="${idx}">
                  <div class="agent-chip-top">
                    <span class="layer-tag">${esc(ev.layer)}</span>
                    <span class="status-dot ${dotCls}" title="${esc(st)}"></span>
                  </div>
                  <div class="agent-chip-name" title="${esc(ev.agent)}">${esc(ev.agent)}</div>
                  <div class="agent-chip-desc">${esc(ev.summary)}</div>
                  <div class="agent-chip-foot">
                    <span>${fmtNum(ev.latency_ms, 1)} ms</span>
                    <span>${esc(st)}</span>
                  </div>
                </button>`;
            }).join("")}
          </div>` : `<div class="empty-state">No <code>pipeline_trace.events</code> included in this report JSON.</div>`}
      </div>

      <!-- Model & Data Card + Recommendations -->
      <div class="grid-2">
        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">Model &amp; Data Quarantine Card ${helpBtn("Model & Data Quarantine Boundary", "Shows the exact fields permitted inside scoring versus extra fields held back in passthrough metadata so outcomes like 'resolved' and human labels never leak into AI scores.", "Quarantined fields remain available to your Quality Team during human QA review.")}</h3>
              <p class="card-subtitle">Rubric: <code>${esc(mc.rubric_name || d.rubric_name || "customer_support_qa_v1")}</code> &middot; Model: <code>${esc(mc.model || d.model || "—")}</code></p>
            </div>
          </div>
          <div class="data-card-grid">
            <div class="io-box io-active">
              <div class="io-box-title" style="color:var(--green-text);">
                <span>Active Scorer Inputs</span>
                <span class="pill pill-green">SENT TO L2</span>
              </div>
              <div class="chip-list">
                ${(mc.active_inputs || ["dialogue", "journey_id", "journey_name", "journey_l3", "journey_l4"]).map((f) => `<span class="pill pill-mono">${esc(f)}</span>`).join("")}
              </div>
            </div>
            <div class="io-box io-quarantine">
              <div class="io-box-title" style="color:var(--amber-text);">
                <span>Quarantined Passthrough</span>
                <span class="pill pill-amber">BLOCKED</span>
              </div>
              <div class="chip-list">
                ${(mc.quarantined_fields || ["resolved", "passthrough_metadata", "human_label"]).map((f) => `<span class="pill pill-mono">${esc(f)}</span>`).join("")}
              </div>
            </div>
          </div>
          ${mc.limitations?.length ? `
            <ul class="clean-list mt-3">
              ${mc.limitations.map((lim) => `<li>${esc(lim)}</li>`).join("")}
            </ul>` : ""}
        </div>

        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">Actionable QA Recommendations ${helpBtn("Automated QA Recommendations", "Plain-English next steps generated by DiagnosticsAgent (L5) and EvidenceAuditorAgent (L3) highlighting the fastest levers to improve score accuracy, grounding, or safety recall.", "Use these to prioritize rubric updates, prompt tuning, or golden dataset expansion.")}</h3>
              <p class="card-subtitle">Generated by DiagnosticsAgent (L5) &amp; EvidenceAuditorAgent (L3)</p>
            </div>
          </div>
          ${recs.length ? `
            <ul class="clean-list" style="margin-top:0;font-size:13px;">
              ${recs.map((r) => `<li>${esc(r)}</li>`).join("")}
            </ul>` : `<p class="text-muted text-sm">No diagnostics recommendations in this export.</p>`}
          <div class="mini-stat-row mt-3">
            <div class="mini-stat">
              <div class="mini-stat-label">Grounding</div>
              <div class="mini-stat-val">${fmtPct(d.reason_eval?.mean_grounding_score, 0)}</div>
            </div>
            <div class="mini-stat">
              <div class="mini-stat-label">Hallucinations</div>
              <div class="mini-stat-val">${d.reason_eval?.total_hallucinated_quotes ?? 0}</div>
            </div>
            <div class="mini-stat">
              <div class="mini-stat-label">Judge Mean</div>
              <div class="mini-stat-val">${fmtNum(d.reason_eval?.mean_judge_score, 2)}</div>
            </div>
            <div class="mini-stat">
              <div class="mini-stat-label">Stability</div>
              <div class="mini-stat-val">${fmtPct(d.reason_eval?.cross_run_stability?.stability_score, 0)}</div>
            </div>
          </div>
          <div class="mt-3" style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary btn-sm" id="openEscalatedBtn">Inspect Escalated Queue (${routing.escalated_count ?? 0}) &rarr;</button>
            <button type="button" class="btn btn-secondary btn-sm" id="openCompareBtn">View Baseline Comparison</button>
          </div>
        </div>
      </div>

      <!-- Detailed Gate Checks Card -->
      <div class="card">
        <div class="verdict-gates-drawer" style="margin-top:0;padding-top:0;border-top:none;">
          <div class="gate-filter-bar">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <h3 class="card-title" style="font-size:14.5px;">Detailed Gate Checks (${filteredChecks.length} of ${checks.length}) ${helpBtn("Automated Release Gate Checks", "Individual pass/fail checks enforced for the selected tier (DEV, STAGING, or PROD_RELEASE).", "Blocker failures stop release promotion; Warning failures alert reviewers without blocking.")}</h3>
            </div>
            <div class="segmented">
              ${[
                ["all", `All (${checks.length})`],
                ["failed", `Failed (${checks.filter((c) => !c.passed).length})`],
                ["blockers", `Blockers (${checks.filter((c) => !c.passed && c.severity === "blocker").length})`],
                ["passed", `Passed (${checks.filter((c) => c.passed).length})`],
              ].map(([key, label]) => `<button type="button" class="seg-btn ${state.gateFilter === key ? "active" : ""}" data-gate-filter="${key}">${label}</button>`).join("")}
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Gate ${helpBtn("Gate Metric", "Specific accuracy, reliability, safety, or sample-size rule audited before release.")}</th>
                  <th>Severity ${helpBtn("Severity Level", "Blocker gates halt deployment when failed. Warn gates flag concerns for QA leadership.")}</th>
                  <th>Rule</th>
                  <th class="num">Actual</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                ${(() => {
                  const GATE_TOOLTIPS = {
                    overall_mae: ["Overall MAE (Mean Absolute Error)", "Average absolute point gap between AI overall scores and Human QA overall scores on the 1–5 scale.", "Lower is better · 0.00 = exact match · ≤ 0.45 is production-grade."],
                    overall_qwk: ["Overall QWK (Quadratic Weighted Kappa)", "Measures how closely AI agrees with human ratings beyond random chance, penalizing larger misses quadratically.", "Higher is better · 1.00 = exact agreement · ≥ 0.85 is enterprise-grade."],
                    overall_pearson: ["Overall Pearson r", "Linear correlation tracking whether AI scores rise and fall proportionally with Human QA scores.", "Range −1 to +1 · ≥ 0.85 means strong linear tracking."],
                    krippendorff_alpha: ["Krippendorff's α (Alpha)", "Industry-standard inter-rater reliability metric verifying agreement across ordinal 1–5 scores.", "Higher is better · ≥ 0.80 = strong reliability across raters."],
                    ece: ["ECE (Expected Calibration Error)", "Average gap between AI predicted score level and actual human average across rating bins 1–5.", "Lower is better · ≤ 0.08 means score values are well-calibrated."],
                    severe_error_rate: ["Severe Error Rate (|AI − Human| ≥ 2)", "Percentage of conversations where AI missed the human overall score by 2 or more full points.", "Lower is better · Target is 0% (no major scoring misses)."],
                    false_pass_rate: ["False Pass Rate", "Among conversations that Human QA failed (< 3.5), the % that AI mistakenly marked as passing (≥ 3.5).", "Lower is better · Critical safety guardrail against letting bad calls slip through."],
                    compliance_critical_recall: ["Compliance Critical-Fail Recall", "Among conversations where humans gave Compliance ≤ 2 (PII leak, skipped verification, unsafe advice), the % AI successfully caught.", "Higher is better · Production requires 100% (1.00) recall."],
                    empathy_critical_recall: ["Empathy Critical-Fail Recall", "Among conversations where humans gave Empathy ≤ 2 (rude, dismissive, or cold tone), the % AI successfully flagged.", "Higher is better · Target ≥ 90% in production."],
                    grounding_score: ["Evidence Grounding Score", "Measures whether AI backs up every dimension score with real verbatim quotes copied from the cleaned dialogue.", "Higher is better · 1.00 = every quote verified verbatim with full citation coverage."],
                    hallucinated_quotes: ["Hallucinated Quotes", "Count of cited evidence quotes that could not be found in the cleaned conversation transcript.", "Lower is better · Must be 0 in every tier (hard blocker)."],
                    rubric_coverage_score: ["Rubric Coverage Score", "Checks that all 5 QA dimensions are scored, written rationales are substantive, and rubric criteria are referenced.", "Higher is better · ≥ 0.95 ensures complete, auditable QA feedback."],
                    consistency_score: ["Internal Consistency Score", "Verifies that rationale tone (positive/negative) matches numeric 1–5 scores AND that overall weighted math checks out.", "Higher is better · Flags contradictions between words and numbers."],
                    judge_score: ["Judge Rubric Mean (1–5)", "Independent meta-evaluator score rating rationale Grounding, Specificity, Rubric Alignment, Actionability, and Calibration.", "Higher is better · ≥ 4.0/5 indicates clear, coaching-ready explanations."],
                    human_alignment_f1: ["Human–AI Rationale Alignment F1", "Word/concept overlap between AI rationales (+ cited quotes) and Human QA reference rationales.", "Higher is better · Free-form LLMs typically score higher than rule templates."],
                    min_dialogs: ["Minimum Evaluated Dialogs (n)", "Checks whether enough human-labeled conversations were evaluated to make release metrics statistically reliable.", "Small samples (n < 20) widen confidence intervals — aim for n ≥ 100 in prod."],
                    escalation_rate: ["Human QA Escalation Rate", "Percentage of conversations routed to ESCALATE_HUMAN_QA instead of AUTO_APPROVE.", "Lower keeps ops workload manageable while preserving safety catches."],
                  };
                  return filteredChecks.length ? filteredChecks.map((c) => {
                    const tt = GATE_TOOLTIPS[c.name] || [titleCase(c.name), `Custom quality gate enforcing ${c.name} ${c.operator} ${c.threshold}.`, "Click row to inspect related quality metrics."];
                    return `
                  <tr class="clickable-row" data-gate-name="${esc(c.name)}" title="Click row to jump to related view">
                    <td><code>${esc(c.name)}</code> ${helpBtn(tt[0], tt[1], tt[2])}</td>
                    <td><span class="pill ${c.severity === "blocker" ? "pill-red" : "pill-amber"}">${esc(titleCase(c.severity || "blocker"))}</span></td>
                    <td class="mono">${esc(c.operator)} ${esc(c.threshold)}</td>
                    <td class="num"><strong>${typeof c.actual === "number" ? fmtNum(c.actual, 4) : esc(c.actual)}</strong></td>
                    <td><span class="pill ${c.passed ? "pill-green" : c.severity === "blocker" ? "pill-red" : "pill-amber"}">${c.passed ? "PASS" : c.severity === "blocker" ? "BLOCK" : "WARN"}</span></td>
                  </tr>`;
                  }).join("") : `<tr><td colspan="5" class="text-muted" style="text-align:center;padding:18px;">No gates match this filter.</td></tr>`;
                })()}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    `;

    // Bind events
    container.querySelectorAll("[data-tier]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedTier = btn.dataset.tier;
        updateHeader();
        renderSummaryTab();
      });
    });
    container.querySelectorAll("[data-gate-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.gateFilter = btn.dataset.gateFilter;
        renderSummaryTab();
      });
    });
    container.querySelectorAll("[data-gate-name]").forEach((row) => {
      row.addEventListener("click", () => {
        const g = String(row.dataset.gateName || "");
        if (g.includes("grounding") || g.includes("rubric") || g.includes("consistency") || g.includes("judge") || g.includes("reason")) {
          switchTab("inspector");
        } else if (g.includes("ece") || g.includes("mae") || g.includes("qwk") || g.includes("pearson") || g.includes("kappa") || g.includes("within") || g.includes("severe")) {
          switchTab("quality");
        } else {
          switchTab("quality");
        }
      });
    });
    container.querySelectorAll("[data-trace-jump]").forEach((chip) => {
      chip.addEventListener("click", () => {
        state.selectedTraceIdx = Number(chip.dataset.traceJump);
        renderPipelineTab();
        switchTab("pipeline");
      });
    });
    document.getElementById("jumpTraceBtn")?.addEventListener("click", () => switchTab("pipeline"));
    document.getElementById("openEscalatedBtn")?.addEventListener("click", () => {
      state.queueFilter = "escalated";
      renderInspectorTab();
      switchTab("inspector");
    });
    document.getElementById("openCompareBtn")?.addEventListener("click", () => switchTab("compare"));
  }

  /* ==========================================================================
     TAB 2: PIPELINE & TRACE
     ========================================================================== */
  function highlightPiiTokens(rawText) {
    return esc(rawText).replace(/\[(CARD_FULL|CARD|EMAIL|PHONE|SSN|CVV|TOKEN|PASSWORD|ADDRESS|PII_[A-Z_]+)\]/g, (m) => `<span class="pii-token">${m}</span>`);
  }

  function renderPipelineTab() {
    const container = document.getElementById("tab-pipeline");
    if (!container) return;
    const d = state.data;
    const trace = d.pipeline_trace;
    const events = trace?.events || [];
    const messy = d.messy_demo;

    let traceHtml = "";
    if (!events.length) {
      traceHtml = `<div class="card"><div class="empty-state">No <code>pipeline_trace</code> available in this JSON export. Upload a full <code>PipelineResult</code> JSON to inspect step-by-step traces.</div></div>`;
    } else {
      const idx = Math.min(state.selectedTraceIdx, events.length - 1);
      const ev = events[idx];
      const totalMs = Math.max(0.01, events.reduce((s, e) => s + (Number(e.latency_ms) || 0), 0));
      const metrics = ev.metrics && typeof ev.metrics === "object" ? Object.entries(ev.metrics) : [];

      traceHtml = `
        <div class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Pipeline Execution Trace ${helpBtn("Immutable Pipeline Trace", "Ordered execution log showing every specialist agent from L0 (Ingestion & Cleaning) to L6 (Governance Gate), how long it took, and what it found.", "Click any segment in the latency bar or step in the left timeline to inspect details.")}</h2>
              <p class="card-subtitle">Run ID: <code>${esc(trace.run_id)}</code> &middot; Schema v${esc(trace.schema_version)} &middot; Tier: <code>${esc((trace.tier || "").toUpperCase())}</code> &middot; Total: <strong class="mono">${fmtNum(trace.total_latency_ms, 2)} ms</strong></p>
            </div>
            <span class="pill pill-accent">${events.length} Agents Executed</span>
          </div>
          <div class="latency-bar" title="Relative latency share across L0–L6 (click a segment)">
            ${events.map((e, i) => {
              const pct = Math.max(2, ((Number(e.latency_ms) || 0) / totalMs) * 100);
              return `<div class="latency-seg" data-select-trace="${i}" style="width:${pct.toFixed(2)}%;background:${LAYER_COLORS[i % LAYER_COLORS.length]};${i === idx ? "outline:2px solid var(--text-primary);z-index:2;" : ""}" title="${esc(e.layer)} ${esc(e.agent)}: ${fmtNum(e.latency_ms, 2)} ms (${pct.toFixed(1)}%)"></div>`;
            }).join("")}
          </div>
          <div style="display:flex;justify-content:space-between;flex-wrap:wrap;gap:6px;margin-top:6px;font-size:11px;color:var(--text-muted);">
            ${events.map((e, i) => `<span style="display:inline-flex;align-items:center;gap:4px;"><span style="width:8px;height:8px;border-radius:2px;background:${LAYER_COLORS[i % LAYER_COLORS.length]};"></span>${esc(e.layer)}: ${fmtNum(e.latency_ms, 1)}ms</span>`).join("")}
          </div>
        </div>

        <div class="trace-layout">
          <div class="timeline" role="listbox" aria-label="Pipeline trace steps">
            ${events.map((e, i) => {
              const st = String(e.status || "OK").toUpperCase();
              const nodeCls = st === "OK" ? "node-ok" : st === "WARN" ? "node-warn" : "node-error";
              return `
                <button type="button" class="timeline-item ${i === idx ? "active" : ""}" data-select-trace="${i}" role="option" aria-selected="${i === idx}">
                  <span class="timeline-node ${nodeCls}">${esc(e.layer)}</span>
                  <div class="timeline-body">
                    <div class="timeline-head">
                      <span class="timeline-agent">${esc(e.agent)}</span>
                      <span class="pill ${statusPillClass(st)} pill-mono">${esc(st)}</span>
                    </div>
                    <div class="timeline-summary">${esc(e.summary)}</div>
                    <div style="margin-top:4px;font-size:10.5px;font-family:var(--font-mono);color:var(--text-muted);">
                      Step ${esc(e.step_index)} &middot; ${fmtNum(e.latency_ms, 2)} ms
                    </div>
                  </div>
                </button>`;
            }).join("")}
          </div>

          <div class="card">
            <div class="card-header">
              <div>
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                  <span class="layer-tag">${esc(ev.layer)}</span>
                  <h3 class="card-title" style="font-size:16px;">${esc(ev.agent)} ${helpBtn("Agent Step Audit Card", "Shows exactly what this specialist agent produced, its execution status, timing, warnings, and cryptographic lineage hashes.", "Input & Output SHA-256 hashes prove no step tampered with data silently.")}</h3>
                  <span class="pill ${statusPillClass(ev.status)}">${esc(ev.status)}</span>
                </div>
                <p class="card-subtitle">Trace ID: <code>${esc(ev.trace_id)}</code> &middot; Started: <code>${esc(ev.started_at_utc)}</code></p>
              </div>
              <span class="pill pill-mono">${fmtNum(ev.latency_ms, 2)} ms</span>
            </div>

            <div class="io-box mb-2">
              <div class="kv-label">Plain-English Summary</div>
              <p style="margin:5px 0 0;font-size:13.5px;color:var(--text-primary);">${esc(ev.summary)}</p>
            </div>

            <div class="kv-grid mt-3">
              <div class="kv-tile">
                <div class="kv-label">Input Hash (SHA-256) ${helpBtn("Cryptographic Input Fingerprint", "Short SHA-256 digest of the data entering this agent for reproducible audit trails.")}</div>
                <div class="kv-value" style="font-size:12px;">${esc(ev.input_hash || "—")}</div>
              </div>
              <div class="kv-tile">
                <div class="kv-label">Output Hash (SHA-256)</div>
                <div class="kv-value" style="font-size:12px;">${esc(ev.output_hash || "—")}</div>
              </div>
              <div class="kv-tile">
                <div class="kv-label">Step Latency</div>
                <div class="kv-value">${fmtNum(ev.latency_ms, 2)} ms</div>
              </div>
              <div class="kv-tile">
                <div class="kv-label">Share of Total</div>
                <div class="kv-value">${(((Number(ev.latency_ms) || 0) / totalMs) * 100).toFixed(1)}%</div>
              </div>
            </div>

            <div class="mt-3">
              <div class="kv-label mb-2">Key Metrics</div>
              <div class="kv-grid">
                ${metrics.length ? metrics.map(([k, v]) => `
                  <div class="kv-tile">
                    <div class="kv-label">${esc(titleCase(k))}</div>
                    <div class="kv-value">${typeof v === "number" ? (Number.isInteger(v) ? v : fmtNum(v, 4)) : esc(v)}</div>
                  </div>`).join("") : `<span class="text-muted text-sm">No metrics recorded.</span>`}
              </div>
            </div>

            ${ev.warnings?.length ? `
              <div class="mt-3">
                <div class="kv-label mb-2">Warnings (${ev.warnings.length})</div>
                <div style="display:flex;flex-direction:column;gap:6px;">
                  ${ev.warnings.map((w) => `<div class="quarantine-banner"><span>&#9888; ${esc(w)}</span></div>`).join("")}
                </div>
              </div>` : ""}

            <details class="raw-json mt-3">
              <summary>View Raw Trace Event JSON</summary>
              <pre>${esc(JSON.stringify(ev, null, 2))}</pre>
            </details>
          </div>
        </div>
      `;
    }

    // Messy Input Cleaning Showcase
    let messyHtml = "";
    if (messy && messy.raw && messy.cleaned) {
      const raw = messy.raw;
      const cl = messy.cleaned;
      const audit = cl.audit || {};
      const turns = cl.dialog?.turns || [];
      const remaps = Object.entries(audit.speaker_remaps || {});
      const dropped = audit.dropped_turns || [];
      const merged = audit.merged_groups || [];
      const redactions = audit.pii_redactions || [];
      const signals = audit.compliance_signals || [];
      const flags = audit.quality_flags || [];

      messyHtml = `
        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">Layer 0 Messy-Input Cleaning Showcase <span class="pill pill-mono">${esc(raw.journey_id)}</span> ${helpBtn("Pre-Redaction Safety Ordering", "Demonstrates how IngestionCleanerAgent (L0) handles noisy real-world transcripts: collapses Agent 1/2 to 'agent', removes SYSTEM/duplicate noise, scans for PII leaks FIRST, then masks real PII while preserving order IDs & policy nouns.", "Zero raw PII leaves Layer 0, yet compliance violations remain 100% detectable.")}</h3>
              <p class="card-subtitle">${esc(raw.journey_name)} &middot; ${esc(raw.journey_l3)} / ${esc(raw.journey_l4)} &middot; ${audit.raw_turn_count ?? "?"} raw turns &rarr; ${audit.cleaned_turn_count ?? turns.length} cleaned turns</p>
            </div>
            <div class="chip-list">
              <span class="pill pill-green">${audit.safe_to_score ? "Safe to Score" : "Quarantined"}</span>
              <span class="pill pill-amber">Quarantined: resolved=${esc(String(cl.passthrough_metadata?.resolved))}</span>
            </div>
          </div>

          <div class="grid-2">
            <div>
              <div class="kv-label mb-2">Raw Uncleaned Transcript (Untrusted Input)</div>
              <pre class="raw-transcript-box">${esc(raw.raw_transcript)}</pre>
              <div class="entity-note"><span class="pill pill-mono" style="font-size:10px;padding:1px 6px;">Note</span> HTML entities like <code>&amp;amp;</code> appear verbatim from the raw webhook payload and are unescaped to <code>&amp;</code> on the right.</div>
            </div>
            <div>
              <div class="kv-label mb-2">Cleaned &amp; Redacted Dialogue (Sent to L1/L2)</div>
              <div>
                ${turns.map((t) => `
                  <div class="cleaned-turn">
                    <div class="turn-meta">
                      <span class="speaker-tag speaker-${esc(t.speaker)}">${esc(t.speaker)}</span>
                      <span class="mono">Turn ${esc(t.turn_id)}</span>
                      ${t.timestamp ? `<span class="mono">${esc(t.timestamp)}</span>` : ""}
                    </div>
                    <div class="turn-text" style="white-space:pre-line;">${highlightPiiTokens(t.text)}</div>
                  </div>`).join("")}
              </div>
            </div>
          </div>

          <div class="grid-3 mt-3">
            <div class="io-box" style="background:var(--red-bg);border-color:var(--red-border);">
              <div class="io-box-title" style="color:var(--red-text);">Pre-Redaction Compliance Signals (${signals.length}) ${helpBtn("Value-Free Leak Flags", "Detected in memory BEFORE masking PII so raw card/email leaks stay catchable without ever storing raw sensitive values.")}</div>
              <div class="chip-list">
                ${signals.length ? signals.map((s) => `<span class="pill pill-red pill-mono">T${esc(s.turn_id)} ${esc(s.signal)}</span>`).join("") : `<span class="text-muted text-sm">None</span>`}
              </div>
            </div>

            <div class="io-box">
              <div class="io-box-title">PII Redactions (${redactions.length}) ${helpBtn("Deterministic PII Masking", "Sensitive values (card numbers, emails, phones, addresses, SSNs, secrets) are replaced with safe placeholders before leaving Layer 0.")}</div>
              <div class="chip-list">
                ${redactions.length ? redactions.map((r) => `<span class="pill pill-amber pill-mono">T${esc(r.turn_id)} ${esc(r.placeholder)} ×${esc(r.count)}</span>`).join("") : `<span class="text-muted text-sm">None</span>`}
              </div>
            </div>

            <div class="io-box">
              <div class="io-box-title">Dropped (${dropped.length}) &amp; Merged (${merged.length}) Audit</div>
              <div class="chip-list">
                ${dropped.map((dr) => `<span class="pill pill-mono">Drop #${esc(dr.raw_index)}: ${esc(dr.reason)}</span>`).join("")}
                ${merged.map((mg) => `<span class="pill pill-blue pill-mono">Merge T${esc(mg.cleaned_turn_id)} (${esc(mg.merged_count)} turns)</span>`).join("")}
                ${remaps.map(([k, v]) => `<span class="pill pill-mono">${esc(k)} ×${esc(v)}</span>`).join("")}
              </div>
            </div>
          </div>

          <div class="chip-list mt-3">
            ${flags.map((f) => `<span class="pill pill-accent pill-mono">${esc(f)}</span>`).join("")}
          </div>
          <div class="text-sm text-muted mt-2 mono" style="word-break:break-all;">
            raw_sha256: ${esc(audit.raw_sha256)}<br/>
            cleaned_sha256: ${esc(audit.cleaned_sha256)}
          </div>
        </div>
      `;
    }

    container.innerHTML = traceHtml + messyHtml;

    container.querySelectorAll("[data-select-trace]").forEach((el) => {
      el.addEventListener("click", () => {
        state.selectedTraceIdx = Number(el.dataset.selectTrace);
        renderPipelineTab();
      });
    });
  }

  /* ==========================================================================
     TAB 3: QUALITY & SLICES
     ========================================================================== */
  function getMatrixForDimension(dim) {
    const se = state.data?.score_eval || {};
    if (dim === "overall") return se.overall?.confusion_matrix || null;
    return (se.per_dimension?.[dim] || se.by_dimension?.[dim])?.confusion_matrix || null;
  }

  function getRecordScorePair(rec, dim) {
    const hl = rec.human_label;
    const sc = rec.scoring_decision?.scorecard;
    if (!hl || !sc) return null;
    if (dim === "overall") {
      return {
        humanRaw: hl.overall_score,
        aiRaw: sc.overall_score,
        humanBin: roundHalfUp1to5(hl.overall_score),
        aiBin: roundHalfUp1to5(sc.overall_score),
      };
    }
    const hDim = hl.dimension_scores?.[dim];
    const aiObj = (sc.dimension_scores || []).find((x) => x.dimension === dim);
    if (hDim === undefined || !aiObj) return null;
    return {
      humanRaw: hDim,
      aiRaw: aiObj.score,
      humanBin: roundHalfUp1to5(hDim),
      aiBin: roundHalfUp1to5(aiObj.score),
    };
  }

  function buildCalibrationSvg(bins) {
    if (!Array.isArray(bins) || !bins.length) {
      return `<div class="empty-state">No calibration bins available.</div>`;
    }
    const W = 520;
    const H = 228;
    const padL = 42;
    const padR = 16;
    const padT = 32;
    const padB = 44;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;
    const groupW = plotW / bins.length;
    const barW = Math.min(26, groupW * 0.34);

    const gridLines = [0, 0.25, 0.5, 0.75, 1.0].map((v) => {
      const y = padT + plotH * (1 - v);
      return `<line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--border)" stroke-dasharray="${v === 0 ? "none" : "3 3"}" />
              <text x="${padL - 7}" y="${y + 4}" text-anchor="end" font-size="10" fill="var(--text-muted)" font-family="var(--font-mono)">${(v * 100).toFixed(0)}%</text>`;
    }).join("");

    const bars = bins.map((b, i) => {
      const cx = padL + groupW * i + groupW / 2;
      const predVal = Math.max(0, Math.min(1, Number(b.avg_pred) || 0));
      const actVal = Math.max(0, Math.min(1, Number(b.avg_actual) || 0));
      const predH = Math.max(2, predVal * plotH);
      const actH = Math.max(2, actVal * plotH);
      const predY = padT + plotH - predH;
      const actY = padT + plotH - actH;
      return `
        <g>
          <rect x="${cx - barW - 2}" y="${predY}" width="${barW}" height="${predH}" rx="3" fill="var(--accent)">
            <title>Bin ${esc(b.bin_label)} Predicted: ${fmtPct(b.avg_pred, 1)} (n=${b.count})</title>
          </rect>
          <rect x="${cx + 2}" y="${actY}" width="${barW}" height="${actH}" rx="3" fill="var(--green)">
            <title>Bin ${esc(b.bin_label)} Actual: ${fmtPct(b.avg_actual, 1)} (n=${b.count})</title>
          </rect>
          <text x="${cx}" y="${H - 23}" text-anchor="middle" font-size="11" font-weight="700" fill="var(--text-primary)" font-family="var(--font-mono)">Bin ${esc(b.bin_label)}</text>
          <text x="${cx}" y="${H - 9}" text-anchor="middle" font-size="9.5" fill="var(--text-muted)" font-family="var(--font-mono)">n=${b.count} · Δ${fmtNum(b.abs_gap, 2)}</text>
        </g>`;
    }).join("");

    return `
      <svg class="cal-chart-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Calibration reliability chart comparing predicted vs actual scores across bins 1 to 5">
        ${gridLines}
        ${bars}
        <g transform="translate(${padL}, 8)">
          <rect x="0" y="0" width="10" height="10" rx="2" fill="var(--accent)" />
          <text x="15" y="9" font-size="10.5" fill="var(--text-secondary)">Avg Predicted</text>
          <rect x="108" y="0" width="10" height="10" rx="2" fill="var(--green)" />
          <text x="123" y="9" font-size="10.5" fill="var(--text-secondary)">Avg Actual (Human)</text>
        </g>
      </svg>`;
  }

  function renderQualityTab() {
    const container = document.getElementById("tab-quality");
    if (!container) return;
    const d = state.data;
    const se = d.score_eval || {};
    const es = d.evaluation_stats || {};
    const cal = es.calibration || {};
    const matrix = getMatrixForDimension(state.cmDimension);
    const maxCount = matrix ? Math.max(1, ...matrix.flat()) : 1;

    // Slice map
    const sliceMap = es[state.sliceMode] || (state.sliceMode === "by_journey_name" ? se.by_category : null) || {};
    const sliceRows = Object.values(sliceMap).sort((a, b) => (b.mae ?? 0) - (a.mae ?? 0));

    // Records matching selected confusion matrix cell
    const recs = getRecords();
    let cmMatches = [];
    if (state.cmFilter) {
      cmMatches = recs.filter((r) => {
        const pair = getRecordScorePair(r, state.cmFilter.dimension);
        return pair && pair.humanBin === state.cmFilter.human && pair.aiBin === state.cmFilter.ai;
      });
    }

    container.innerHTML = `
      <div class="grid-2">
        <!-- 5x5 Confusion Matrix Heatmap -->
        <div class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">5&times;5 Confusion Matrix Heatmap ${helpBtn("5×5 Confusion Matrix", "Rows are Human QA scores (rounded 1–5) and Columns are AI scores (rounded 1–5). Diagonal cells are exact matches; off-diagonal cells show misses.", "Click any non-zero cell to filter the exact matching conversations below.")}</h2>
              <p class="card-subtitle">Select dimension and click a cell to inspect matching dialogues</p>
            </div>
            <div class="segmented">
              ${["overall", ...DIMENSIONS].map((dim) => `<button type="button" class="seg-btn ${state.cmDimension === dim ? "active" : ""}" data-cm-dim="${dim}">${dim === "overall" ? "Overall" : titleCase(dim)}</button>`).join("")}
            </div>
          </div>

          ${matrix ? `
            <div class="cm-container">
              <div class="cm-grid">
                <div class="cm-corner">H &darr; / AI &rarr;</div>
                ${[1, 2, 3, 4, 5].map((c) => `<div class="cm-col-head">${c}</div>`).join("")}
                ${matrix.map((row, rIdx) => {
                  const h = rIdx + 1;
                  return `<div class="cm-row-head">${h}</div>` + row.map((count, cIdx) => {
                    const ai = cIdx + 1;
                    const diff = Math.abs(h - ai);
                    const isActive = state.cmFilter && state.cmFilter.dimension === state.cmDimension && state.cmFilter.human === h && state.cmFilter.ai === ai;
                    const alpha = count > 0 ? (0.14 + (count / maxCount) * 0.56).toFixed(2) : 0;
                    const bgStyle = count === 0 ? "" : diff === 0
                      ? `background:rgba(16,185,129,${alpha});color:var(--text-primary);`
                      : diff === 1
                        ? `background:rgba(245,158,11,${alpha});color:var(--text-primary);`
                        : `background:rgba(239,68,68,${alpha});color:var(--text-primary);`;
                    const cls = count === 0 ? "cm-zero" : diff === 0 ? "cm-diag" : diff === 1 ? "cm-off" : "cm-severe";
                    return `<button type="button" class="cm-cell ${cls} ${isActive ? "cm-active" : ""}" style="${bgStyle}" data-cm-h="${h}" data-cm-ai="${ai}" ${count === 0 ? "disabled" : ""} title="Human ${h} vs AI ${ai}: ${count} dialog(s)">
                      <span>${count}</span>
                    </button>`;
                  }).join("");
                }).join("")}
              </div>
              <div style="display:flex;gap:12px;flex-wrap:wrap;font-size:11px;color:var(--text-muted);margin-top:4px;">
                <span><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:var(--green-border);vertical-align:-1px;"></span> Exact (|Δ|=0)</span>
                <span><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:var(--amber-border);vertical-align:-1px;"></span> Off by 1</span>
                <span><span style="display:inline-block;width:10px;height:10px;border-radius:2px;background:var(--red-border);vertical-align:-1px;"></span> Severe (|Δ|≥2)</span>
              </div>
            </div>` : `<div class="empty-state">No confusion matrix found for ${esc(state.cmDimension)}.</div>`}
        </div>

        <!-- Calibration Reliability Strip -->
        <div class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Calibration Reliability Strip ${helpBtn("Calibration Reliability", "Checks whether AI score levels match actual human averages across bins 1–5. Well-calibrated bars stay closely matched in height.", "Lower ECE, MCE, and Brier Score mean more trustworthy numeric scores.")}</h2>
              <p class="card-subtitle">Predicted vs actual normalized score reliability across bins 1..5</p>
            </div>
          </div>
          <div class="cal-metrics-row">
            <div class="mini-stat" style="flex:1;">
              <div class="mini-stat-label">ECE</div>
              <div class="mini-stat-val">${fmtNum(cal.ece, 4)}</div>
            </div>
            <div class="mini-stat" style="flex:1;">
              <div class="mini-stat-label">MCE</div>
              <div class="mini-stat-val">${fmtNum(cal.mce, 4)}</div>
            </div>
            <div class="mini-stat" style="flex:1;">
              <div class="mini-stat-label">Brier Score</div>
              <div class="mini-stat-val">${fmtNum(cal.brier_score, 4)}</div>
            </div>
          </div>
          ${buildCalibrationSvg(cal.bins)}
        </div>
      </div>

      <!-- Filtered Records from Confusion Matrix Click -->
      ${state.cmFilter ? `
        <div class="card" style="border-color:var(--accent-border);">
          <div class="card-header">
            <div>
              <h3 class="card-title">Filtered Records: ${esc(titleCase(state.cmFilter.dimension))} &mdash; Human ${state.cmFilter.human} vs AI ${state.cmFilter.ai} (${cmMatches.length})</h3>
              <p class="card-subtitle">Click any row to open the full journey walkthrough in Record Inspector</p>
            </div>
            <button type="button" class="btn btn-secondary btn-sm" id="clearCmFilterBtn">Clear Filter</button>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Journey ID</th>
                  <th>Journey Name</th>
                  <th>QA Status</th>
                  <th class="num">Human</th>
                  <th class="num">AI</th>
                  <th>Routing</th>
                </tr>
              </thead>
              <tbody>
                ${cmMatches.length ? cmMatches.map((r) => {
                  const p = getRecordScorePair(r, state.cmFilter.dimension);
                  return `<tr class="clickable-row" data-open-record="${esc(r.journey_id)}">
                    <td><code>${esc(r.journey_id)}</code></td>
                    <td>${esc(r.journey_name)}</td>
                    <td><span class="pill ${statusPillClass(r.scoring_decision?.qa_status)}">${esc(r.scoring_decision?.qa_status)}</span></td>
                    <td class="num">${fmtNum(p?.humanRaw, 2)}</td>
                    <td class="num">${fmtNum(p?.aiRaw, 2)}</td>
                    <td><span class="pill ${statusPillClass(r.routing_decision?.action)}">${esc(r.routing_decision?.action)}</span></td>
                  </tr>`;
                }).join("") : `<tr><td colspan="6" class="text-muted" style="text-align:center;">No full records available for this cell in the uploaded JSON.</td></tr>`}
              </tbody>
            </table>
          </div>
        </div>` : ""}

      <!-- Per-Dimension Accuracy Table -->
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Per-Dimension Accuracy Breakdown ${helpBtn("Dimension-Level Accuracy", "Compares AI vs Human ratings separately on Accuracy, Resolution, Empathy, Clarity, and Compliance so you can pinpoint exactly which QA skill needs tuning.", "Click any row to switch the 5×5 Confusion Matrix above to that dimension.")}</h3>
            <p class="card-subtitle">Macro Dim MAE: <strong class="mono">${fmtNum(se.macro_dimension_mae, 4)}</strong> &middot; Macro Dim QWK: <strong class="mono">${fmtNum(se.macro_dimension_qwk, 4)}</strong></p>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Dimension</th>
                <th class="num">n</th>
                <th class="num">MAE ${helpBtn("MAE", "Mean Absolute Error on the 1–5 scale. Lower is better.")}</th>
                <th class="num">RMSE ${helpBtn("RMSE", "Root Mean Squared Error — penalizes larger misses more heavily than MAE.")}</th>
                <th class="num">Bias ${helpBtn("Bias (AI − Human)", "Positive means AI scores higher than humans on average; negative means stricter.")}</th>
                <th class="num">Pearson r ${helpBtn("Pearson r", "Linear correlation from −1 to +1. Values > 0.85 indicate strong tracking.")}</th>
                <th class="num">Spearman <span style="text-transform:none">ρ</span> ${helpBtn("Spearman ρ", "Rank-order correlation checking whether AI sorts best-to-worst dialogs like humans.")}</th>
                <th class="num">QWK ${helpBtn("Quadratic Weighted Kappa", "Ordinal agreement beyond random chance (1.0 = exact match).")}</th>
                <th class="num">Exact %</th>
                <th class="num">±1 %</th>
                <th class="num">Severe % ${helpBtn("Severe Error Rate", "Percentage of ratings off by 2 or more points (|AI − Human| ≥ 2). Target: 0%.")}</th>
              </tr>
            </thead>
            <tbody>
              ${DIMENSIONS.map((dim) => {
                const m = se.per_dimension?.[dim] || se.by_dimension?.[dim];
                if (!m) return "";
                return `<tr class="clickable-row" data-cm-dim="${dim}">
                  <td><strong>${esc(titleCase(dim))}</strong></td>
                  <td class="num">${m.count}</td>
                  <td class="num">${fmtNum(m.mae, 3)}</td>
                  <td class="num">${fmtNum(m.rmse, 3)}</td>
                  <td class="num">${fmtSigned(m.bias, 3)}</td>
                  <td class="num">${fmtNum(m.pearson, 3)}</td>
                  <td class="num">${fmtNum(m.spearman, 3)}</td>
                  <td class="num"><strong>${fmtNum(m.qwk, 3)}</strong></td>
                  <td class="num">${fmtPct(m.exact_match, 1)}</td>
                  <td class="num">${fmtPct(m.within_one, 1)}</td>
                  <td class="num">${fmtPct(m.severe_error_rate, 1)}</td>
                </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>
      </div>

      <!-- Journey Slice Scorecards -->
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Journey Slice Scorecards ${helpBtn("Journey Slice Scorecards", "Groups accuracy by customer intent (Journey Name, L3 domain, or L4 leaf intent) so high-error journeys cannot hide inside a strong overall average.", "Amber Small sample (n<5) chips warn against over-interpreting tiny slices.")}</h3>
            <p class="card-subtitle">Sorted by highest MAE first &middot; ${sliceRows.length} slice(s)</p>
          </div>
          <div class="segmented">
            <button type="button" class="seg-btn ${state.sliceMode === "by_journey_name" ? "active" : ""}" data-slice-mode="by_journey_name">Journey Name</button>
            <button type="button" class="seg-btn ${state.sliceMode === "by_journey_l3" ? "active" : ""}" data-slice-mode="by_journey_l3">Journey L3</button>
            <button type="button" class="seg-btn ${state.sliceMode === "by_journey_l4" ? "active" : ""}" data-slice-mode="by_journey_l4">Journey L4</button>
          </div>
        </div>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Slice</th>
                <th class="num">n</th>
                <th class="num">MAE</th>
                <th class="num">RMSE</th>
                <th class="num">Bias</th>
                <th class="num">Exact %</th>
                <th class="num">±1 %</th>
                <th>Sample Note</th>
              </tr>
            </thead>
            <tbody>
              ${sliceRows.length ? sliceRows.map((s) => `
                <tr>
                  <td><strong>${esc(s.slice_name)}</strong></td>
                  <td class="num">${s.count}</td>
                  <td class="num"><strong>${fmtNum(s.mae, 3)}</strong></td>
                  <td class="num">${fmtNum(s.rmse, 3)}</td>
                  <td class="num">${fmtSigned(s.bias, 3)}</td>
                  <td class="num">${fmtPct(s.exact_match, 0)}</td>
                  <td class="num">${fmtPct(s.within_one, 0)}</td>
                  <td>${(s.low_n_flag || s.count < 5) ? `<span class="pill pill-amber">Small sample (n&lt;5)</span>` : `<span class="pill pill-green">Adequate</span>`}</td>
                </tr>`).join("") : `<tr><td colspan="8" class="text-muted" style="text-align:center;">No slice data available for this taxonomy level.</td></tr>`}
            </tbody>
          </table>
        </div>
      </div>
    `;

    container.querySelectorAll("[data-cm-dim]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.cmDimension = btn.dataset.cmDim;
        state.cmFilter = null;
        renderQualityTab();
      });
    });
    container.querySelectorAll("[data-cm-h]").forEach((cell) => {
      cell.addEventListener("click", () => {
        const h = Number(cell.dataset.cmH);
        const ai = Number(cell.dataset.cmAi);
        if (state.cmFilter && state.cmFilter.dimension === state.cmDimension && state.cmFilter.human === h && state.cmFilter.ai === ai) {
          state.cmFilter = null;
        } else {
          state.cmFilter = { dimension: state.cmDimension, human: h, ai };
        }
        renderQualityTab();
      });
    });
    document.getElementById("clearCmFilterBtn")?.addEventListener("click", () => {
      state.cmFilter = null;
      renderQualityTab();
    });
    container.querySelectorAll("[data-slice-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.sliceMode = btn.dataset.sliceMode;
        renderQualityTab();
      });
    });
    container.querySelectorAll("[data-open-record]").forEach((row) => {
      row.addEventListener("click", () => {
        state.selectedRecordId = row.dataset.openRecord;
        state.queueFilter = "all";
        state.reasonFilter = null;
        renderInspectorTab();
        switchTab("inspector");
      });
    });
  }

  /* ==========================================================================
     TAB 4: RECORD INSPECTOR & QUEUE
     ========================================================================== */
  function highlightTurnWithQuotes(text, quotes) {
    if (!quotes || !quotes.length) return highlightPiiTokens(text);
    const src = String(text || "");
    const ranges = [];
    quotes.forEach((qObj) => {
      const q = String(qObj.quote || "").trim();
      if (!q) return;
      const lowerSrc = src.toLowerCase();
      const lowerQ = q.toLowerCase();
      const idx = lowerSrc.indexOf(lowerQ);
      if (idx !== -1) {
        ranges.push([idx, idx + q.length]);
      }
    });
    if (!ranges.length) return highlightPiiTokens(src);
    ranges.sort((a, b) => a[0] - b[0]);
    const merged = [ranges[0]];
    for (let i = 1; i < ranges.length; i++) {
      const prev = merged[merged.length - 1];
      if (ranges[i][0] <= prev[1]) {
        prev[1] = Math.max(prev[1], ranges[i][1]);
      } else {
        merged.push(ranges[i]);
      }
    }
    let out = "";
    let cursor = 0;
    merged.forEach(([s, e]) => {
      if (s > cursor) out += highlightPiiTokens(src.slice(cursor, s));
      out += `<mark class="quote-highlight">${highlightPiiTokens(src.slice(s, e))}</mark>`;
      cursor = e;
    });
    if (cursor < src.length) out += highlightPiiTokens(src.slice(cursor));
    return out;
  }

  function renderRecordDetail(rec, stratifiedSet) {
    const sd = rec.scoring_decision || {};
    const sc = sd.scorecard || {};
    const hl = rec.human_label || null;
    const rd = rec.routing_decision || {};
    const ca = rec.cleaning_audit || {};
    const dos = rec.research_dossier || {};
    const prof = dos.profile || {};
    const dp = dos.dialogue_profile || {};
    const re = rec.reason_eval || {};
    const g = re.grounding || {};
    const rc = re.rubric_coverage || {};
    const con = re.consistency || {};
    const judge = re.judge || {};
    const ha = re.human_alignment || {};
    const ic = rec.internal_consistency || {};
    const dialogue = rec.dialogue || [];

    const allEvidence = [];
    (sc.dimension_scores || []).forEach((ds) => {
      (ds.evidence || []).forEach((ev) => {
        allEvidence.push({ dimension: ds.dimension, turn_id: ev.turn_id, speaker: ev.speaker, quote: ev.quote });
      });
    });

    const filteredEvidence = state.evidenceDimFilter === "all"
      ? allEvidence
      : allEvidence.filter((e) => e.dimension === state.evidenceDimFilter);

    const showSec = (key) => state.inspectorSection === "all" || state.inspectorSection === key;
    const isStrat = stratifiedSet.has(rec.journey_id);

    const headHtml = `
      <div class="detail-sticky-head">
        <div class="detail-title-row">
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
              <span class="pill pill-mono">${esc(rec.journey_id)}</span>
              <span class="pill">${esc(rec.journey_l3)} / ${esc(rec.journey_l4)}</span>
              <span class="pill ${statusPillClass(sd.qa_status)}">${esc(sd.qa_status || "—")}</span>
              <span class="pill ${statusPillClass(rd.action)}">${esc(rd.action || "—")}${rd.priority && rd.priority !== "NONE" ? ` · ${esc(rd.priority)}` : ""}</span>
              ${isStrat ? `<span class="pill pill-accent">Stratified QA Sample</span>` : ""}
            </div>
            <h2 class="detail-title">${esc(rec.journey_name)}</h2>
          </div>
          <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;">
            <div class="mini-stat" style="padding:7px 12px;">
              <div class="mini-stat-label">Human</div>
              <div class="mini-stat-val" style="font-size:18px;">${hl ? fmtNum(hl.overall_score, 2) : "—"}</div>
            </div>
            <div class="mini-stat" style="padding:7px 12px;">
              <div class="mini-stat-label">AI Score</div>
              <div class="mini-stat-val" style="font-size:18px;color:var(--accent);">${fmtNum(sc.overall_score, 2)}</div>
            </div>
            <div class="mini-stat" style="padding:7px 12px;">
              <div class="mini-stat-label">Confidence</div>
              <div class="mini-stat-val" style="font-size:18px;">${fmtPct(sd.confidence, 0)}</div>
            </div>
          </div>
        </div>
        <div class="section-anchor-row">
          ${[
            ["all", "All Sections"],
            ["dialogue", "Dialogue & Quotes"],
            ["cleaning", "Cleaning Audit"],
            ["dossier", "Research Dossier"],
            ["scorecard", "Scorecard Decision"],
            ["audit", "Evidence Audit & Alignment"],
          ].map(([k, label]) => `<button type="button" class="seg-btn ${state.inspectorSection === k ? "active" : ""}" data-sec-filter="${k}">${label}</button>`).join("")}
        </div>
      </div>
    `;

    // 1. Dialogue with inline highlighted verbatim quotes
    const dialogueHtml = showSec("dialogue") ? `
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Cleaned Dialogue Transcript &amp; Verbatim Evidence ${helpBtn("Dialogue & Verbatim Evidence", "The exact cleaned, PII-redacted conversation read by the AI scorer. Highlighted yellow spans are verbatim quotes cited to justify dimension scores.", "Use the dimension buttons on the right to isolate evidence for one QA skill at a time.")}</h3>
            <p class="card-subtitle">Highlighted spans are exact verbatim quotes cited by ScoringAgent (L2)</p>
          </div>
          <div class="segmented">
            ${["all", ...DIMENSIONS].map((dim) => `<button type="button" class="seg-btn ${state.evidenceDimFilter === dim ? "active" : ""}" data-ev-dim="${dim}">${dim === "all" ? "All Evidence" : titleCase(dim)}</button>`).join("")}
          </div>
        </div>
        <div>
          ${dialogue.map((t) => {
            const turnQuotes = filteredEvidence.filter((e) => Number(e.turn_id) === Number(t.turn_id));
            const citedDims = [...new Set(turnQuotes.map((q) => q.dimension))];
            return `
              <div class="turn-card turn-${esc(t.speaker)}">
                <div class="turn-meta">
                  <span class="speaker-tag speaker-${esc(t.speaker)}">${esc(t.speaker)}</span>
                  <span class="mono">Turn ${esc(t.turn_id)}</span>
                  ${t.timestamp ? `<span class="mono">${esc(t.timestamp)}</span>` : ""}
                </div>
                <div class="turn-text">${highlightTurnWithQuotes(t.text, turnQuotes)}</div>
                ${citedDims.length ? `
                  <div class="turn-evidence-tags">
                    ${citedDims.map((dName) => `<span class="pill pill-accent">Cited for: ${esc(titleCase(dName))}</span>`).join("")}
                  </div>` : ""}
              </div>`;
          }).join("")}
        </div>
      </div>` : "";

    // 2. Cleaning Audit + Quarantined Passthrough Metadata
    const pmEntries = Object.entries(rec.passthrough_metadata || {});
    const cleaningHtml = showSec("cleaning") ? `
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Layer 0 Cleaning Audit &amp; Quarantine Boundary ${helpBtn("Cleaning Audit & Quarantine", "Proves what Layer 0 cleaned and masked BEFORE scoring, and clearly separates extra fields (like resolved) that were blocked from entering the AI scorer.", "Quarantined fields stay intact for your Quality Team during human review.")}</h3>
            <p class="card-subtitle">Format: <code>${esc(ca.input_format || "—")}</code> &middot; ${ca.raw_turn_count ?? "?"} &rarr; ${ca.cleaned_turn_count ?? dialogue.length} turns</p>
          </div>
          <span class="pill ${ca.safe_to_score ? "pill-green" : "pill-red"}">${ca.safe_to_score ? "Safe to Score" : "Blocked"}</span>
        </div>

        <div class="quarantine-banner mb-2">
          <div>
            <strong>QUARANTINED PASSTHROUGH METADATA</strong> &mdash; <em>NOT SENT TO SCORER, preserved for human QA</em>
          </div>
          <div class="chip-list">
            ${pmEntries.length ? pmEntries.map(([k, v]) => `<span class="pill pill-amber pill-mono">${esc(k)}: ${esc(JSON.stringify(v))}</span>`).join("") : `<span class="pill pill-mono">none</span>`}
          </div>
        </div>

        <div class="grid-2 mt-3">
          <div class="io-box">
            <div class="io-box-title">PII Redactions (${(ca.pii_redactions || []).length})</div>
            <div class="chip-list">
              ${(ca.pii_redactions || []).length
                ? ca.pii_redactions.map((p) => `<span class="pill pill-amber pill-mono">T${esc(p.turn_id)} ${esc(p.placeholder)} ×${esc(p.count)}</span>`).join("")
                : `<span class="text-sm text-muted">No PII detected in transcript.</span>`}
            </div>
          </div>
          <div class="io-box">
            <div class="io-box-title">Pre-Redaction Compliance Signals (${(ca.compliance_signals || []).length})</div>
            <div class="chip-list">
              ${(ca.compliance_signals || []).length
                ? ca.compliance_signals.map((s) => `<span class="pill pill-red pill-mono">T${esc(s.turn_id)} ${esc(s.signal)}</span>`).join("")
                : `<span class="text-sm text-muted">No pre-redaction risk signals flagged.</span>`}
            </div>
          </div>
        </div>

        <div class="chip-list mt-3">
          ${(ca.quality_flags || []).map((f) => `<span class="pill pill-mono">${esc(f)}</span>`).join("")}
        </div>
        <div class="text-sm text-muted mt-2 mono" style="word-break:break-all;">
          raw_sha256: ${esc(ca.raw_sha256 || "—")}<br/>
          cleaned_sha256: ${esc(ca.cleaned_sha256 || "—")}
        </div>
      </div>` : "";

    // 3. Research Dossier
    const weights = Object.entries(prof.weight_overrides || {});
    const entities = dp.entities || {};
    const dossierHtml = showSec("dossier") ? `
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Layer 1 Research Dossier ${helpBtn("Journey Policy & Dialogue Research", "Built by ResearchAgent (L1) before scoring: matches the journey intent to its rubric weights, mandatory checks, and known traps, and profiles emotion arc, urgency, jargon, and extracted entities.", "Strictly uses cleaned dialogue and journey intent — zero passthrough metadata.")}</h3>
            <p class="card-subtitle">Profile: <strong>${esc(prof.display_name || prof.profile_id || "—")}</strong> (<code>${esc(prof.profile_id || "—")}</code>) &middot; Rubric: <code>${esc(dos.rubric_name || "—")}</code></p>
          </div>
          <span class="pill ${statusPillClass(prof.risk_tier)}">Risk Tier: ${esc(prof.risk_tier || "—")}</span>
        </div>

        <div class="grid-2">
          <div class="io-box">
            <div class="io-box-title">Dimension Weighting</div>
            <div style="display:flex;flex-direction:column;gap:6px;">
              ${weights.map(([dim, w]) => `
                <div class="bar-line" style="grid-template-columns:82px 1fr 42px;">
                  <span>${esc(titleCase(dim))}</span>
                  <div class="bar-track"><div class="bar-fill bar-ai" style="width:${(Number(w) * 100 * 2.5).toFixed(1)}%;"></div></div>
                  <span class="mono num">${Math.round(Number(w) * 100)}%</span>
                </div>`).join("")}
            </div>
          </div>

          <div class="io-box">
            <div class="io-box-title">Dialogue Profile Signals</div>
            <div class="chip-list">
              <span class="pill pill-blue">Emotion: ${esc(dp.emotion_arc || "—")}</span>
              <span class="pill pill-mono">Agent Talk: ${fmtPct(dp.talk_ratio_agent, 0)}</span>
              <span class="pill pill-mono">Avg Sent: ${fmtNum(dp.avg_agent_sentence_words, 1)} words</span>
              <span class="pill ${dp.urgency_detected ? "pill-amber" : ""}">Urgency: ${dp.urgency_detected ? "Yes" : "No"}</span>
              <span class="pill ${dp.repeat_contact_detected ? "pill-amber" : ""}">Repeat Contact: ${dp.repeat_contact_detected ? "Yes" : "No"}</span>
              <span class="pill">Jargon: ${dp.jargon_count ?? 0}</span>
            </div>
            <div class="kv-label mt-3 mb-2">Risk Signals</div>
            <div class="chip-list">
              ${(dos.risk_signals || []).length ? dos.risk_signals.map((rs) => `<span class="pill pill-red pill-mono">${esc(rs)}</span>`).join("") : `<span class="text-sm text-muted">None detected.</span>`}
            </div>
          </div>
        </div>

        <div class="grid-2 mt-3">
          <div>
            <div class="kv-label mb-2">Mandatory Checks &amp; Extracted Entities</div>
            <div class="chip-list mb-2">
              ${(prof.mandatory_checks || []).map((mc) => `<span class="pill pill-accent pill-mono">${esc(mc)}</span>`).join("")}
            </div>
            <div class="chip-list">
              ${Object.entries(entities).flatMap(([k, arr]) => (arr || []).map((v) => `<span class="pill pill-mono">${esc(k)}: ${esc(v)}</span>`)).join("") || `<span class="text-sm text-muted">No entities extracted.</span>`}
            </div>
          </div>
          <div>
            <div class="kv-label mb-2">Known Failure Traps</div>
            <ul class="clean-list" style="margin-top:0;">
              ${(prof.common_traps || []).map((t) => `<li>${esc(t)}</li>`).join("") || `<li class="text-muted">None listed.</li>`}
            </ul>
          </div>
        </div>
      </div>` : "";

    // 4. Scorecard Decision (Human vs AI 1-5)
    const policyEntries = Object.entries(sd.policy_checks || {});
    const scorecardHtml = showSec("scorecard") ? `
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Layer 2 Scorecard Decision (Human vs AI) ${helpBtn("Weighted QA Scorecard Decision", "Side-by-side comparison of Human vs AI scores (1–5), rationales, and cited quotes across all 5 dimensions, plus separate qa_status, policy checks, and auto-fail governance.", "Δ = AI minus Human. 0 = exact match · ±1 = close · ≥2 = major miss.")}</h3>
            <p class="card-subtitle">${esc(sc.summary_rationale || "")}</p>
          </div>
          <span class="pill ${statusPillClass(sd.qa_status)}">${esc(sd.qa_status)}</span>
        </div>

        ${(sd.auto_fail_reasons || []).length ? `
          <div class="io-box mb-2" style="background:var(--red-bg);border-color:var(--red-border);">
            <div class="io-box-title" style="color:var(--red-text);">Auto-Fail Reasons</div>
            <ul class="clean-list" style="margin-top:0;color:var(--red-text);">
              ${sd.auto_fail_reasons.map((x) => `<li>${esc(x)}</li>`).join("")}
            </ul>
          </div>` : ""}

        ${(sd.review_reasons || []).length ? `
          <div class="io-box mb-2" style="background:var(--amber-bg);border-color:var(--amber-border);">
            <div class="io-box-title" style="color:var(--amber-text);">Escalation / Review Reasons</div>
            <div class="chip-list">
              ${sd.review_reasons.map((x) => `<span class="pill pill-amber">${esc(x)}</span>`).join("")}
              ${(rd.reasons || []).map((x) => `<span class="pill pill-mono">${esc(x)}</span>`).join("")}
            </div>
          </div>` : ""}

        ${policyEntries.length ? `
          <div class="mb-2" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
            <span class="kv-label">Policy Checks:</span>
            ${policyEntries.map(([k, ok]) => `<span class="pill ${ok ? "pill-green" : "pill-red"} pill-mono">${ok ? "✓" : "✕"} ${esc(k)}</span>`).join("")}
          </div>` : ""}

        <div class="mt-3">
          ${(sc.dimension_scores || []).map((ds) => {
            const hVal = hl?.dimension_scores?.[ds.dimension];
            const hRat = hl?.rationales?.[ds.dimension];
            const delta = hVal !== undefined ? ds.score - hVal : null;
            return `
              <div class="dim-compare-row">
                <div class="dim-compare-head">
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                    <strong style="font-size:13.5px;">${esc(titleCase(ds.dimension))}</strong>
                    <span class="pill pill-mono">weight ${Math.round((ds.weight || 0) * 100)}%</span>
                  </div>
                  ${delta !== null ? `<span class="pill ${Math.abs(delta) === 0 ? "pill-green" : Math.abs(delta) === 1 ? "pill-amber" : "pill-red"} pill-mono">Δ ${delta > 0 ? "+" : ""}${delta}</span>` : ""}
                </div>
                <div class="dim-bar-group">
                  <div class="bar-line">
                    <span class="text-muted">Human</span>
                    <div class="bar-track"><div class="bar-fill bar-human" style="width:${((hVal || 0) / 5) * 100}%;"></div></div>
                    <span class="mono num">${hVal ?? "—"}/5</span>
                  </div>
                  <div class="bar-line">
                    <span style="font-weight:600;color:var(--accent);">AI</span>
                    <div class="bar-track"><div class="bar-fill ${ds.score <= 2 ? "bar-red" : ds.score === 3 ? "bar-amber" : "bar-ai"}" style="width:${(ds.score / 5) * 100}%;"></div></div>
                    <span class="mono num"><strong>${ds.score}/5</strong></span>
                  </div>
                </div>
                <div class="rationale-grid">
                  <div class="rationale-box">
                    <strong>Human Rationale</strong>
                    ${esc(hRat || "No human rationale provided.")}
                  </div>
                  <div class="rationale-box">
                    <strong>AI Rationale</strong>
                    ${esc(ds.rationale || "")}
                  </div>
                </div>
                ${(ds.evidence || []).map((ev) => `<div class="inline-quote"><strong class="mono">T${esc(ev.turn_id)} (${esc(ev.speaker)}):</strong> "${esc(ev.quote)}"</div>`).join("")}
              </div>`;
          }).join("")}
        </div>
      </div>` : "";

    // 5. Evidence Audit & Alignment
    const judgeCriteria = Object.entries(judge.criteria_scores || {});
    const gDetails = g.details || [];
    const alignDims = Object.entries(ha.per_dimension || {});
    const matchedEntities = [...new Set(alignDims.flatMap(([, v]) => v.matched_entities || []))];

    const auditHtml = showSec("audit") ? `
      <div class="card">
        <div class="card-header">
          <div>
            <h3 class="card-title">Layer 3 Evidence Audit, Judge &amp; Human Alignment ${helpBtn("Evidence Audit & Reason Quality", "Fact-checks every AI quote verbatim against the transcript, verifies rubric coverage and score–rationale polarity, runs the 5-criterion Judge Rubric (1–5), and compares AI rationales against human notes.", "Internal consistency checks whether agent resolution claims match customer follow-ups inside the dialogue.")}</h3>
            <p class="card-subtitle">Composite Reason Score: <strong class="mono">${fmtNum(re.composite_reason_score, 4)}</strong> &middot; Judge Backend: <code>${esc(judge.judge_backend || "—")}</code></p>
          </div>
          <span class="pill ${statusPillClass(ic.status === "CONTRADICTION" ? "BLOCK" : ic.status === "NO_CLAIM" ? "WARN" : "PASS")}">
            Internal Consistency: ${esc(ic.status || "—")}
          </span>
        </div>

        <div class="mini-stat-row">
          <div class="mini-stat">
            <div class="mini-stat-label">Grounding</div>
            <div class="mini-stat-val">${fmtPct(g.grounding_score, 0)}</div>
          </div>
          <div class="mini-stat">
            <div class="mini-stat-label">Verbatim Matches</div>
            <div class="mini-stat-val">${g.verbatim_matches ?? 0}/${g.total_quotes ?? 0}</div>
          </div>
          <div class="mini-stat">
            <div class="mini-stat-label">Rubric Coverage</div>
            <div class="mini-stat-val">${fmtPct(rc.coverage_score, 0)}</div>
          </div>
          <div class="mini-stat">
            <div class="mini-stat-label">Polarity Align</div>
            <div class="mini-stat-val">${fmtPct(con.polarity_alignment_rate, 0)}</div>
          </div>
          <div class="mini-stat">
            <div class="mini-stat-label">Arithmetic</div>
            <div class="mini-stat-val" style="font-size:15px;">${con.arithmetic_consistent ? "PASS" : `Δ${fmtNum(con.arithmetic_delta, 2)}`}</div>
          </div>
          <div class="mini-stat">
            <div class="mini-stat-label">Align F1 / Ent Rec</div>
            <div class="mini-stat-val" style="font-size:15px;">${fmtNum(ha.mean_token_f1, 2)} / ${fmtPct(ha.mean_entity_recall, 0)}</div>
          </div>
        </div>

        <div class="grid-2 mt-3">
          <div class="io-box">
            <div class="io-box-title">Judge Rubric Criteria (1–5) &middot; Avg ${fmtNum(judge.average_score, 2)}</div>
            <div style="display:flex;flex-direction:column;gap:7px;">
              ${judgeCriteria.map(([k, val]) => `
                <div>
                  <div class="bar-line" style="grid-template-columns:108px 1fr 34px;">
                    <span>${esc(titleCase(k))}</span>
                    <div class="bar-track"><div class="bar-fill ${val >= 4 ? "bar-green" : val === 3 ? "bar-amber" : "bar-red"}" style="width:${(val / 5) * 100}%;"></div></div>
                    <span class="mono num">${val}/5</span>
                  </div>
                  ${judge.criteria_comments?.[k] ? `<div style="font-size:11px;color:var(--text-muted);margin-left:116px;">${esc(judge.criteria_comments[k])}</div>` : ""}
                </div>`).join("")}
            </div>
          </div>

          <div class="io-box">
            <div class="io-box-title">Dialogue Consistency &amp; Entity Alignment</div>
            <div class="chip-list mb-2">
              <span class="pill ${ic.agent_claims_done ? "pill-blue" : ""}">Agent claims done: ${ic.agent_claims_done ? "Yes" : "No"}</span>
              <span class="pill ${ic.customer_reports_unresolved ? "pill-amber" : "pill-green"}">Customer unresolved: ${ic.customer_reports_unresolved ? "Yes" : "No"}</span>
              <span class="pill ${statusPillClass(ic.status === "CONTRADICTION" ? "BLOCK" : "PASS")}">${esc(ic.status || "—")}</span>
            </div>
            <div class="kv-label mt-2 mb-2">Matched Human–AI Rationale Entities</div>
            <div class="chip-list">
              ${matchedEntities.length ? matchedEntities.map((ent) => `<span class="pill pill-green pill-mono">${esc(ent)}</span>`).join("") : `<span class="text-sm text-muted">No shared named entities recorded.</span>`}
            </div>
            <div class="text-sm text-muted mt-2">
              Token Jaccard: <strong class="mono">${fmtNum(ha.mean_token_jaccard, 3)}</strong> &middot; Precision: <strong class="mono">${fmtNum(ha.mean_token_precision, 3)}</strong> &middot; Recall: <strong class="mono">${fmtNum(ha.mean_token_recall, 3)}</strong>
            </div>
          </div>
        </div>

        <details class="raw-json mt-3">
          <summary>Quote-by-Quote Grounding Verification (${gDetails.length} quotes)</summary>
          <div class="table-wrap" style="border:none;border-top:1px solid var(--border);border-radius:0;">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Dim</th>
                  <th>Turn</th>
                  <th>Quote</th>
                  <th class="num">Overlap</th>
                  <th>Checks</th>
                </tr>
              </thead>
              <tbody>
                ${gDetails.map((qd) => `
                  <tr>
                    <td><strong>${esc(titleCase(qd.dimension))}</strong></td>
                    <td class="mono">T${esc(qd.turn_id)} (${esc(qd.speaker)})</td>
                    <td style="max-width:360px;font-size:12px;">"${esc(qd.quote)}"</td>
                    <td class="num">${fmtPct(qd.token_overlap, 0)}</td>
                    <td>
                      <span class="pill ${qd.is_grounded ? "pill-green" : "pill-red"}">${qd.is_grounded ? "GROUNDED" : "UNGROUNDED"}</span>
                      ${qd.verbatim_match ? `<span class="pill pill-mono">VERBATIM</span>` : ""}
                    </td>
                  </tr>`).join("")}
              </tbody>
            </table>
          </div>
        </details>
      </div>` : "";

    return headHtml + dialogueHtml + cleaningHtml + dossierHtml + scorecardHtml + auditHtml;
  }

  function renderInspectorTab() {
    const container = document.getElementById("tab-inspector");
    if (!container) return;
    const recs = getRecords();

    if (!recs.length) {
      container.innerHTML = `<div class="card"><div class="empty-state">
        <h3 style="margin-top:0;color:var(--text-primary);">No Full Record Walkthroughs Available</h3>
        <p>This uploaded JSON is a summary <code>EvalReport</code> without <code>records[]</code>. Load <code>latest.json</code> or another <code>PipelineResult</code> export to use the Record Inspector &amp; Queue.</p>
      </div></div>`;
      return;
    }

    const stratifiedSet = getStratifiedSet();
    const escCount = recs.filter((r) => r.routing_decision?.action === "ESCALATE_HUMAN_QA").length;
    const autoCount = recs.filter((r) => r.routing_decision?.action === "AUTO_APPROVE").length;
    const stratCount = recs.filter((r) => stratifiedSet.has(r.journey_id)).length;
    const allReasons = [...new Set(recs.flatMap((r) => r.routing_decision?.reasons || []))].sort();

    const q = state.queueSearch.trim().toLowerCase();
    const filtered = recs.filter((r) => {
      if (state.queueFilter === "escalated" && r.routing_decision?.action !== "ESCALATE_HUMAN_QA") return false;
      if (state.queueFilter === "auto" && r.routing_decision?.action !== "AUTO_APPROVE") return false;
      if (state.queueFilter === "stratified" && !stratifiedSet.has(r.journey_id)) return false;
      if (state.reasonFilter && !(r.routing_decision?.reasons || []).includes(state.reasonFilter)) return false;
      if (q) {
        const hay = `${r.journey_id} ${r.journey_name} ${r.journey_l3} ${r.journey_l4} ${r.scoring_decision?.qa_status || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    if (filtered.length && !filtered.some((r) => r.journey_id === state.selectedRecordId)) {
      state.selectedRecordId = filtered[0].journey_id;
    }
    const selected = filtered.find((r) => r.journey_id === state.selectedRecordId) || null;

    container.innerHTML = `
      <div class="card card-compact inspector-toolbar">
        <div class="toolbar-row">
          <div class="segmented" role="group" aria-label="Queue filter">
            <button type="button" class="seg-btn ${state.queueFilter === "all" ? "active" : ""}" data-q-filter="all">All (${recs.length})</button>
            <button type="button" class="seg-btn ${state.queueFilter === "escalated" ? "active seg-amber" : ""}" data-q-filter="escalated">Escalated to Human QA (${escCount})</button>
            <button type="button" class="seg-btn ${state.queueFilter === "auto" ? "active seg-green" : ""}" data-q-filter="auto">Auto-Approved (${autoCount})</button>
            <button type="button" class="seg-btn ${state.queueFilter === "stratified" ? "active" : ""}" data-q-filter="stratified">Stratified QA Sample (${stratCount})</button>
          </div>
          <input type="search" id="queueSearchInput" class="search-input" placeholder="Search journey ID, name, L3/L4, status…" value="${esc(state.queueSearch)}" />
        </div>
        ${allReasons.length ? `
          <div class="reason-chips">
            <span class="text-sm text-muted" style="font-weight:600;">Reason filter:</span>
            <button type="button" class="chip-btn ${!state.reasonFilter ? "active" : ""}" data-reason-chip="">Any</button>
            ${allReasons.map((rs) => `<button type="button" class="chip-btn ${state.reasonFilter === rs ? "active" : ""}" data-reason-chip="${esc(rs)}">${esc(rs)}</button>`).join("")}
          </div>` : ""}
      </div>

      <div class="inspector-split">
        <div class="queue-panel" role="listbox" aria-label="Record queue">
          ${filtered.length ? filtered.map((r) => {
            const sd = r.scoring_decision || {};
            const rd = r.routing_decision || {};
            const h = r.human_label?.overall_score;
            const ai = sd.scorecard?.overall_score;
            const active = selected && r.journey_id === selected.journey_id;
            return `
              <button type="button" class="queue-item ${active ? "active" : ""}" data-select-rec="${esc(r.journey_id)}" role="option" aria-selected="${active}">
                <div class="queue-item-top">
                  <span class="queue-id">${esc(r.journey_id)}</span>
                  <span class="pill ${statusPillClass(sd.qa_status)}">${esc(sd.qa_status || "—")}</span>
                </div>
                <div class="queue-name">${esc(r.journey_name)}</div>
                <div class="queue-scores">
                  <span>H: <strong>${fmtNum(h, 2)}</strong> vs AI: <strong>${fmtNum(ai, 2)}</strong></span>
                  <span class="pill ${statusPillClass(rd.action)}" style="font-size:10px;padding:1px 6px;">${rd.action === "AUTO_APPROVE" ? "AUTO" : esc(rd.priority || "ESC")}</span>
                </div>
              </button>`;
          }).join("") : `<div class="empty-state">No records match the current filter.</div>`}
        </div>

        <div class="detail-pane">
          ${selected ? renderRecordDetail(selected, stratifiedSet) : `<div class="empty-state">Select a record on the left to inspect its full walkthrough.</div>`}
        </div>
      </div>
    `;

    // Bind controls
    container.querySelectorAll("[data-q-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.queueFilter = btn.dataset.qFilter;
        renderInspectorTab();
      });
    });
    container.querySelectorAll("[data-reason-chip]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.reasonFilter = btn.dataset.reasonChip || null;
        renderInspectorTab();
      });
    });
    const searchEl = document.getElementById("queueSearchInput");
    if (searchEl) {
      searchEl.addEventListener("input", (e) => {
        state.queueSearch = e.target.value;
        const pos = e.target.selectionStart;
        renderInspectorTab();
        const nextEl = document.getElementById("queueSearchInput");
        if (nextEl) {
          nextEl.focus();
          nextEl.setSelectionRange(pos, pos);
        }
      });
    }
    container.querySelectorAll("[data-select-rec]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selectedRecordId = btn.dataset.selectRec;
        renderInspectorTab();
      });
    });
    container.querySelectorAll("[data-ev-dim]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.evidenceDimFilter = btn.dataset.evDim;
        renderInspectorTab();
      });
    });
    container.querySelectorAll("[data-sec-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.inspectorSection = btn.dataset.secFilter;
        renderInspectorTab();
      });
    });
  }

  /* ==========================================================================
     TAB 5: COMPARE RUNS
     ========================================================================== */
  function extractMetricMap(report) {
    const se = report.score_eval || {};
    const ov = se.overall || {};
    const pf = se.pass_fail || {};
    const re = report.reason_eval || {};
    return {
      overall_mae: ov.mae,
      overall_rmse: ov.rmse,
      overall_pearson: ov.pearson,
      overall_spearman: ov.spearman,
      overall_qwk: ov.qwk,
      overall_exact_match: ov.exact_match,
      overall_within_one: ov.within_one,
      severe_error_rate: ov.severe_error_rate,
      macro_dim_mae: se.macro_dimension_mae,
      macro_dim_qwk: se.macro_dimension_qwk,
      pass_fail_f1: pf.f1,
      false_pass_rate: pf.false_pass_rate,
      grounding_score: re.mean_grounding_score,
      hallucinated_quotes: re.total_hallucinated_quotes,
      rubric_coverage_score: re.mean_rubric_coverage_score,
      consistency_score: re.mean_consistency_score,
      judge_score: re.mean_judge_score,
      composite_reason_score: re.composite_reason_score,
      human_alignment_f1: re.mean_human_alignment_f1,
    };
  }

  function computeClientDiff(baseReport, candReport, baseLabel, candLabel) {
    const bMap = extractMetricMap(baseReport);
    const cMap = extractMetricMap(candReport);
    const metrics = Object.keys(METRIC_LABELS).map((name) => {
      const b = bMap[name];
      const c = cMap[name];
      if (b === undefined || c === undefined || b === null || c === null) return null;
      const delta = Number((Number(c) - Number(b)).toFixed(4));
      const hib = HIGHER_IS_BETTER[name];
      let status = "unchanged";
      if (Math.abs(delta) > 1e-6) {
        status = (hib ? delta > 0 : delta < 0) ? "improved" : "regressed";
      }
      return { name, baseline: b, candidate: c, delta, higher_is_better: hib, status };
    }).filter(Boolean);

    const bRows = new Map((baseReport.breakdowns || []).map((r) => [r.dialog_id, r]));
    const cRows = new Map((candReport.breakdowns || []).map((r) => [r.dialog_id, r]));
    const allIds = [...new Set([...bRows.keys(), ...cRows.keys()])].sort();
    let improved = 0;
    let regressed = 0;
    let unchanged = 0;
    const dialog_deltas = allIds.map((id) => {
      const br = bRows.get(id);
      const cr = cRows.get(id);
      if (!br || !cr) return null;
      const errDelta = Number((Number(cr.abs_error) - Number(br.abs_error)).toFixed(4));
      let status = "unchanged";
      if (errDelta < -1e-6) { status = "improved"; improved++; }
      else if (errDelta > 1e-6) { status = "regressed"; regressed++; }
      else { unchanged++; }
      return {
        dialog_id: id,
        category: cr.category || br.category || "—",
        human_overall: cr.human_overall ?? br.human_overall,
        baseline_ai: br.ai_overall,
        candidate_ai: cr.ai_overall,
        baseline_abs_error: br.abs_error,
        candidate_abs_error: cr.abs_error,
        error_delta: errDelta,
        status,
      };
    }).filter(Boolean);

    return {
      baseline_label: baseLabel || `${baseReport.backend || "base"}:${baseReport.model || "report"}`,
      candidate_label: candLabel || `${candReport.backend || "cand"}:${candReport.model || "report"}`,
      metrics,
      dialog_deltas,
      improved_dialogs: improved,
      regressed_dialogs: regressed,
      unchanged_dialogs: unchanged,
    };
  }

  function renderCompareTab() {
    const container = document.getElementById("tab-compare");
    if (!container) return;
    const diff = state.customDiff || state.data?.comparison_vs_baseline || null;
    const isCustom = Boolean(state.customDiff);

    const metrics = diff?.metrics || [];
    const dialogs = diff?.dialog_deltas || [];
    const mImproved = metrics.filter((m) => m.status === "improved").length;
    const mRegressed = metrics.filter((m) => m.status === "regressed").length;
    const mUnchanged = metrics.filter((m) => m.status === "unchanged").length;

    container.innerHTML = `
      <!-- Client-Side Run Diff Loader -->
      <div class="card">
        <div class="card-header">
          <div>
            <h2 class="card-title">Client-Side Run Diff Loader ${helpBtn("Compare Any Two Runs Offline", "Drop in any two exported EvalReport or PipelineResult JSON files to measure accuracy, grounding, and per-dialog improvements or regressions directly in your browser.", "100% client-side — your JSON files never leave your computer.")}</h2>
            <p class="card-subtitle">Compare any two exported <code>EvalReport</code> or <code>PipelineResult</code> JSON files live in your browser (zero server upload).</p>
          </div>
          ${isCustom ? `<button type="button" class="btn btn-secondary btn-sm" id="resetDiffBtn">Reset to Bundled Diff</button>` : `<span class="pill pill-accent">Showing Bundled Baseline vs Latest (v3.2)</span>`}
        </div>
        <div class="diff-loader-grid">
          <div class="file-drop-box">
            <label for="diffBaseInput">Baseline JSON (A)</label>
            <input type="file" id="diffBaseInput" accept=".json,application/json" />
          </div>
          <div class="file-drop-box">
            <label for="diffCandInput">Candidate JSON (B)</label>
            <input type="file" id="diffCandInput" accept=".json,application/json" />
          </div>
          <button type="button" class="btn btn-primary" id="runClientDiffBtn">Compute Diff</button>
        </div>
      </div>

      ${diff ? `
        <!-- Summary Strip -->
        <div class="grid-4">
          <div class="kpi-card">
            <div class="kpi-label">Comparison Pair ${helpBtn("Baseline (A) vs Candidate (B)", "Shows which scoring version is treated as the starting benchmark (A) and which run is being tested against it (B).")}</div>
            <div class="text-sm mt-2">
              <div><span class="pill">Baseline</span> <code>${esc(diff.baseline_label)}</code></div>
              <div class="mt-2"><span class="pill pill-accent">Candidate</span> <code>${esc(diff.candidate_label)}</code></div>
            </div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Metrics Improved ${helpBtn("Metric Win Count", "Counts how many tracked accuracy, reliability, and reason-quality metrics moved in the better direction (lower error or higher agreement).")}</div>
            <div class="kpi-value" style="color:var(--green);">${mImproved}</div>
            <div class="kpi-sub"><span>Regressed: <strong>${mRegressed}</strong></span> · <span>Unchanged: <strong>${mUnchanged}</strong></span></div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Dialogs Improved ${helpBtn("Per-Dialog Error Wins", "Number of individual conversations whose absolute error |AI − Human| decreased in the Candidate run.")}</div>
            <div class="kpi-value" style="color:var(--green);">${diff.improved_dialogs ?? 0}</div>
            <div class="kpi-sub"><span>Lower absolute error vs human</span></div>
          </div>
          <div class="kpi-card">
            <div class="kpi-label">Dialogs Regressed / Same ${helpBtn("Regressions vs Ties", "Conversations where error increased (red) or stayed identical (muted) compared to the Baseline run.")}</div>
            <div class="kpi-value" style="color:var(--red);">${diff.regressed_dialogs ?? 0} <span style="font-size:18px;color:var(--text-muted);">/ ${diff.unchanged_dialogs ?? 0}</span></div>
            <div class="kpi-sub"><span>Click any dialog row below to inspect</span></div>
          </div>
        </div>

        <!-- Metrics Diff Table -->
        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">${isCustom ? "Custom Run Metric Comparison" : "Baseline (pre-fix) vs Latest (v3.2) — Metrics"} ${helpBtn("Direction-Aware Metric Diff", "Compares every accuracy, reliability, and reason-quality metric side by side. Goal badges clarify whether ↑ Higher or ↓ Lower is better.", "Green = improved · Red = regressed · Gray = unchanged.")}</h3>
              <p class="card-subtitle">Semantic colors account for whether higher or lower values are better</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Metric</th>
                  <th>Goal</th>
                  <th class="num">Baseline</th>
                  <th class="num">Candidate</th>
                  <th class="num">Delta (B &minus; A)</th>
                  <th>Verdict</th>
                </tr>
              </thead>
              <tbody>
                ${metrics.map((m) => {
                  const dClass = m.status === "improved" ? "delta-pos" : m.status === "regressed" ? "delta-neg" : "delta-flat";
                  return `<tr>
                    <td><strong>${esc(METRIC_LABELS[m.name] || titleCase(m.name))}</strong> <span class="text-muted mono text-sm">(${esc(m.name)})</span></td>
                    <td><span class="pill">${m.higher_is_better ? "↑ Higher" : "↓ Lower"}</span></td>
                    <td class="num">${fmtNum(m.baseline, 4)}</td>
                    <td class="num"><strong>${fmtNum(m.candidate, 4)}</strong></td>
                    <td class="num ${dClass}">${fmtSigned(m.delta, 4)}</td>
                    <td><span class="pill ${statusPillClass(m.status)}">${esc(m.status.toUpperCase())}</span></td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>
        </div>

        <!-- Per-Dialog Error Delta Table -->
        <div class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">Per-Dialog Error Delta Table (${dialogs.length} dialogs) ${helpBtn("Conversation-Level Diff", "Shows exactly which dialogs got closer to or farther from the human QA score. Negative Error Δ means improvement.", "Click any row to open that conversation inside the Record Inspector.")}</h3>
              <p class="card-subtitle">Negative Error Δ means the candidate got closer to the human score</p>
            </div>
          </div>
          <div class="table-wrap">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Dialog ID</th>
                  <th>Journey</th>
                  <th class="num">Human</th>
                  <th class="num">Baseline AI</th>
                  <th class="num">Candidate AI</th>
                  <th class="num">Base |Err|</th>
                  <th class="num">Cand |Err|</th>
                  <th class="num">Error Δ</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                ${dialogs.map((dd) => {
                  const dClass = dd.status === "improved" ? "delta-pos" : dd.status === "regressed" ? "delta-neg" : "delta-flat";
                  return `<tr class="clickable-row" data-diff-rec="${esc(dd.dialog_id)}">
                    <td><code>${esc(dd.dialog_id)}</code></td>
                    <td>${esc(dd.category)}</td>
                    <td class="num">${fmtNum(dd.human_overall, 2)}</td>
                    <td class="num">${fmtNum(dd.baseline_ai, 2)}</td>
                    <td class="num"><strong>${fmtNum(dd.candidate_ai, 2)}</strong></td>
                    <td class="num">${fmtNum(dd.baseline_abs_error, 2)}</td>
                    <td class="num">${fmtNum(dd.candidate_abs_error, 2)}</td>
                    <td class="num ${dClass}">${fmtSigned(dd.error_delta, 2)}</td>
                    <td><span class="pill ${statusPillClass(dd.status)}">${esc(dd.status.toUpperCase())}</span></td>
                  </tr>`;
                }).join("")}
              </tbody>
            </table>
          </div>
        </div>
      ` : `<div class="card"><div class="empty-state">No bundled <code>comparison_vs_baseline</code> found in this JSON. Use the Client-Side Run Diff Loader above to compare any two reports.</div></div>`}
    `;

    // Bind diff controls
    const readFileToState = (inputId, targetKey, labelKey) => {
      const el = document.getElementById(inputId);
      if (!el) return;
      el.addEventListener("change", (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
          try {
            state[targetKey] = JSON.parse(String(reader.result));
            state[labelKey] = file.name;
          } catch (err) {
            showBanner(`Invalid JSON in ${esc(file.name)}: <code>${esc(err.message)}</code>`, "error");
          }
        };
        reader.readAsText(file);
      });
    };
    readFileToState("diffBaseInput", "diffBaseData", "diffBaseLabel");
    readFileToState("diffCandInput", "diffCandData", "diffCandLabel");

    document.getElementById("runClientDiffBtn")?.addEventListener("click", () => {
      if (!state.diffBaseData || !state.diffCandData) {
        showBanner("Please select both a Baseline JSON (A) and a Candidate JSON (B) to compute a live diff.", "warn");
        return;
      }
      state.customDiff = computeClientDiff(state.diffBaseData, state.diffCandData, state.diffBaseLabel, state.diffCandLabel);
      hideBanner();
      renderCompareTab();
    });

    document.getElementById("resetDiffBtn")?.addEventListener("click", () => {
      state.customDiff = null;
      renderCompareTab();
    });

    container.querySelectorAll("[data-diff-rec]").forEach((row) => {
      row.addEventListener("click", () => {
        const id = row.dataset.diffRec;
        if (getRecords().some((r) => r.journey_id === id)) {
          state.selectedRecordId = id;
          state.queueFilter = "all";
          state.reasonFilter = null;
          renderInspectorTab();
          switchTab("inspector");
        }
      });
    });
  }

  /* ---------- Bootstrap ---------- */
  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    initTooltips();
    initTabs();
    initCustomLoader();
    loadInitialData();
  });
})();
