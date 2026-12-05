# Security

Report security problems privately with **Report a vulnerability** on this repository's Security tab, not in a public issue or on Discord.

Only the latest release gets fixes.

## Card apps are trusted code

A card app (any `.<id>/` folder on the card, from the App Store or copied by hand) runs as an ordinary user, not as root: it can't read your saved Wi-Fi passwords or your Tidal and Baidu logins, or change the system's files. It does run as root when its `q2app` says `root=1` or `takeover=1`, or when the card couldn't be mounted for that user.

This limits a faulty app, not a hostile one. Any app can ask for root, and all apps share the card: each can read and change anything on it, including other apps, files the firmware runs as root, and the Last.fm, ListenBrainz and Spotify logins kept there. Install only apps you trust. [Card apps](docs/internals.md#card-apps) has the details.

## Q2 Pod's Last.fm API pair is public

Q2 Pod's own Last.fm API key and secret are built into the firmware so that a listener needs no API key, and anyone who reads the firmware can take them out. This is expected and is not a vulnerability: no listener's account depends on the pair, since each account still has to be linked with that listener's approval on Last.fm. [Scrobbling](docs/internals.md#scrobbling) has the details.
