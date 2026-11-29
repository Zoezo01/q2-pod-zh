# Security

Report security problems privately with **Report a vulnerability** on this repository's Security tab, not in a public issue or on Discord.

Only the latest release gets fixes.

## Card apps are trusted code

A card app (any `.<id>/` folder on the card, from the App Store or copied by hand) runs as root, as the firmware does, and nothing isolates it from the firmware or from other apps: it can read and change anything on the card, including other apps' logins and your Last.fm, ListenBrainz and Spotify logins. Install only apps you trust.

## Q2 Pod's Last.fm API pair is public

Q2 Pod's own Last.fm API key and secret are built into the firmware so that a listener needs no API key, and anyone who reads the firmware can take them out. This is expected and is not a vulnerability: no listener's account depends on the pair, since each account still has to be linked with that listener's approval on Last.fm. [Scrobbling](docs/internals.md#scrobbling) has the details.
