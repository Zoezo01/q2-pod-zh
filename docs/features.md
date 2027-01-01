# Features

<table>
  <tr valign="top">
    <td width="200"><b>Interface</b></td>
    <td>Home in a Split, Full or Carousel layout. Menus, Now Playing (regular, or Centred: full screen on a colour from the cover), Cover Flow you can swipe, with only your albums if you turn off Show Action Covers, and six visualizers. Quick Settings with a swipe down from the top of the screen.</td>
  </tr>
  <tr valign="top">
    <td><b>Display</b></td>
    <td>Minimal, Modern, Classic and Classic Modern themes, accent colours, Light Mode with an Auto schedule, Rounded Corners, Night Shift for the evening, Smart Awake, and Show Sample Rate for the output rate (44.1k, DSD64) in the status bar. Blur puts the playing cover’s colours behind Split Home, Now Playing and the visualizer. In themes that support it, Full Cover fills the right side of Split Home with album art. Card themes can include light and dark looks in one download, and Light Mode switches between them immediately.</td>
  </tr>
  <tr valign="top">
    <td><b>Languages</b></td>
    <td>The Languages app from the App Store adds 33 languages to System settings → Language, including right-to-left Arabic. Choose one of <a href="https://diamondbond.github.io/q2-pod/guide/#keyboard">35 extra keyboard layouts</a>, including Chinese pinyin and Japanese kana, and switch between it and English as you type.</td>
  </tr>
  <tr valign="top">
    <td><b>Wheel</b></td>
    <td>Smooth scrolling that speeds up as you spin, with adjustable sensitivity. Folders and music lists remember your place. So do playlist covers, rated albums and the albums of artists you recently browsed. Hold Return for Now Playing or Home, and Single Press Scrub.</td>
  </tr>
  <tr valign="top">
    <td><b>Library</b></td>
    <td><a href="https://diamondbond.github.io/q2-pod/guide/#library-search">Search by wheel or touch</a>, albums by genre, Era (albums by decade or year), Most Played, Long Songs and favourites. Sort Albums and Cover Flow by album, artist, year, Recently Added or Most Played, and turn quickly to see the sort letter (C for The Cure). Playlists with Edit Playlist and M3U import and export. Play Next, Add to Queue, View Queue and Save Queue as Playlist. <a href="https://diamondbond.github.io/q2-pod/guide/#queue">Restore Previous Queue</a> returns to the song and second you left, with the same shuffle order. An empty <code>database.ignore</code> file <a href="library.md">hides a folder</a>.</td>
  </tr>
  <tr valign="top">
    <td><b>Fast library scan</b></td>
    <td>The first Scan music now after updating from 2.1.0 or earlier reads every song to correct Japanese names. Later scans read only new or changed songs. Full scan reads them all again.</td>
  </tr>
  <tr valign="top">
    <td><b>Ratings</b></td>
    <td>Rate songs, albums and artists from 0 to 5 hearts, then browse Top Rated, Loved, rated albums and rated artists. Five hearts is a favourite. A copy stays on the card as <code>.q2/data/ratings.tsv</code>.</td>
  </tr>
  <tr valign="top">
    <td><b>Playback</b></td>
    <td>Gapless FLAC, MP3, AAC, Opus and Ogg Vorbis, and gapless USB DAC output. Five <a href="https://diamondbond.github.io/q2-pod/guide/#digital-filters">digital filters</a> on the Q2’s DAC, including NOS emulation for PCM. Crossfade up to 15 s that follows sample-rate changes and Shuffle, with Smooth Crossfade to ease the start and end of each fade. Shuffle by song, album or folder. Playback speed per folder. Resume Songs, and Memory Playback that brings back the queue you left, Play Next and Add to Queue included.</td>
  </tr>
  <tr valign="top">
    <td><b>EQ</b></td>
    <td>Simple has Low, Mid and High sliders with presets. For headphones and IEMs, open Playback → DSE. The <a href="internals.md#realistic-surround">Diamond Sound Engine</a> starts off with Spatial selected. From 2.1.5, choose Presets → Off to use DSE without a room. Choose Studio for a focused reference sound or Spatial for more depth and ambience. Both select Smart Width Auto. Studio turns Dynamics and <a href="https://diamondbond.github.io/q2-pod/guide/#dse">Spectral Contrast</a> off. Spatial selects Dynamics Auto and Full range, and remembers if you turn Dynamics off. The Stereo Width slider in Channels keeps your manual percentage. Try the <a href="https://diamondbond.github.io/q2-pod/guide/#dsp">recommended DSP pipeline</a>. Use the <a href="https://diamondbond.github.io/q2-pod/guide/#sound-shortcuts">DSP Panel</a> to compare effects without leaving the current screen. Tap DSE to resume the selected setting or switch between Studio and Spatial. Hold DSE to open its settings. In Auto, hold Smart Width to adjust Auto Width Bias as you listen. You can <a href="https://diamondbond.github.io/q2-pod/guide/#eqgear">save output gain, Crossfeed, Realistic Surround, Stereo Width, Smart Width and Dynamics with an EQ preset</a>. Choose it in Simple → Presets to apply the curve and its saved settings together. Advanced is a parametric EQ with up to 30 bands, a live curve, Auto preamp and Balance. A limiter turns down peaks that a preset pushes past full volume. AutoEQ and Equalizer APO presets import from the card. Mono Audio mixes both channels or plays just the left or right in both ears. Swap L/R exchanges the channels.</td>
  </tr>
  <tr valign="top">
    <td><b>Lyrics and covers</b></td>
    <td>Synced <code>.lrc</code> lyrics on Now Playing and full screen. Download Cover &amp; Lyrics from LRCLIB, MusicBrainz, the Cover Art Archive and iTunes, then Shanling’s own cover search, and Download Album Lyrics. <a href="https://diamondbond.github.io/q2-pod/guide/#online">What the Q2 sends, and when</a> lists every service.</td>
  </tr>
  <tr valign="top">
    <td><b>Streaming</b></td>
    <td>Spotify (Premium): browse your library, search, play and download playlists on the Q2 after a one-time pairing from your phone. AirPlay from your iPhone, and to AirPlay and Google Cast speakers with the AirPlay app. Tidal: download the album or playlist that's playing to the card, and replay tracks you've played from it.</td>
  </tr>
  <tr valign="top">
    <td><b>App Store</b></td>
    <td>Installs and updates Rockbox, its themes, Spotify and the <a href="app-catalogue.md">card apps</a> over Wi-Fi. Network update installs new Q2 Pod releases.</td>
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
    <td><b>Lock screen and boot logo</b></td>
    <td>At a Glance shows the time, the song and its cover on a colour from the cover or the blurred cover, with slide to unlock. Six wallpapers, a large clock or your own images on the lock screen. For the <a href="boot.md#startup-screen">Startup Screen</a>, choose a JPEG, PNG or silent H.264 MP4 up to five seconds long.</td>
  </tr>
  <tr valign="top">
    <td><b>Bluetooth and AirPods</b></td>
    <td>AirPods listening modes, earbud and case battery levels, stem controls, ear detection and two-way volume sync. Resume on Connect, Control Device Volume, and separate volume levels for Bluetooth and wired output. Smoother AAC and click-free gapless changes.</td>
  </tr>
  <tr valign="top">
    <td><b>Battery and buttons</b></td>
    <td>An optional 80% charge limit, a Standby limit that powers off a Q2 left asleep, Smart Wi-Fi, and a player that sleeps while paused. Battery History with voltage in the exported log when available. Wake by double press and Volume Guard.</td>
  </tr>
  <tr valign="top">
    <td><b>Stock fixes</b></td>
    <td>The clock keeps its time after power-off. The song and second come back after an update or restart. Accented tags show as tagged, time zones show their current offset, and the interface is English throughout.</td>
  </tr>
</table>
