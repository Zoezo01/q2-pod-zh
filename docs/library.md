# Library

Copy your music to the card over USB-C, then run **Library → Update Library → Scan music now** on the Q2. To open **Update Library** directly from Home, highlight **Library** and hold Play/Pause.

**Hi-Res** opens at **Artists** by default. Select an artist, then an album to see only its tracks at 88 kHz or higher. Your **Artist View** and **Artist Album Order** settings apply here too. If the row is hidden, turn it on in **Playback → Library & Folders → Show in Library**.

To change the view, highlight **Hi-Res** in Library and hold **Play/Pause**. Choose **Albums** to go straight to your Hi-Res albums, or **All Songs** for the original list, highest sample rate first. The tick marks your current choice. Press Return to cancel. The Q2 remembers this choice for Hi-Res alone.

- **More than music:** these folders at the card's root each add their own Library entry: `Podcasts/` and `Audiobooks/`. `EQ/` holds EQ presets to import. See the [user guide][guide] for supported formats.
- **Playlists:** M3U playlists import from the `_explaylist_data/` folder at the card's root, all of them, each time. Stock uses the same folder. Q2 Pod keeps it as it is, so your stock playlists carry over.
- **Add several songs in a row** by holding Play/Pause on the first song and choosing **Start Selection**. Turn the wheel to the last song in the same list, hold Play/Pause again and choose **Add Selection to Playlist**. Pick a playlist to add up to 500 songs in list order.
- **Long audiobooks:** a book too long for the Q2's memory (from around 24 hours in one 44.1 kHz file) needs splitting into parts. The [user guide][guide] shows how.
- **Hiding a folder:** to keep a folder out of Songs, Albums, Artists, Cover Flow and library shuffle, put an empty file named `database.ignore` in it and run **Update Library** again. Its songs still play from Folder view and from playlists, and an empty `database.unignore` in a subfolder lets that subfolder back in.

[guide]: https://github.com/DiamondBond/q2-pod/releases/tag/guide
