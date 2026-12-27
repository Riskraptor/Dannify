// What a room's chat needs that is only words (model/room/chat.js): who a
// message names, how messages group, each person's colour, times.
import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import {
  ago,
  atWord,
  endsGroup,
  GROUP_GAP,
  hueOf,
  initial,
  left,
  matchPeople,
  timeOf,
  mentionsIn,
  mmss,
  names,
  parts,
  startsGroup,
  tint,
} from '/src/model/room/chat'

const people = [
  { id: 'a', name: 'Ana' },
  { id: 'b', name: 'Ana Maria' },
  { id: 'c', name: 'Juma' },
  { id: 'd', name: 'Ünal' },
]

describe('a face', () => {
  it('is the first letter, whatever the script', () => {
    expect(initial('amina')).toBe('A')
    expect(initial('  juma')).toBe('J')
    expect(initial('ünal')).toBe('Ü')
    expect(initial('😀 Party')).toBe('😀')
    expect(initial('')).toBe('?')
  })

  it('has the same colour for the same name everywhere', () => {
    expect(hueOf('Amina')).toBe(hueOf('Amina'))
    expect(hueOf('Amina')).not.toBe(hueOf('Juma'))
    expect(tint('Amina').background).toMatch(/^hsl\(\d+ 62% 42%\)$/)
  })
})

describe('a mention', () => {
  it('is @name, whole, in any case', () => {
    expect(names('hey @ana!', 'Ana')).toBe(true)
    expect(names('@Ana', 'Ana')).toBe(true)
    expect(names('@Anabel come', 'Ana')).toBe(false)
    expect(names('ana without the at', 'Ana')).toBe(false)
    expect(names('email ana@ana.com', 'Ana')).toBe(false)
    expect(names('@Ana Maria listen', 'Ana Maria')).toBe(true)
    expect(names('anything', '')).toBe(false)
  })

  it('names the people meant, the longest name first, never yourself', () => {
    expect(mentionsIn('@Ana Maria and @Juma', people, 'x')).toEqual(['b', 'c'])
    expect(mentionsIn('@Ana and @ana maria', people, 'x').sort()).toEqual(['a', 'b'])
    expect(mentionsIn('@Juma hi', people, 'c')).toEqual([])
    expect(mentionsIn('nobody', people)).toEqual([])
  })

  it('is cut out of the text to be shown apart, and the rest stays text', () => {
    expect(parts('hi @Juma <b>x</b>', people, 'Juma')).toEqual([
      { text: 'hi ' },
      { text: '@Juma', at: true, me: true },
      { text: ' <b>x</b>' },
    ])
    expect(parts('@Ana Maria, @ana', people, 'Ana')).toEqual([
      { text: '@Ana Maria', at: true, me: false },
      { text: ', ' },
      { text: '@ana', at: true, me: true },
    ])
    expect(parts('no one here', people)).toEqual([{ text: 'no one here' }])
    expect(parts('@someone else', people)).toEqual([{ text: '@someone else' }])
  })

  it('is offered while typing after an @', () => {
    expect(atWord('hello @Ju', 9)).toEqual({ start: 6, query: 'Ju' })
    expect(atWord('@', 1)).toEqual({ start: 0, query: '' })
    expect(atWord('mail@x', 6)).toBe(null)
    expect(atWord('hello @Ju and', 13)).toBe(null)
    expect(matchPeople(people, 'ma', 'x').map((p) => p.id)).toEqual(['b'])
    expect(matchPeople(people, 'an', 'a').map((p) => p.id)).toEqual(['b'])
    expect(matchPeople(people, '', 'a')).toHaveLength(3)
  })
})

describe('messages together', () => {
  const said = (from, local) => ({ kind: 'said', from, local })
  const list = [said('a', 0), said('a', 1000), said('b', 2000), { kind: 'line', local: 2500 }, said('b', 3000), said('b', 3000 + GROUP_GAP + 1)]

  it('group by person, broken by a line or a long pause', () => {
    expect(list.map((_, i) => startsGroup(list, i))).toEqual([true, false, true, true, true, true])
    expect(list.map((_, i) => endsGroup(list, i))).toEqual([false, true, true, true, true, true])
  })
})

