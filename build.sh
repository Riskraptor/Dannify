#!/bin/sh
# What the static site serves is public/: the files committed here (the live
# fixes and the Support page's details, signed with the release key), and the
# owner's control file, signed by the owner's site with the control key.
#
# The owner's site asks for a build after each change (its deploy hook); the
# build takes the newest control file of: the one committed here, the one the
# owner's site holds now, and the one served now; and the newest approved
# lyrics (lyrics.json, never committed here) of the site's feed and the one
# served now. A copy believes a file only when its signature is right, so
# this only chooses which to offer.
set -u
SITE="${CONTROL_SITE:-https://dannify-control.onrender.com}"
SELF="${LIVE_SITE:-https://dannify-live.onrender.com}"
tmp=$(mktemp -d)
PY=python3
"$PY" -c 1 2>/dev/null || PY=python

version() {
  "$PY" -c 'import json,sys
try:
    v = json.load(open(sys.argv[1], encoding="utf-8")).get("version")
    print(v if isinstance(v, int) and not isinstance(v, bool) else 0)
except Exception:
    print(0)' "$1"
}

# fetch NAME BASE: BASE/live.json and its signature into $tmp/NAME
fetch() {
  mkdir -p "$tmp/$1"
  curl -fsS --retry 4 --retry-delay 5 --max-time 90 \
    -H 'Cache-Control: no-cache' "$2/live.json?b=$(date +%s)" -o "$tmp/$1/live.json" &&
  curl -fsS --retry 4 --retry-delay 5 --max-time 90 \
    -H 'Cache-Control: no-cache' "$2/live.json.dsig?b=$(date +%s)" -o "$tmp/$1/live.json.dsig"
}

for pair in "site $SITE/feed/control" "served $SELF/control"; do
  name=${pair%% *}
  url=${pair#* }
  if fetch "$name" "$url"; then
    have=$(version public/control/live.json)
    got=$(version "$tmp/$name/live.json")
    echo "control: $name has $got, kept $have"
    if [ "$got" -gt "$have" ]; then
      cp "$tmp/$name/live.json" "$tmp/$name/live.json.dsig" public/control/
    fi
  else
    echo "control: $name not reached"
  fi
done

# The approved lyrics, signed with the control key by the owner's site (kind
# "lyrics"): the newest of the one its feed holds and the one served now.
# None is committed here, so with neither reached there is none.
lyrics_fetch() {
  mkdir -p "$tmp/lyrics-$1"
  curl -fsS --retry 4 --retry-delay 5 --max-time 90 --max-filesize 8000000 \
    -H 'Cache-Control: no-cache' "$2?b=$(date +%s)" -o "$tmp/lyrics-$1/lyrics.json" &&
  curl -fsS --retry 4 --retry-delay 5 --max-time 90 --max-filesize 4096 \
    -H 'Cache-Control: no-cache' "$2.dsig?b=$(date +%s)" -o "$tmp/lyrics-$1/lyrics.json.dsig"
}

for pair in "site $SITE/feed/lyrics.json" "served $SELF/lyrics.json"; do
  name=${pair%% *}
  url=${pair#* }
  if lyrics_fetch "$name" "$url"; then
    have=$(version public/lyrics.json)
    got=$(version "$tmp/lyrics-$name/lyrics.json")
    echo "lyrics: $name has $got, kept $have"
    if [ "$got" -gt "$have" ]; then
      cp "$tmp/lyrics-$name/lyrics.json" "$tmp/lyrics-$name/lyrics.json.dsig" public/
    fi
  else
    echo "lyrics: $name not reached"
  fi
done

"$PY" - <<'PY'
import json
def version(path):
    try:
        return json.load(open(path, encoding='utf-8')).get('version') or 0
    except Exception:
        return 0
v = {
    'base': version('public/live.json'),
    'control': version('public/control/live.json'),
    'support': version('public/support-live.json'),
    'lyrics': version('public/lyrics.json'),
}
open('public/v.json', 'w', encoding='utf-8', newline='\n').write(json.dumps(v) + '\n')
print('serving', v)
PY
