<p align="center">
  <a href="https://diamondbond.github.io/q2-pod/"><img src="assets/readme-banner.svg" alt="Q2 Pod: iPod-style firmware for the Shanling Q2. The Q2's screen fades through Now Playing, Home and Cover Flow in the Classic and Minimal themes" width="100%"></a>
</p>

<p align="center">
  <a href="https://github.com/DiamondBond/q2-pod/releases/latest"><img alt="Download the latest release" src="https://img.shields.io/github/v/release/DiamondBond/q2-pod?label=download&style=flat-square&labelColor=3D424B&color=2F6FDE" height="26"></a>
  <a href="https://diamondbond.github.io/q2-pod/"><img alt="Website" src="https://img.shields.io/badge/website-3D424B?style=flat-square" height="26"></a>
  <a href="#installing"><img alt="Install" src="https://img.shields.io/badge/install-3D424B?style=flat-square" height="26"></a>
  <a href="https://diamondbond.github.io/q2-pod/guide/"><img alt="User guide" src="https://img.shields.io/badge/user%20guide-3D424B?style=flat-square" height="26"></a>
  <a href="docs/changelog.md"><img alt="Changelog" src="https://img.shields.io/badge/changelog-3D424B?style=flat-square" height="26"></a>
  <a href="https://www.youtube.com/watch?v=cc581MRAtp0"><img alt="Watch on YouTube" src="https://img.shields.io/badge/YouTube-3D424B?style=flat-square&logo=youtube&logoColor=FF4B45" height="26"></a>
  <a href="https://discord.gg/MY3FTNuAdG"><img alt="Join the Discord" src="https://img.shields.io/badge/Discord-3D424B?style=flat-square&logo=discord&logoColor=8C97FF" height="26"></a>
</p>

<details>
<summary><h2>Screenshots</h2></summary>

<p align="center">
  <img src="assets/screenshots/screens.svg" alt="Home, the menu beside the playing album's cover, and Now Playing, the cover beside the title, artist and album over the progress bar: the Minimal theme fading to Classic and back" width="86%">
</p>

</details>

## Features

Everything you loved about the iPod-style experience & more now on the Shanling Q2.

