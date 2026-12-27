// A chat's list, following its newest: whether it stands at its end, told from
// the scrolling that happens to it. What the app moves itself (going to the
// end, keeping the end in sight as things change size) is never taken for the
// person scrolling up; what the person does always counts, at once, even in
// the middle of a move of the app's. No Vue and no page here.

// This close to the end is at the end.
export const NEAR_END = 60

export function follower(now = () => Date.now()) {
  let atEnd = true
  let oursUntil = 0
  return {
    get atEnd() {
      return atEnd
    },
    /** The app is about to move the list, for up to *ms*. */
    ours(ms) {
      oursUntil = now() + ms
      atEnd = true
    },
    /** The person has hold of it (a wheel, a finger, a key, the scrollbar):
     *  what moves it from here on is theirs. */
    theirs() {
      oursUntil = 0
    },
    /** It moved: whether it is at its end now. */
    moved({ scrollTop, scrollHeight, clientHeight }) {
      const end = scrollHeight - scrollTop - clientHeight < NEAR_END
      if (end || now() > oursUntil) atEnd = end
      return atEnd
    },
  }
}
