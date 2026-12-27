import { describe, expect, it } from 'vitest'
import en from '../i18n/locales/en.js'
import more from '../i18n/locales/en-more.js'
import android from '../i18n/locales/parts/android/en.js'
import { NEW_TOURS, highlightsOf, hasHighlights, newTour, tourSteps } from '../components/tour/steps.js'

// What each version brought, as a tour of its own and as the highlights of
// its "What's new".

const words = { ...en.tour, ...more.tour, ...android.tour }

describe('the "new" tour', () => {
  it('is the version’s own', () => {
    expect(newTour('4.18.0', false)).toBe(NEW_TOURS['4.18'].desktop)
    expect(newTour('4.18.2', true)).toBe(NEW_TOURS['4.18'].phone)
    expect(newTour('4.17.0', true)).toBe(NEW_TOURS['4.17'].phone)
  })

  it('a version without one shows the newest before it, or the newest of all', () => {
    expect(newTour('4.19.0', false)).toBe(NEW_TOURS['4.18'].desktop)
    expect(newTour('5.0.0', false)).toBe(NEW_TOURS['5.0'].desktop)
    expect(newTour('5.1.0', true)).toBe(NEW_TOURS['5.0'].phone)
    expect(newTour('', false)).toBe(NEW_TOURS[Object.keys(NEW_TOURS)[0]].desktop)
    expect(newTour('3.0.0', false)).toBe(NEW_TOURS[Object.keys(NEW_TOURS)[0]].desktop)
  })

  it('every step has its words', () => {
    for (const entry of Object.values(NEW_TOURS)) {
      for (const step of [...entry.desktop, ...entry.phone]) {
        expect(words[`${step.id}Title`], step.id).toBeTypeOf('string')
        expect(words[`${step.id}Text`], step.id).toBeTypeOf('string')
      }
    }
  })

  it('4.18 points at the update page, at About in Settings', () => {
    const step = NEW_TOURS['4.18'].phone.find((s) => s.id === 'n418Update')
    expect(step).toMatchObject({ target: 'update-hero', route: 'Settings', query: { pane: 'about' } })
    expect(NEW_TOURS['4.18'].phone.find((s) => s.id === 'n418Install')).toMatchObject({ optional: true })
  })

  it('the welcome tour is still there, a phone’s and a computer’s', () => {
    expect(tourSteps('welcome', { phone: false })[0].id).toBe('hello')
    expect(tourSteps('welcome', { phone: true }).some((s) => s.id === 'lyricsPhone')).toBe(true)
    expect(tourSteps('new', { phone: true, version: '4.18.0' })).toBe(NEW_TOURS['4.18'].phone)
  })
})

describe('highlights', () => {
  it('are the tour’s steps between hello and done', () => {
    const ids = highlightsOf('4.18.0', true).map((h) => h.id)
    expect(ids).toEqual(['n418Update', 'n418Install', 'n418Rooms', 'n418Live', 'n418Welcome'])
    expect(highlightsOf('4.18.0', true).every((h) => h.icon.startsWith('ph:'))).toBe(true)
  })

  it('only a version with a tour of its own has any', () => {
    expect(hasHighlights('4.18.0')).toBe(true)
    expect(hasHighlights('4.19.0')).toBe(false)
    expect(highlightsOf('nonsense')).toEqual([])
  })
})
