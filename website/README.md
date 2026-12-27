# Dannify website

The public site for Dannify: features, downloads for every platform, Android,
listening rooms and room links, help, and a status page. Live at
https://dannify-app.vercel.app (Vercel project `dannify`).

Astro 7 with two Vue islands (the download picker and the status board).
Every page is static except `/r/[code]`, the room link page, which renders on
each request so chat apps' link previews show the room.

`/pair/#CODE` is the address in the QR code Dannify shows when adding a device
to one's devices. The code is after `#`, so it never reaches a server: the page
reads it in the browser, sends it nowhere, and offers to open Dannify on it
(`dannify://pair/CODE`, or Android's intent). It has one address for every
language (`?lang=`), like room links.

## Run and build

```sh
npm install
npm run dev      # http://127.0.0.1:8860
npm run build    # .vercel/output, ready for Vercel
```

`npm run build` runs, in order:

1. `scripts/prepare.mjs`: fetches the download list (`latest.json` from the
   GitHub Pages site) and GitHub's release data (SHA-256, signatures, download
   counts) into `src/data/release.json`; falls back to
   `src/data/release.fallback.json` when offline. When the newest release on
   GitHub is newer than that list, the release's own files are used (from
   the release's own `latest.json` asset when GitHub's API refuses, as it
   does after 60 calls an hour from one address; the checksums then come
   from the signed `update.json`). Mirrors the release (see below). Fetches any missing screenshot. Checks the signed
   update manifest (see below).
2. `scripts/og.mjs`: draws the link-preview pictures and the home-screen icon.
3. `astro build`.
4. `scripts/finish.mjs`: adds to Vercel's routes the JSON headers, the
   mirror's headers, `/apk` (redirect to the newest arm64 APK, for TVs'
   Downloader app) and `/relay/health` (the room service's `/health`,
   passed through).

## The download mirror

GitHub's file servers are slow on some networks, so the site serves the
newest release's files itself: every asset but `latest.json` (installers,
APKs, `.deb`, `package-*.json`/`.zip`, every `.dsig`, `update.json` and its
`.dsig`) at `/dl/<tag>/<exact asset name>`, for example
`/dl/v5.0.0/android-Dannify-5.0.0-arm64.apk`. Each release's signed
`update.json` lists `https://dannify-app.vercel.app/dl/<tag>/` as its first
mirror, with GitHub after it; the app checks every file's signature, so the
mirror only serves the bytes unchanged.

At build time `scripts/prepare.mjs` downloads them (four at a time, with
retries) into `public/dl/<tag>/` (not in git) and checks each against
GitHub's size and the SHA-256 in the release's signed `update.json` (or
GitHub's digest). A file that fails is left out and keeps its GitHub link;
the build log says `NOT MIRRORED` for it, and the build carries on. The
site's download links, `/apk` and `/latest.json` point at the mirror where it
has the file; the download page also links each file on GitHub. `/dl/*` is
cached for good (`immutable`: a tag's files never change), with each type's
`Content-Type`; Vercel's CDN answers `Range` requests with `206`, which
Windows updates need for `package-*.zip`. Only the newest release is
mirrored: a redeploy after a release moves the mirror to it.

## Deploy

From this folder, with the Vercel CLI signed in to the owner's account:

```sh
npx vercel@latest deploy            # a preview
npx vercel@latest deploy --prod     # production
```

Redeploy after every release, so the downloads, checksums and the update
manifest are current. Without the CLI: in the Vercel dashboard, project
`dannify`, Deployments, the newest production deployment, Redeploy. The build
fetches the new release's data by itself, so nothing in the code changes.

## The signed update manifest

Place the release's `update.json` and `update.json.dsig` in `public/` and
redeploy; they are served at `/update.json` and `/update.json.dsig`. The
build checks the signature against the release key and the expiry, and also
copies a newer valid manifest from the live site or the GitHub release by
itself, so a plain redeploy after a release is enough.

## What's new

The home page's "what's new" section is about the version `NEWS` in
`src/lib/release.ts` (its words are `news` in `src/i18n/*.ts`). Until the
newest release reaches that version, the page says it is coming; a redeploy
after the release makes it "new" and links its release notes. The phone and
computer pictures are in `public/screenshots/52/` (WebP, the phone's own
status bar replaced by a plain drawn one).

## Languages

English is `src/i18n/en.ts`; `fr`, `es`, `pt`, `de` and `sw` override it and
fall back to English for anything missing. Pages are at `/`, `/fr/`, `/es/`…

## App Links

`public/.well-known/assetlinks.json` lets Android open
`https://dannify-app.vercel.app/r/CODE` in the app (`app.dannify`). Keep one
host for it and never redirect `/.well-known/`.
