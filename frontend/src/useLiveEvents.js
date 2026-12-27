import { useEffect, useReducer } from 'react'
import { getToken } from './api.js'

const empty = { items: [], pending: [], busy: false, connected: false }

function apply(state, event) {
  const items = state.items
  const update = (match, change) => items.map((item) => (match(item) ? { ...item, ...change(item) } : item))
  const streaming = (item) => item.type === 'assistant' && item.streaming && item.run_id === event.run_id

  switch (event.type) {
    case 'user_message':
      return { ...state, busy: true, items: [...items, { ...event, type: 'user' }] }
    case 'token':
      return items.some(streaming)
        ? { ...state, items: update(streaming, (i) => ({ text: i.text + event.text })) }
        : { ...state, items: [...items, { ...event, type: 'assistant', streaming: true }] }
    case 'assistant_message':
      return items.some(streaming)
        ? { ...state, items: update(streaming, () => ({ text: event.text, streaming: false })) }
        : { ...state, items: [...items, { ...event, type: 'assistant' }] }
    case 'tool_start':
      return { ...state, items: [...items, { ...event, type: 'tool', done: false }] }
    case 'tool_result':
      return {
        ...state,
        items: update(
          (i) => i.type === 'tool' && !i.done && i.call_id === event.call_id && i.run_id === event.run_id,
          () => ({ done: true, ok: event.ok, output: event.output, screenshot: event.screenshot }),
        ),
      }
    case 'heartbeat':
    case 'notice':
      return { ...state, items: [...items, event] }
    case 'run_end': {
      const settled = update(streaming, () => ({ streaming: false }))
      const next = event.error ? [...settled, { ...event, type: 'error' }] : settled
      return { ...state, busy: event.source === 'chat' ? false : state.busy, items: next }
    }
    case 'approval_request':
      return { ...state, pending: [...state.pending.filter((p) => p.approval_id !== event.approval.approval_id), event.approval] }
    case 'approval_resolved':
      return { ...state, pending: state.pending.filter((p) => p.approval_id !== event.approval_id) }
    case 'cleared':
      return { ...state, items: [] }
    default:
      return state
  }
}

function reducer(state, event) {
  if (event.type === 'connection') return { ...state, connected: event.connected }
  if (event.type === 'snapshot') {
    const replayed = event.events.reduce(apply, empty)
    return { ...replayed, pending: event.pending, busy: event.busy, connected: true }
  }
  return apply(state, event)
}

export function useLiveEvents(onUnauthorized) {
  const [state, dispatch] = useReducer(reducer, empty)

  useEffect(() => {
    let socket
    let retry
    let closed = false
    const connect = () => {
      socket = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`)
      socket.onopen = () => socket.send(JSON.stringify({ token: getToken() }))
      socket.onmessage = (message) => dispatch(JSON.parse(message.data))
      socket.onclose = (event) => {
        if (closed) return
        dispatch({ type: 'connection', connected: false })
        if (event.code === 4401) onUnauthorized()
        else retry = setTimeout(connect, 2000)
      }
    }
    connect()
    return () => {
      closed = true
      clearTimeout(retry)
      socket.close()
    }
  }, [onUnauthorized])

  return state
}
