/**
 * hermes-ideas: Ideas page for the Hermes desktop app (and its Webapp).
 *
 * The desktop half of the hermes-ideas package. Plain ESM, loaded uncompiled: UI is jsx()
 * calls, and only @hermes/plugin-sdk, react and react/jsx-runtime resolve. All data goes through
 * the plugin's own backend (dashboard/plugin_api.py) via ctx.rest, on whichever Hermes the app is
 * connected to.
 */
import { Button, host, PALETTE_AREA, ROUTES_AREA, SIDEBAR_NAV_AREA, useQuery, useQueryClient } from '@hermes/plugin-sdk'
import { useEffect, useRef, useState } from 'react'
import { jsx, jsxs, Fragment } from 'react/jsx-runtime'

const ID = 'hermes-ideas'
const PATH = '/ideas'
const QK = ['hermes-ideas', 'state']

const COLS = [
  ['spark', 'Sparks', 'raw'],
  ['exploring', 'Exploring', 'being shaped'],
  ['shaped', 'Shaped', 'needs your go'],
  ['promoted', 'In motion', 'on the kanban'],
  ['done', 'Done', '']
]
const EDIT_STAGES = ['spark', 'exploring', 'shaped', 'parked']

let rest = null // ctx.rest, captured in register()
let focusCapture = false // set by the palette command, read once by the page

const api = (path, body) =>
  rest(path, body === undefined ? {} : { method: 'POST', body })

const enc = encodeURIComponent

function ago(t) {
  if (!t) return ''
  const m = (Date.now() / 1000 - t) / 60
  if (m < 60) return Math.max(1, Math.round(m)) + 'm'
  if (m < 1440) return Math.round(m / 60) + 'h'
  if (m < 43200) return Math.round(m / 1440) + 'd'
  return Math.round(m / 43200) + 'mo'
}

function errText(e) {
  const d = e && (e.detail || (e.body && e.body.detail))
  if (typeof d === 'string') return d
  const m = (e && e.message) || String(e)
  try { // the app reports a failed call as `409: {"detail":"…"}`
    const detail = JSON.parse(m.slice(m.indexOf('{'))).detail
    if (typeof detail === 'string') return detail
  } catch { /* not JSON */ }
  return m
}

const toast = (message, kind = 'info') => host.notify({ kind, message })

function autoSize(el) {
  if (!el) return
  el.style.height = 'auto'
  el.style.height = el.scrollHeight + 'px'
}

function owners(i) {
  const s = []
  for (const it of i.items || []) if (it.assignee && !s.includes(it.assignee)) s.push(it.assignee)
  return s
}

// ---------- styles (scoped by the .hid- prefix, themed by the app's --ui-* variables) ----------

