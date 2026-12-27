import { describe, expect, it } from 'vitest'

// Words of one part of the app kept in files of their own
// (i18n/locales/parts/<part>/<code>.js): every language there, with the same
// keys and the same placeholders as English.

const LANGS = ['en', 'fr', 'es', 'pt', 'de', 'sw']
const files = import.meta.glob('../i18n/locales/parts/*/*.js', { eager: true, import: 'default' })
const parts = {}
for (const [path, words] of Object.entries(files)) {
  const [, part, lang] = path.match(/parts\/([^/]+)\/([^/]+)\.js$/)
  parts[part] = { ...parts[part], [lang]: words }
}

function flat(obj, prefix = '', out = {}) {
  for (const [k, v] of Object.entries(obj || {})) {
    const key = prefix ? `${prefix}.${k}` : k
    if (v && typeof v === 'object') flat(v, key, out)
    else out[key] = v
  }
  return out
}

const holes = (text) => [...new Set([...String(text).matchAll(/\{(\w+)\}/g)].map((m) => m[1]))].sort()

describe('the parts’ words', () => {
  it('are there', () => {
    expect(Object.keys(parts).length).toBeGreaterThan(0)
  })
  for (const [part, langs] of Object.entries(parts)) {
    it(`${part}: only the six languages`, () => {
      expect(Object.keys(langs).sort()).toEqual([...LANGS].sort())
    })
    const en = flat(langs.en)
    for (const lang of LANGS.slice(1)) {
      it(`${part}: ${lang} has every key English has, with its placeholders`, () => {
        const other = flat(langs[lang])
        expect(Object.keys(other).sort()).toEqual(Object.keys(en).sort())
        for (const [key, text] of Object.entries(en)) {
          expect(typeof other[key]).toBe('string')
          expect(holes(other[key])).toEqual(holes(text))
        }
      })
    }
  }
})

describe('a language and its parts', () => {
  it('arrive together', async () => {
    const i18n = await import('../i18n/index.js')
    await i18n.setLocale('fr')
    const fr = parts.rooms.fr.rooms.open
    expect(i18n.t('rooms.open')).toBe(fr)
    await i18n.setLocale('en')
    expect(i18n.t('rooms.open')).toBe(parts.rooms.en.rooms.open)
  })
})
