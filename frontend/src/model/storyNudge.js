// Your Soundtrack, found. Someone who never opens it never learns it is
// there, so the app says when it has something worth seeing: a card at the
// top of Home, and a toast if they are elsewhere when it comes up.
//
// What counts, strongest first: a first story worth telling (for someone
// who has never opened it), a year (in December, so far; early in January,
// the one gone), a month just gone, a milestone in hours listened, a week
// just gone, and an artist who has just gone to the top of the week. Each
// only with enough listening behind it, each once, and for a few days.
//
// Kept quiet: one at a time; a new small one at most every day and a half;
// someone who has put three away in a month hears only of the big ones, and
// someone who opens it often does not need telling about the small ones.
// Opening Your Soundtrack, by any way, counts as having seen what was due.

import { ref } from 'vue'
import { navigate } from '/src/model/navigate'
import API from '/src/model/api'
import { fetchStats } from '/src/model/listens'
import { durationText } from '/src/model/statsFormat'
import { t, currentLocale } from '/src/i18n'
import { toast } from '/src/model/toast'
import { dayOfWeek, weekStart } from '/src/model/weekStart'

const KEY = 'dn.soundtrack'
// Enough listening for a story: a few songs a day.
export const WEEK_PLAYS = 10
export const MONTH_PLAYS = 25
export const YEAR_PLAYS = 100
// Enough for a first one: some songs, over more than a sitting.
export const FIRST_PLAYS = 15
// Hours listened worth a word, ever.
export const MILESTONES = [10, 25, 50, 100, 250, 500, 1000, 2500, 5000]
// An artist at the top of the week, with this many plays behind it.
export const TOP_PLAYS = 8

const HOUR = 3600_000
const DAY = 24 * HOUR
const PACE = 36 * HOUR

/** What is due now, for Home's card (null: nothing). */
export const moment = ref(null)

function readMemory() {
  try {
    const got = JSON.parse(localStorage.getItem(KEY) || '{}')
    return got && typeof got === 'object' ? got : {}
  } catch {
    return {}
  }
}
function writeMemory(memory) {
  try {
    localStorage.setItem(KEY, JSON.stringify(memory))
  } catch {
    // shown again next start, at worst
  }
}

/**
 * The one moment to show, from *facts* (see gatherFacts) and what was
 * shown and put away before (*memory*). Pure: no clock but *now*.
 */
export function pickMoment(facts, memory = {}, now = Date.now()) {
  const seen = memory.seen || {}
  const putAway = (memory.dismissed || []).filter((at) => now - at < 30 * DAY)
  const quiet = putAway.length >= 3
  const regular = !!memory.opened && now - memory.opened < 10 * DAY
  const found = []
  if (facts.first) found.push({ id: 'first', kind: 'first', score: 100, big: true, ...facts.first })
  if (facts.year) found.push({ id: `year:${facts.year.year}:${facts.year.soFar ? 'so-far' : 'all'}`, kind: 'year', score: 95, big: true, ...facts.year })
  if (facts.month) found.push({ id: `month:${facts.month.start}`, kind: 'month', score: 90, big: true, ...facts.month })
  if (facts.hours) found.push({ id: `hours:${facts.hours.hours}`, kind: 'hours', score: 80, big: facts.hours.hours >= 50, ...facts.hours })
  if (facts.week) found.push({ id: `week:${facts.week.start}`, kind: 'week', score: 70, big: false, ...facts.week })
  if (facts.top) found.push({ id: `top:${facts.top.start}:${facts.top.name}`, kind: 'top', score: 50, big: false, ...facts.top })
  const due = found
    .filter((m) => !seen[m.id])
    .filter((m) => m.big || (!quiet && !(regular && m.kind === 'top')))
    .sort((a, b) => b.score - a.score)
  const best = due[0]
  if (!best) return null
  // The one already up stays up; a new small one waits its turn.
  const current = memory.current
  if (current && current.id !== best.id && !best.big && now - (current.at || 0) < PACE) {
    return due.find((m) => m.id === current.id) || null
  }
  return best
}

function summary(story) {
  const artist = story.top_artists && story.top_artists[0]
  const song = story.top_songs && story.top_songs[0]
  return {
    start: story.start,
    seconds: story.seconds || 0,
    plays: story.plays || 0,
    artist: artist ? artist.name : '',
    cover: (song && song.cover) || (artist && artist.cover) || '',
  }
}

async function story(period, year, ago) {
  const res = await API.getStory(period, year, ago, weekStart.value)
  return (res && res.data) || {}
}

