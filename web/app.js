/* Gieok demo UI — vanilla, no build step, no external requests.
   All numbers come from the FastAPI demo; this file only renders and routes. */

(() => {
  "use strict";

  const app = {
    data: null,
    busy: false,
    slider: { rate: 1, extra: 200_000 },
    highlight: [],
    sliderTimer: null,
  };

  const $ = (sel) => document.querySelector(sel);

  /* ------------------------------------------------------------- helpers */

  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === undefined || v === null || v === false) continue;
        if (k === "class") el.className = v;
        else if (k === "dataset") Object.assign(el.dataset, v);
        else if (k === "text") continue;
        else if (k.startsWith("on") && typeof v === "function")
          el.addEventListener(k.slice(2).toLowerCase(), v);
        else if (v === true) el.setAttribute(k, "");
        else el.setAttribute(k, String(v));
      }
    }
    const list = children.flat(3);
    for (const c of list) {
      if (c === undefined || c === null || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    if (attrs && attrs.text) el.textContent = attrs.text;
    return el;
  }

  const fmt = (n) =>
    "₩" + Math.round(Number(n) || 0).toLocaleString("en-US");

  const signed = (n) => {
    const v = Math.round(Number(n) || 0);
    if (v === 0) return "₩0";
    return (v > 0 ? "+" : "−") + "₩" + Math.abs(v).toLocaleString("en-US");
  };

  const compact = (n) => {
    const v = Number(n) || 0;
    const a = Math.abs(v);
    if (a >= 1e6) return "₩" + (v / 1e6).toFixed(1) + "M";
    if (a >= 1e3) return "₩" + Math.round(v / 1e3) + "k";
    return "₩" + v;
  };

  const pct = (n) => (Math.round(Number(n) * 1000) / 10).toFixed(1) + "%";

  const sessionLabel = (n) => {
    if (!n) return "Before we start";
    const s = (app.data?.sessions || []).find((x) => x.n === n);
    return s ? `Session ${n} · ${s.title}` : `Session ${n}`;
  };

  async function api(path, options) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || detail;
      } catch (_) {
        /* non-JSON error body */
      }
      throw new Error(detail);
    }
    return res.json();
  }

  function note(message) {
    const wrap = $("#transcript");
    wrap.append(
      h(
        "div",
        { class: "msg" },
        h("p", { class: "msg-text", style: "color:var(--clay)", text: message })
      )
    );
    wrap.scrollTop = wrap.scrollHeight;
  }

  /* --------------------------------------------------------------- render */

  function render(highlightIds = []) {
    app.highlight = highlightIds;
    renderTopbar();
    renderRail();
    renderStageHead();
    renderTranscript();
    renderMemory();
    const wrap = $("#transcript");
    wrap.scrollTop = wrap.scrollHeight;
  }

  function renderTopbar() {
    const d = app.data;
    $("#datapack-chip").textContent = d.datapack || "gieok-household-kim";
    const chip = $("#backend-chip");
    const live = d.backend && d.backend.backend === "meko" && !d.backend.degraded;
    chip.textContent = live ? "Meko memory · live" : "local memory fallback";
    chip.className = "chip " + (live ? "is-live" : "is-local");
    chip.title = d.backend ? d.backend.note : "";
  }

  function renderRail() {
    const d = app.data;
    const hh = d.household;
    $("#hh-name").textContent = hh.name;
    $("#hh-meta").textContent = `${hh.age} · ${hh.residence}`;
    $("#hh-initials").textContent = hh.name
      .split(" ")
      .map((p) => p[0])
      .join("")
      .slice(0, 2);

    const stats = [
      ["Net income / mo", compact(hh.net_income_krw)],
      ["Emergency fund", hh.emergency_months.toFixed(1) + " mo"],
      ["Variable debt", compact(hh.debt_krw) + " · " + pct(hh.debt_rate)],
      ["Wedding fund", compact(hh.wedding_current_krw) + " / " + compact(hh.wedding_target_krw)],
    ];
    const dl = $("#hh-stats");
    dl.replaceChildren(
      ...stats.map(([k, v]) => h("div", {}, h("dt", { text: k }), h("dd", { text: v })))
    );

    const list = $("#session-list");
    list.replaceChildren(
      ...d.sessions.map((s) => {
        const badge = s.status === "done" ? "✓" : s.status === "next" ? String(s.n) : String(s.n);
        return h(
          "li",
          { class: `session-item is-${s.status}` },
          h("span", { class: "bullet", text: badge }),
          h(
            "div",
            {},
            h("strong", { text: s.title }),
            h("span", { text: s.blurb })
          )
        );
      })
    );

    const plans = $("#plan-list");
    if (!d.plans.length) {
      plans.replaceChildren(h("li", { class: "empty", text: "No plan yet" }));
    } else {
      plans.replaceChildren(
        ...d.plans.map((p) =>
          h(
            "li",
            {},
            h(
              "button",
              {
                class: "plan-item",
                type: "button",
                onclick: () => scrollToPlan(p.version),
              },
              h("span", { class: "v", text: p.version }),
              h("span", { class: "lbl", text: p.label }),
              h("span", { class: "amt", text: compact(p.total_krw) })
            )
          )
        )
      );
    }

    $("#rail-backend").textContent = d.backend ? d.backend.label : "—";
    $("#rail-backend").title = d.backend ? d.backend.note : "";
  }

  function renderStageHead() {
    const d = app.data;
    const n = d.session;
    const eyebrow = `Session ${n} of 3 · ${
      n === 0 ? "before we start" : d.sessions.find((s) => s.n === n)?.title.toLowerCase()
    }`;
    const titles = {
      0: "One household, three sessions, one memory.",
      1: "Nothing about this household is asked twice.",
      2: "The plan changed because the situation did.",
      3: "Every line above traces back to a stored fact.",
    };
    $("#stage-eyebrow").textContent = eyebrow;
    $("#stage-title").textContent = titles[n] || titles[0];
    const btn = $("#next-btn");
    if (d.next_action) {
      btn.disabled = false;
      btn.textContent = d.next_action.label;
      btn.title = d.next_action.hint;
    } else {
      btn.disabled = true;
      btn.textContent = "All three sessions done";
      btn.title = "Reset the demo to run them again";
    }
  }

  function scrollToPlan(version) {
    const target = document.querySelector(`[data-plan-version="${version}"]`);
    if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  /* ----------------------------------------------------------- transcript */

  function renderTranscript() {
    const wrap = $("#transcript");
    wrap.replaceChildren(...app.data.messages.map(renderMessage));
  }

  function renderMessage(msg) {
    if (msg.role === "user") {
      return h("div", { class: "msg msg-user", text: msg.text });
    }
    const head = h(
      "div",
      { class: "msg-head" },
      h("span", { class: "msg-session", text: sessionLabel(msg.session) }),
      h("div", { class: "agents" }, ...(msg.agents || []).map((a) => h("span", { class: "agent", text: a })))
    );
    const body = (msg.blocks || []).map(renderBlock);
    return h("article", { class: "msg" }, head, ...body);
  }

  function renderBlock(block) {
    switch (block.type) {
      case "text":
        return h("p", { class: "msg-text", text: block.text });
      case "memory_note":
        return h("p", {
          class: "msg-text",
          style: "font-size:12.5px;color:var(--ink-3)",
          text: block.text,
        });
      case "plan":
        return planCard(block.plan);
      case "brief":
        return briefCard(block);
      case "diff":
        return diffCard(block.diff);
      case "guards":
        return guardsCard(block);
      case "why":
        return whyCard(block);
      case "event":
        return eventCard(block);
      case "sliders":
        return sliderCard(block);
      case "portfolio":
        return portfolioCard(block.portfolio);
      case "reuse":
        return reuseCard(block.reuse);
      case "recall":
        return recallCard(block);
      default:
        return h("p", { class: "msg-text", text: JSON.stringify(block) });
    }
  }

  function cardHead(title, sub) {
    return h(
      "div",
      { class: "card-head" },
      h("h3", { text: title }),
      sub ? h("span", { class: "sub", text: sub }) : null
    );
  }

  function planCard(plan) {
    const total = plan.total_krw || plan.rows.reduce((s, r) => s + r.amount_krw, 0);
    const bar = h(
      "div",
      { class: "bar", role: "img", "aria-label": "Allocation of this month's free cash" },
      ...(plan.rows
        .filter((r) => r.amount_krw > 0)
        .map((r) =>
          h("div", {
            class: "bar-seg",
            dataset: { bucket: r.bucket },
            style: `width:${(r.amount_krw / total) * 100}%`,
            title: `${r.label} ${fmt(r.amount_krw)}`,
          })
        ) || [])
    );

    const rows = plan.rows.map((r) =>
      h(
        "tr",
        {},
        h(
          "td",
          {},
          h("span", { class: "swatch", dataset: { bucket: r.bucket } }),
          r.label,
          r.note ? h("span", { class: "note", text: r.note }) : null
        ),
        h("td", { class: "amount r", text: fmt(r.amount_krw) })
      )
    );

    const totalRow = h(
      "tr",
      { class: "total" },
      h("td", { text: "Assigned this month" }),
      h("td", { class: "amount r", text: fmt(total) })
    );

    const table = h(
      "table",
      { class: "ledger" },
      h(
        "thead",
        {},
        h(
          "tr",
          {},
          h("th", { text: "Bucket" }),
          h("th", { class: "r", text: "Monthly" })
        )
      ),
      h("tbody", {}, ...rows, totalRow)
    );

    const timeline = h(
      "dl",
      { class: "timeline" },
      ...plan.timeline.map((t) =>
        h("div", {}, h("dt", { text: t.label }), h("dd", { text: t.value }))
      )
    );

    const steady = plan.steady
      ? h(
          "div",
          { class: "steady" },
          h(
            "div",
            { class: "steady-head" },
            h("span", { text: "Steady state" }),
            h("strong", { text: plan.steady.label })
          ),
          h(
            "ul",
            {},
            ...plan.steady.rows.map((r) =>
              h(
                "li",
                {},
                h("span", { text: r.label + (r.note ? ` · ${r.note}` : "") }),
                h("span", { text: fmt(r.amount_krw) })
              )
            )
          )
        )
      : null;

    return h(
      "section",
      {
        class: "card",
        dataset: { planVersion: plan.version },
      },
      cardHead(`Plan ${plan.version} · ${plan.headline}`, `${plan.label} · ${plan.date}`),
      h(
        "div",
        { class: "card-body" },
        bar,
        table,
        timeline,
        steady,
        plan.note ? h("p", { class: "card-foot", style: "border-top:0;padding:12px 0 0;background:none", text: plan.note }) : null
      ),
      h("div", { class: "card-foot", text: `Free cash this month ${fmt(plan.free_krw)}` })
    );
  }

  function diffCard(diff) {
    const rows = diff.rows.map((r) => {
      const kind = r.delta_krw > 0 ? "up" : r.delta_krw < 0 ? "down" : "flat";
      return h(
        "tr",
        {},
        h("td", { text: r.label }),
        h("td", { class: "amount r", text: fmt(r.before_krw) }),
        h("td", { class: "amount r", text: fmt(r.after_krw) }),
        h("td", { class: "delta r " + kind, text: r.delta_krw === 0 ? "—" : signed(r.delta_krw) })
      );
    });
    return h(
      "section",
      { class: "card", dataset: { diff: `${diff.from}-${diff.to}` } },
      cardHead(diff.title, "same month, new facts"),
      h(
        "div",
        { class: "card-body" },
        h(
          "table",
          { class: "ledger" },
          h(
            "thead",
            {},
            h(
              "tr",
              {},
              h("th", { text: "Bucket" }),
              h("th", { class: "r", text: "v1" }),
              h("th", { class: "r", text: "v2" }),
              h("th", { class: "r", text: "Change" })
            )
          ),
          h("tbody", {}, ...rows)
        )
      ),
      h(
        "div",
        { class: "card-foot" },
        `Free cash ${fmt(diff.before_total_krw)} → ${fmt(diff.after_total_krw)}`
      )
    );
  }

  function guardsCard(block) {
    return h(
      "section",
      { class: "card" },
      cardHead(block.title, block.summary),
      h(
        "div",
        { class: "card-body guard-list" },
        ...block.items.map((g) =>
          h(
            "div",
            { class: "guard", dataset: { status: g.status } },
            h("span", { class: "marker", text: g.status === "pass" ? "✓" : "!" }),
            h(
              "div",
              {},
              h("strong", { text: g.check }),
              h("p", { text: g.detail })
            )
          )
        )
      ),
      block.trace_id ? traceFooter(block.trace_id) : null
    );
  }

  function whyCard(block) {
    const lines = h(
      "dl",
      { class: "why-lines" },
      ...block.lines.map((l) =>
        h("div", { class: "why-line" }, h("dt", { text: l.label }), h("dd", { text: l.text }))
      )
    );
    const because = h(
      "div",
      { class: "because" },
      ...block.because.map((b) =>
        h(
          "button",
          {
            class: "because-item",
            type: "button",
            title: b.type === "memory" ? `Highlight ${b.id} in memory` : b.id,
            onclick: () => {
              if (b.type === "memory") focusMemory(b.id);
            },
          },
          h("span", { class: "type", text: b.type }),
          h("span", { class: "txt", text: b.text }),
          h("span", { class: "score", text: Number(b.score).toFixed(2) })
        )
      )
    );
    return h(
      "section",
      { class: "card" },
      cardHead(block.title, `${block.because.length} citations`),
      h("div", { class: "card-body" }, lines, because),
      block.trace_id
        ? h(
            "div",
            { class: "card-foot" },
            h(
              "button",
              {
                class: "trace-link",
                type: "button",
                onclick: () => openTrace(block.trace_id),
              },
              `trace ${block.trace_id} · open JSON`
            )
          )
        : null
    );
  }

  function traceFooter(traceId) {
    return h(
      "div",
      { class: "card-foot" },
      h(
        "button",
        { class: "trace-link", type: "button", onclick: () => openTrace(traceId) },
        `trace ${traceId} · open JSON`
      )
    );
  }

  function briefCard(block) {
    return h(
      "section",
      { class: "card" },
      cardHead(block.title, "three sessions · one datapack"),
      h(
        "div",
        { class: "card-body" },
        h(
          "ol",
          { class: "brief-steps" },
          ...block.steps.map((s) =>
            h(
              "li",
              { class: "brief-step" },
              h("span", { class: "brief-num", text: s.n }),
              h("strong", { text: s.title }),
              h("p", { text: s.text }),
              h("span", { class: "brief-foot", text: s.foot })
            )
          )
        )
      ),
      h("div", { class: "card-foot", text: block.note })
    );
  }

  function eventCard(block) {    return h(
      "section",
      { class: "card" },
      cardHead(block.title, "stored before the plan was rebuilt"),
      h(
        "div",
        { class: "card-body" },
        h(
          "dl",
          { class: "rows" },
          ...block.rows.map((r) =>
            h("div", {}, h("dt", { text: r.label }), h("dd", { text: r.value }))
          )
        )
      )
    );
  }

  function sliderCard(block) {
    const rateOut = h("output", { text: `+${app.slider.rate.toFixed(2)}pp` });
    const extraOut = h("output", { text: fmt(app.slider.extra) });

    const rate = h("input", {
      type: "range",
      min: "0",
      max: "2",
      step: "0.25",
      value: String(app.slider.rate),
      "aria-label": "Rate step in percentage points",
      oninput: (e) => {
        app.slider.rate = Number(e.target.value);
        rateOut.textContent = `+${app.slider.rate.toFixed(2)}pp`;
        queueWhatIf();
      },
    });

    const extra = h("input", {
      type: "range",
      min: "0",
      max: "500",
      step: "50",
      value: String(app.slider.extra / 1000),
      "aria-label": "Extra monthly saving in thousands of won",
      oninput: (e) => {
        app.slider.extra = Number(e.target.value) * 1000;
        extraOut.textContent = fmt(app.slider.extra);
        queueWhatIf();
      },
    });

    return h(
      "section",
      { class: "card" },
      cardHead(block.title, "recomputed by the deterministic engine, not the model"),
      h(
        "div",
        { class: "card-body" },
        h(
          "div",
          { class: "slider-grid" },
          h(
            "div",
            { class: "slider-row" },
            h(
              "div",
              { class: "slider-label" },
              h("span", { text: "Rate step on the jeonse loan" }),
              rateOut
            ),
            rate
          ),
          h(
            "div",
            { class: "slider-row" },
            h(
              "div",
              { class: "slider-label" },
              h("span", { text: "Extra saved for the wedding each month" }),
              extraOut
            ),
            extra
          )
        ),
        h(
          "div",
          { class: "whatif-readout", id: "whatif-readout" },
          ...readoutCells(app.data.whatif)
        )
      )
    );
  }

  function readoutCells(w) {
    if (!w) {
      return [h("div", {}, h("p", { class: "k", text: "Adjust a slider" }))];
    }
    return [
      h(
        "div",
        {},
        h("p", { class: "k", text: "Payment / month" }),
        h("p", { class: "v" }, fmt(w.monthly_after_krw)),
        h("small", { text: `${signed(w.payment_delta_krw)} vs today` })
      ),
      h(
        "div",
        {},
        h("p", { class: "k", text: "Buffer used" }),
        h("p", { class: "v" }, pct(w.buffer_use_pct / 100)),
        h("small", { text: `${fmt(w.buffer_after_krw)} left of ${fmt(w.buffer_krw)}` })
      ),
      h(
        "div",
        {},
        h("p", { class: "k", text: "Wedding fund lands" }),
        h("p", { class: "v" }, monthName(w.eta)),
        h("small", {
          text: `${w.months_exact} months of saving (was ${w.base_months_exact})`,
        })
      ),
    ];
  }

  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function monthName(ym) {
    if (!ym) return "—";
    const [y, m] = ym.split("-");
    return `${MONTHS[Number(m) - 1]} ${y}`;
  }

  function queueWhatIf() {
    clearTimeout(app.sliderTimer);
    app.sliderTimer = setTimeout(async () => {
      try {
        const res = await api("/api/demo/whatif", {
          method: "POST",
          body: JSON.stringify({ rate_delta: app.slider.rate / 100, extra_saving: app.slider.extra }),
        });
        app.data.whatif = res.whatif;
        const box = document.getElementById("whatif-readout");
        if (box) box.replaceChildren(...readoutCells(res.whatif));
        // keep the plan and the portfolio in step with the sliders
        const planEl = document.querySelector("[data-plan-version='v3']");
        if (planEl && res.plan) planEl.replaceWith(planCard(res.plan));
        const portEl = document.querySelector("[data-portfolio]");
        if (portEl && res.portfolio) portEl.replaceWith(portfolioCard(res.portfolio));
      } catch (err) {
        note(`Could not recompute: ${err.message}`);
      }
    }, 180);
  }

  function portfolioCard(p) {
    const rows = p.rows.map((r) =>
      h(
        "tr",
        {},
        h(
          "td",
          {},
          r.instrument,
          h("span", { class: "note", text: r.protection })
        ),
        h("td", { class: "amount r", text: r.monthly_krw ? fmt(r.monthly_krw) : "held" }),
        h("td", { class: "amount r", style: "font-size:10.5px;color:var(--ink-3)", text: r.cite })
      )
    );
    return h(
      "section",
      { class: "card", dataset: { portfolio: "1" } },
      cardHead(p.title, `${fmt(p.total_krw)} a month, row by row`),
      h(
        "div",
        { class: "card-body" },
        h(
          "table",
          { class: "ledger" },
          h(
            "thead",
            {},
            h(
              "tr",
              {},
              h("th", { text: "Instrument" }),
              h("th", { class: "r", text: "Monthly" }),
              h("th", { class: "r", text: "Source" })
            )
          ),
          h(
            "tbody",
            {},
            ...rows,
            h(
              "tr",
              { class: "total" },
              h("td", { text: "Total" }),
              h("td", { class: "amount r", text: fmt(p.total_krw) }),
              h("td", {})
            )
          )
        )
      ),
      h("div", { class: "card-foot", text: p.note })
    );
  }

  function reuseCard(r) {
    return h(
      "section",
      { class: "card" },
      cardHead(r.title, "special prize: shared memory"),
      h(
        "div",
        { class: "card-body reuse" },
        h(
          "div",
          { class: "reuse-head" },
          h("span", { class: "agent", text: r.agent }),
          h("span", { class: "tag-shared", text: "shared" }),
          h(
            "button",
            {
              class: "mem-link",
              type: "button",
              onclick: () => focusMemory(r.memory_id),
            },
            r.memory_id
          )
        ),
        h("p", { text: r.text })
      )
    );
  }

  function recallCard(block) {
    return h(
      "section",
      { class: "card" },
      cardHead(`Memory recall · “${block.query}”`, `${block.hits.length} hits`),
      h(
        "div",
        { class: "card-body recall-hits" },
        ...block.hits.map((hit) =>
          h(
            "button",
            {
              class: "recall-hit",
              type: "button",
              onclick: () => focusMemory(hit.id),
            },
            h("span", { class: "kind", text: hit.kind }),
            h("span", { class: "txt", text: hit.text }),
            h("span", { class: "score", text: Number(hit.score).toFixed(2) })
          )
        )
      )
    );
  }

  /* --------------------------------------------------------------- memory */

  function renderMemory() {
    const d = app.data;
    const mem = d.memory;
    $("#mem-active").textContent = String(mem.active);
    $("#mem-stats").textContent = `${mem.active} active · ${mem.superseded} superseded · ${mem.shared} shared`;
    $("#mem-source").textContent = `${d.knowledge.count} rule cards · ${d.knowledge.source}`;
    const pill = $("#mem-backend");
    const live = d.backend.backend === "meko" && !d.backend.degraded;
    pill.textContent = live ? "meko" : "local";
    pill.className = "pill " + (live ? "is-live" : "");
    pill.title = d.backend.note;

    const list = $("#memory-list");
    if (!mem.items.length) {
      list.replaceChildren(h("p", { class: "empty", text: "Nothing stored yet. Run Session 1." }));
      return;
    }
    const groups = new Map();
    for (const item of mem.items) {
      const key = item.session || 0;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(item);
    }
    const nodes = [];
    for (const [session, items] of [...groups.entries()].sort((a, b) => a[0] - b[0])) {
      nodes.push(
        h(
          "div",
          { class: "mem-group" },
          h("p", { class: "eyebrow", text: sessionLabel(session) }),
          ...items.map(memoryItem)
        )
      );
    }
    list.replaceChildren(...nodes);
    for (const id of app.highlight) {
      const el = document.getElementById(`mem-${id}`);
      if (el) el.classList.add("is-cited");
    }
    if (app.highlight.length) {
      const first = document.getElementById(`mem-${app.highlight[0]}`);
      if (first) first.scrollIntoView({ block: "nearest" });
    }
  }

  function memoryItem(item) {
    const isOld = item.status === "superseded";
    const badges = [];
    if (item.supersedes) badges.push(h("span", { class: "badge badge-upd", text: "updated" }));
    if (item.shared) badges.push(h("span", { class: "badge badge-shared", text: "shared" }));
    if (isOld) badges.push(h("span", { class: "badge", text: "superseded" }));

    const meta = [
      h("span", { text: item.agent }),
      h("span", { text: Number(item.confidence).toFixed(2) }),
      item.cites ? h("span", { class: "cited", text: `cited ${item.cites}×` }) : null,
      h("span", { text: item.source }),
    ].filter(Boolean);

    return h(
      "article",
      {
        class: "mem" + (isOld ? " is-old" : ""),
        id: `mem-${item.id}`,
        dataset: { kind: item.kind, id: item.id },
      },
      h(
        "div",
        { class: "mem-top" },
        h("span", { class: "mem-kind", text: item.kind }),
        ...badges
      ),
      h("p", { class: "mem-text", text: item.text }),
      h("div", { class: "mem-meta" }, ...meta),
      isOld && item.superseded_by
        ? h(
            "p",
            { class: "mem-chain" },
            "replaced by ",
            h(
              "button",
              { type: "button", onclick: () => focusMemory(item.superseded_by) },
              item.superseded_by
            )
          )
        : null
    );
  }

  function focusMemory(id) {
    const el = document.getElementById(`mem-${id}`);
    if (!el) return;
    document
      .querySelectorAll(".mem.is-target")
      .forEach((n) => n.classList.remove("is-target"));
    el.classList.add("mem-flash", "is-cited");
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => el.classList.remove("mem-flash"), 1000);
  }

  /* ---------------------------------------------------------------- traces */

  async function openTrace(traceId) {
    const dialog = $("#trace-dialog");
    $("#trace-body").textContent = "loading…";
    if (typeof dialog.showModal === "function") dialog.showModal();
    try {
      const trace = await api(`/api/demo/trace/${traceId}`);
      $("#trace-body").textContent = JSON.stringify(trace, null, 2);
    } catch (err) {
      $("#trace-body").textContent = `Could not load ${traceId}: ${err.message}`;
    }
  }

  /* ---------------------------------------------------------------- actions */

  function highlightFromState() {
    const msgs = app.data.messages;
    const last = [...msgs].reverse().find((m) => m.role === "assistant");
    if (!last) return [];
    const ids = new Set();
    for (const block of last.blocks || []) {
      if (block.type === "why") {
        for (const b of block.because) if (b.type === "memory") ids.add(b.id);
      }
      if (block.type === "reuse" && block.reuse.memory_id) ids.add(block.reuse.memory_id);
    }
    return [...ids];
  }

  async function runNextSession() {
    if (app.busy || !app.data.next_action) return;
    app.busy = true;
    const btn = $("#next-btn");
    btn.disabled = true;
    try {
      const res = await api(`/api/demo/session/${app.data.next_action.session}`, {
        method: "POST",
      });
      app.data = res.state;
      render(highlightFromState());
    } catch (err) {
      note(`Session failed: ${err.message}`);
    } finally {
      app.busy = false;
      btn.disabled = !app.data.next_action;
    }
  }

  async function sendMessage(text) {
    if (app.busy || !text.trim()) return;
    app.busy = true;
    try {
      const local = {
        id: "local",
        role: "user",
        session: app.data.session,
        text: text.trim(),
      };
      app.data.messages.push(local);
      renderTranscript();
      $("#transcript").scrollTop = $("#transcript").scrollHeight;
      const res = await api("/api/demo/chat", {
        method: "POST",
        body: JSON.stringify({ text: text.trim() }),
      });
      app.data = res.state;
      render(highlightFromState());
    } catch (err) {
      note(`Could not send: ${err.message}`);
      app.data.messages = app.data.messages.filter((m) => m.id !== "local");
      renderTranscript();
    } finally {
      app.busy = false;
    }
  }

  function wire() {
    $("#next-btn").addEventListener("click", runNextSession);
    $("#composer").addEventListener("submit", (e) => {
      e.preventDefault();
      const input = $("#composer-input");
      const text = input.value;
      input.value = "";
      sendMessage(text);
    });
    $("#composer-input").addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        $("#composer").requestSubmit();
      }
    });
    $("#reset-btn").addEventListener("click", async () => {
      if (!window.confirm("Reset the demo? Plan versions, memory and traces are cleared.")) return;
      try {
        const res = await api("/api/demo/reset", { method: "POST" });
        app.data = res.state;
        app.slider = { rate: 1, extra: 200_000 };
        render([]);
      } catch (err) {
        note(`Reset failed: ${err.message}`);
      }
    });
    $("#trace-close").addEventListener("click", () => {
      const d = $("#trace-dialog");
      if (typeof d.close === "function") d.close();
      else d.removeAttribute("open");
    });
    $("#trace-dialog").addEventListener("click", (e) => {
      if (e.target === $("#trace-dialog")) $("#trace-dialog").close();
    });
  }

  async function boot() {
    wire();
    try {
      app.data = await api("/api/demo/state");
      render([]);
    } catch (err) {
      note(`The demo API did not answer: ${err.message}. Is uvicorn running?`);
    }
  }

  document.addEventListener("DOMContentLoaded", boot);
})();
