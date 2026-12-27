import { describe, expect, it, vi } from 'vitest'

vi.mock('/src/model/player', () => ({ usePlayer: () => ({}) }))
vi.mock('/src/model/connectivity', () => ({ useConnectivity: () => ({}) }))
vi.mock('/src/model/toast', () => ({ toast: () => {} }))
vi.mock('/src/desktop/bridge', () => ({ isTv: false }))
vi.mock('/src/model/lyrics/publish', () => ({ openLyricsEditor: () => {}, openLyricsSearch: () => {} }))

import en from '../i18n/locales/en-more.js'
import { lyricsCredit } from '../model/lyrics/useLyricsTools'

const t = (key, vars = {}) =>
  key
    .split('.')
    .reduce((obj, k) => obj[k], en)
    .replace(/\{(\w+)\}/g, (_m, name) => vars[name])

describe('the line under the lyrics', () => {
  it('names who the words are by, and the service they came through', () => {
    expect(lyricsCredit({ name: 'lrcred', credit: 'Apple Music', via: 'lrc.red' }, t)).toBe('Lyrics by Apple Music, via lrc.red')
    expect(lyricsCredit({ name: 'kugou', credit: 'KuGou' }, t)).toBe('Lyrics by KuGou')
    expect(lyricsCredit({ name: 'qq', credit: 'QQ Music' }, t)).toBe('Lyrics by QQ Music')
    expect(lyricsCredit({ name: 'ytm', credit: 'Musixmatch' }, t)).toBe('Lyrics by Musixmatch')
  })

  it('says nothing for LRCLIB, as before', () => {
    expect(lyricsCredit({ name: 'lrclib', credit: '' }, t)).toBe('')
    expect(lyricsCredit(null, t)).toBe('')
  })
})
