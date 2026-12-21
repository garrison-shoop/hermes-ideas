/**
 * hermes-ideas: Ideas tab for the Hermes dashboard / Desktop.
 * Plain IIFE, no build step. React + components come from window.__HERMES_PLUGIN_SDK__.
 */
(function () {
  "use strict";
  const SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK) return;
  const { React } = SDK;
  const h = React.createElement;
  const { useState, useEffect, useCallback, useRef } = SDK.hooks;
  const C = SDK.components || {};
  const API = "/api/plugins/hermes-ideas";

  const COLS = [
    ["spark", "Sparks", "raw"],
    ["exploring", "Exploring", "being shaped"],
    ["shaped", "Shaped", "needs your go"],
    ["promoted", "In motion", "on the kanban"],
    ["done", "Done", ""],
  ];
  const EDIT_STAGES = ["spark", "exploring", "shaped", "parked"];

  const post = (path, body) =>
    SDK.fetchJSON(API + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

  function ago(t) {
    if (!t) return "";
    const m = (Date.now() / 1000 - t) / 60;
    if (m < 60) return Math.max(1, Math.round(m)) + "m";
    if (m < 1440) return Math.round(m / 60) + "h";
    if (m < 43200) return Math.round(m / 1440) + "d";
    return Math.round(m / 43200) + "mo";
  }
  function errText(e) {
    return (e && (e.detail || e.message)) || String(e);
  }
  function owners(i) {
    const s = [];
    (i.items || []).forEach((it) => { if (it.assignee && s.indexOf(it.assignee) < 0) s.push(it.assignee); });
    return s;
  }
  function Btn(props) {
    const p = Object.assign({}, props);
    const label = p.children; delete p.children;
    return C.Button ? h(C.Button, p, label) : h("button", Object.assign({ className: "hi-btn" }, p), label);
  }

  function StatusDot({ status }) {
    return h("span", { className: "hi-dot hi-st-" + (status || "none"), title: status || "not started" });
  }

  function Card({ i, selected, onOpen, onDragStart }) {
    const text = i.summary || i.raw.split("\n")[0];
    const items = i.items || [];
    const done = items.filter((it) => it.task_status === "done").length;
    return h("div", {
      className: "hi-card hi-stage-" + i.stage + (selected ? " hi-sel" : ""),
      draggable: i.stage !== "promoted" && i.stage !== "done",
      onDragStart: (e) => onDragStart(e, i.id), onClick: () => onOpen(i.id),
    },
      h("div", { className: "hi-card-title" }, i.title),
      text && text !== i.title ? h("div", { className: "hi-card-sum" + (i.summary ? "" : " hi-raw") }, text.length > 150 ? text.slice(0, 147) + "…" : text) : null,
      h("div", { className: "hi-meta" },
        i.size ? h("span", { className: "hi-chip" }, i.size) : null,
        owners(i).map((o) => h("span", { key: o, className: "hi-chip hi-owner" }, "@" + o)),
        i.open_questions ? h("span", { className: "hi-q" }, "? " + i.open_questions) : null,
        i.stage === "shaped" ? (i.problems.length ? h("span", { className: "hi-muted" }, "○ " + i.problems.length + " to fix") : h("span", { className: "hi-ready" }, "● ready")) : null,
        i.stage === "promoted" && items.length ? h("span", { className: "hi-prog" }, items.map((it) => h(StatusDot, { key: it.ord, status: it.task_status })), " " + done + "/" + items.length) : null,
        (i.tags || []).map((t) => h("span", { key: t, className: "hi-muted" }, "#" + t)),
        h("span", { className: "hi-age" }, ago(i.updated))
      )
    );
  }

  function Question({ n, ideaId, onDone, toast }) {
    const [ans, setAns] = useState("");
    return h("div", { className: "hi-qbox" },
      h("div", { className: "hi-qtext" }, n.body),
      h("div", { className: "hi-row" },
        h("input", { className: "hi-input", value: ans, placeholder: "Your answer…", onChange: (e) => setAns(e.target.value),
          onKeyDown: (e) => { if (e.key === "Enter" && ans.trim()) submit(); } }),
        h(Btn, { size: "sm", disabled: !ans.trim(), onClick: () => submit() }, "Answer")));
    function submit() {
      post("/ideas/" + encodeURIComponent(ideaId) + "/note", { text: ans, resolve_question: n.id })
        .then(() => { setAns(""); onDone(); }).catch((e) => toast(errText(e)));
    }
  }

  function Drawer({ i, stages, onClose, refresh, toast }) {
    const [note, setNote] = useState("");
    const [busy, setBusy] = useState(false);
    if (!i) return null;
    const save = (fields) => post("/ideas/" + encodeURIComponent(i.id) + "/update", { fields }).then(refresh).catch((e) => toast(errText(e)));
    const frozen = i.stage === "promoted" || i.stage === "done";
    const openQ = i.notes.filter((n) => n.kind === "question" && !n.resolved);
    const history = i.notes.filter((n) => !(n.kind === "question" && !n.resolved));
    return h("aside", { className: "hi-drawer" },
      h("button", { className: "hi-close", onClick: onClose, title: "Close" }, "×"),
      h("div", { className: "hi-meta" },
        h("span", { className: "hi-chip hi-stage-chip hi-stage-" + i.stage }, i.stage),
        h("span", { className: "hi-muted" }, i.id),
        i.source_profile ? h("span", { className: "hi-muted" }, "from " + i.source_profile) : null,
        h("span", { className: "hi-age" }, "captured " + ago(i.created) + " ago")),
      h("textarea", { className: "hi-title", defaultValue: i.title, key: "t" + i.id, rows: Math.max(1, Math.ceil(i.title.length / 46)),
        onKeyDown: (e) => { if (e.key === "Enter") { e.preventDefault(); e.target.blur(); } },
        onBlur: (e) => e.target.value !== i.title && save({ title: e.target.value }) }),
      h("input", { className: "hi-summary", defaultValue: i.summary, key: "s" + i.id, placeholder: "One line on what this is and why it matters…",
        onBlur: (e) => e.target.value !== i.summary && save({ summary: e.target.value }) }),
      h("div", { className: "hi-fields" },
        h("label", null, "Stage",
          h("select", { value: i.stage, disabled: frozen, onChange: (e) => save({ stage: e.target.value }) },
            (frozen ? [i.stage] : EDIT_STAGES).map((s) => h("option", { key: s, value: s }, s)))),
        h("label", null, "Tags",
          h("input", { className: "hi-input", defaultValue: (i.tags || []).join(", "), key: "g" + i.id, onBlur: (e) => save({ tags: e.target.value }) }))),
      i.raw.trim() !== i.title.trim() ? h("blockquote", { className: "hi-rawq" }, i.raw) : null,

      openQ.length ? h("section", { className: "hi-box hi-box-q" },
        h("h4", null, "Waiting on you (" + openQ.length + ")"),
        openQ.map((n) => h(Question, { key: n.id, n, ideaId: i.id, onDone: refresh, toast }))) : null,

      i.items.length ? h("section", { className: "hi-box" },
        h("h4", null, "Plan · " + i.size + (i.lead ? " · lead @" + i.lead : ""),
          i.root_status ? h("span", { className: "hi-root" }, h(StatusDot, { status: i.root_status }), " outcome " + i.root_status) : null),
        h("ol", { className: "hi-items" }, i.items.map((it) => h("li", { key: it.ord },
          h("div", { className: "hi-item-head" },
            it.task_status ? h(StatusDot, { status: it.task_status }) : null,
            h("b", null, it.title), h("span", { className: "hi-chip hi-owner" }, "@" + it.assignee),
            it.depends.length ? h("span", { className: "hi-muted" }, "after " + it.depends.join(", ")) : null,
            it.task_status ? h("span", { className: "hi-muted" }, it.task_status) : null),
          it.spec ? h("div", { className: "hi-item-spec" }, it.spec) : null,
          h("div", { className: "hi-item-kv" }, "Done when: ", it.done_when),
          it.verify ? h("div", { className: "hi-item-kv" }, "Verify: ", h("code", null, it.verify)) : null,
          it.repo ? h("div", { className: "hi-item-kv" }, "Repo: ", h("code", null, it.repo)) : null,
          it.task_error ? h("div", { className: "hi-err" }, "⚠ " + it.task_error) : null)))) :
        (!frozen ? h("p", { className: "hi-hint" }, "No plan yet. Ask your agent to shape it: \u201cshape the idea " + i.title + "\u201d.") : null),

      i.stage === "shaped" || (i.stage === "exploring" && i.items.length) ? h("section", { className: "hi-box" },
        h("h4", null, "Ready to promote?"),
        i.problems.length ? h("ul", { className: "hi-problems" }, i.problems.map((p) => h("li", { key: p }, p)))
          : h("p", { className: "hi-ok" }, "Plan passes the check. Promoting creates " + i.items.length + " kanban task" + (i.items.length > 1 ? "s" : "") + (i.size === "project" ? " plus an outcome task for @" + i.lead : "") + "."),
        h(Btn, { disabled: busy || i.problems.length > 0 || i.stage !== "shaped", onClick: () => {
          setBusy(true);
          post("/ideas/" + encodeURIComponent(i.id) + "/promote").then(() => { toast("Promoted to the kanban"); refresh(); })
            .catch((e) => toast(errText(e))).finally(() => setBusy(false));
        } }, busy ? "Promoting…" : "Promote to kanban"),
        i.stage !== "shaped" && !i.problems.length ? h("span", { className: "hi-muted", style: { marginLeft: 8 } }, "Move to shaped first") : null) : null,

      i.root_result ? h("section", { className: "hi-box" }, h("h4", null, "Outcome"), h("pre", { className: "hi-pre" }, i.root_result)) : null,

      h("section", null,
        h("h4", { className: "hi-h4" }, "Notes"),
        history.map((n) => h("div", { key: n.id, className: "hi-note hi-note-" + n.kind },
          h("div", { className: "hi-note-head" }, h("b", null, n.author), " · " + n.kind + " · " + ago(n.created) + " ago"),
          h("div", { className: "hi-note-body" }, n.body))),
        h("div", { className: "hi-row" },
          h("textarea", { className: "hi-input hi-ta", value: note, placeholder: "Add a thought…", onChange: (e) => setNote(e.target.value) }),
          h(Btn, { size: "sm", disabled: !note.trim(), onClick: () => post("/ideas/" + encodeURIComponent(i.id) + "/note", { text: note }).then(() => { setNote(""); refresh(); }).catch((e) => toast(errText(e))) }, "Add")))
    );
  }

  function IdeasPage() {
    const [st, setSt] = useState(null);
    const [err, setErr] = useState("");
    const [sel, setSel] = useState(null);
    const [cap, setCap] = useState("");
    const [msg, setMsg] = useState("");
    const [showParked, setShowParked] = useState(false);
    const [dropCol, setDropCol] = useState(null);
    const drag = useRef(null);
    const capRef = useRef(null);

    const refresh = useCallback(() => SDK.fetchJSON(API + "/state").then((s) => { setSt(s); setErr(""); }).catch((e) => setErr(errText(e))), []);
    useEffect(() => { refresh(); const t = setInterval(refresh, 10000); return () => clearInterval(t); }, [refresh]);
    useEffect(() => {
      const onKey = (e) => {
        if (e.target.closest && e.target.closest("input, textarea, select")) return;
        if (e.key === "n" && capRef.current) { e.preventDefault(); capRef.current.focus(); }
        if (e.key === "Escape") setSel(null);
      };
      window.addEventListener("keydown", onKey);
      return () => window.removeEventListener("keydown", onKey);
    }, []);
    const toast = (m) => { setMsg(m); setTimeout(() => setMsg(""), 3000); };

    if (!st) return h("div", { className: "hi-page" }, err ? h("p", { className: "hi-err" }, "Couldn't load ideas: " + err) : h("p", { className: "hi-muted" }, "Loading ideas…"));

    const by = (s) => st.ideas.filter((i) => i.stage === s);
    const current = st.ideas.find((i) => i.id === sel);
    const waiting = by("shaped").filter((i) => !i.problems.length).length;
    const questions = st.ideas.reduce((n, i) => n + (i.open_questions || 0), 0);
    const stale = st.ideas.filter((i) => ["spark", "exploring", "parked"].indexOf(i.stage) >= 0 && Date.now() / 1000 - i.updated > 3 * 86400)
      .sort((a, b) => a.updated - b.updated).slice(0, 3);

    const capture = () => {
      const v = cap.trim(); if (!v) return;
      post("/ideas", { text: v }).then(() => { setCap(""); toast("Captured"); refresh(); }).catch((e) => toast(errText(e)));
    };
    const onDrop = (stage) => (e) => {
      e.preventDefault(); setDropCol(null);
      const id = drag.current; drag.current = null;
      if (!id) return;
      post("/ideas/" + encodeURIComponent(id) + "/update", { fields: { stage } }).then(refresh).catch((er) => toast(errText(er)));
    };
    const onDragStart = (e, id) => { drag.current = id; e.dataTransfer.effectAllowed = "move"; };
    const card = (i) => h(Card, { key: i.id, i, selected: sel === i.id, onOpen: setSel, onDragStart });

    return h("div", { className: "hi-page" },
      h("header", { className: "hi-head" },
        h("div", null, h("h1", null, "Ideas"),
          h("div", { className: "hi-muted" }, st.ideas.length + " ideas · " + waiting + " awaiting your go · " + questions + " question" + (questions === 1 ? "" : "s") + " for you")),
        h("div", { className: "hi-capture" },
          h("textarea", { ref: capRef, rows: 1, value: cap, placeholder: "Dump a thought. Messy is fine.", onChange: (e) => setCap(e.target.value),
            onKeyDown: (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); capture(); } } }),
          h("span", { className: "hi-hint-k" }, "⏎ save · n to focus"))),
      !st.set_up ? h("div", { className: "hi-banner" }, "Not set up yet. Tell your general agent: \u201cset up my idea backlog\u201d. It will ask a few questions about your profiles and save your rules.") : null,
      stale.length ? h("div", { className: "hi-resurface" }, h("i", null, "Worth another look: "),
        stale.map((i, n) => h("span", { key: i.id }, n ? " · " : "", h("a", { onClick: () => setSel(i.id) }, i.title), h("span", { className: "hi-age" }, " " + ago(i.updated))))) : null,
      h("div", { className: "hi-board" }, COLS.map(([k, label, sub]) => h("div", {
        key: k, className: "hi-col" + (dropCol === k ? " hi-drop" : ""),
        onDragOver: (e) => { if (drag.current && k !== "promoted" && k !== "done") { e.preventDefault(); setDropCol(k); } },
        onDragLeave: () => setDropCol(null), onDrop: onDrop(k),
      },
        h("h2", null, h("span", { className: "hi-dot hi-stage-bg-" + k }), label, " ", h("span", { className: "hi-muted" }, by(k).length), h("small", null, sub)),
        by(k).length ? by(k).map(card) : h("div", { className: "hi-empty" }, k === "spark" ? "Nothing captured yet." : "—")))),
      h("section", { className: "hi-parked" },
        h("h3", { onClick: () => setShowParked(!showParked) }, "Parked (" + by("parked").length + ") " + (showParked ? "▾" : "▸")),
        showParked ? h("div", { className: "hi-parked-list", onDragOver: (e) => drag.current && e.preventDefault(), onDrop: onDrop("parked") }, by("parked").map(card)) : null),
      h(Drawer, { i: current, stages: st.stages, onClose: () => setSel(null), refresh, toast }),
      msg ? h("div", { className: "hi-toast" }, msg) : null
    );
  }

  if (window.__HERMES_PLUGINS__ && typeof window.__HERMES_PLUGINS__.register === "function") {
    window.__HERMES_PLUGINS__.register("hermes-ideas", IdeasPage);
  }
})();
