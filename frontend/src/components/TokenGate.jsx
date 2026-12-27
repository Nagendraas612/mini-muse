import { useState } from 'react'
import { api, setToken } from '../api.js'

export default function TokenGate({ onSignIn }) {
  const [value, setValue] = useState('')
  const [error, setError] = useState('')

  const submit = async (event) => {
    event.preventDefault()
    setToken(value.trim())
    try {
      await api('/status')
      onSignIn()
    } catch (e) {
      setToken('')
      setError(e.status === 401 ? 'That token does not match SENTINEL_UI_TOKEN.' : e.message)
    }
  }

  return (
    <div className="flex h-full items-center justify-center p-6">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4">
        <h1 className="text-2xl font-semibold">Mini-Muse</h1>
        <label className="block text-sm text-muted" htmlFor="token">
          Paste the SENTINEL_UI_TOKEN value from your .env file.
        </label>
        <input id="token" type="password" autoFocus value={value}
          onChange={(e) => setValue(e.target.value)} className="field w-full" />
        {error && <p role="alert" className="text-sm text-deny">{error}</p>}
        <button type="submit" disabled={!value.trim()} className="btn bg-accent text-ground">Sign in</button>
      </form>
    </div>
  )
}
