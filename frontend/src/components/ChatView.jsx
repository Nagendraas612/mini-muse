import { useEffect, useRef, useState } from 'react'
import { HeartPulse, Send, Square, Trash2 } from 'lucide-react'
import Markdown from 'react-markdown'
import { api } from '../api.js'
import ToolBlock from './ToolBlock.jsx'

// Remote images are never loaded: an injected image URL could leak data.
const components = {
  img: ({ alt, src }) => <span className="text-muted">[image not loaded: {alt || src}]</span>,
  a: ({ href, children }) => <a href={href} target="_blank" rel="noreferrer" title={href}>{children}</a>,
}

function Item({ item, pending }) {
  if (item.type === 'user')
    return <div className="ml-auto w-fit max-w-[85%] whitespace-pre-wrap rounded-lg bg-panel px-4 py-2">{item.text}</div>
  if (item.type === 'assistant')
    return (
      <div className="prose-chat break-words leading-relaxed">
        {item.source === 'heartbeat' && <p className="text-xs text-muted">Heartbeat report</p>}
        <Markdown components={components}>{item.text}</Markdown>
      </div>
    )
  if (item.type === 'tool')
    return <ToolBlock item={item} waiting={!item.done && pending.some((p) => p.run_id === item.run_id && p.tool === item.name)} />
  if (item.type === 'error') return <p role="alert" className="text-sm text-deny">{item.error}</p>
  return (
    <p className="flex items-center gap-2 text-xs text-muted">
      <HeartPulse size={12} /> {item.text} {new Date(item.ts * 1000).toLocaleTimeString()}
    </p>
  )
}

export default function ChatView({ live, identity, openSentinel }) {
  const [draft, setDraft] = useState('')
  const [error, setError] = useState('')
  const scroller = useRef(null)
  const stick = useRef(true)

  useEffect(() => {
    if (stick.current) scroller.current.scrollTop = scroller.current.scrollHeight
  }, [live.items])

  const act = async (request) => {
    setError('')
    try {
      await request()
      return true
    } catch (e) {
      setError(e.message)
      return false
    }
  }

  const send = async () => {
    const message = draft.trim()
    if (!message || live.busy) return
    stick.current = true
    if (await act(() => api('/chat', 'POST', { message }))) setDraft('')
  }

  return (
    <div className="flex h-full flex-col">
      <header className="flex justify-end gap-1 px-4 pt-2">
        <button className="btn text-muted hover:text-ink" onClick={() => act(() => api('/heartbeat', 'POST'))}>
          <HeartPulse size={14} /> Run heartbeat
        </button>
        <button className="btn text-muted hover:text-ink" disabled={live.busy} onClick={() => act(() => api('/chat', 'DELETE'))}>
          <Trash2 size={14} /> Clear
        </button>
      </header>

      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-4 py-4"
        onScroll={(e) => {
          const el = e.currentTarget
          stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
        }}>
        <div className="mx-auto max-w-2xl space-y-4">
          {live.items.length === 0 && (
            <p className="pt-16 text-center text-muted">Ask {identity.name} to work on a file, or research something with your approval first.</p>
          )}
          {live.items.map((item) => <Item key={item.id} item={item} pending={live.pending} />)}
        </div>
      </div>

      <footer className="border-t border-line p-4">
        <div className="mx-auto max-w-2xl space-y-2">
          {live.pending.length > 0 && (
            <button onClick={openSentinel} className="btn w-full justify-center border border-hold text-hold">
              {live.pending.length} action{live.pending.length > 1 ? 's' : ''} waiting for approval. Review
            </button>
          )}
          {error && <p role="alert" className="text-sm text-deny">{error}</p>}
          <div className="flex items-end gap-2">
            <textarea aria-label="Message" rows={2} value={draft} placeholder={`Message ${identity.name}`}
              className="field flex-1 resize-none"
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault()
                  send()
                }
              }} />
            {live.busy ? (
              <button onClick={() => act(() => api('/chat/stop', 'POST'))} className="btn border border-line">
                <Square size={16} /> Stop
              </button>
            ) : (
              <button onClick={send} disabled={!draft.trim()} className="btn bg-accent text-ground">
                <Send size={16} /> Send
              </button>
            )}
          </div>
        </div>
      </footer>
    </div>
  )
}