const CSS = `
.hid-page{position:relative;height:100%;overflow:auto;padding:20px 24px 32px;color:var(--ui-text-primary);font-size:13px;box-sizing:border-box}
.hid-head{display:flex;gap:20px;align-items:flex-start;margin-bottom:10px}
.hid-head h1{font-size:20px;font-weight:600;margin:0 0 4px}
.hid-muted{color:var(--ui-text-tertiary)}
.hid-faint{color:var(--ui-text-quaternary)}
.hid-capture{flex:1;position:relative}
.hid-capture textarea{width:100%;box-sizing:border-box;resize:none;padding:9px 110px 9px 12px;border-radius:8px;border:1px solid var(--ui-stroke-secondary);background:var(--ui-bg-secondary);color:inherit;font:inherit;font-size:14px;outline:none}
.hid-capture textarea:focus{border-color:var(--ui-accent)}
.hid-capture span{position:absolute;right:10px;top:10px;font-size:11px;color:var(--ui-text-quaternary)}
.hid-banner{padding:8px 12px;border-radius:8px;background:var(--ui-bg-secondary);margin:8px 0;color:var(--ui-text-secondary)}
.hid-resurface{margin:6px 0 12px;color:var(--ui-text-secondary)}
.hid-resurface a{cursor:pointer;text-decoration:underline dotted;color:var(--ui-text-primary)}
.hid-board{display:grid;grid-template-columns:repeat(5,minmax(140px,1fr));gap:10px;align-items:start}
.hid-col{background:var(--ui-bg-secondary);min-width:0;border-radius:10px;padding:10px;min-height:120px;border:1px solid transparent}
.hid-col.hid-drop{border-color:var(--ui-accent)}
.hid-col h2{display:flex;align-items:baseline;gap:6px;font-size:11px;letter-spacing:.06em;text-transform:uppercase;margin:2px 2px 10px;font-weight:600}
.hid-col h2 small{display:block;width:100%;text-transform:none;letter-spacing:0;font-weight:400;color:var(--ui-text-quaternary)}
.hid-col h2 .hid-wrap{display:flex;flex-direction:column}
.hid-dot{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--ui-text-quaternary);flex:none}
.hid-c-spark{background:var(--ui-orange)}.hid-c-exploring{background:var(--ui-blue)}.hid-c-shaped{background:var(--ui-green)}
.hid-c-promoted{background:var(--ui-purple)}.hid-c-done{background:var(--ui-text-quaternary)}.hid-c-parked{background:var(--ui-text-quaternary)}
.hid-card{background:var(--ui-bg-card,var(--ui-bg-primary));overflow-wrap:anywhere;border:1px solid var(--ui-stroke-tertiary);border-left:3px solid var(--ui-stroke-secondary);border-radius:8px;padding:9px 10px;margin-bottom:8px;cursor:pointer}
.hid-card:hover{border-color:var(--ui-stroke-secondary)}
.hid-card.hid-sel{outline:1px solid var(--ui-accent)}
.hid-b-spark{border-left-color:var(--ui-orange)}.hid-b-exploring{border-left-color:var(--ui-blue)}.hid-b-shaped{border-left-color:var(--ui-green)}
.hid-b-promoted{border-left-color:var(--ui-purple)}
.hid-card-title{font-weight:600;line-height:1.3}
.hid-card-sum{color:var(--ui-text-secondary);margin-top:3px;line-height:1.35}
.hid-meta{display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin-top:7px;font-size:11.5px}
.hid-chip{padding:1px 7px;border-radius:999px;background:var(--ui-bg-tertiary);color:var(--ui-text-secondary)}
.hid-q{color:var(--ui-orange);font-weight:600}
.hid-ready{color:var(--ui-green)}
.hid-age{margin-left:auto;color:var(--ui-text-quaternary)}
.hid-st-done{background:var(--ui-green)}.hid-st-running{background:var(--ui-blue)}.hid-st-ready{background:var(--ui-cyan)}
.hid-st-blocked,.hid-st-failed{background:var(--ui-red)}.hid-st-review{background:var(--ui-yellow)}
.hid-empty{color:var(--ui-text-quaternary);padding:6px 2px}
.hid-parked h3{font-size:11px;letter-spacing:.06em;text-transform:uppercase;cursor:pointer;color:var(--ui-text-tertiary);margin:16px 0 8px;font-weight:600}
.hid-parked-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:8px}
.hid-drawer{position:absolute;top:0;right:0;bottom:0;width:min(460px,92%);overflow:auto;background:var(--ui-bg-elevated,var(--ui-bg-primary));border-left:1px solid var(--ui-stroke-secondary);padding:18px 20px 28px;box-sizing:border-box;box-shadow:-12px 0 30px rgba(0,0,0,.18)}
.hid-x{position:absolute;right:12px;top:10px;background:none;border:0;color:var(--ui-text-tertiary);font-size:18px;cursor:pointer}
.hid-title{width:100%;font:inherit;font-size:17px;font-weight:600;background:none;border:0;color:inherit;resize:none;overflow:hidden;line-height:1.3;padding:0;margin:8px 0 2px;outline:none}
.hid-summary{width:100%;font:inherit;background:none;border:0;border-bottom:1px dashed var(--ui-stroke-secondary);color:var(--ui-text-secondary);padding:4px 0 8px;outline:none}
.hid-fields{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:12px 0}
.hid-fields label{display:flex;flex-direction:column;gap:4px;font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--ui-text-tertiary)}
.hid-input,.hid-fields select{font:inherit;font-size:13px;text-transform:none;letter-spacing:0;padding:6px 8px;border-radius:6px;border:1px solid var(--ui-stroke-secondary);background:var(--ui-bg-secondary);color:var(--ui-text-primary);outline:none;box-sizing:border-box;width:100%}
.hid-raw{margin:10px 0;padding:6px 10px;border-left:3px solid var(--ui-stroke-secondary);color:var(--ui-text-secondary);white-space:pre-wrap}
.hid-box{border:1px solid var(--ui-stroke-tertiary);border-radius:8px;padding:10px 12px;margin:12px 0}
.hid-box-q{border-color:var(--ui-orange)}
.hid-h4{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--ui-text-tertiary);margin:0 0 8px;font-weight:600;display:flex;gap:8px;align-items:center}
.hid-h4 .hid-right{margin-left:auto;text-transform:none;letter-spacing:0;font-weight:400;display:flex;gap:5px;align-items:center}
.hid-items{margin:0;padding:0;list-style:none}
.hid-items li{padding:6px 0;border-top:1px solid var(--ui-stroke-quaternary)}
.hid-items li:first-child{border-top:0}
.hid-item-head{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.hid-kv{color:var(--ui-text-tertiary);font-size:12px;margin-top:2px}
.hid-kv code{font-size:11.5px;background:var(--ui-inline-code-background);color:var(--ui-inline-code-foreground);padding:0 4px;border-radius:3px}
.hid-spec{color:var(--ui-text-secondary);margin-top:3px}
.hid-err{color:var(--ui-red)}
.hid-ok{color:var(--ui-green);margin:0 0 8px}
.hid-problems{margin:0 0 8px;padding-left:18px;color:var(--ui-text-secondary)}
.hid-row{display:flex;gap:8px;align-items:flex-start;margin-top:6px}
.hid-pre{white-space:pre-wrap;margin:0;font:inherit;color:var(--ui-text-secondary)}
.hid-note{padding:7px 0;border-top:1px solid var(--ui-stroke-quaternary)}
.hid-note-head{font-size:11.5px;color:var(--ui-text-tertiary)}
.hid-note-body{white-space:pre-wrap;margin-top:2px}
.hid-note-context .hid-note-body{border-left:2px solid var(--ui-blue);padding-left:8px}
.hid-ta{min-height:54px;resize:vertical}
.hid-alert{color:var(--ui-red);font-weight:600}
.hid-box-alert{border-color:var(--ui-red)}
.hid-card.hid-stuck{border-left-color:var(--ui-red)}
.hid-link{cursor:pointer;text-decoration:underline dotted}
.hid-st-triage,.hid-st-missing{background:var(--ui-red)}.hid-st-unclaimed{background:var(--ui-yellow)}
`

