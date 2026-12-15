# Troubleshooting

[Power and updates](#power-and-updates) · [Music and artwork](#music-and-artwork) · [Sound and streaming](#sound-and-streaming) · [Apps](#apps) · [Get help](#get-help)

## Power and updates

**The Q2 is frozen or won't start.** Connect it to the charger. Hold Centre for 15 seconds, past the shutdown prompt. In Rockbox, hold Play/Pause instead. If it still won't start, follow [Shanling recovery](../README.md#restoring-stock-firmware).

**The update won't install.** On your computer, open the card. You should see `update.tar` alongside the folders. Leave it packed. Eject the card, unplug the cable and select **System settings → System Update → TF card update**. Leave the card in until the player restarts. Check **System settings → About → CFW. Version**.

**My computer wants to repair the card.** A power loss or freeze can leave a write unfinished. See [how to check the card on Windows, macOS or Linux](setup.md#check-the-card).

## Music and artwork

**My music is on the card but missing from Songs.** Look in **Folder** first. If the files are there, run **Library → Update Library → Scan music now**. A large card can show **No.0** while the player reads the folders. If the scan finishes and a whole folder is missing, check it and its parent folders for [`database.ignore`](library.md). If changed tags still don't appear, try **Update Library → Full scan**.

**One album appears twice.** Check that the tracks have the same Album and Album Artist tags. [Correct the tags](https://diamondbond.github.io/q2-pod/guide/#tagging), then scan again.

**Cover Flow shows a grey disc.** Embed the cover in the tracks or put a cover image named `cover.jpg` or `folder.jpg` in the album's own folder. Run **Refresh Cover Flow**. For repeated scans or restarts, see [Cover Flow problems](https://diamondbond.github.io/q2-pod/guide/#trouble-sound).

## Sound and streaming

**The song advances but I hear nothing.** Check the volume and reconnect the intended output. Pause and resume playback. If this started after streaming, select **Streaming → Configuration → Stop Streaming Services** and try a local track.

**Bluetooth audio breaks up.** For LDAC, try **Quality → LDAC Connection (auto)**. See [Bluetooth headphones](https://diamondbond.github.io/q2-pod/guide/#bt) for pairing and output settings.

**Spotify can't find the player.** Put the phone and Q2 on the same Wi-Fi network. Open **Streaming → Spotify** on the Q2, then look for **Q2** in the phone's device list. Check [pairing and account requirements](setup.md#2-optional-spotify).

## Apps

**The Q2 always starts in Rockbox.** Hold Play/Pause while turning it on. In Q2 Pod, set **System settings → Power → Boot to → Q2 Pod** to keep that choice.

**An installed app won't open.** Eject the card on your computer and unplug USB storage. With the card available to the Q2 again, try the app. If it still won't start, use the app's **Stop** row and reopen it. Removing a card app can erase its settings and login.

## Get help

Check the [full troubleshooting chapter](https://diamondbond.github.io/q2-pod/guide/#c11) or [ask on Discord](https://discord.gg/MY3FTNuAdG). For a repeatable problem, [report a bug](../CONTRIBUTING.md#reporting-a-bug). Keep the crash logs if the player restarted. Review files for private information before sharing them. Never include passwords, keys or login caches.
