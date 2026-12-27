const KEY = 'muse-token'

export const getToken = () => localStorage.getItem(KEY) || ''
export const setToken = (token) =>
  token ? localStorage.setItem(KEY, token) : localStorage.removeItem(KEY)

export async function raw(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({}))
    const error = new Error(typeof body.detail === 'string' ? body.detail : `Request failed (${response.status})`)
    error.status = response.status
    throw error
  }
  return response
}

export const api = async (path, method = 'GET', body) =>
  (await raw(path, { method, body: body ? JSON.stringify(body) : undefined })).json()
