import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api.js'

const FILES = ['IDENTITY.md', 'SOUL.md', 'MEMORY.md', 'TASKS.md']

function Editor({ name, visible, onSaved }) {
  const [text, setText] = useState('')
  const [state, setState] = useState('loading')
  const doc = useRef({ text: '', saved: '', version: null })
  const timer = useRef(null)
  const saving = useRef(false)

  const load = useCallback(async () => {
    try {
      const file = await api(`/brain/${name}`)
      doc.current = { text: file.content, saved: file.content, version: file.version }
      setText(file.content)
      setState('saved')
    } catch (e) {
      setState(e.message)
    }
  }, [name])

  // Pick up changes the agent made, unless there are unsaved edits here.
  useEffect(() => {
    if (visible && doc.current.text === doc.current.saved) load()
  }, [visible, load])

  const save = async () => {
    clearTimeout(timer.current)
    const current = doc.current
    if (saving.current || current.text === current.saved || current.version === null) return
    saving.current = true
    const content = current.text
    let ok = false
    try {
      const result = await api(`/brain/${name}`, 'PUT', { content, version: current.version })
      current.version = result.version
      current.saved = content
      ok = true
      setState(current.text === content ? 'saved' : 'unsaved')
      onSaved()
    } catch (e) {
      setState(e.status === 409 ? 'conflict' : e.message)
    }
    saving.current = false
    if (ok && current.text !== content) save()
  }

  const change = (value) => {
    setText(value)
    doc.current.text = value
    if (state === 'conflict') return
    setState('unsaved')
    clearTimeout(timer.current)
    timer.current = setTimeout(save, 700)
  }

  const labels = { loading: 'Loading…', saved: 'Saved', unsaved: 'Saving…' }

  return (
    <div className={visible ? 'flex min-h-0 flex-1 flex-col gap-2' : 'hidden'}>
      <textarea aria-label={name} value={text} spellCheck={false} disabled={state === 'loading'}
        className="field min-h-0 flex-1 resize-none font-mono leading-relaxed"
        onChange={(e) => change(e.target.value)}
        onKeyDown={(e) => {
          if ((e.ctrlKey || e.metaKey) && e.key === 's') {
            e.preventDefault()
            save()
          }
        }} />
      {state === 'conflict' ? (
        <p role="alert" className="text-sm text-hold">
          The agent changed this file while you were editing. Copy anything you need, then{' '}
          <button className="underline" onClick={load}>load the new version</button>.
        </p>
      ) : (
        <p className="text-xs text-muted">{labels[state] || state}</p>
      )}
    </div>
  )
}

export default function BrainView({ active, onSaved }) {
  const [tab, setTab] = useState(FILES[0])
  return (
    <div className="mx-auto flex h-full max-w-3xl flex-col gap-3 p-4 md:p-8">
      <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line">
        {FILES.map((name) => (
          <button key={name} role="tab" aria-selected={tab === name} onClick={() => setTab(name)}
            className={`border-b-2 px-3 py-2 font-mono text-sm ${tab === name ? 'border-accent' : 'border-transparent text-muted'}`}>
            {name}
          </button>
        ))}
      </div>
      {FILES.map((name) => (
        <Editor key={name} name={name} visible={active && tab === name} onSaved={onSaved} />
      ))}
    </div>
  )
}