const STATUS_TEXT = {
  blocked: 'blocked', review: 'needs your review', triage: 'back in triage',
  missing: 'not found on the kanban', unclaimed: 'waiting to be claimed', archived: 'archived'
}

// ---------- components ----------

/**
 * A text field that saves on blur, only when you changed it. While you aren't editing it follows
 * the server, and it sends the value you started from, so an agent's newer edit is never
 * overwritten by accident: you're told, your text stays, and leaving the field again saves it.
 */
function EditField({ tag, value, field, save, ...props }) {
  const [draft, setDraft] = useState(null) // null: not editing
  const base = useRef(value)
  const el = useRef(null)
  const shown = draft === null ? value : draft
  useEffect(() => { if (tag === 'textarea') autoSize(el.current) }, [shown])
  return jsx(tag, {
    ...props, ref: el, value: shown,
    onFocus: () => { if (draft === null) base.current = value },
    onChange: e => setDraft(e.target.value),
    onBlur: () => {
      if (draft === null) return
      if (draft === base.current) { setDraft(null); return }
      const sent = draft
      save({ [field]: sent }, { [field]: base.current }).then(latest => {
        if (latest === undefined) setDraft(d => (d === sent ? null : d)) // saved
        else base.current = latest[field] // changed elsewhere: next blur is a deliberate overwrite
      })
    },
    onKeyDown: e => {
      if (e.key === 'Enter') { e.preventDefault(); e.target.blur() }
      if (e.key === 'Escape') setDraft(null)
    }
  })
}

function Dot({ status }) {
  return jsx('span', { className: 'hid-dot hid-st-' + (status || 'none'), title: status || 'not started' })
}

