// Dannify says its own name. Google is named only where it is the sign-in.
import { describe, it, expect } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    return statSync(path).isDirectory() ? files(path) : [path]
  })
}

describe('the words people read', () => {
  it('never name the catalogue, in any language', () => {
    const said = files('src/i18n/locales')
      .flatMap((file) => readFileSync(file, 'utf8').split('\n').map((line) => ({ file, line })))
      // The keys' own names are never shown.
      .filter(({ line }) => /YouTube|YT Music/i.test(line.replace(/^\s*\w+:/, '')))
    expect(said).toEqual([])
  })
})

describe('a story', () => {
  const page = readFileSync('src/views/Recap.vue', 'utf8')
  it('opens still, and turns by itself only once Play is pressed', () => {
    expect(page).toContain('const paused = ref(true)')
    expect(page).toMatch(/function startPlaying\(\) \{\s+paused\.value = false/)
  })
  it('never starts the music by itself: following it is not remembered', () => {
    expect(page).toContain('const follow = ref(false)')
    expect(page).not.toContain('recapFollow')
  })
})
