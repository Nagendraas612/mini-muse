import { Brain, LogOut, MessageSquare, ShieldCheck } from 'lucide-react'

const VIEWS = [
  { id: 'chat', label: 'Chat', icon: MessageSquare },
  { id: 'sentinel', label: 'Sentinel', icon: ShieldCheck },
  { id: 'brain', label: 'Brain', icon: Brain },
]

export default function Sidebar({ view, setView, identity, status, connected, pending, onSignOut }) {
  return (
    <aside className="flex shrink-0 items-center gap-2 border-b border-line p-3 md:w-52 md:flex-col md:items-stretch md:border-b-0 md:border-r">
      <div className="flex items-center gap-3 md:mb-4">
        <span aria-hidden className="flex h-9 w-9 items-center justify-center rounded-full border-2 text-lg"
          style={{ borderColor: identity.color }}>
          {identity.emoji}
        </span>
        <span className="hidden font-semibold sm:inline">{identity.name}</span>
      </div>
      <nav className="flex flex-1 gap-1 md:flex-col md:flex-none">
        {VIEWS.map(({ id, label, icon: Icon }) => (
          <button key={id} onClick={() => setView(id)} aria-current={view === id ? 'page' : undefined}
            className={`btn ${view === id ? 'bg-panel text-ink' : 'text-muted hover:text-ink'}`}>
            <Icon size={16} />
            {label}
            {id === 'sentinel' && pending > 0 && (
              <span className="ml-auto rounded-full bg-hold px-2 text-xs font-bold text-ground">{pending}</span>
            )}
          </button>
        ))}
      </nav>
      <div className="ml-auto text-xs text-muted md:ml-0 md:mt-auto md:space-y-2">
        <p className={connected ? '' : 'text-deny'}>{connected ? 'Connected' : 'Reconnecting…'}</p>
        {status && <p className="hidden break-all md:block">{status.model}</p>}
        <button onClick={onSignOut} className="hidden items-center gap-1 hover:text-ink md:flex">
          <LogOut size={12} /> Sign out
        </button>
      </div>
    </aside>
  )
}
