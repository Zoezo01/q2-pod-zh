<p align="center">
  <a href="https://diamondbond.github.io/q2-pod/"><img src="assets/readme-banner.svg" alt="Q2 Pod: iPod-style firmware for the Shanling Q2. The Q2's screen fades through Now Playing, Home and Cover Flow in the Classic and Minimal themes" width="100%"></a>
</p>

<p align="center">
  <a href="https://github.com/DiamondBond/q2-pod/releases/latest"><img alt="Download the latest release" src="https://img.shields.io/github/v/release/DiamondBond/q2-pod?label=download&style=flat-square&labelColor=3D424B&color=2F6FDE" height="26"></a>
  <a href="https://diamondbond.github.io/q2-pod/"><img alt="Website" src="https://img.shields.io/badge/website-3D424B?style=flat-square" height="26"></a>
  <a href="#install"><img alt="Install" src="https://img.shields.io/badge/install-3D424B?style=flat-square" height="26"></a>
  <a href="https://github.com/DiamondBond/q2-pod/releases/tag/guide"><img alt="User guide" src="https://img.shields.io/badge/user%20guide-3D424B?style=flat-square" height="26"></a>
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

<details>
<summary><h2>Features</h2></summary>

<table>
  <tr valign="top">
    <td width="200"><b>Interface</b></td>
    <td>Home in a Split, Full or Carousel layout. Menus, Now Playing (regular or Centred), Cover Flow you can swipe and six visualizers. Quick Settings with a swipe down from the top of the screen.</td>
  </tr>
  <tr valign="top">
    <td><b>Display</b></td>
    <td>Minimal, Modern, Classic and Classic Modern themes, accent colours, Light Mode with an Auto schedule, Rounded Corners, Night Shift for the evening, and Smart Awake.</td>
  </tr>
  <tr valign="top">
    <td><b>Wheel</b></td>
    <td>Smooth scrolling that speeds up as you spin, with adjustable sensitivity. Menus remember your place. Hold Return for Now Playing or Home, and Single Press Scrub.</td>
  </tr>
  <tr valign="top">
    <td><b>Library</b></td>
    <td>Search, Era (albums by decade or year), Most Played, Long Songs and favourites. Playlists with Edit Playlist and M3U import and export. Play Next, Add to Queue and View Queue. An empty <code>database.ignore</code> file <a href="#library">hides a folder</a>.</td>
  </tr>
  <tr valign="top">
    <td><b>Ratings</b></td>
    <td>Rate songs, albums and artists from 0 to 5 hearts, then browse Top Rated, Loved, rated albums and rated artists. Five hearts is a favourite. A copy stays on the card as <code>.ratings.tsv</code>.</td>
  </tr>
  <tr valign="top">
    <td><b>Playback</b></td>
    <td>Gapless FLAC, MP3, AAC, Opus and Ogg Vorbis, and gapless USB DAC output. Crossfade up to 15 s that follows sample-rate changes and Shuffle. Shuffle by song, album or folder. Playback speed per folder. Resume Songs, and Memory Playback that brings back the queue you left, Play Next and Add to Queue included.</td>
  </tr>
  <tr valign="top">
    <td><b>EQ</b></td>
    <td>Simple has Low, Mid and High sliders with presets. Advanced is a parametric EQ with up to 30 bands, a live curve, Auto preamp and Balance. AutoEQ and Equalizer APO presets import from the card. Mono Audio and Swap L/R.</td>
  </tr>
  <tr valign="top">
    <td><b>Lyrics and covers</b></td>
    <td>Synced <code>.lrc</code> lyrics on Now Playing and full screen. Download Cover &amp; Lyrics from LRCLIB, the Cover Art Archive and iTunes, and Download Album Lyrics.</td>
  </tr>
  <tr valign="top">
    <td><b>Streaming</b></td>
    <td>Spotify (Premium): browse your library, search, play and download playlists on the Q2 after a one-time pairing from your phone. AirPlay from your iPhone, and to AirPlay and Google Cast speakers with the AirPlay app. Internet Radio with your own stations. Tidal: download the album or playlist that's playing to the card, and replay tracks you've played from it.</td>
  </tr>
  <tr valign="top">
    <td><b>App Store</b></td>
    <td>Installs and updates Rockbox, its themes, Spotify and the <a href="#apps">card apps</a> over Wi-Fi. Network update installs new Q2 Pod releases.</td>
  </tr>
  <tr valign="top">
    <td><b>Scrobbling</b></td>
    <td>Send your listens to Last.fm or ListenBrainz over Wi-Fi, by hand or automatically, and choose how much of a song counts. Link Last.fm on the Q2 with your phone, no API key needed.</td>
  </tr>
  <tr valign="top">
    <td><b>Podcasts and audiobooks</b></td>
    <td><code>.m4b</code> audiobooks, including ones split by a CUE sheet, and podcasts resume where you stopped. The Podcasts app subscribes to shows, downloads episodes and has a sleep timer.</td>
  </tr>
  <tr valign="top">
    <td><b>Photos</b></td>
    <td>A <code>Photos</code> folder at the card's root adds JPEG and PNG photo albums.</td>
  </tr>
  <tr valign="top">
    <td><b>Lock screen and boot logo</b></td>
    <td>Six wallpapers, a large clock or your own images on the lock screen. Your own JPEG at power-on.</td>
  </tr>
  <tr valign="top">
    <td><b>Bluetooth and AirPods</b></td>
    <td>AirPods stem controls, ear detection and two-way volume sync. Resume on Connect, Control Device Volume, and separate volume levels for Bluetooth and wired output. Smoother AAC and click-free gapless changes.</td>
  </tr>
  <tr valign="top">
    <td><b>Battery and buttons</b></td>
    <td>An optional 80% charge limit, a Standby limit that powers off a Q2 left asleep, Smart Wi-Fi, and a player that sleeps while paused. Wake by double press and Volume Guard.</td>
  </tr>
  <tr valign="top">
    <td><b>Stock fixes</b></td>
    <td>The clock keeps its time after power-off. The song and second come back after an update or restart. Accented tags show as tagged, time zones show their current offset, and the interface is English throughout.</td>
  </tr>