describe('times', () => {
  it('say the time of day, in the language asked, and nothing when it cannot', () => {
    const at = new Date(2026, 10, 5, 14, 7).getTime()
    expect(timeOf(at, 'en-GB')).toBe('14:07')
    expect(timeOf(at, 'de')).toBe('14:07')
    expect(timeOf(Number.NaN, 'en')).toBe('')
    expect(timeOf(at, 'not a language!')).toBe('')
  })

  it('make a formatter once for each language, however many rows are drawn', () => {
    const counted = (name) => {
      const Real = Intl[name]
      const seen = { made: 0, restore: () => (Intl[name] = Real) }
      Intl[name] = class extends Real {
        constructor(...args) {
          super(...args)
          seen.made += 1
        }
      }
      return seen
    }
    const at = Date.now()
    const times = counted('DateTimeFormat')
    for (let i = 0; i < 200; i += 1) timeOf(at + i, 'pt-PT')
    times.restore()
    expect(times.made).toBe(1)
    const agos = counted('RelativeTimeFormat')
    for (let i = 0; i < 200; i += 1) ago(at - 5000, at, 'es-ES')
    agos.restore()
    expect(agos.made).toBe(1)
  })

  it('say how long ago, in the language asked', () => {
    const now = 1_000_000_000
    expect(ago(now - 5000, now, 'en')).toBe('now')
    expect(ago(now - 5 * 60_000, now, 'en')).toMatch(/5 min/)
    expect(ago(now - 2 * 3600_000, now, 'en')).toMatch(/2 h/)
    expect(ago(now - 5000, now, 'fr')).toMatch(/maintenant/i)
  })

  it('count down', () => {
    expect(mmss(65)).toBe('1:05')
    expect(mmss(-3)).toBe('0:00')
    const now = 0
    expect(left(42_000, now, 'en')).toBe('0:42')
    expect(left(12 * 60_000, now, 'en')).toMatch(/12 min/)
    expect(left(12 * 3600_000, now, 'en')).toMatch(/12 h/)
    expect(left((4 * 60 + 20) * 60_000, now, 'en')).toMatch(/4 h.*20 min/)
    // A few seconds into a twelve-hour code: twelve hours, never "11 hr 60 min".
    expect(left(12 * 3600_000 - 20_000, now, 'en')).not.toMatch(/60 min/)
    expect(left(12 * 3600_000 - 20_000, now, 'en')).toMatch(/^12 h/)
    expect(left(3600_000 - 10_000, now, 'en')).toMatch(/^1 h/)
  })
})

describe('a message of emoji', () => {
  it('is shown large when it is an emoji or three, and nothing else', async () => {
    const { onlyEmoji, isolate } = await import('/src/model/room/chat')
    expect(onlyEmoji('🔥')).toBe(true)
    expect(onlyEmoji('🔥🔥🔥')).toBe(true)
    expect(onlyEmoji(' 👍🏽 ❤️ ')).toBe(true)
    expect(onlyEmoji('👨‍👩‍👧')).toBe(true)
    expect(onlyEmoji('🇰🇪')).toBe(true)
    expect(onlyEmoji('🔥🔥🔥🔥')).toBe(false)
    expect(onlyEmoji('ok 🔥')).toBe(false)
    expect(onlyEmoji('123')).toBe(false)
    expect(onlyEmoji('')).toBe(false)
    expect(isolate('محمد')).toBe('⁨محمد⁩')
  })
})

describe('a room’s screens on a phone', () => {
  const read = (name) => readFileSync(new URL(`../components/room/${name}`, import.meta.url), 'utf8')

  it('a person’s row offers one sheet, not five buttons in a row', () => {
    const panel = read('RoomPanel.vue')
    expect(panel).toContain('personSheet(m, $event)')
    expect(panel).toMatch(/v-if="phone && room\.you && m\.id !== room\.you\.id"[\s\S]*v-else-if="!phone"/)
  })

  it('a message’s menu, the attachments and what everyone can do open as sheets', () => {
    const chat = read('RoomChat.vue')
    expect(chat).toContain('opensAsSheet(e)')
    expect(chat).toContain('messageMenu(m,')
    expect(read('RoomPanel.vue')).toContain('levelSheet(perm, $event)')
  })

  it('a long chat draws in chunks, and a row again only when it changes', () => {
    const chat = read('RoomChat.vue')
    expect(chat).toContain('v-for="c in chunks"')
    expect(chat).toContain('v-memo="rowWatches(m, c.from + j)"')
    expect(chat).toContain('content-visibility: auto')
  })

  it('older messages joining hold the place by a row on screen, never twice over', () => {
    // Added to the browser's own holding of its place, this threw the reader
    // a screenful away (measured: 3.7 thousand pixels; now none).
    const chat = read('RoomChat.vue')
    expect(chat).toContain('row.getBoundingClientRect().top - top')
    expect(chat).not.toContain('scrollHeight - before')
  })

  it('nothing claims more than is true of a private chat', () => {
    for (const lang of ['en', 'de', 'es', 'fr', 'pt', 'sw']) {
      const words = readFileSync(new URL(`../i18n/locales/parts/rooms/${lang}.js`, import.meta.url), 'utf8')
      expect(words, lang).not.toMatch(/end.to.end|encrypt|verschl|cifrad|chiffr|criptograf|WebSocket|relay|YouTube/i)
    }
  })
})

