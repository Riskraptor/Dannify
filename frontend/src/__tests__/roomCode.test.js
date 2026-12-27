// A room's code, read out of whatever was typed, pasted or shared
// (model/room/code.js, state.js).
import { describe, it, expect } from 'vitest'
import { codeLetters, findCode, hasStrangers, isCode, linkIn } from '/src/model/room/code'
import { codeFrom, inviteIn, inviteLink } from '/src/model/room/state'

describe('the letters of a code', () => {
  it('are upper case, and only those a code can have', () => {
    expect(codeLetters('abc 2-34')).toBe('ABC234')
    expect(codeLetters('O0I1abc')).toBe('ABC')
    expect(codeLetters('')).toBe('')
    expect(codeLetters(null)).toBe('')
  })

  it('knows a letter no code has, but not a space or a dash', () => {
    expect(hasStrangers('o')).toBe(true)
    expect(hasStrangers('1')).toBe(true)
    expect(hasStrangers('é')).toBe(true)
    expect(hasStrangers(' ')).toBe(false)
    expect(hasStrangers('-')).toBe(false)
    expect(hasStrangers('abc')).toBe(false)
  })

  it('is whole at six', () => {
    expect(isCode('ABC234')).toBe(true)
    expect(isCode('ABC23')).toBe(false)
    expect(isCode('abc234')).toBe(false)
  })
})

describe('a code in what was pasted', () => {
  const share = (code, e) =>
    `Listen with me on Dannify. Room code ${code}: https://riskraptor.github.io/Dannify/join/?c=${code}${e ? `&e=${e}` : ''}`

  it('comes from the invite Dannify shares, with when it ends', () => {
    expect(findCode(share('QWE234', 1793000000))).toEqual({ code: 'QWE234', ends: 1793000000000, link: true })
    expect(findCode(share('QWE234'))).toEqual({ code: 'QWE234', ends: 0, link: true })
    expect(findCode('https://riskraptor.github.io/Dannify/join/#zxc234')).toEqual({ code: 'ZXC234', ends: 0, link: true })
    expect(findCode('open dannify://join/rty234 please')).toEqual({ code: 'RTY234', ends: 0, link: true })
  })

  it('comes from the code alone, however it was written', () => {
    for (const text of ['ABC234', 'abc234', ' abc 234 ', 'ABC-234', 'abc\n234']) {
      expect(findCode(text)).toEqual({ code: 'ABC234', ends: 0, link: false })
    }
  })

  it('comes from a message with the code in it', () => {
    expect(findCode('Join my room: ABC 234 on Dannify').code).toBe('ABC234')
    expect(findCode('Room code ABC234, see you there').code).toBe('ABC234')
    expect(findCode('PLEASE JOIN ABC234').code).toBe('ABC234')
  })

  it('is nowhere in words, links of other kinds, or too many codes to choose from', () => {
    expect(findCode('hello there friend')).toBe(null)
    expect(findCode('https://example.com/ABC234x')).toBe(null)
    expect(findCode('ABC234 or DEF567')).toBe(null)
    expect(findCode('ABC10O')).toBe(null)
    expect(findCode('')).toBe(null)
  })

  it('reads a link as a link only', () => {
    expect(linkIn('just words, and ABC234')).toBe(null)
    expect(linkIn('https://riskraptor.github.io/Dannify/join/?c=ABC234&e=99')).toEqual({ code: 'ABC234', ends: 0 })
  })
})

describe('an invite', () => {
  it('carries when the code stops letting new people in, and old readers still find the code', () => {
    const link = inviteLink('ABC234', 1793000000999)
    expect(link).toBe('https://dannify.kavangi.co.ke/r/ABC234?e=1793000000')
    expect(inviteLink('ABC234')).toBe('https://dannify.kavangi.co.ke/r/ABC234')
    // What this copy reads, and what Dannify 4.17 finds in it: no link it
    // knows, so the code written in it (capitals, standing alone).
    expect(linkIn(link)).toEqual({ code: 'ABC234', ends: 1793000000000 })
    const written = /(?:^|[^A-Za-z0-9])([A-HJ-NP-Z2-9]{3})[  -]?([A-HJ-NP-Z2-9]{3})(?![A-Za-z0-9])/g
    expect([...link.matchAll(written)].map((m) => m[1] + m[2])).toEqual(['ABC234'])
    expect(inviteIn(`Room code ABC234: ${link}`)).toBe('ABC234')
    expect(codeFrom(`Room code ABC234: ${link}`)).toBe('ABC234')
    expect(codeFrom('hello')).toBe('')
  })
})

describe('the invites from 5.0', () => {
  it('come from the website’s room page and the app link in either form', () => {
    expect(linkIn('Join me https://dannify-app.vercel.app/r/abc234')).toEqual({ code: 'ABC234', ends: 0 })
    expect(linkIn('Join me https://dannify.kavangi.co.ke/r/abc234')).toEqual({ code: 'ABC234', ends: 0 })
    expect(linkIn('https://dannify-app.vercel.app/r/ABC234?e=1798000000')).toEqual({ code: 'ABC234', ends: 1798000000000 })
    expect(linkIn('dannify://join?code=ABC234')).toEqual({ code: 'ABC234', ends: 0 })
    expect(linkIn('dannify://join/ABC234')).toEqual({ code: 'ABC234', ends: 0 })
    expect(linkIn('https://dannify-app.vercel.app/x/ABC234')).toBe(null)
  })
})
