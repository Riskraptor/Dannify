// Opening the room's window (model/room/state.js): from a button, from an
// invite, from a notification pressed.
import { describe, it, expect, vi, afterAll } from 'vitest'

const target = new EventTarget()
const opened = []
target.addEventListener('dannify:open-room', (e) => opened.push(e.detail))
// Before the import: state.js listens for notifications as it is read.
vi.stubGlobal('window', target)
afterAll(() => vi.unstubAllGlobals())

const { room, openRoom } = await import('/src/model/room/state')

describe('opening the room', () => {
  it('takes a button’s click for no code at all', () => {
    // PlayerBar.vue and PhoneNowPlaying.vue: @click="openRoom". The click
    // was taken for the code once: "[object PointerEvent]" in the boxes.
    opened.length = 0
    openRoom({ type: 'click', isTrusted: true })
    openRoom(new Event('pointerup'))
    expect(opened).toEqual([{ code: '' }, { code: '' }])
    expect(room.openTab).toBe('')
  })

  it('takes an invite’s code, however it was written, and a tab', () => {
    opened.length = 0
    openRoom('Join me: ABC 234')
    openRoom('ABC10O')
    openRoom('', 'chat')
    expect(opened).toEqual([{ code: 'ABC234' }, { code: '' }, { code: '' }])
    expect(room.openTab).toBe('chat')
    room.openTab = ''
  })

  it('asks for the box to type in when a message’s notification is pressed, not for any other', () => {
    room.composeAsked = 0
    target.dispatchEvent(new CustomEvent('dannify:notification-click', { detail: { tag: 'room-knock' } }))
    expect(room.composeAsked).toBe(0)
    target.dispatchEvent(new CustomEvent('dannify:notification-click', { detail: { tag: 'room-chat' } }))
    expect(room.composeAsked).toBeGreaterThan(0)
    room.composeAsked = 0
    target.dispatchEvent(new CustomEvent('dannify:notification-click', { detail: { tag: 'room-mention' } }))
    expect(room.composeAsked).toBeGreaterThan(0)
    room.composeAsked = 0
    room.openTab = ''
  })

  it('opens on the chat when a message’s notification is pressed', () => {
    for (const [kind, tag, tab] of [
      ['dannify:notification-click', 'room-mention', 'chat'],
      ['dannify:notification-open', 'room-chat', 'chat'],
      ['dannify:notification-click', 'room-knock', ''],
      ['dannify:notification-click', 'room', ''],
    ]) {
      opened.length = 0
      room.openTab = ''
      target.dispatchEvent(new CustomEvent(kind, { detail: { tag } }))
      expect(opened, `${kind} ${tag}`).toEqual([{ code: '' }])
      expect(room.openTab).toBe(tab)
    }
    opened.length = 0
    target.dispatchEvent(new CustomEvent('dannify:notification-click', { detail: { tag: 'update' } }))
    expect(opened).toEqual([])
  })
})
