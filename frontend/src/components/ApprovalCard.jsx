import { useState } from 'react'
import { Check, X } from 'lucide-react'
import { api } from '../api.js'

// Make invisible and direction-changing characters visible, so a payload cannot disguise itself.
export const showJson = (value) =>
  JSON.stringify(value, null, 2).replace(
    /[\u007f-\u009f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]/g,
    (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, '0')}`,
  )

export default function ApprovalCard({ item }) {
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const total = item.expires_at - item.created_at
  const left = Math.max(0, item.expires_at - Date.now() / 1000)
  const [timing] = useState({ left, from: Math.min(1, left / total) })

  const decide = async (approve) => {
    setSending(true)
    try {
      await api(`/approvals/${item.approval_id}`, 'POST', { approve })
    } catch (e) {
      setError(e.message)
      setSending(false)
    }
  }

  return (
    <article className="overflow-hidden rounded-lg border border-hold/50 bg-panel">
      <div className="h-1 bg-hold drain" style={{ '--from': timing.from, animationDuration: `${timing.left}s` }} />
      <div className="space-y-3 p-4">
        <header className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-mono text-base font-semibold">{item.tool}</h2>
          <p className="text-xs text-muted">
            From {item.source}. Denied automatically at {new Date(item.expires_at * 1000).toLocaleTimeString()}.
          </p>
        </header>
        <p className="text-sm text-muted">{item.reason}</p>
        <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-all rounded-md bg-ground p-3 font-mono text-xs">
          {showJson(item.args)}
        </pre>
        {error && <p role="alert" className="text-sm text-deny">{error}</p>}
        <div className="flex gap-2">
          <button disabled={sending} onClick={() => decide(true)} className="btn bg-allow text-ground">
            <Check size={16} /> Approve
          </button>
          <button disabled={sending} onClick={() => decide(false)} className="btn border border-deny text-deny">
            <X size={16} /> Deny
          </button>
        </div>
      </div>
    </article>
  )
}