function Card({ i, selected, onOpen, onDragStart }) {
  const text = i.summary || i.raw.split('\n')[0]
  const items = i.items || []
  const done = items.filter(it => it.task_status === 'done').length
  return jsxs('div', {
    className: 'hid-card hid-b-' + i.stage + (i.attention.length ? ' hid-stuck' : '') + (selected ? ' hid-sel' : ''),
    draggable: i.stage !== 'promoted' && i.stage !== 'done',
    onDragStart: e => onDragStart(e, i.id),
    onClick: () => onOpen(i.id),
    children: [
      jsx('div', { className: 'hid-card-title', children: i.title }),
      text && text !== i.title
        ? jsx('div', { className: 'hid-card-sum', children: text.length > 150 ? text.slice(0, 147) + '…' : text })
        : null,
      jsxs('div', {
        className: 'hid-meta',
        children: [
          i.size ? jsx('span', { className: 'hid-chip', children: i.size }) : null,
          ...owners(i).map(o => jsx('span', { className: 'hid-chip', children: '@' + o }, o)),
          i.attention.length
            ? jsx('span', {
                className: 'hid-alert',
                children: '⚠ ' + (STATUS_TEXT[i.attention[0].status] || i.attention[0].status) + (i.attention.length > 1 ? ' +' + (i.attention.length - 1) : '')
              })
            : null,
          i.open_questions ? jsx('span', { className: 'hid-q', children: '? ' + i.open_questions }) : null,
          i.stage === 'shaped'
            ? i.problems.length
              ? jsx('span', { className: 'hid-muted', children: '○ ' + i.problems.length + ' to fix' })
              : jsx('span', { className: 'hid-ready', children: '● ready' })
            : null,
          i.stage === 'promoted' && items.length
            ? jsxs('span', {
                style: { display: 'inline-flex', gap: 3, alignItems: 'center' },
                children: [...items.map(it => jsx(Dot, { status: it.task_status }, it.ord)), ' ' + done + '/' + items.length]
              })
            : null,
          ...(i.tags || []).map(t => jsx('span', { className: 'hid-faint', children: '#' + t }, 't' + t)),
          jsx('span', { className: 'hid-age', children: ago(i.updated) })
        ]
      })
    ]
  })
}

function Question({ n, ideaId, refresh }) {
  const [ans, setAns] = useState('')
  const submit = () =>
    api('/ideas/' + enc(ideaId) + '/note', { text: ans, resolve_question: n.id })
      .then(() => { setAns(''); refresh() })
      .catch(e => toast(errText(e), 'error'))
  return jsxs('div', {
    style: { marginBottom: 8 },
    children: [
      jsx('div', { style: { marginBottom: 4 }, children: n.body }),
      jsxs('div', {
        className: 'hid-row',
        children: [
          jsx('input', {
            className: 'hid-input', value: ans, placeholder: 'Your answer…',
            onChange: e => setAns(e.target.value),
            onKeyDown: e => { if (e.key === 'Enter' && ans.trim()) submit() }
          }),
          jsx(Button, { size: 'sm', disabled: !ans.trim(), onClick: submit, children: 'Answer' })
        ]
      })
    ]
  })
}

