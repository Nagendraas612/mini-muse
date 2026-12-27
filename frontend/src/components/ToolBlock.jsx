import { useEffect, useState } from 'react'
import { Check, ChevronRight, Loader2, X } from 'lucide-react'
import { raw } from '../api.js'
import { showJson } from './ApprovalCard.jsx'

function Screenshot({ name }) {
  const [src, setSrc] = useState('')
  useEffect(() => {
    let url = ''
    let gone = false
    raw(`/screenshots/${name}`)
      .then((r) => r.blob())
      .then((blob) => {
        if (gone) return
        url = URL.createObjectURL(blob)
        setSrc(url)
      })
      .catch(() => {})
    return () => {
      gone = true
      if (url) URL.revokeObjectURL(url)
    }
  }, [name])
  return src ? <img src={src} alt="Page as the agent saw it" className="max-h-80 rounded-md border border-line" /> : null
}

export default function ToolBlock({ item, waiting }) {
  const [open, setOpen] = useState(false)
  const Icon = !item.done ? Loader2 : item.ok ? Check : X
  const color = !item.done ? 'text-muted' : item.ok ? 'text-allow' : 'text-deny'
  return (
    <div className="space-y-2">
      <div className="rounded-md border border-line">
        <button onClick={() => setOpen(!open)} aria-expanded={open}
          className="flex w-full items-center gap-2 px-3 py-2 text-left text-sm">
          <ChevronRight size={14} className={open ? 'rotate-90' : ''} />
          <span className="font-mono">{item.name}</span>
          <span className={item.level === 'WRITE' ? 'text-hold' : 'text-muted'}>{item.level.toLowerCase()}</span>
          <span className="min-w-0 flex-1 truncate text-muted">{Object.values(item.args || {})[0]?.toString()}</span>
          {waiting && <span className="text-hold">waiting for you</span>}
          <Icon size={14} className={`${color} ${!item.done ? 'animate-spin' : ''}`} />
        </button>
        {open && (
          <div className="space-y-2 border-t border-line p-3 font-mono text-xs">
            <pre className="overflow-x-auto whitespace-pre-wrap break-all">{showJson(item.args)}</pre>
            {item.done && (
              <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words text-muted">{item.output}</pre>
            )}
          </div>
        )}
      </div>
      {item.screenshot && <Screenshot name={item.screenshot} />}
    </div>
  )
}
