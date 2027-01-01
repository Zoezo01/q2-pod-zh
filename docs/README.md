# Q2 Pod documentation

**[Search the user guide](https://diamondbond.github.io/q2-pod/guide/)** · [PDF, EPUB and Markdown](https://github.com/DiamondBond/q2-pod/releases/tag/guide) · [Glossary](https://diamondbond.github.io/q2-pod/guide/#glossary) · [Download firmware](https://github.com/DiamondBond/q2-pod/releases/latest)

Check **System settings → About → CFW. Version** on your Q2. The [release notes](https://github.com/DiamondBond/q2-pod/releases) describe what shipped. The [changelog](changelog.md) and docs on `main` can include work for the next release.

## Use the player

| I want to… | Start here |
| --- | --- |
| Set up a new Q2 | [Install Q2 Pod](setup.md) · [Play your first song](setup.md#play-your-first-song) |
| Learn the wheel and buttons | [Controls](https://diamondbond.github.io/q2-pod/guide/#essentials) · [Shortcuts](https://diamondbond.github.io/q2-pod/guide/#controls) · [Accessibility](../ACCESSIBILITY.md) |
| Organise music, playlists or audiobooks | [Card folders and scans](library.md) · [Music tags](https://diamondbond.github.io/q2-pod/guide/#tagging) · [Import playlists](https://diamondbond.github.io/q2-pod/guide/#import) |
| Change the sound or appearance | [EQ](https://diamondbond.github.io/q2-pod/guide/#c5) · [Bluetooth](https://diamondbond.github.io/q2-pod/guide/#bt) · [Themes](https://diamondbond.github.io/q2-pod/guide/#appearance) · [Boot logo](boot.md#from-the-card) |
| Find something to install | [Built-in features](features.md) · [Apps and games](app-catalogue.md) · [Add an unlisted app](setup.md#4-optional-a-card-app-that-isnt-in-the-app-store) |
| Fix a problem | [Troubleshooting](troubleshooting.md) · [Update](../README.md#updating) · [Restore Shanling firmware](../README.md#restoring-stock-firmware) |
| See what's inside the Q2 | [Specifications](hardware.md) · [Teardown photo](teardown.jpg) · [Battery replacement](battery.md) · [Centre button replacement](hardware.md#replacing-the-centre-button-switch) |

## Make something for the Q2

| I want to… | Start here |
| --- | --- |
| Make a card app or game | [App API](apps.md) · [Examples](../CONTRIBUTING.md#adding-an-app) · [Design and controls](design.md) · [Check a release ZIP](apps.md#preserve-personal-files) |
| Make a theme | [Theme format](https://github.com/DiamondBond/q2-pod-themes/blob/main/FORMAT.md) · [Test and list a theme](../CONTRIBUTING.md#listing-a-theme) |

## Work on the firmware

| I want to… | Start here |
| --- | --- |
| Change the firmware | [Architecture](architecture.md) · [Find the code and tests](../CONTRIBUTING.md#find-the-code-and-tests) · [Internals by topic](internals.md#find-a-subsystem) |
| Check a change | [Choose a test](building.md#choose-a-check) · [Build an update](building.md#build) · [Drive a development Q2](remote.md) |
| Work on a new stock version | [Port the patch](rebasing.md) · [Rebuilt components](third-party.md) · [Release procedure](releasing.md) |
| Report a problem | [What to include](../CONTRIBUTING.md#reporting-a-bug) · [Report a security issue privately](../SECURITY.md) |

## Trace a bug

Start with the behaviour in the [manual](manual/guide.html), then use the [code and test map](../CONTRIBUTING.md#find-the-code-and-tests) to find the smallest case that exercises it. [An installed app has no row](architecture.md#example-investigation--an-installed-app-has-no-row) walks through a symptom, the firmware checks and a focused test, including the queries for a checkout with Graphify.

## Where to edit

Change the [user manual](manual/guide.html) once for the website and the [downloadable editions](releasing.md). Keep its heading IDs when rewording a title so links to the topic still work. Put implementation details in [internals.md](internals.md) and user-visible changes in the [changelog](changelog.md). The [contribution guide](../CONTRIBUTING.md) covers pull requests and [AGENTS.md](../AGENTS.md) has the repository instructions for coding agents.
