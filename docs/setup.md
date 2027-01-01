# Q2 setup guide

You'll need a charged Shanling Q2, a microSD card, a USB-C cable and a computer with internet access. Insert or remove the card only when the player is fully shut down.

## 1. Install Q2 Pod

**Before updating an existing card**, make a backup that includes hidden files if you might go back to older firmware. Older versions may miss apps, themes, ratings and scrobble settings after the move. Restore the backup if you downgrade.

If you use **Vault**, install [Vault v0.5](https://github.com/js-surya/q2-vault/releases/tag/q2-v0.5) or later before updating Q2 Pod. This lets Vault recognise apps that move and keep their saved logins.

1. Download `update.tar` from the [latest release](https://github.com/DiamondBond/q2-pod/releases/latest).
2. Turn on the Q2 and connect it to your computer. Open the card drive.
3. Copy `update.tar` to the card's top level. Leave it packed. Eject the drive and unplug the Q2.
4. On the Q2, select **System settings → System Update → TF card update**. Leave the card in until the Q2 restarts.

Home appears. The first time, Setup opens over it. Select **Get Started** to choose Wi-Fi, language, playback, system, power and theme settings, or **Skip** to go straight to Home. Press Centre to close Tips. You can see them again under **System settings → About → Tips**.

**“Memory is not enough” on a 2 TB card?** [Check how much space the Q2 sees](troubleshooting.md#power-and-updates). If the card has plenty of room, try the steps above with a separate, smaller microSD card. After the Q2 restarts, shut it down fully before putting your music card back.

### Where Q2 Pod keeps its files

At startup and after USB storage disconnects, Q2 Pod moves its files into the hidden `.q2/` folder. Turn on **Show Hidden Files** in your file manager to see it. Keep `update.tar` at the card’s top level. Your music, books, EQ presets and radio stations stay where you put them.

- `.q2/apps/` holds apps that support the move, including their saved data. Leave other app folders and `.rockbox/` in place. You can keep using the same release ZIPs.
- `.q2/themes/` holds installed themes. Theme Studio uses `.q2/theme.txt` and `.q2/images/`. The [boot logo](boot.md) goes in `.q2/boot/`. Older `Q2Pod/` exports still work.
- `.q2/data/` holds ratings, scrobble settings and new scrobble logs. If you already have a `.scrobbler.log` at the root, the player keeps using it and its `.sent` history there for desktop uploaders.
- `.q2/store/` holds the App Store’s records. Your own list stays at `.q2/custom-sources.list`.

A busy app or a full or read-only card can delay a move. Q2 Pod keeps using the old location and tries again on the next mount. If both copies exist, it keeps them separate. An app or theme left at the root can appear again after you remove the copy in `.q2/`.

### Play your first song

Start with one album so you can try the controls before copying your whole library.

1. Plug in headphones or [pair a Bluetooth device](https://diamondbond.github.io/q2-pod/guide/#bt).
2. Connect the Q2 over USB-C again. Copy an album folder onto the card, eject the drive and unplug.
3. Open **Library → Update Library → Scan music now**. When it finishes, the album should appear in **Library → Albums**.
4. Turn the wheel to highlight the album and press Centre. **Now Playing** opens. Press Play/Pause to pause or resume.

| Home | Now Playing |
| --- | --- |
| <img src="../assets/screenshots/home-split.png" width="280" alt="Home with Library in the menu beside the album cover"> | <img src="../assets/screenshots/now-playing.png" width="280" alt="Now Playing shows the album cover, track and progress bar"> |

Hold Return to jump to Now Playing from a list. Hold it again to go back. [Learn the shortcuts](https://diamondbond.github.io/q2-pod/guide/#controls) or [find a missing album](troubleshooting.md#music-and-artwork).

### Revisit Setup or back up your preferences

Open **System settings → Backup & Reset**.

- **Run Setup Again** opens the same walkthrough. You can leave with **Skip**. Only the settings you change are saved.
- **Export Settings** saves `Q2 Pod Settings.q2` at the top of the SD card. The Q2 asks before replacing it. Copy the file to your computer to keep a second backup.
- **Import Settings** checks the file before asking you to restart. Choose **Import** to apply the saved preferences and restart, or **Cancel** to keep your settings.

The file carries appearance, wheel and button preferences, library views and playback options such as Gapless, Crossfade, Smooth Crossfade, the DSE room, Spectral Contrast and Resume Songs. It also saves Show Action Covers and each theme’s Blur, Popup Blur, Full Cover and Blurred Background choices, even when all four are off. Themes with no saved choices in the backup keep their settings on the receiving player. Older firmware may reject a backup with newer settings. Each player keeps its own accounts, pairing, volume, gain, EQ files, power timers, charging settings, Home shortcut and card theme files. Music, ratings, playlists and apps stay where they are.

## 2. Optional: Spotify

Spotify needs Spotify Premium and a card app, not included in Q2 Pod.

1. With the Q2 on Wi-Fi, open **Library → App Store** and install **Spotify**.
2. Open **Streaming → Spotify**, then pick **Q2** in the Spotify app on a phone on the same Wi-Fi.

## 3. Optional: Rockbox

Rockbox is a separate player. With Q2 Pod on Wi-Fi, open **Library → App Store → Rockbox**. You can also install **Rockbox Themes** there. Open **Library → Apps → Rockbox** to start it.

For a manual installation, unzip [`rockbox.zip`](https://github.com/DiamondBond/q2-rockbox/releases) onto the card so that `.rockbox` is at the top level. To add themes, unzip the [theme pack](https://github.com/DiamondBond/q2-rockbox-themes/releases) there too. In Rockbox, select **Settings → Theme Settings → Browse Theme Files**.

To start Rockbox at power-on, choose **System settings → Power → Boot to → Rockbox** in Q2 Pod. You can [switch back](#using-rockbox) at any time.

## 4. Optional: a card app that isn't in the App Store

Check the GitHub owner under the app’s name. Install only apps you trust. Apps can read and change files on the card, including saved logins. Some [run as root](../SECURITY.md#card-apps-are-trusted-code).

1. On a computer, create `.q2/custom-sources.list` on the card. Enter one GitHub repository and display name per line. Replace the examples below with the apps you want. Games go below `[Games]`.
2. Eject and unplug. On the Q2, open **Library → App Store → Check for Updates**. Look under **Apps** or **Games**.

```text
someone/q2-myapp My App
[Games]
someone/q2-mygame My Game
```

The store reads up to 16 personal entries separately from the 128 official entries (96 from 2.0.4 through 2.1.0). Older firmware shares one limit between both files. If a row is missing, check the repository name. In `q2-myapp`, the id is `myapp`. Use 1 to 15 lower-case letters, digits or hyphens and an id the store doesn't already list or reserve. The latest release needs a zip containing `.myapp/q2-myapp`.

Back up important files before updating. The store replaces any file included in the new ZIP. To stop following a personal listing, delete its line. To delete the app and its data, use **Remove** on the player before deleting the line.

<a id="how-to-use-it"></a>

## Using Rockbox

- **Want Q2 Pod instead of Rockbox?** With **Boot to: Rockbox** set, hold Play/Pause while turning the Q2 on. It only lasts that time; the next start is Rockbox. To always start Q2 Pod, set **System settings → Power → Boot to: Q2 Pod**.
- **To copy music over USB:** turn on with Play/Pause held, plug in, drag your files over.
- **No card in it?** It starts Q2 Pod.
- **Bluetooth headphones with Rockbox:** shut Rockbox down (it goes to Q2 Pod), turn on Bluetooth and connect your headphones, and pick **Rockbox** in **Library → Apps**. Rockbox starts and plays through the headphones. When it shuts down, you are back in Q2 Pod.

## If something goes wrong

[Find your symptom](troubleshooting.md) or [restore Shanling's firmware](../README.md#restoring-stock-firmware). If Rockbox won't start, check that the card is exFAT or FAT32 and the `.rockbox` folder is at the top level.

### Check the card

If the Q2 froze, restarted or lost power during a write, a computer may offer to scan the card. Back up readable files first. Shut down the Q2 and put the card in a computer's card reader. Check the drive name carefully before repairing it.

- **Windows:** right-click the card in File Explorer, then **Properties → Tools → Check**. Or, in a Command Prompt run as administrator, `chkdsk X: /f` with the card's drive letter.
- **macOS:** open **Disk Utility**, select the card and click **First Aid**.
- **Linux:** with the card unmounted, replace `/dev/sdX1` with the card partition and run `sudo fsck.exfat -y /dev/sdX1` for an exFAT card or `sudo fsck.fat -a /dev/sdX1` for FAT32. `lsblk -f` shows the card's name and which of the two it is.
