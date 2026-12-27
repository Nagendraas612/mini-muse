import { useCallback, useEffect, useState } from 'react'
import { api, getToken, setToken } from './api.js'
import { useLiveEvents } from './useLiveEvents.js'
import Sidebar from './components/Sidebar.jsx'
import ChatView from './components/ChatView.jsx'
import SentinelView from './components/SentinelView.jsx'
import BrainView from './components/BrainView.jsx'
import TokenGate from './components/TokenGate.jsx'

function parseIdentity(text) {
  const read = (key, fallback) => text.match(new RegExp(`^${key}:\\s*(.+)$`, 'm'))?.[1].trim() || fallback
  return { name: read('name', 'Muse'), emoji: read('avatar_emoji', '🪶'), color: read('avatar_color', '#8ea2ff') }
}

function Shell({ onSignOut }) {
  const [view, setView] = useState('chat')
  const [identity, setIdentity] = useState(parseIdentity(''))
  const [status, setStatus] = useState(null)
  const live = useLiveEvents(onSignOut)

  const loadIdentity = useCallback(() => {
    api('/brain/IDENTITY.md').then((file) => setIdentity(parseIdentity(file.content))).catch(() => {})
  }, [])

  useEffect(() => {
    loadIdentity()
    api('/status').then(setStatus).catch(() => {})
  }, [loadIdentity, live.connected])

  useEffect(() => {
    document.title = live.pending.length ? `(${live.pending.length}) ${identity.name}` : identity.name
  }, [live.pending.length, identity.name])

  return (
    <div className="flex h-full flex-col md:flex-row">
      <Sidebar view={view} setView={setView} identity={identity} status={status}
        connected={live.connected} pending={live.pending.length} onSignOut={onSignOut} />
      <main className="min-h-0 min-w-0 flex-1">
        {view === 'chat' && <ChatView live={live} identity={identity} openSentinel={() => setView('sentinel')} />}
        {view === 'sentinel' && <SentinelView pending={live.pending} />}
        <div className={view === 'brain' ? 'h-full' : 'hidden'}>
          <BrainView onSaved={loadIdentity} active={view === 'brain'} />
        </div>
      </main>
    </div>
  )
}

export default function App() {
  const [signedIn, setSignedIn] = useState(Boolean(getToken()))
  const signOut = useCallback(() => {
    setToken('')
    setSignedIn(false)
  }, [])
  return signedIn ? <Shell onSignOut={signOut} /> : <TokenGate onSignIn={() => setSignedIn(true)} />
}
