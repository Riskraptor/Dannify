import { describe, expect, it, vi } from 'vitest'

// The library's lists carry the server's version (ETag). The window sends it
// back when it asks again and keeps what it has when told "not changed"
// (304): a big library is not sent again every time the window comes back to
// the front. What is current is always the server's to say.

vi.mock('/src/config.js', () => ({
  default: { PROTOCOL: 'http:', WS_PROTOCOL: 'ws:', BACKEND: 'localhost', PORT: 1, BASEURL: '' },
}))

class QuietSocket {
  close() {}
}
vi.stubGlobal('WebSocket', QuietSocket)

const server = { version: 'v1', library: { tracks: [{ file: 'a.mp3' }] }, fail: false }
const asked = []
vi.stubGlobal(
  'fetch',
  vi.fn(async (url, init = {}) => {
    const path = new URL(String(url), 'http://localhost').pathname
    const sent = (init.headers || {})['If-None-Match']
    asked.push({ path, sent })
    if (path === '/api/library') {
      if (server.fail) return new Response(JSON.stringify({ detail: 'busy' }), { status: 500 })
      const tag = `"library-${server.version}"`
      if (sent === tag) return new Response(null, { status: 304, headers: { ETag: tag } })
      await new Promise((r) => setTimeout(r, 5))
      return new Response(JSON.stringify(server.library), { status: 200, headers: { ETag: tag } })
    }
    return new Response('{}', { status: 200 })
  })
)

const API = (await import('/src/model/api')).default
const libraryAsks = () => asked.filter((a) => a.path === '/api/library')

describe('the library lists, by version', () => {
  it('asks with no version first, then with the one it has, and keeps what it has when nothing changed', async () => {
    const first = await API.getLibrary()
    expect(first.status).toBe(200)
    expect(first.data.tracks).toEqual([{ file: 'a.mp3' }])
    expect(libraryAsks()[0].sent).toBeUndefined()

    const again = await API.getLibrary()
    expect(libraryAsks().at(-1).sent).toBe('"library-v1"')
    expect(again.status).toBe(200)
    expect(again.data).toBe(first.data) // the same list, not sent again
  })

  it('takes the new list the moment the folder changed', async () => {
    server.version = 'v2'
    server.library = { tracks: [{ file: 'a.mp3' }, { file: 'b.mp3' }] }
    const changed = await API.getLibrary()
    expect(changed.data.tracks).toHaveLength(2)
    expect(libraryAsks().at(-1).sent).toBe('"library-v1"')
    await API.getLibrary()
    expect(libraryAsks().at(-1).sent).toBe('"library-v2"')
  })

  it('asks once for two readers at once', async () => {
    server.version = 'v3'
    const before = libraryAsks().length
    const [a, b] = await Promise.all([API.getLibrary(), API.getLibrary()])
    expect(libraryAsks().length).toBe(before + 1)
    expect(a.data).toEqual(b.data)
  })

  it('keeps its version through a failure, and asks with it after', async () => {
    server.fail = true
    await expect(API.getLibrary()).rejects.toBeTruthy()
    server.fail = false
    const back = await API.getLibrary()
    expect(libraryAsks().at(-1).sent).toBe('"library-v3"')
    expect(back.status).toBe(200)
    expect(back.data.tracks).toHaveLength(2)
  })
})