// Found walking rooms through as people meet them (2026-11).
describe('words as the relay passes them on', () => {
  it('a cut never leaves half an emoji, and half of one already there is made whole', async () => {
    const { cut } = await import('/src/model/room/chat')
    expect(cut('ab😀', 3)).toBe('ab')
    expect(cut('ab😀', 4)).toBe('ab😀')
    expect(cut('short', 300)).toBe('short')
    expect(cut('x\ud83d', 10)).toBe('x\ufffd')
    expect(cut('\udc00y', 10)).toBe('\ufffdy')
  })

  it('a message is tidied as the relay tidies it, so this device knows its own when it comes back', async () => {
    const { cleanSay } = await import('/src/model/room/chat')
    expect(cleanSay('  one\n\n\n\ntwo  ')).toBe('one\n\ntwo')
    expect(cleanSay('a\u0007b‮c⁨d⁩')).toBe('abcd')
    expect(cleanSay('　 hi ')).toBe('hi')
    expect(cleanSay('⁦⁩')).toBe('')
    expect(cleanSay('x'.repeat(299) + '  y', 300)).toBe('x'.repeat(299))
    expect(cleanSay('tab\tkept')).toBe('tab\tkept')
  })

  it('a name too, cut whole at 32', async () => {
    const { cleanName } = await import('/src/model/room/chat')
    expect(cleanName(' Ana‮ ')).toBe('Ana')
    expect(cleanName('n'.repeat(31) + '🎧')).toBe('n'.repeat(31))
    expect(cleanName('\u0000')).toBe('')
  })
})

describe('a room’s screens, as people use them', () => {
  const read = (name) => readFileSync(new URL(`../components/room/${name}`, import.meta.url), 'utf8')

  it('on a small phone with its keyboard up, the messages give way and the box stays in sight', () => {
    const chat = read('RoomChat.vue')
    expect(chat).toMatch(/\.rc-scroll \{[^}]*min-height: min\(200px, 12vh\)/)
    expect(chat).toMatch(/@media \(max-height: 420px\) \{\s*\.rc-typing \{\s*height: 18px;/)
    expect(read('RoomPrivate.vue')).toMatch(/\.rv-scroll \{[^}]*min-height: min\(160px, 12vh\)/)
    expect(read('RoomPanel.vue')).toMatch(/@media \(max-height: 420px\) \{\s*\.is-phone \.rp-head \{\s*height: 44px;/)
  })

  it('Send in a private chat keeps the keyboard up, which a moment’s reconnecting does not take down', () => {
    const view = read('RoomPrivate.vue')
    expect(view).toMatch(/class="rv-send[^>]*@mousedown\.prevent/)
    expect(view).toContain(":disabled=\"!!why && !PASSING.includes(why)\"")
    expect(view).toContain('if (!desktop.isAndroid) box.value?.focus(')
  })

  it('an invite opened while in a room says so or asks, every time it is opened', () => {
    const panel = read('RoomPanel.vue')
    expect(panel).toContain("window.addEventListener('dannify:open-room', onOpenRoom)")
    expect(panel).toContain("window.removeEventListener('dannify:open-room', onOpenRoom)")
    expect(panel).toContain("t('rooms.switchTitle')")
    expect(panel).toContain("t('rooms.alreadyIn')")
  })

  it('what it says is in every language', () => {
    for (const lang of ['en', 'de', 'es', 'fr', 'pt', 'sw']) {
      const words = readFileSync(new URL(`../i18n/locales/parts/rooms/${lang}.js`, import.meta.url), 'utf8')
      for (const key of ['alreadyIn', 'switchTitle', 'switchText', 'switchJoin']) expect(words, `${lang} ${key}`).toMatch(new RegExp(`\\n    ${key}: '`))
      expect(words, lang).toMatch(/switchText: '[^']*\{code\}/)
    }
  })
})