</table>

</details>

## Install

1. **Download** `update.tar` from the [latest release][release].
2. **Plug the Q2 into your computer** with the USB-C cable. The card shows up as a drive.
3. **Copy** `update.tar` to the root of the card (not inside a folder), then eject and unplug.
4. **Update:** open **System settings → System Update → TF card update**. Leave the card in until the Q2 restarts.

## Controls

| Control                        | Action                                                                                   |
| ------------------------------ | ---------------------------------------------------------------------------------------- |
| **Wheel**                      | Scroll. Spin faster to speed up. Adjust a slider when one is open.                       |
| **Centre**                     | Open the selected item. Double-press to turn the screen off.                             |
| **Hold Play/Pause**            | View the playing queue, or open track, playlist and shuffle/repeat options.              |
| **Hold Return**                | Jump to Now Playing; hold again to go back. Controls can make it go Home.                |
| **Hold the heart**             | On Now Playing: rate the song.                                                           |
| **Pull the Library list down** | Search. In the Classic themes, select **Search**.                                        |
| **Swipe down from the top**    | Quick Settings. Hold Play/Pause there to switch the wheel between brightness and volume. |

The [user guide][guide] covers every control, EQ, Cover Flow and more tips.

## Updating

- **Over Wi-Fi:** **System settings → System Update → Network update**.
- **By hand:** repeat the [install steps](#install) with the newest release.

<details>
<summary><h2>Apps</h2></summary>

**Library → App Store** installs, updates and removes these over Wi-Fi:

<table>
  <tr valign="top">
    <td width="200"><b><a href="https://github.com/DiamondBond/q2-rockbox">Rockbox</a></b></td>
    <td>The open source jukebox firmware, as a separate player. Runs from Library → Apps; Boot to in Power starts it at power-on.</td>
    <td width="60"></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-rockbox-themes">Rockbox Themes</a></b></td>
    <td>Rockbox themes ported to the Q2's screen.</td>
    <td><a href="https://diamondbond.github.io/q2-rockbox-themes/">Gallery</a></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-rockwheel">RockWheel</a></b></td>
    <td>Sergei Sarkisian's iPod firmware, built on Rockbox, as a separate player: the iPod's menus, Cover Flow and Live Lyrics. Runs from Library → Apps; from Q2 Pod 1.9.6, Boot to in Power starts it at power-on.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-librespot">Spotify</a></b></td>
    <td>Needs Premium. Open <b>Streaming → Spotify</b> and, the first time, pick the Q2 in the Spotify app on your phone on the same Wi-Fi. If playback won't start on your account, see <a href="https://github.com/DiamondBond/q2-pod/issues/98">#98</a>, or try <a href="https://github.com/jtliang24/q2-soloify">Soloify</a>: it plays Spotify through a computer at home that stays on, and takes Spotify's place on the card. Soloify isn't part of Q2 Pod: you set it up by hand, with your own Soloist key from Spotify, and it is still a test release.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/group-a-study/q2-deezer">Deezer</a></b></td>
    <td>Browse your Deezer library and Deezer's catalogue. What you pick downloads to the card.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/group-a-study/q2-soulseek">Soulseek</a></b></td>
    <td>Search the Soulseek network and download music straight to the card.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-filebrowser">File Browser</a></b></td>
    <td>Browse the card and upload files from a phone or computer on the same Wi-Fi, in <b>Library → Apps → File Browser</b>.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/andsuor/q2-subsonic">Subsonic</a></b></td>
    <td>Sync music from your Subsonic server to the card, or stream it.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/A4Link/q2-jellyfin">Jellyfin</a></b></td>
    <td>Stream music from your Jellyfin server, or sync it to the card. Sign in with Quick Connect.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-plex">Plex</a></b></td>
    <td>Stream music from your Plex server, with search and a play queue.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/m-d-e-v/q2-podcasts">Podcasts</a></b></td>
    <td>Subscribe to shows and download episodes, with a sleep timer.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/harpmudd/q2-lma">Live Music Archive</a></b></td>
    <td>Stream concerts from the Internet Archive's Live Music Archive.</td>
    <td><a href="https://github.com/harpmudd/q2-lma/raw/main/docs/guide/LMA-Mini-Guide.pdf">Guide</a></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-airplay">AirPlay</a></b></td>
    <td>Send what the Q2 plays to AirPlay and Google Cast speakers: choose <b>AirPlay</b> at the top of Now Playing's <b>⋯</b>.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-utilities-app">Utilities</a></b></td>
    <td>A stopwatch, a calendar, a to-do list, a calculator and the weather with a seven-day forecast, in <b>Library → Apps → Utilities</b>.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-books">Books</a></b></td>
    <td>Read EPUB and TXT books from the card's <code>Books</code> folder, with CrossPoint Reader's layout and fonts, bookmarks and a dictionary, in <b>Library → Apps → Books</b>. It closes after two minutes untouched: turn on <b>Smart Awake</b> in Display to stay on a page longer.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-eq-studio">EQ Studio</a></b></td>
    <td>Edit the EQ on your phone: open <b>Library → Apps → EQ Studio</b> and scan the code with a phone on the same Wi-Fi. Drag the bands on a curve, or pick one of AutoEq's presets for thousands of headphones, and hear each change as you make it.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-deck">Deck</a></b></td>
    <td>Play the Q2 from your phone, tablet or computer: open <b>Library → Apps → Deck</b> and scan the code with a phone on the same Wi-Fi. Browse and search the library, see the cover and lyrics, change the queue, and use the Q2's own screen and click wheel from the page.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-mixtape">Mixtape</a></b></td>
    <td>Mixes from your own music, 5 minutes to an hour long: a shuffle, your most played, forgotten favourites, songs that sound like an album or artist, artists like your most played, or ListenBrainz's picks. In <b>Library → Apps → Mixtape</b>.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-groovebox">Groovebox</a></b></td>
    <td>Sixteen pads, a step sequencer and punch-in effects, in <b>Library → Apps → Groovebox</b>.</td>
    <td><a href="https://github.com/DiamondBond/q2-groovebox/raw/main/docs/guide/Groovebox-Mini-Guide.pdf">Guide</a></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-ambient">Ambient</a></b></td>
    <td>Makes its own ever-changing ambient music over scenic wallpapers, with sound controls to turn, your own samples and a sleep timer, in <b>Library → Apps → Ambient</b>.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-videos">Videos</a></b></td>
    <td>Plays the videos in the card's <code>Videos</code> folder, in <b>Library → Apps → Videos</b>: folders with thumbnails, Continue Watching, subtitles, sound tracks and chapters.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/js-surya/q2-tailscale">Tailscale</a></b></td>
    <td>Puts the Q2 on your tailnet, so its apps reach your own music server from anywhere: sign in with a QR code, MagicDNS names, Taildrop to the card, in <b>System settings → Network → Tailscale</b>.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/js-surya/q2-vault">Vault</a></b></td>
    <td>Keeps other card apps' logins sealed on the card, with the key in the Q2's own storage, so a card read in another device shows none of them. Tailscale's keys go into it. In <b>Library → Apps → Vault</b>.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-devices">Devices</a></b></td>
    <td>An Xbox controller turns the wheel and presses the Q2's buttons, a Bluetooth remote plays, pauses and skips, and card games can read the whole controller. Pair it in <b>System settings → Bluetooth</b>; it runs while Bluetooth is on.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-wallpapers">Wallpapers</a></b></td>
    <td>Browse and download wallpaper collections, which Ambient shows behind its music, in <b>Library → Apps → Wallpapers</b>.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/DiamondBond/q2-langs">Languages</a></b></td>
    <td>Q2 Pod in 33 more languages (<a href="https://github.com/DiamondBond/q2-langs#languages">the list</a>), Arabic among them, picked in <b>System settings → Language</b>; Arabic, Persian and Urdu titles, and Tamil and Hindi lyrics, show in any language.</td>
    <td></td>
  </tr>
</table>

</details>

<details>
<summary><h2>Games</h2></summary>

On the App Store's **Games** tab. Each plays in **Library → Games**, which shows once one is installed.

<table>
  <tr valign="top">
    <td width="200"><b><a href="https://github.com/DiamondBond/q2-fidget">Buddy</a></b></td>
    <td>A Tamagotchi-style buddy to poke.</td>
    <td width="60"><a href="https://github.com/DiamondBond/q2-fidget/raw/main/docs/guide/Buddy-Mini-Guide.pdf">Guide</a></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-arcade">Arcade Games</a></b></td>
    <td>Sudoku, Bricks, Solitaire, Snake, Pong, Blocks, Breakout, Battleship and Minesweeper.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-2048">2048</a></b></td>
    <td>Slide the tiles and join matching numbers to reach 2048.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-dino-runner">Dino Runner</a></b></td>
    <td>The no-internet dinosaur runner: jump the cacti, duck the pterodactyls, beat your best distance.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-flappybird">Flappy Bird</a></b></td>
    <td>Tap or press Centre to flap through the gaps between the pipes.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-ClassiCube">ClassiCube</a></b></td>
    <td>Build and explore a world of blocks, saved on the card: the wheel turns, a touch stick walks.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-Doom">Doom</a></b></td>
    <td>Doom with its first episode, or your own WAD: the wheel turns, a touch stick walks.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-Wings">Wings</a></b></td>
    <td>Slide down the hills and fly off the tops, island to island, before the sun sets.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-Miami">Q2A Miami</a></b></td>
    <td>Drive, walk and take taxi fares across the real Miami, staying ahead of the police.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/js-surya/q2-sixtrack">Six Track</a></b></td>
    <td>A one-button cricket batting game: chase a target over 1, 2 or 5 overs.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-Hero">Q2 Hero</a></b></td>
    <td>A guitar game played to the music on your card: pick a song and a difficulty, and hit the notes coming down three lanes with Previous, Centre and Next.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-Wordle">Wordle</a></b></td>
    <td>Guess the five-letter word in six tries: today's New York Times word over Wi-Fi, or a random word offline.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-ConnectFour">Connect Four</a></b></td>
    <td>Line up four discs in a row against the Q2 at three levels, or a friend on the same Q2.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-TicTacToe">Tic-Tac-Toe</a></b></td>
    <td>Play the Q2 at three levels, or a friend on the same Q2.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-ChessCheckers">Chess &amp; Checkers</a></b></td>
    <td>Chess and checkers against the Q2 at six levels, or a friend on the same Q2.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/Carbon-66/Q2-iPodGames">iPod Classic: Collection</a></b></td>
    <td>Installs, updates and starts the Q2 ports of the click-wheel iPod games, such as Vortex and Challenger Deep; each game reads its art and sound from your own copy of the iPod game.</td>
    <td></td>
  </tr>
  <tr valign="top">
    <td><b><a href="https://github.com/lampsonlnguyen/q2-emuhub">Emu Hub</a></b></td>
    <td>Installs, updates and starts the emulators from one shelf: Pocket Boy, N64, PICO-8, Atari 2600 and PlayStation 1.</td>
    <td></td>
  </tr>
</table>

**Controllers:** with [Devices](https://github.com/DiamondBond/q2-devices) from the Apps tab, an Xbox controller over Bluetooth turns the wheel and presses the buttons, in games too.

</details>

<details>
<summary><h2>Extras</h2></summary>

<table>
  <tr valign="top">
    <td width="200"><b>Scrobbling</b></td>
    <td>Connect Last.fm or ListenBrainz.</td>
  </tr>
  <tr valign="top">
    <td><b>Lock screen</b></td>
    <td>Six built-in wallpapers, a large clock, or your own images.</td>
  </tr>
  <tr valign="top">
    <td><b>Boot logo</b></td>
    <td>Put your own JPEG at <code>/Q2Pod/boot/boot-logo.jpg</code> on the card. It shows from the next power-on.</td>
  </tr>
</table>

The [user guide][guide] has the steps for each.

</details>

<details>
<summary><h2>Library</h2></summary>

Copy your music to the card over USB-C, then run **Library → Update Library → Scan music now** on the Q2.

- **More than music:** these folders at the card's root each add their own Library entry: `Podcasts/`, `Audiobooks/` and `Photos/`. `EQ/` holds EQ presets to import. See the [user guide][guide] for supported formats.
- **Playlists:** M3U playlists import from the `_explaylist_data/` folder at the card's root, all of them, each time. Stock uses the same folder. Q2 Pod keeps it as it is, so your stock playlists carry over.
- **Long audiobooks:** a book too long for the Q2's memory (from around 24 hours in one 44.1 kHz file) needs splitting into parts. The [user guide][guide] shows how.
- **Hiding a folder:** to keep a folder out of Songs, Albums, Artists, Cover Flow and library shuffle, put an empty file named `database.ignore` in it and run **Update Library** again. Its songs still play from Folder view and from playlists, and an empty `database.unignore` in a subfolder lets that subfolder back in.

</details>

## Restoring stock firmware

- **Back to Shanling's firmware:** install the [official Shanling firmware](https://en.shanling.com/download/150) the same way.
- **If the Q2 won't start up:** copy the `recovery-update` folder from [Shanling's recovery package](https://drive.google.com/file/d/1aINQfJu6n0JTQ4hOzzD1uSpSj3TS_NJj/view?usp=drive_link) to the card, then hold **Previous** and power on with **Centre**.

## Help

- **Question or suggestion?** Join the [Discord](https://discord.gg/MY3FTNuAdG).
- **Found a bug?** [Open an issue](https://github.com/DiamondBond/q2-pod/issues).
- **Security problem?** Report it privately, as [SECURITY.md](SECURITY.md) describes.

## Documentation

- **For users:** [User guide][guide] · [Setup](docs/setup.md) · [Changelog](docs/changelog.md) · [Accessibility](ACCESSIBILITY.md)
- **Hardware:** [Specs and internals](docs/hardware.md) · [Replacing the battery](docs/battery.md) · [Teardown photo](docs/teardown.jpg)
- **For developers:** [Building](docs/building.md) · [Releasing](docs/releasing.md) · [Internals](docs/internals.md) · [Remote control (dev builds)](docs/remote.md) · [Contributing](CONTRIBUTING.md) · [Making a card app](CONTRIBUTING.md#adding-an-app)

## From the community

Made by others, not part of Q2 Pod: use them at your own risk.

- **[Q2 Emulator](https://github.com/bryanmario/q2-emulator)**, by bryanmario: runs a Q2 Pod build on a computer.
- **[EQ Studio for iPhone and iPad](https://github.com/js-surya/q2-eq-studio-ios)**, by js-surya: shape [EQ Studio](https://github.com/DiamondBond/q2-eq-studio)'s curve on your phone.
- **[Q2 Theme Studio](https://tyleree.github.io/q2-themes/)**, by tyleree: make themes and EQ presets in the browser.
- **[Q2 Sync](https://github.com/PaleoLabs/Q2-Sync)**, by PaleoLabs: sync the music files in your Mac's Music app to the Q2.

<details>
<summary><h2>License</h2></summary>

Q2 Pod's code, tools, tests, documentation and artwork are under the [GNU General Public License, version 3](LICENSE) (GPL-3.0-only). The fonts in `assets/fonts` keep their own licences: Liberation Sans (OFL, shipped cut down and unhinted, with a ▶ added, and renamed Q2 Pod Sans) and TeX Gyre Heros (GUST Font License, shipped cut down and unhinted, with a ▶ added, and renamed Q2 Pod Classic Light, see `assets/fonts/README-classic-light.txt`). The Shanling firmware included in release images remains Shanling's. Q2 Pod is an independent project and is not affiliated with Shanling, Apple or Google. Cover Flow, iPod, iPhone, AirPods and AirPlay are trademarks of Apple Inc. Google Cast is a trademark of Google LLC. Cover Flow in Q2 Pod is Q2 Pod's own software. It contains no software or artwork from Apple.

</details>

## Support

Q2 Pod is free and built with love in spare time. If it has made your Q2 better and you'd like to give something back, you can [support development on Ko-fi](https://ko-fi.com/diamondbond). Otherwise if you can, please consider donating to a good cause instead ❤️

[guide]: https://github.com/DiamondBond/q2-pod/releases/tag/guide
[release]: https://github.com/DiamondBond/q2-pod/releases/latest
