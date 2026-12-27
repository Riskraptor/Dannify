// The relay's clock, as seen from here. Every ping says when it left; the
// pong says the relay's time when it answered. Half the round trip after
// that answer is "now" on the relay. Answers that came back fastest are
// trusted most: a slow one was held up somewhere, and its half-way guess is
// off by however long it waited. (The same idea MetroList and NTP use.)

const GOOD_MARGIN = 50 // ms over the best round trip still counted as good
const MAX_AGE = 60_000 // a ping older than this is not believed

export class ServerClock {
  constructor(now = () => performance.timeOrigin + performance.now()) {
    this.local = now
    this.offset = null
    this.best = Infinity
    this.samples = 0
  }

  reset() {
    this.offset = null
    this.best = Infinity
    this.samples = 0
  }

  /** A pong: `sent` is the local time the ping left, `server` the relay's
   *  time when it answered. Whether it was believed. */
  record(sent, server, received = this.local()) {
    if (!(sent > 0) || !(server > 0) || received < sent || received - sent > MAX_AGE) return false
    const trip = received - sent
    const sample = server + trip / 2 - received
    this.best = Math.min(this.best, trip)
    const weight = trip <= this.best + GOOD_MARGIN ? 0.25 : 0.05
    this.offset = this.offset == null ? sample : this.offset + weight * (sample - this.offset)
    this.samples += 1
    return true
  }

  get ready() {
    return this.offset != null
  }

  /** The relay's time now, in ms (this device's clock until it is known). */
  now() {
    return this.local() + (this.offset ?? 0)
  }
}