function Drawer({ i, onClose, refresh, getState }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirmPark, setConfirmPark] = useState(false)
  // Resolves to undefined when saved, or to the idea as it is now when it wasn't.
  const save = (fields, expect) =>
    api('/ideas/' + enc(i.id) + '/update', { fields, expect })
      .then(() => refresh())
      .then(() => undefined)
      .catch(e => {
        const m = errText(e)
        toast(/while you were editing/.test(m) ? m + '. Your text is still in the box: click in and out of it to save yours instead.' : m, 'error')
        return refresh().then(() => {
          const now = ((getState() || {}).ideas || []).find(x => x.id === i.id) || i
          return { ...now, tags: (now.tags || []).join(', ') }
        })
      })
  const frozen = i.stage === 'promoted' || i.stage === 'done'
  const openQ = i.notes.filter(n => n.kind === 'question' && !n.resolved)
  const history = i.notes.filter(n => !(n.kind === 'question' && !n.resolved))
  const promote = () => {
    setBusy(true)
    api('/ideas/' + enc(i.id) + '/promote', { plan_rev: i.plan_rev })
      .then(() => refresh())
      .then(() => toast('Promoted to the kanban', 'success'))
      .catch(e => { toast(errText(e), 'error'); return refresh() })
      .finally(() => setBusy(false))
  }
  const park = () => {
    setBusy(true)
    api('/ideas/' + enc(i.id) + '/update', { fields: { stage: 'parked' } })
      .then(() => refresh())
      .then(() => toast('Parked', 'success'))
      .catch(e => toast(errText(e), 'error'))
      .finally(() => { setBusy(false); setConfirmPark(false) })
  }
  const addNote = () => {
    setBusy(true)
    api('/ideas/' + enc(i.id) + '/note', { text: note })
      .then(r => {
        setNote('')
        if (r.failed) toast('Saved, but ' + r.failed + ' kanban task(s) could not be told', 'error')
        else if (r.delivered) toast('Saved and sent to ' + r.delivered + ' kanban task' + (r.delivered > 1 ? 's' : ''), 'success')
        return refresh()
      })
      .catch(e => toast(errText(e), 'error'))
      .finally(() => setBusy(false))
  }

  return jsxs('aside', {
    className: 'hid-drawer',
    children: [
      jsx('button', { className: 'hid-x', onClick: onClose, title: 'Close', children: '×' }),
      jsxs('div', {
        className: 'hid-meta', style: { marginTop: 0, paddingRight: 24 },
        children: [
          jsx('span', { className: 'hid-chip', children: i.stage }),
          jsx('span', { className: 'hid-faint', children: i.id }),
          i.source_profile ? jsx('span', { className: 'hid-faint', children: 'from ' + i.source_profile }) : null,
          jsx('span', { className: 'hid-age', children: 'captured ' + ago(i.created) + ' ago' })
        ]
      }),
      jsx(EditField, { tag: 'textarea', className: 'hid-title', rows: 1, value: i.title, field: 'title', save }),
      jsx(EditField, {
        tag: 'input', className: 'hid-summary', value: i.summary, field: 'summary', save,
        placeholder: 'One line on what this is and why it matters…'
      }),
      jsxs('div', {
        className: 'hid-fields',
        children: [
          jsxs('label', {
            children: ['Stage', jsx('select', {
              value: i.stage, disabled: frozen, onChange: e => save({ stage: e.target.value }),
              children: (frozen ? [i.stage] : EDIT_STAGES).map(s => jsx('option', { value: s, children: s }, s))
            })]
          }),
          jsxs('label', {
            children: ['Tags', jsx(EditField, { tag: 'input', className: 'hid-input', value: (i.tags || []).join(', '), field: 'tags', save })]
          })
        ]
      }),
      i.raw.trim() !== i.title.trim() ? jsx('div', { className: 'hid-raw', children: i.raw }) : null,

      i.attention.length
        ? jsxs('section', {
            className: 'hid-box hid-box-alert',
            children: [
              jsx('div', { className: 'hid-h4', children: 'Needs attention (' + i.attention.length + ')' }),
              ...i.attention.map((a, n) => jsxs('div', {
                style: { marginBottom: 6 },
                children: [
                  jsx('b', { children: a.title }), ' ',
                  jsx('span', { className: 'hid-alert', children: STATUS_TEXT[a.status] || a.status }),
                  a.note ? jsx('div', { className: 'hid-spec', style: { whiteSpace: 'pre-wrap' }, children: a.note }) : null
                ]
              }, n)),
              jsx('div', { className: 'hid-kv', children: 'Unblock or review tasks on the kanban. Notes you add below are sent to the unfinished tasks.' })
            ]
          })
        : null,

      openQ.length
        ? jsxs('section', {
            className: 'hid-box hid-box-q',
            children: [
              jsx('div', { className: 'hid-h4', children: 'Waiting on you (' + openQ.length + ')' }),
              ...openQ.map(n => jsx(Question, { n, ideaId: i.id, refresh }, n.id))
            ]
          })
        : null,

      i.items.length
        ? jsxs('section', {
            className: 'hid-box',
            children: [
              jsxs('div', {
                className: 'hid-h4',
                children: [
                  'Plan · ' + i.size + (i.lead ? ' · lead @' + i.lead : ''),
                  i.root_status
                    ? jsxs('span', { className: 'hid-right hid-muted', children: [jsx(Dot, { status: i.root_status }), 'outcome ' + i.root_status] })
                    : null
                ]
              }),
              jsx('ol', {
                className: 'hid-items',
                children: i.items.map(it => jsxs('li', {
                  children: [
                    jsxs('div', {
                      className: 'hid-item-head',
                      children: [
                        it.task_status ? jsx(Dot, { status: it.task_status }) : null,
                        jsx('b', { children: it.title }),
                        jsx('span', { className: 'hid-chip', children: '@' + it.assignee }),
                        it.depends.length ? jsx('span', { className: 'hid-faint', children: 'after ' + it.depends.join(', ') }) : null,
                        it.task_status ? jsx('span', { className: 'hid-muted', children: it.task_status }) : null
                      ]
                    }),
                    it.spec ? jsx('div', { className: 'hid-spec', children: it.spec }) : null,
                    jsx('div', { className: 'hid-kv', children: 'Done when: ' + it.done_when }),
                    it.verify ? jsxs('div', { className: 'hid-kv', children: ['Verify: ', jsx('code', { children: it.verify })] }) : null,
                    it.repo ? jsxs('div', { className: 'hid-kv', children: ['Repo: ', jsx('code', { children: it.repo })] }) : null
                  ]
                }, it.ord))
              })
            ]
          })
        : !frozen
          ? jsx('p', { className: 'hid-muted', style: { fontStyle: 'italic' }, children: 'No plan yet. Ask your agent to shape it: “shape the idea ' + i.title + '”.' })
          : null,

      i.stage === 'shaped' || (i.stage === 'exploring' && i.items.length)
        ? jsxs('section', {
            className: 'hid-box',
            children: [
              jsx('div', { className: 'hid-h4', children: 'Ready to promote?' }),
              i.problems.length
                ? jsx('ul', { className: 'hid-problems', children: i.problems.map(p => jsx('li', { children: p }, p)) })
                : jsx('p', {
                    className: 'hid-ok',
                    children: 'Plan passes the check. Promoting creates ' + i.items.length + ' kanban task' +
                      (i.items.length > 1 ? 's' : '') + (i.size === 'project' ? ' plus an outcome task for @' + i.lead : '') + '.'
                  }),
              jsx(Button, {
                disabled: busy || i.problems.length > 0 || i.stage !== 'shaped', onClick: promote,
                children: busy ? 'Promoting…' : 'Promote to kanban'
              }),
              i.stage !== 'shaped' && !i.problems.length
                ? jsx('span', { className: 'hid-muted', style: { marginLeft: 8 }, children: 'Move to shaped first' })
                : null
            ]
          })
        : null,

      i.root_result
        ? jsxs('section', { className: 'hid-box', children: [jsx('div', { className: 'hid-h4', children: 'Outcome' }), jsx('pre', { className: 'hid-pre', children: i.root_result })] })
        : null,

      jsxs('section', {
        style: { marginTop: 16 },
        children: [
          jsx('div', { className: 'hid-h4', children: 'Notes' }),
          ...history.map(n => jsxs('div', {
            className: 'hid-note hid-note-' + n.kind,
            children: [
              jsxs('div', { className: 'hid-note-head', children: [jsx('b', { children: n.author }), ' · ' + n.kind + ' · ' + ago(n.created) + ' ago'] }),
              jsx('div', { className: 'hid-note-body', children: n.body })
            ]
          }, n.id)),
          jsxs('div', {
            className: 'hid-row',
            children: [
              jsx('textarea', { className: 'hid-input hid-ta', value: note, placeholder: i.stage === 'promoted' ? 'Add a note. It’s also sent to the unfinished tasks…' : 'Add a thought…', onChange: e => setNote(e.target.value) }),
              jsx(Button, { size: 'sm', disabled: busy || !note.trim(), onClick: addNote, children: 'Add' })
            ]
          })
        ]
      }),

      i.stage === 'promoted'
        ? jsx('div', {
            className: 'hid-row', style: { marginTop: 18, alignItems: 'center' },
            children: confirmPark
              ? [
                  jsx('span', { className: 'hid-muted', children: 'Stop its unfinished kanban tasks and park it?' }, 'q'),
                  jsx(Button, { size: 'sm', variant: 'destructive', disabled: busy, onClick: park, children: busy ? 'Stopping…' : 'Stop and park' }, 'y'),
                  jsx(Button, { size: 'sm', variant: 'ghost', disabled: busy, onClick: () => setConfirmPark(false), children: 'Keep going' }, 'n')
                ]
              : jsx('span', { className: 'hid-muted hid-link', onClick: () => setConfirmPark(true), children: 'Stop work and park this idea' })
          })
        : null
    ]
  })
}

