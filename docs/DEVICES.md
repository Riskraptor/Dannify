# Your devices: how they find each other

One person's copies of Dannify share a household key and meet on a route on the
relay. The relay never sees anything but sealed boxes. The design is in
`docs/superpowers/plans/2026-10-28-device-control.md`; this page is about what
keeps them in touch, and why, after what was seen on real devices in
November 2026.

## Who is online

A device is shown online once it has been heard on the route, and until the
relay says it left (`dev-left`), or it stops beating.

- **Saying here.** On joining the route, a device says `here`. If the relay says
  others are there and none has answered, it says it again after 3, 10 and 30 s.
  After that it beats every 3 minutes (`hb`). A beat is not answered by devices
  that already know it, because the relay's bandwidth is its tightest limit.
- **Answering.** A `here` to everyone is answered by the device's backend, so a
  phone whose page is frozen still answers.
- **Going quiet.** One that has beaten and has gone quiet for 10.5 minutes is no
  longer online, for the case where the relay's word was missed.
- **Asked and not answered.** A command with no answer asks the device once more.
  If nothing at all is heard in 5 s it is shown as away, and the controls come
  back to this device.

## Coming back

A phone frozen in the background or a computer asleep comes back with a line
that looks open and is dead.

- The window attaches whenever it comes back into sight or online, and on focus
  (at most every 20 s). Attaching asks the hub for a pong (6 s) and reopens the
  line if none comes, and ends any wait before reconnecting (`hub.check_line`).
- A line quiet for 60 s is asked (a ping), and reopened if no answer comes in 15 s
  (`hub._deaf`). It has to ask. The relay's own pings never reach the app through
  Render's network (measured on the live relay, 2026-11-04: none in 205 s, while a
  ping from the app is answered in about 300 ms). 5.0.0 waited 150 s to hear from
  the relay instead, so it reopened every healthy idle line every few minutes, and
  devices came and went from each other's lists.
- The relay cannot tell a frozen phone from a quiet one by pinging, for the same
  reason. A line says `alive` about once a minute to a relay that offers it, and is
  closed if it stops for 200 s, and its devices are told.
- Copies on 5.0.0 get a word from the relay every 2 minutes (`tick`), which is enough
  to keep their lines open until they update.

Measured on a Galaxy S23 Ultra over mobile data and the live relay: phone opened,
the desktop sees it in about 4 s; put away and brought back, about 3 s; left idle
for 190 s, never out of sight and the line never reopened.

## Removing and leaving

Saying so to whoever is online was not enough: a device that was off stayed
listed on the others and could not work.

- **Removing a device** works with or without a connection. It is remembered in
  the household file (`gone`, 180 days), so it cannot list itself again, and it
  is told the moment it is next heard. It then forgets the household and says
  who removed it. A new pairing gives it a new id.
- **The others** learn of a removal they were off for from any device's `here`.
- **Leaving, or setting the link up again,** seals one goodbye (`household-farewell`:
  the route's proof and a box, no key), said on the old route when Dannify starts,
  then every 30 minutes (10 when nobody was there), for 30 days
  (`hub.visit_route`). This reaches the devices that were off.

`here`, `bye` and `drop` are never stale: they stay true however late they come.

## Clocks

Commands and moves must never run late, and comparing two devices' clocks made a
wrong clock look like lateness.

- Stamps and freshness use the time the relay gives in `hi` (`hub.now_ms`).
- A move carries how long it has (`within`), counted from when it arrives here.
  `by` remains for copies before this.
- What is shown of a song is measured from when its state arrived here (`at`), by
  this device's clock.

## What cannot be done

A phone with Dannify closed, or frozen by Android while paused and out of sight,
cannot be reached. That would need push messages (FCM), which Dannify does not
use. Such a phone is shown as "last seen", or "open Dannify on this phone". The
keep-ready experiment failed on the S23: see `docs/research/2026-10-28-android-findings.md`.

Removing is not a lock. All devices in a household share one key, so a device that
was stolen can still read what is said until the link is set up again on the
others. Per-device keys would be needed to change that.

A device that left while every other was off, and that never runs Dannify again,
cannot say goodbye. The others keep listing it as last seen until it is removed
from Settings > Your devices.
