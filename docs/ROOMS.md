# Listening together: research and design

Built in 4.16.0 (below, "What is built"). The rest of this page is the research it came from: what MetroList does, what was worth taking, and where Dannify goes further.

## What is built

- **The relay**, `rooms/server.py`: one Python file on `websockets`, JSON messages, no storage. Rooms of up to 20, six-letter codes without look-alike letters, an optional "ask before letting people in", suggestions to the host, reactions, handing the host role on (and automatically to the longest present when a host leaves), removing someone, a 90-second grace to come back after a drop, a host taking its room back with the room's key even after the relay forgot it (it slept), and limits on message rate and on join attempts per address. Tests: `rooms/test_server.py`.
- **Where it runs**: Render's free plan, service `dannify-rooms` (Frankfurt), deployed from `main` (`pip install -r rooms/requirements.txt`, `python rooms/server.py`). The app wakes it with a plain request before connecting. The owner can move it or switch rooms off from the signed live file (docs/CONTROL.md).
- **The app**: `frontend/src/model/room/` (state, the relay's clock, the follow maths, the engine) and `components/room/` (the window and the reactions). Every device plays the song itself, a saved copy when it has one. A guest measures the relay's clock, works out where the host's song is now, plays 2% faster or slower when 60 to 750 ms out, and jumps when further. Measured against each device's clock (the phone's was 3.4 s off the PC's, which the relay's clock takes care of): two copies on one PC 60 to 80 ms apart; a Galaxy S23 Ultra and the PC 17 to 92 ms apart, with either as host; the Android TV emulator 40 ms. A phone guest in a pocket keeps following, through the host's Next and through a song ending, as long as it is playing. A guest's pause is its own ("Catch up" rejoins), Next or choosing a song says the host chooses, and "Play next" or "Suggest to the room" sends the song to the host. A device that restarts goes back into its room by itself for 15 minutes.
- **Ways in**: the player bar's people button on a computer, Now Playing's tools and the side menu on a phone, the command palette, and a song's menu (Suggest to the room).

- **4.18**: a code lets new people in for 12 hours, and the host's "New code" ends the old one at once (everyone in moves to the new one; an old invite is told it was replaced). Host keys are signed, tied to their code, and good for 30 minutes after they were last handed out. Wrong codes are limited per address (fewer when many addresses are guessing at once). Who is typing, reactions on messages and @mentions are passed on and kept nowhere, like the chat. A device that says `"v": 2` gets the new messages; 4.17 gets exactly what it always did. In the app: the code boxes take any paste (a code, an invite link, a message with a code in it), the chat groups messages, marks mentions, counts what is unread and can make a soft sound, and a mention or a message while Dannify is out of sight comes as a notification.

- **Private chats** (a relay and devices that say `private`): from People, words go to one person and back to the sender (`private`), and to nobody else: not the others, not the room's log or what a member gets on coming back, not the owner or any log. Words only. The relay carries them and could read them, so the app says what is true ("only you and Ana see this in the room") and claims no more. They live in memory on the two devices and end with the room. Someone gone is refused with a reason; someone away is too, since nothing is held for them. A notification of one opens it and has no reply on it (a phone's reply goes to the whole room).
- **Word that it arrived** (a relay and two devices that say `receipts`): the device a private message reaches says so (`private-got`), by way of the relay. The sender sees Sent, then Delivered; with no word after 30 s, Not delivered and Try again, and word that comes later still counts. Sent again it keeps its id (made from who, to whom and the sender's `ref`), so the person sees it once and word goes back again. 5.0.0 cannot give word, so its messages stay Sent, and the relay remembers the ids it passed to such a device (ids, never words) so it is not passed the same one twice.
- **Coming back**: a line on screen that stops answering (a computer back from sleep, a change of network) is let go after 6 s and opened again; a page put away is left alone. A guest keeps trying for 45 s after the relay first answers, however long the relay took to come back, so the host has its moment to come back too.
- **A relay that restarted**: a member's token is signed (`m1.<room>.<member>.<signature>`; devices keep it without reading it, so every version carries one). For `RESTART_GRACE` after its host brings the room back, a token that proves it is let straight in under the id it had, without knocking, so a private conversation carries on between the same two people; meanwhile the other person shows as having lost connection, and after 135 s without them it ends. A name never proves anything, and a conversation is never moved to a new id: with no lasting secret on the relay (`ROOMS_SECRET` or `ROOMS_STATS_TOKEN`), or with a token from before these, people come back under new ids and it ends as it did. The admin's device says again how the room was set (ask first, chat on or off, what members may do) and, from what it knows, who the co-admins were and who it removed (`restore`), since the relay remembers neither. A device whose page also restarted at that moment has nothing to say again.

- **A reply from a phone's notification** is kept on the phone's storage from the moment it is typed (`ReplyQueue.kt`) until the page says the room has it or never can. A process killed on the way loses nothing: the page, once back in the room, asks for what waits. It goes once: the id stays with it, the page takes each id once, and the relay, given it as the message's `ref`, answers `said-ok` to one it already has (on a relay from before that, one sent again in the instant the process died may show twice). With no room to go back to, the phone says it was not sent.

- **A long chat**: a device keeps the newest 1000 messages while in the room (a private conversation too) and says so once older ones go. Rows are drawn only as they are scrolled to, in chunks a browser can skip whole, and each is redrawn only when something it shows changes. Coming back after the line dropped brings at most the relay's last 100.

- **Walked through as people meet it (2026-11)**: every message carries the device's own mark (`ref`), and the relay names it in a refusal (`too-fast`, `chat-off`), so a message is known when it comes back and is never sent twice after a dropped line; the app tidies a message as the relay does before sending it. A device that says `changes` is given, coming back, the edits and unsends of messages it saw before (older devices get what they always did). After a restart a device asks from when it came in, and what it had seen is drawn again without a sound or a count. A token of someone the admin removed is answered `kicked`, and one of a room its admin ended `ended` (both understood since rooms began), instead of letting them back in or saying there is no such room. A knock taken back leaves the door; `end` from a device no longer the admin leaves the room. The parts of a file count apart from other messages (a file over about 2.6 MB used to close its sender's line), an upload cut off with its line is let go at once, and half an emoji written in JSON is replaced where it comes in (it used to close the line of everyone it was passed to).

One limit Android sets: a page out of sight that has gone quiet is put to sleep. A phone guest in a pocket while the host stays paused for more than about a minute waits until it is opened, then catches up at once.

Not yet: rooms on the same Wi-Fi with no relay, starting a song at a planned moment instead of catching up, end-to-end encryption, and a speaker-latency setting. They are next in the order below.

## How MetroList does it

Read from MetroList's source (`listentogether/` in the app, and the `MetrolistGroup/metroserver` server it talks to).

**One relay server, run by a volunteer.** The app has a list of servers built in; today it holds one, `wss://metroserverx.meowery.eu/ws` (Poland, one operator). Every room goes through it. If it goes down, nobody can listen together, and its operator sees every room's songs and names.

**Shared state, not shared sound.** No audio is sent. The server keeps each room's state (current track as a YouTube id, playing or not, position, queue, a revision number) and every phone streams the song from YouTube itself.

**The messages.** WebSocket, each message a protobuf `Envelope {type, payload, compressed}` (payloads over a size are gzipped). The client says what it can do first (capabilities), then:

- `create_room {username}` gives back a room code, a user id and a session token.
- `join_room {code, username}` is a *request*: the host sees it and approves or rejects it.
- The host sends `playback_action` (play, pause, seek, change track, queue changes, volume), each with the server time it was captured at and a revision number, so stale actions are dropped.
- Guests can `suggest_track`; the host approves or rejects each suggestion.
- The host can `kick_user` and `transfer_host`.
- `buffer_ready {track_id}` from each phone; the server answers `buffer_wait` until everyone has the track loaded, then `buffer_complete`, so a change of song starts together.
- `reconnect {session_token}` after a dropped connection puts a phone back in its room; others see "disconnected" and "reconnected".

**Keeping time.** Each phone pings the server and records `clientTime`, the server's receive and send times, and when the answer arrived. From each sample it works out the offset between its clock and the server's (the network round trip halved, minus the server's own processing time). Samples are blended: a sample whose round trip is within 50 ms of the best seen gets weight 0.25, a slower one 0.05, so one slow answer barely moves it. Samples older than a minute are thrown away. The position of the song "now" is the position the host reported plus the server time since.

**Staying together.** Every 250 ms each phone compares where it is with where it should be:

- within 50 ms: leave it;
- 750 ms or more out: jump (seek) to the right place;
- in between: play 2% faster or slower until caught up, then back to normal speed. 2% is not heard as a change of pitch on most music.

## What Dannify should do the same way

- Share the state and let every device play the song itself. It costs the server almost nothing and nobody's sound quality depends on anyone else's connection.
- Measure the clock offset from round trips and trust the fastest samples most.
- Correct small drift by speed and large drift by a jump, with the same kind of thresholds.
- Wait until everyone has the next song ready before starting it.
- Give a dropped connection a token to come back with.

## Where Dannify can do better

1. **No single volunteer server.**
   - *On the same Wi-Fi, no server at all.* Dannify already runs its own server on every device (the phone opens the window over the LAN). One device hosts the room; the others join by scanning a QR code (Dannify already draws QR codes). This works at a party with no internet beyond what the songs need, and nobody outside sees anything.
   - *Over the internet, a relay the owner runs*, named in the signed live file (`rooms: {servers: [...]}`), so it can be moved, added to or switched off for every copy at once (`--off rooms`), like everything else in docs/CONTROL.md.
2. **Start at a time, not "now".** Instead of "play" followed by drift correction, the host says "play this song from 0:00 at server time T", with T a second or two ahead. Every device schedules its start for that moment and is together from the first note. Drift correction is then for keeping it, not reaching it.
3. **Count the speaker, not only the clock.** Bluetooth headphones and some TVs add 150 to 300 ms between the app and the ear. Chrome reports part of it (`AudioContext.outputLatency`); the rest can be set once per device with a "sounds early / sounds late" slider in the room. MetroList ignores this, which is why two phones "in sync" can still sound apart.
4. **Saved songs play from the device.** When a member has the same song saved (same video id), it plays from the file: no data used, no buffering, and it still counts as in step.
5. **Lyrics in step for everyone.** Dannify's lyrics are timed; in a room they light up together on every screen, which makes a karaoke room for free.
6. **A queue everyone can shape.** Suggestions as in MetroList, plus votes: the host can let the queue order itself by votes, or approve each one by hand.
7. **Easier to join, safer to run.** Join by link or QR code; the host chooses "anyone with the link" or "ask me". Room codes expire with the room. The relay only passes messages on; with a key carried in the link's `#fragment` (which never reaches a server), what is said in a room can be encrypted end to end, so the relay cannot read which songs are played.
8. **Every Dannify, not only phones.** Desktop, phone and TV in one room: a TV as the room's speaker, phones as remotes.

## Hard parts, known up front

- **Different YouTube answers in different countries.** A song available to the host may not be to a guest. The guest's Dannify should look for the same song (title, artist and length) and play that, or say it is skipping this one.
- **Phones in a pocket.** Android slows timers in the background. The sync loop has to run where Android lets it (the playback service, not the page) or correct itself as soon as it wakes.
- **Crossfade and gapless.** A room plays songs back to back; the start-at-a-time scheme has to account for the fade, or turn crossfade off in rooms.
- **Abuse.** Rate limits per connection, a cap on room size, and the host able to kick and lock the room.

## Suggested order

1. **Same-Wi-Fi rooms**, no server: host on one device, join by QR, start-at-a-time, drift correction, lyrics in step. Proves the timing with nothing to run or pay for.
2. **Internet rooms** through a small relay named in the live file, with the owner's switch.
3. **The extras:** votes, reactions, end-to-end encryption, the speaker-latency slider, TV as the speaker.

## Decided

- A relay, free: Render's free plan, on the owner's workspace (2026-10-25). It sleeps when unused and wakes in up to a minute.
- Rooms for everyone, no account needed.
- 20 people in a room.
