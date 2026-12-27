# Designing a card app for Q2 Pod

This guide is for anyone making an app for Q2 Pod. It says how an app looks and behaves so that it feels like part of the Q2, in every theme and language. [CONTRIBUTING.md](../CONTRIBUTING.md#adding-an-app) says how to start one, and [internals.md's Card apps](internals.md#card-apps) and [librespot.md](librespot.md) give the exact formats.

## 1. What a card app is

- An app lives in its own GitHub repo, never in the firmware. The firmware names no app: what an app needs is a `q2app` key or a word in `/tmp/q2-addon.caps` that any app can use.
- Its id is the repo's name without `q2-`, in lower case: `q2-radio` is `radio`. Its release zip holds `.<id>/q2-<id>`, its `q2app` and `run`.
- Each release has its own version tag (`v1.2.0`). A fixed tag such as `latest` never shows as an update.
- To be listed in the App Store, open a pull request that adds one line to [`sources.list`](../sources.list) and the app's row to [`docs/app-catalogue.md`](app-catalogue.md), and nothing else.

## 2. Let Q2 Pod draw it

Use the firmware's pages before you draw your own screen. They follow the user's theme, font, language and accent, they work with the wheel and touch, and they get better with each release.

- **Lists and rows** over Q2SPOT/1: lists, actions, switches, fields, search, sort, sections, progress bars.
- **Covers**: a list as Cover Flow (`covers`), with your own pictures.
- **Now Playing**: songs on the card or URLs through `.play`, a station list through `#Q2STATIONS/1`, or your own sound shown as a source (`source=1`).
- **A QR code page** for a phone (`qr=1`).

Take the whole screen only for what the pages can't show: a game, a photo, a book page, a video.

## 3. The screen

- The screen is 375 x 320 px. The status bar is the firmware's: don't draw your own.
- Rows are 48 px high, or 64 px with a second line. The theme sets these and the text column: use the firmware's rows, not your own copies of them.
- Q2 Pod's own screens stay flat in every theme: no gloss, gradients or glass. A card theme may opt into `material glass` for its controls.
- Classic keeps its look. Don't restyle it; follow the theme the user picked.
- Text must read on the theme's colours. Check it in Minimal, Modern, Classic and a dark theme.
- On a full screen of your own, draw menus in the style and colours `Q2_POPUP` gives you, so they match the theme's pop-ups.

## 4. Controls mean the same everywhere

| Control | Does |
|---|---|
| Wheel | Moves the selection |
| Centre | Opens or plays what is selected |
| Return | Goes back one step. On a full screen of your own, holding Return ends it: the firmware does this, so don't take it |
| Play/Pause | Plays or pauses |
| Hold Play/Pause | Options for what is selected |
| Previous / Next | Step to the previous or next item |
| Touch | As in the firmware's lists: tap to open, swipe to scroll |

Don't give a control a meaning it has nowhere else.

## 5. Words

- Name rows and pages the way the screen does, in short plain English: **Add to Favourites**, not "Fav+".
- Say what happened, not how: "Can't play this station", not an error code.
- Keep testing notes, names and to-do items out of the app and its texts.

## 6. Being a good guest

- **The card**: write only inside `.<id>/`. Write a file whole and rename it into place. Never write while USB storage is on; the firmware stops your app first.
- **Wi-Fi**: don't keep Wi-Fi up yourself. Ask Smart Wi-Fi with `wifiplay=1` (while music plays) or `wifi_hold=1` in your status file (while you need it).
- **Power**: use no CPU while paused or with the screen off. End by yourself after a while with nothing to do.
- **Other apps**: never read another app's files or settings.
- **`run`**: return at once. Anything slow goes in the loop it starts in the background.

## 7. Check the caps, fall back

Every feature added since 1.x has a word in `/tmp/q2-addon.caps`: `covers`, `source`, `wifihold`, `needs`, `bt`, `secrets` and more. Read the file, use a feature only when its word is there, and keep working without it. Older firmware ignores a key or message it doesn't know, so one reply can serve both.

## 8. Before you ask for a listing

- A full release with its zip: the App Store can't install a pre-release.
- Put the app ZIP first among the release’s ZIPs. [Check the package](apps.md#preserve-personal-files) and test an update with saved settings.
- [Disclose privileged access](apps.md#publish-and-disclose-access) and explain what Remove deletes.
- The app has run on a Q2.
- The row for [`docs/app-catalogue.md`](app-catalogue.md) is in the pull request.
