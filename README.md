# Mom's Daily Feed

A large-print page with whitelisted YouTube channels, local news, breaking news and world news. Items from sources you recommend get a gold outline and a **★ Recommended** badge.

## Changing what's in it — edit `sources.json`

| What you want | What to change |
|---|---|
| Add a YouTube channel | Add `{ "name": "Channel Name", "channel": "@handle" }` to `youtube`. Every whitelisted channel is marked recommended. Add `"recommended": false` to turn the badge off for one. |
| Pinned new posts | Videos and Shorts from your channels posted in the last `priority_hours` (72) sit at the top of Home, above everything. |
| Tab order | `tab_order` lists the section ids in order (Home and ★ Recommended always come first). |
| Open Source tab | Section `osint`. Bluesky accounts use `https://bsky.app/profile/<handle>/rss`. Reddit sources add `min_score` (upvotes needed); without Reddit API keys they come from the Arctic Shift archive, which shows each subreddit's best posts of the last two days. X/Twitter has no free access, so the same OSINT accounts are followed on Bluesky. |
| Shorts | Each channel's latest Shorts appear in the Shorts tab (`max_shorts_per_channel`, default 6). Add `"shorts": false` to a channel to leave its Shorts out. |
| Mark a news source as recommended | Add `"recommended": true` to that feed. |
| Mark a publisher inside Google News results (e.g. AP) | Add its name to `recommended_publishers`. |
| Change the badge text | `badge_text`, e.g. `"★ Picked by Nick"`. |
| Add any RSS feed | Add `{ "name": "...", "url": "..." }` to a section's `feeds`. |
| Add a subreddit | `{ "name": "r/xyz", "reddit": "xyz" }` (needs Reddit keys, see below). |

After you edit, commit and push; the page rebuilds within a minute or two.

## Hosting it free on GitHub Pages (one-time setup)

1. Create a free account at github.com, then create a **new repository** (e.g. `mom-feed`). It can be public or private (Pages from a private repo needs a paid plan, so public is easiest; the feed contains nothing personal).
2. Push this folder to it:
   ```
   git init -b main
   git add .
   git commit -m "Mom's feed"
   git remote add origin https://github.com/<you>/mom-feed.git
   git push -u origin main
   ```
3. On GitHub: **Settings → Pages → Source: GitHub Actions**.
4. **Actions** tab → "Build feed" → **Run workflow**. Her link will be `https://<you>.github.io/mom-feed/`.
5. Install it as an app on her Android phone (see below).

## Installing it as an app on her Android phone

The feed is an installable web app. Chrome on Android turns it into a real app: its own icon in the app drawer, full screen with no address bar, and it opens to the last copy even without internet.

1. On her phone, open **Chrome** (not Samsung Internet) and go to `https://<you>.github.io/mom-feed/`.
2. Tap **⋮** (top right) → **Install app** (older Chrome versions say **Add to Home screen → Install**).
3. The gold-star **Daily Feed** icon appears on her home screen and in the app drawer.

To change the app's name or colors, edit `static/manifest.webmanifest`. To change the icon, edit and rerun `python make_icons.py`, or drop your own PNGs into `static/` with the same file names.
Changes to sources show up in her installed app on their own; nothing to reinstall.

It rebuilds every 30 minutes on its own. (GitHub may delay scheduled runs a little during busy times.)

## Android app (.apk) — alternative to installing from Chrome

The `android/` folder is a small app that shows the feed full screen. News stories open in Chrome, YouTube links open in the YouTube app, and she can pull down to refresh. GitHub builds it for you; no Android tools needed on your PC.

**Signing key:** already set up. The key is stored as the repository secrets `ANDROID_KEYSTORE_B64` and `ANDROID_KEYSTORE_PASSWORD`, with a backup in `Documents\mom-feed-signing-key` on the PC that set this up. Keep that backup: every version of the app must be signed with the same key, or her phone won't accept it as an update. The workflow rebuilds the APK whenever `android/` changes, or on demand from the **Actions** tab.

**On her phone:**
1. In Chrome, open `https://github.com/<you>/mom-feed/releases/latest/download/DailyFeed.apk`.
2. Tap the downloaded file. Android asks to allow installs from Chrome: **Settings → Allow from this source**, then go back and tap **Install**.
3. Play Protect may warn that it's an unknown app; tap **More details → Install anyway**.

You only need to update the app if you change the `android/` code. New stories and source changes show up without reinstalling.

## Optional keys (Settings → Secrets and variables → Actions)

- **`YT_API_KEY`**: free YouTube Data API key from console.cloud.google.com. Only needed if videos stop appearing (YouTube sometimes blocks automated requests from GitHub's servers).
- **`REDDIT_CLIENT_ID` / `REDDIT_CLIENT_SECRET`**: Reddit blocks anonymous requests, so the Reddit sources are skipped without these. Create a "script" app at reddit.com/prefs/apps. Reddit may require you to request API access first.

## Running it on this PC

```
python build.py
```
Then open `site/index.html`.