**[See every feature →](https://diamondbond.github.io/q2-pod/#features)**

## Apps & games

More from the App Store, right on the Q2: Jellyfin, Plex, Rockbox, Doom and dozens more.

**[Browse apps & games →](https://diamondbond.github.io/q2-pod/#apps)**

## Installing & Updating

### Installing

Charge the Q2 first and make sure its microSD card is in place.

1. **Download** `update.tar` from the [latest release][release].
2. **Plug the Q2 into your computer** with the USB-C cable. The card shows up as a drive.
3. **Copy** `update.tar` to the root of the card (not inside a folder), then eject and unplug.
4. **Update:** open **System settings → System Update → TF card update**. Leave the card in until the Q2 restarts.

Once Home appears, [play your first song](docs/setup.md#play-your-first-song).

If the Q2 says **Memory is not enough** on a nearly empty 2 TB card, [try a smaller card for the update](docs/troubleshooting.md#power-and-updates).

### Updating
- **Over Wi-Fi:** **System settings → System Update → Network update**.
- **By hand:** repeat the [install steps](#installing) with the newest release.

## Controls

| Control                        | Action                                                                                   |
| ------------------------------ | ---------------------------------------------------------------------------------------- |
| **Wheel**                      | Scroll. Spin faster to speed up. Adjust a slider when one is open.                       |
| **Centre**                     | Open the selected item. Double-press to turn the screen off.                             |
| **Hold Play/Pause**            | View the playing queue, or open track, playlist and shuffle/repeat options.              |
| **Hold Return**                | Jump to Now Playing; hold again to go back. Controls can make it go Home.                |
| **Hold the heart**             | On Now Playing: rate the song.                                                           |
| **Library → Search**           | Tap a key or turn the wheel and press Centre. You can also pull down in Library.         |
| **Swipe down from the top**    | Quick Settings. Hold Play/Pause there to switch the wheel between brightness and volume. |

For headphones or IEMs, turn on **Playback → DSE**. From 2.1.5, choose **Presets → Off** to use DSE without a room. Choose **Studio** for a focused reference sound or **Spatial** for a wider, more immersive stage. Both use **Smart Width Auto**. Studio turns **Dynamics** and **Spectral Contrast** off. Spatial defaults to **Dynamics Auto** and **Spectral Contrast Full range**. The [user guide][guide] covers the [recommended DSP pipeline](https://diamondbond.github.io/q2-pod/guide/#dsp), EQ, Cover Flow and more tips.

## Restoring stock firmware

- Download [Shanling Q2 firmware V1.39 (ZIP)](https://drive.google.com/file/d/1RkrLMuJQR3_6w4qNDK8skdnY4yVoc1zP/view?usp=drive_link) and extract `update.tar`. Use that file in [installation steps 2–4](#installing).
- **If the Q2 won't start up:** copy the `recovery-update` folder from [Shanling's recovery package](https://drive.google.com/file/d/1aINQfJu6n0JTQ4hOzzD1uSpSj3TS_NJj/view?usp=drive_link) to the card, then hold **Previous** and power on with **Centre**.

## Help

- **Something isn't working?** [Find your symptom](docs/troubleshooting.md).
- **Question?** Ask other owners on the [Discord](https://discord.gg/MY3FTNuAdG).
- **Found a bug or have an idea?** [Open an issue](https://github.com/DiamondBond/q2-pod/issues/new/choose).
- **Security problem?** Report it privately, as [SECURITY.md](SECURITY.md) describes.

## Documentation

- [Read the user guide][guide] or [download the PDF, EPUB or Markdown](https://github.com/DiamondBond/q2-pod/releases/tag/guide).
- [Find a guide by task](docs/README.md) for the player, hardware, apps, themes and firmware.
- [Contribute](CONTRIBUTING.md) · [How the firmware works](docs/architecture.md) · [Build and test](docs/building.md)

## From the community

Made by others, not part of Q2 Pod: use them at your own risk.

- **[Q2 Emulator](https://github.com/lampsonlnguyen/q2-emulation)**, by bryanmario and lampsonlnguyen: runs a Q2 Pod build on a computer. Use [Q2 Web Emulator](https://lampsonlnguyen.github.io/q2-emulation) to run the emulator on a Chromium web browser.
- **[Q2 Studio](https://github.com/js-surya/q2-eq-studio-ios)**, by js-surya: control playback with [Deck](https://github.com/DiamondBond/q2-deck) and shape [EQ Studio](https://github.com/DiamondBond/q2-eq-studio)'s curve on your iPhone or iPad.
- **[Q2 Theme Studio](https://tyleree.github.io/q2-themes/)**, by tyleree: make themes and EQ presets in the browser.

<details>
<summary><h2>License</h2></summary>

Q2 Pod's code, tools, tests, documentation and artwork are under the [GNU General Public License, version 3](LICENSE) (GPL-3.0-only). The fonts in `assets/fonts` keep their own licences: Liberation Sans (OFL, shipped cut down and unhinted, with a ▶ added, and renamed Q2 Pod Sans) and TeX Gyre Heros (GUST Font License, shipped cut down and unhinted, with a ▶ added, and renamed Q2 Pod Classic Light, see `assets/fonts/README-classic-light.txt`). [DSE Studio](assets/surround/studio-notice.txt) and [DSE Spatial](assets/surround/spatial-notice.txt) use Jon Francombe’s IoSR Listening Room measurements from the University of Surrey under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [original room files](assets/surround/surround-notice.txt) for the white paper keep their [GPL version 2 licence](assets/surround/surround-license.txt).

The [Diamond Sound Engine™ (DSE) notice](assets/surround/dse-notice.txt) covers the marked code for [Studio and Spatial](patch/studio.inc), [shared analysis](patch/spatial.inc), [Spectral Contrast](patch/contrast.inc), [stereo processing](patch/stereo.c), [room rendering](patch/surround.c) and [loading](patch/room_loader.c). It also covers the [room fitting scripts](assets/surround) and [DSE 1.0 reference](docs/dse/reference.py).

Under GPLv3 sections 7(b) and 7(c), preserve the notice and credit in the code and in any Appropriate Legal Notices the work displays. Mark modified versions and identify their origin accurately.

> Contains the Diamond Sound Engine (DSE) by Diamond Bond, https://github.com/DiamondBond/libdse

The Shanling firmware included in release images remains Shanling's. Q2 Pod is an independent project and is not affiliated with Shanling, Apple or Google. Cover Flow, iPod, iPhone, AirPods and AirPlay are trademarks of Apple Inc. Google Cast is a trademark of Google LLC. Cover Flow in Q2 Pod is Q2 Pod's own software. It contains no software or artwork from Apple.

</details>

## Support

Q2 Pod is free and built with love in spare time. If it has made your Q2 better and you'd like to give something back, you can [support development on Ko-fi](https://ko-fi.com/diamondbond). Otherwise if you can, please consider donating to a good cause instead ❤️

[guide]: https://diamondbond.github.io/q2-pod/guide/
[release]: https://github.com/DiamondBond/q2-pod/releases/latest
