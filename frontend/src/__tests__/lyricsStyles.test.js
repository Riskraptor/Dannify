// Two ways the lyrics' styles went wrong without anything failing:
//
// * `:global(.a) .b` in a scoped style is compiled to `.a` alone: Vue puts
//   the inside of :global() in place of the whole selector. The karaoke and
//   reveal looks painted the word sweep's white gradient over the whole
//   lyrics pane that way. Written `:global(.a .b)` it is what it says.
// * A scoped `.is-compact .x` also matches the page's own `html.is-compact`
//   (a phone): the mini player's small, dim empty state was every phone's.
import { describe, it, expect } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const LYRICS = join(dirname(fileURLToPath(import.meta.url)), '..', 'components', 'lyrics')

function vueFiles(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    return statSync(path).isDirectory() ? vueFiles(path) : name.endsWith('.vue') ? [path] : []
  })
}

function styles(file) {
  return [...readFileSync(file, 'utf8').matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]).join('\n')
}

// Selectors only: what comes before each `{`, comments taken out.
function selectors(css) {
  return css
    .replace(/\/\*[\s\S]*?\*\//g, '')
    .split('{')
    .slice(0, -1)
    .map((part) => part.split(/[;}]/).pop().trim())
    .filter(Boolean)
}

const files = vueFiles(LYRICS)

describe('the lyrics styles', () => {
  it('are all found', () => {
    expect(files.length).toBeGreaterThan(20)
  })

  it('never follow :global(...) with more selector', () => {
    const wrong = []
    for (const file of files) {
      for (const sel of selectors(styles(file))) {
        for (const one of sel.split(',')) {
          if (/:global\([^)]*\)\s*\S/.test(one.trim())) wrong.push(`${file}: ${one.trim()}`)
        }
      }
    }
    expect(wrong).toEqual([])
  })

  it('never start a scoped selector with a class the page itself wears', () => {
    const pageClasses = ['is-compact', 'is-touch', 'is-desktop', 'is-tv', 'is-typing']
    const wrong = []
    for (const file of files) {
      for (const sel of selectors(styles(file))) {
        for (const one of sel.split(',')) {
          const first = one.trim().split(/\s+/)[0]
          if (pageClasses.some((c) => first === `.${c}`)) wrong.push(`${file}: ${one.trim()}`)
        }
      }
    }
    expect(wrong).toEqual([])
  })
})
