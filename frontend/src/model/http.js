// Talking to Dannify's own server, on the browser's own fetch.
//
// Shaped like the library it replaces (axios), so nothing that calls it had to
// change: get, post, patch, put and delete; `params`, `timeout` and `signal`;
// a promise of `{ data, status, headers }`. A request the server answered with
// an error rejects with `.response = { status, data }`; one it never answered
// rejects without a response, with `code` 'ECONNABORTED' when it timed out and
// name 'CanceledError' when it was called off. That library was the heaviest
// thing the window loaded after Vue itself, for what fetch already does.

function query(params) {
  const q = new URLSearchParams()
  for (const [key, value] of Object.entries(params || {})) {
    if (value === undefined || value === null) continue
    if (Array.isArray(value)) value.forEach((v) => q.append(key, String(v)))
    else q.append(key, String(value))
  }
  return q.toString()
}

function failure(message, extra) {
  const err = new Error(message)
  err.isAxiosError = true // what the rest of the app checks for
  return Object.assign(err, extra)
}

// Told when the server refuses for the owner (Backend/dannify/control.py):
// Dannify paused, or a part of it switched off. model/control.js listens.
let ownerRefusal = null
export function onOwnerRefusal(fn) {
  ownerRefusal = fn
}

function byOwner(status, data) {
  return !!data && typeof data === 'object' && (
    (status === 503 && data.detail === 'paused') || (status === 403 && data.detail === 'switched_off')
  )
}

async function readBody(res) {
  const text = await res.text()
  if (!text) return ''
  try {
    return JSON.parse(text)
  } catch {
    return text
  }
}

function copyData(data) {
  if (!data || typeof data !== 'object') return data
  try {
    return structuredClone(data)
  } catch {
    return JSON.parse(JSON.stringify(data))
  }
}

// A shared answer, with data of the caller's own.
function copied(res) {
  return { data: copyData(res.data), status: res.status, headers: res.headers }
}

export function createClient({ baseURL = '' } = {}) {
  async function request(method, url, data, config = {}) {
    let full = /^[a-z]+:/i.test(url) ? url : baseURL + url
    const qs = query(config.params)
    if (qs) full += (full.includes('?') ? '&' : '?') + qs

    const headers = { Accept: 'application/json, text/plain, */*', ...(config.headers || {}) }
    let body
    if (data !== undefined && data !== null) {
      const raw = typeof data === 'string' || data instanceof Blob || data instanceof FormData
      body = raw ? data : JSON.stringify(data)
      if (!raw) headers['Content-Type'] = 'application/json'
    }

    // One controller for the time limit and for whoever may call it off.
    const controller = new AbortController()
    let timedOut = false
    const timeout = Number(config.timeout) || 0
    const timer = timeout > 0 ? setTimeout(() => ((timedOut = true), controller.abort()), timeout) : 0
    const outer = config.signal
    const forward = () => controller.abort()
    if (outer) {
      if (outer.aborted) controller.abort()
      else outer.addEventListener('abort', forward, { once: true })
    }

    let res
    try {
      res = await fetch(full, { method, headers, body, signal: controller.signal })
    } catch (err) {
      if (timedOut) throw failure(`timeout of ${timeout}ms exceeded`, { code: 'ECONNABORTED' })
      if (controller.signal.aborted) throw failure('canceled', { name: 'CanceledError', code: 'ERR_CANCELED' })
      throw failure('Network Error', { code: 'ERR_NETWORK', cause: err })
    } finally {
      clearTimeout(timer)
      if (outer) outer.removeEventListener('abort', forward)
    }

    const response = { data: await readBody(res).catch(() => ''), status: res.status, headers: res.headers }
    // "Not changed" (304) is an answer: to an ask that sent the version it
    // has (If-None-Match), which keeps what it has (model/api.js).
    if (!res.ok && res.status !== 304) {
      const owner = byOwner(res.status, response.data)
      if (owner && ownerRefusal) ownerRefusal(response.data)
      throw failure(`Request failed with status code ${res.status}`, { response, status: res.status, ownerRefused: owner })
    }
    return response
  }

  // The same read asked for again while it is on its way (two parts of the
  // window wanting the same list, a page and its prefetch, a song's details
  // as it starts) shares that request instead of making another. Only while
  // it is on its way: the next ask after the answer asks again, so nothing
  // grows old here. Each caller gets data of its own, copied before any of
  // them can change it. A request its caller may call off (`signal`) or that
  // asks not to share (`shared: false`) goes alone.
  const onTheWay = new Map()
  function get(url, config = {}) {
    if (config.signal || config.shared === false) return request('GET', url, undefined, config)
    const key = `${url}?${query(config.params)}#${Number(config.timeout) || 0}#${JSON.stringify(config.headers || {})}`
    const running = onTheWay.get(key)
    if (running) return running.then(copied)
    const sent = request('GET', url, undefined, config)
    const done = () => {
      if (onTheWay.get(key) === sent) onTheWay.delete(key)
    }
    sent.then(done, done)
    onTheWay.set(key, sent)
    // Through a step of its own, like everyone joining it: the copies are
    // taken before the first caller's own code runs.
    return sent.then((res) => res)
  }

  return {
    get,
    delete: (url, config) => request('DELETE', url, undefined, config),
    post: (url, data, config) => request('POST', url, data, config),
    put: (url, data, config) => request('PUT', url, data, config),
    patch: (url, data, config) => request('PATCH', url, data, config),
  }
}
