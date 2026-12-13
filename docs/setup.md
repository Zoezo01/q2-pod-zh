# Q2 setup guide

For a brand new Q2. You need the Q2, its microSD card, a USB-C cable and a computer with internet. The [user guide](https://github.com/DiamondBond/q2-pod/releases/download/guide/Q2-Pod-User-Guide.pdf) has the full walkthrough, with what you should see at each step.

## 1. Install Q2 Pod

1. Download the latest `update.tar` here: https://github.com/DiamondBond/q2-pod/releases/latest.
2. Copy `update.tar` onto the card (the main folder, not inside a folder). Eject the card and unplug the Q2.
3. Put the card in the Q2 and turn it on.
4. On the Q2: **System settings → System Update → TF card update**. Leave the card in until the Q2 restarts. Do not unplug it while it updates.

After the restart the Q2 opens on Q2 Pod's Home, and Setup opens over it once: **Get Started**, then Wi-Fi (select it to join a network, then push Return; passed over when the Q2 is connected), a language (**More Languages…** downloads them over Wi-Fi, or leads to Wi-Fi first), then Playback, System and Power, each with **Continue**, a theme to pick, and Tips, which Centre closes ([Setup](internals.md#setup)). To see the tips again, select **System settings → About → Tips**; Return closes them. Then follow **Start here: play your first song** in the [user guide](https://github.com/DiamondBond/q2-pod/releases/download/guide/Q2-Pod-User-Guide.pdf): plug in headphones, copy your music, then choose **Library → Update Library**.

## 2. Optional: Spotify

Spotify needs Spotify Premium and a card app, not included in Q2 Pod.

1. With the Q2 on Wi-Fi, open **Library → App Store** and install **Spotify**.
2. Open **Streaming → Spotify**, then pick **Q2** in the Spotify app on a phone on the same Wi-Fi.

## 3. Optional: Rockbox

Rockbox is a separate player and is not needed for Q2 Pod. Skip this step unless you want it.

1. Download `rockbox.zip` here: https://github.com/DiamondBond/q2-rockbox/releases
2. Unzip it onto the card (the main folder). It adds a `.rockbox` folder.
3. Turn the Q2 on and select **Rockbox** in **Library → Apps**. To start it at power-on, set **System settings → Power → Boot to: Rockbox**.
4. Optional themes: download the zip here: https://github.com/DiamondBond/q2-rockbox-themes/releases, unzip it onto the card (it fills in the `.rockbox` folder), then on the Q2: **Settings → Theme Settings → Browse Theme Files**. Pick one and load it.

Or, with Q2 Pod on Wi-Fi: **Library → App Store → Rockbox** installs it, then **Rockbox Themes** installs the themes. The same page updates and removes them.

## 4. Optional: a card app that isn't in the App Store

**Library → App Store** also installs and updates apps you list yourself. On a computer, make a text file named `custom-sources.list` in the card's `.q2` folder, with one app a line: its GitHub repository and the name to show, such as `someone/q2-myapp My App`. Apps go on the **Apps** tab; lines under a `[Games]` line go on **Games**. They show after the App Store's own apps, the next time the page checks for updates. The repository's name less `q2-` names the app's folder, `.myapp`: it must be up to 15 lower-case letters, digits or `-`, and not the same as an app the App Store already lists, or the line is skipped. The app's latest GitHub release must have a zip with that folder and the app in it, `.myapp/q2-myapp`. To take an app off the page, delete its line; while it is installed it stays, to be removed there.

## How to use it

- **Want Q2 Pod instead of Rockbox?** With **Boot to: Rockbox** set, hold Play/Pause while turning the Q2 on. It only lasts that time; the next start is Rockbox. To always start Q2 Pod, set **System settings → Power → Boot to: Q2 Pod**.
- **To copy music over USB:** turn on with Play/Pause held, plug in, drag your files over.
- **No card in it?** It starts Q2 Pod.
- **Bluetooth headphones with Rockbox:** shut Rockbox down (it goes to Q2 Pod), turn on Bluetooth and connect your headphones, and pick **Rockbox** in **Library → Apps**. Rockbox starts and plays through the headphones. When it shuts down, you are back in Q2 Pod.

## If something goes wrong

- **Rockbox is stuck:** hold Play/Pause while turning the Q2 on. It goes to Q2 Pod.
- **Rockbox does not start:** the card must be exFAT or FAT32, and the `.rockbox` folder must be in the card's main folder.
- **Want the normal Shanling player back:** flash Shanling's stock V1.39 file the same way as step 1.
- **The Q2 froze, restarted by itself or lost power with the card in:** the card is left marked as not cleanly ejected, and a computer may offer to scan and fix it. Your music is normally fine. Q2 Pod has no card check of its own; to clear the mark, and repair anything a half-finished write left behind, shut the Q2 down, put the card in a computer's card reader and check it there:
  - **Windows:** right-click the card in File Explorer, then **Properties → Tools → Check**. Or, in a Command Prompt run as administrator, `chkdsk X: /f` with the card's drive letter.
  - **macOS:** open **Disk Utility**, select the card and click **First Aid**.
  - **Linux:** with the card unmounted, `sudo fsck.exfat -y /dev/sdX1` for an exFAT card or `sudo fsck.fat -a /dev/sdX1` for FAT32. `lsblk -f` shows the card's name and which of the two it is.
- **Anything else:** see **Problems with the Q2 and your library**, **Problems with Cover Flow, sound and streaming** and **Help** in Chapter 11 of the [user guide](https://github.com/DiamondBond/q2-pod/releases/download/guide/Q2-Pod-User-Guide.pdf).
