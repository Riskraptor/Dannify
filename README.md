# Dannify live files

This branch is served by the Render static site `dannify-live`
(https://dannify-live.onrender.com), which publishes `public/` after running
`sh build.sh`. Every installed copy of Dannify (4.18 and later) reads:

- `live.json` (+ `.dsig`): live fixes and the owner's switches, signed with
  the release key (packaging/live_details.py in the code repository commits
  it here).
- `control/live.json` (+ `.dsig`): the owner's control file, signed with the
  control key by the owner's site, which asks for a build after each change.
- `support-live.json` (+ `.dsig`): the Support page's details.
- `lyrics.json` (+ `.dsig`): the lyrics the owner approved, signed with the
  control key (kind `lyrics`) by the owner's site, which asks for a build
  after each approval or taking back. Not committed here: each build takes
  the newest of the site's feed and the one served now.
- `v.json`: the version of each, so a copy can tell in one tiny request
  whether anything changed. Not signed: it only says when to look.

Nothing here is secret (every copy downloads these files), and none of it is
in the public repository.