function IdeasPage() {
  const qc = useQueryClient()
  const q = useQuery({ queryKey: QK, queryFn: () => rest('/state'), refetchInterval: 15000 })
  const refresh = () => qc.refetchQueries({ queryKey: QK })
  const [sel, setSel] = useState(null)
  const [cap, setCap] = useState('')
  const [showParked, setShowParked] = useState(false)
  const [dropCol, setDropCol] = useState(null)
  const drag = useRef(null)
  const capRef = useRef(null)

  useEffect(() => {
    if (focusCapture && capRef.current) { focusCapture = false; capRef.current.focus() }
  })
  useEffect(() => {
    const onKey = e => {
      if (e.target.closest && e.target.closest('input, textarea, select, [contenteditable]')) return
      if (e.key === 'n' && !e.metaKey && !e.ctrlKey && capRef.current) { e.preventDefault(); capRef.current.focus() }
      if (e.key === 'Escape') setSel(null)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const style = jsx('style', { children: CSS })
  const st = q.data
  if (!st) {
    return jsxs('div', {
      className: 'hid-page',
      children: [
        style,
        q.error
          ? jsxs('div', {
              className: 'hid-banner',
              children: [
                jsx('b', { children: 'Couldn’t reach the ideas backend. ' }),
                errText(q.error),
                jsx('div', {
                  style: { marginTop: 6 },
                  children: 'Install and enable hermes-ideas on the Hermes server this app is connected to: ' +
                    '`hermes plugins install garrison-shoop/hermes-ideas --enable`, then restart the gateway.'
                })
              ]
            })
          : jsx('p', { className: 'hid-muted', children: 'Loading ideas…' })
      ]
    })
  }

  const by = s => st.ideas.filter(i => i.stage === s)
  const current = st.ideas.find(i => i.id === sel)
  const waiting = by('shaped').filter(i => !i.problems.length).length
  const questions = st.ideas.reduce((n, i) => n + (i.open_questions || 0), 0)
  const stuck = st.ideas.filter(i => i.attention.length)
  const stale = st.ideas
    .filter(i => ['spark', 'exploring', 'parked'].includes(i.stage) && Date.now() / 1000 - i.updated > 3 * 86400)
    .sort((a, b) => a.updated - b.updated)
    .slice(0, 3)

  const capture = () => {
    const v = cap.trim()
    if (!v) return
    api('/ideas', { text: v })
      .then(() => { setCap(''); toast('Captured'); refresh() })
      .catch(e => toast(errText(e), 'error'))
  }
  const onDrop = stage => e => {
    e.preventDefault()
    setDropCol(null)
    const id = drag.current
    drag.current = null
    if (!id) return
    api('/ideas/' + enc(id) + '/update', { fields: { stage } }).then(refresh).catch(er => toast(errText(er), 'error'))
  }
  const onDragStart = (e, id) => { drag.current = id; e.dataTransfer.effectAllowed = 'move' }
  const card = i => jsx(Card, { i, selected: sel === i.id, onOpen: setSel, onDragStart }, i.id)

  return jsxs('div', {
    className: 'hid-page',
    children: [
      style,
      jsxs('header', {
        className: 'hid-head',
        children: [
          jsxs('div', {
            children: [
              jsx('h1', { children: 'Ideas' }),
              jsx('div', {
                className: 'hid-muted',
                children: st.ideas.length + ' ideas · ' + waiting + ' awaiting your go · ' + questions + ' question' + (questions === 1 ? '' : 's') + ' for you'
              })
            ]
          }),
          jsxs('div', {
            className: 'hid-capture',
            children: [
              jsx('textarea', {
                ref: capRef, rows: 1, value: cap, placeholder: 'Dump a thought. Messy is fine.',
                onChange: e => setCap(e.target.value),
                onKeyDown: e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); capture() } }
              }),
              jsx('span', { children: '⏎ save · n to focus' })
            ]
          })
        ]
      }),
      !st.set_up
        ? jsx('div', {
            className: 'hid-banner',
            children: 'Not set up yet. Tell your general agent: “set up my idea backlog”. It will ask a few questions about your profiles and save your rules.'
          })
        : null,
      st.sync_error
        ? jsxs('div', { className: 'hid-banner', children: [jsx('b', { children: 'Kanban status may be out of date. ' }), st.sync_error] })
        : null,
      stuck.length
        ? jsxs('div', {
            className: 'hid-resurface',
            children: [
              jsx('span', { className: 'hid-alert', children: '⚠ Needs attention: ' }),
              ...stuck.map((i, n) => jsxs(Fragment, { children: [n ? ' · ' : '', jsx('a', { onClick: () => setSel(i.id), children: i.title })] }, i.id))
            ]
          })
        : null,
      stale.length
        ? jsxs('div', {
            className: 'hid-resurface',
            children: [
              jsx('i', { children: 'Worth another look: ' }),
              ...stale.map((i, n) => jsxs(Fragment, {
                children: [n ? ' · ' : '', jsx('a', { onClick: () => setSel(i.id), children: i.title }), jsx('span', { className: 'hid-faint', children: ' ' + ago(i.updated) })]
              }, i.id))
            ]
          })
        : null,
      jsx('div', {
        className: 'hid-board',
        children: COLS.map(([k, label, sub]) => jsxs('div', {
          className: 'hid-col' + (dropCol === k ? ' hid-drop' : ''),
          onDragOver: e => { if (drag.current && k !== 'promoted' && k !== 'done') { e.preventDefault(); setDropCol(k) } },
          onDragLeave: () => setDropCol(null),
          onDrop: onDrop(k),
          children: [
            jsxs('h2', {
              children: [
                jsx('span', { className: 'hid-dot hid-c-' + k }),
                jsxs('span', { className: 'hid-wrap', children: [jsxs('span', { children: [label, ' ', jsx('span', { className: 'hid-muted', children: by(k).length })] }), sub ? jsx('small', { children: sub }) : null] })
              ]
            }),
            ...(by(k).length ? by(k).map(card) : [jsx('div', { className: 'hid-empty', children: k === 'spark' ? 'Nothing captured yet.' : '—' }, 'empty')])
          ]
        }, k))
      }),
      jsxs('section', {
        className: 'hid-parked',
        children: [
          jsx('h3', { onClick: () => setShowParked(!showParked), children: 'Parked (' + by('parked').length + ') ' + (showParked ? '▾' : '▸') }),
          showParked
            ? jsx('div', {
                className: 'hid-parked-list',
                onDragOver: e => drag.current && e.preventDefault(),
                onDrop: onDrop('parked'),
                children: by('parked').map(card)
              })
            : null
        ]
      }),
      current ? jsx(Drawer, { i: current, onClose: () => setSel(null), refresh, getState: () => qc.getQueryData(QK) }, current.id) : null
    ]
  })
}

export default {
  id: ID,
  name: 'Ideas',
  register(ctx) {
    rest = ctx.rest
    ctx.register({ id: 'page', area: ROUTES_AREA, data: { path: PATH }, render: () => jsx(IdeasPage, {}) })
    ctx.register({ id: 'nav', area: SIDEBAR_NAV_AREA, data: { path: PATH, label: 'Ideas', codicon: 'lightbulb' } })
    ctx.register({ id: 'open', area: PALETTE_AREA, data: { label: 'Ideas: Open backlog', run: () => host.navigate(PATH) } })
    ctx.register({
      id: 'capture', area: PALETTE_AREA,
      data: { label: 'Ideas: Capture an idea', run: () => { focusCapture = true; host.navigate(PATH) } }
    })
  }
}