/** What there is to go on, asked of the history (a handful of requests). */
export async function gatherFacts(now = new Date(), memory = readMemory()) {
  const facts = {}
  const ever = await fetchStats(0, 1)
  if (!ever || !ever.plays) return facts
  const start = weekStart.value
  // Never opened, and there is a story: the first one.
  const firstAt = Number(ever.first || 0) * 1000
  if (!memory.opened && ever.plays >= FIRST_PLAYS && now.getTime() - firstAt > 20 * HOUR) {
    const week = await story('week', 0, 0)
    facts.first = { ...summary(week.plays >= WEEK_PLAYS ? week : await story('year', 0, 0)), period: week.plays >= WEEK_PLAYS ? 'week' : 'year' }
  }
  // A milestone crossed in the last week.
  const lastWeek = await fetchStats(7, 1)
  const hours = (ever.seconds || 0) / 3600
  const before = hours - ((lastWeek && lastWeek.seconds) || 0) / 3600
  const crossed = MILESTONES.filter((h) => before < h && hours >= h).pop()
  if (crossed) facts.hours = { hours: crossed }
  // The week gone, on the first three days of a new one.
  const into = dayOfWeek(now, start)
  if (into <= 2) {
    const week = await story('week', 0, 1)
    if (week.plays >= WEEK_PLAYS) facts.week = summary(week)
  }
  // The month gone, in the first week of a new one.
  if (now.getDate() <= 7) {
    const month = await story('month', 0, 1)
    if (month.plays >= MONTH_PLAYS) {
      const name = new Date(now.getFullYear(), now.getMonth() - 1, 1).toLocaleDateString(currentLocale.value || 'en', { month: 'long' })
      facts.month = { ...summary(month), month: name }
    }
  }
  // The year: so far, all through December; the one gone, early in January.
  const december = now.getMonth() === 11
  if (december || (now.getMonth() === 0 && now.getDate() <= 10)) {
    const year = december ? now.getFullYear() : now.getFullYear() - 1
    const told = await story('year', year, 0)
    if (told.plays >= YEAR_PLAYS) facts.year = { ...summary(told), year, soFar: december }
  }
  // A new name at the top of the week, once the week is under way.
  if (into >= 3) {
    const [now_, then] = await Promise.all([story('week', 0, 0), story('week', 0, 1)])
    const top = now_.top_artists && now_.top_artists[0]
    const was = then.top_artists && then.top_artists[0]
    if (top && top.plays >= TOP_PLAYS && (!was || was.name !== top.name)) {
      facts.top = { name: top.name, count: top.plays, cover: top.cover || '', start: now_.start }
    }
  }
  return facts
}

/** The card's words, picture and where it opens. */
export function momentView(m) {
  const time = durationText(m.seconds || 0, t)
  const told = m.artist ? t('story.momentTimeTop', { time, artist: m.artist }) : t('story.momentTime', { time })
  switch (m.kind) {
    case 'first':
      return { icon: 'ph:sparkle-fill', title: t('story.momentFirst'), text: t('story.momentFirstText'), query: { period: m.period } }
    case 'year':
      return {
        icon: 'ph:confetti-fill',
        title: t(m.soFar ? 'story.momentYearSoFar' : 'story.momentYear', { year: m.year }),
        text: told,
        params: { year: String(m.year) },
      }
    case 'month':
      return { icon: 'ph:calendar-check-fill', title: t('story.momentMonth', { month: m.month }), text: told, query: { period: 'month', ago: 1 } }
    case 'hours':
      return { icon: 'ph:hourglass-high-fill', title: t('story.momentHours', { hours: m.hours }), text: t('story.momentHoursText'), query: {} }
    case 'week':
      return { icon: 'ph:music-notes-fill', title: t('story.momentWeek'), text: told, query: { period: 'week', ago: 1 } }
    default:
      return {
        icon: 'ph:crown-simple-fill',
        title: t('story.momentTop', { artist: m.name }),
        text: t('story.momentTopText', { count: m.count }),
        query: { period: 'week' },
      }
  }
}

/**
 * The picture for a moment. The server names a saved song's by its file; asked
 * for as it is, the window went looking for a place on the disk it may not read
 * (a "Not allowed to load local resource" in the console) and the card had none.
 */
export function momentCover(m) {
  const cover = (m && m.cover) || ''
  return cover.startsWith('file:') ? API.coverFileURL(cover.slice(5)) : cover
}

function remember(change) {
  const memory = readMemory()
  change(memory)
  writeMemory(memory)
}

/** Look again for what is due; a new one, with Home out of sight, is said in a toast. */
export async function nudgeStories(now = new Date(), { onHome = false } = {}) {
  let memory = readMemory()
  let facts
  try {
    facts = await gatherFacts(now, memory)
  } catch {
    // offline, or the history not there yet: asked again later
    return null
  }
  memory = readMemory()
  const picked = pickMoment(facts, memory, now.getTime())
  moment.value = picked
  if (!picked) return null
  if (!memory.current || memory.current.id !== picked.id) {
    remember((m) => (m.current = { id: picked.id, at: now.getTime() }))
  }
  if (!onHome && !(memory.toasted || {})[picked.id]) {
    remember((m) => (m.toasted = { ...(m.toasted || {}), [picked.id]: now.getTime() }))
    const view = momentView(picked)
    toast(view.title, {
      icon: view.icon,
      timeout: 14000,
      action: { label: t('story.nudgeSee'), run: () => openMoment() },
    })
  }
  return picked
}

/** The card, opened: Your Soundtrack, at the stretch it is about. */
export function openMoment() {
  const m = moment.value
  if (!m) return
  const view = momentView(m)
  markSeen(m.id)
  navigate({ name: 'Recap', params: view.params || {}, query: view.query || {} })
}

/** The card, put away. */
export function dismissMoment() {
  const m = moment.value
  if (!m) return
  remember((memory) => {
    memory.seen = { ...(memory.seen || {}), [m.id]: Date.now() }
    memory.dismissed = [...(memory.dismissed || []).slice(-9), Date.now()]
  })
  moment.value = null
}

function markSeen(id) {
  remember((memory) => {
    memory.seen = { ...(memory.seen || {}), [id]: Date.now() }
  })
  if (moment.value && moment.value.id === id) moment.value = null
}

/** Your Soundtrack was opened (Recap.vue): what was due has been seen, and
 *  whoever opens it does not need it found for them. */
export function noteSoundtrackOpened() {
  remember((memory) => {
    memory.opened = Date.now()
    memory.seen = { ...(memory.seen || {}), first: memory.seen?.first || Date.now() }
    if (moment.value) memory.seen[moment.value.id] = Date.now()
  })
  moment.value = null
}
