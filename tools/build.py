#!/usr/bin/env python3
"""Reproducibly patch only the audited Q2 V1.39 ZIP. Requires LLVM, squashfs-tools and ImageMagick.

--logo swaps the boot splash JPEG (320x375); it defaults to assets/boot-logo.jpg.
"""
import argparse, concurrent.futures, copy, gc, hashlib, io, json, os, pathlib, re, shlex, shutil, struct, subprocess, tarfile, unicodedata, zipfile
from mmap import mmap
from typing import TypeVar
import keyboards
ROOT = pathlib.Path(__file__).resolve().parents[1]
ZIP_SHA = 'e70d0d16e2bfc843f563287d3554c0f746eba31f4a74751b1353b80447ff656d'
# 中文版：也直接吃山灵官方 V1.39 的 update.tar（ZIP 里的那一份，同一底座），用 tar 自身的 SHA-256 钉住。
TAR_SHA = '3541221e15763e872dc2a39548a134b58c30c6861d6d152b71db0dc05d06ee66'
DEMO_SHA = '64f6ffbeb8690bda210f32c8d16204fe16bb80fe0b7c10c3926703ac7352b04a'
VERSION = '2.1.7'  # major.minor.patch, single digits, shown as is (About and release tag)
BETA = 0  # a pre-release's beta number (1-9), 0 for the release itself
REPO = 'Zoezo01/q2-pod-zh'  # 中文版：自己的发布仓（网络更新读它的 releases/latest，语言包也发在这里）
# The updater's identity (firmware_v20.info and demo's version literal) must be 5 characters and
# differ from the installed one, so it packs the digits and the beta number: 1.8.0 beta 2 is V1802,
# 1.8.0 itself V1800, so each installs over the betas before it. Releases up to 1.8.0 BETA ended in I
# (1.0.1 was V101I). About shows the stock firmware version and a CFW. Version row with VERSION and
# the edition instead (ringnav_about).
# 中文版（外挂语言包线）：同一条上游版本线内每重新出一包，LETTER 顺次 +1（A→B→C…），刷机标记
# TAG = V<三位版本><LETTER>，与上游 2.0.5 的 V2050 不同，两边才能互刷。发布 tag / Q2POD_TAG 用
# RELEASE_TAG：A 是裸 VERSION，之后追加点位（B→2.0.5.2、C→2.0.5.3…），网络更新按 strcmp 比大小。
LETTER = 'D'  # 2.1.7 线第四个包：应用商店对语言包只在仓库版本更新时提示（本地已装未发布的 v5 不再被提示装回 v4）
TAG = 'V' + VERSION.replace('.', '') + LETTER
RELEASE_TAG = VERSION if LETTER == 'A' else f'{VERSION}.{ord(LETTER) - 64}'

def version_ok(version, beta):
    """VERSION is three single digits and BETA one, as TAG packs them; 17.6 or 1.76 would give a 5-character tag too."""
    return bool(re.fullmatch(r'[0-9]\.[0-9]\.[0-9]', version)) and beta in range(10)

def dev_tag(number):
    """--dev build number's tag: V, three base-36 digits and i (V00Ai), so no two test builds share a
    tag, and none equals a release's, and the updater takes each."""
    digits, n = '', (number - 1) % (36**3 - 1) + 1  # 1..ZZZ, then round again
    for _ in range(3): n, d = divmod(n, 36); digits = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'[d] + digits
    return 'V' + digits + 'i'
BASE = 0xb00000
SCRATCH = 0xc30000  # 1,216 KiB of payload text below it, as in patch/link.ld
SCRATCH_MAX = 0x40000  # the most its state may fill, 256 KB: the segment is demo's last, the heap after it
ROOTFS_FREE_MIN = 1 << 19  # bytes of stock's rootfs size a build must leave unused, 512 KiB (docs/building.md, Free space)
RING_STEP = 48
HOOKS = {
    'main': (0x4761f0, 'guarded_main', 'main'),  # the payload's stack guard gets its value (stack_guard.c)
    # USB charging is inhibited before insertion and guarded through enumeration/disconnect.
    'switch_charge_enable': (0x501e2c, 'ringnav_usb_charge', None),
    'config_init': (0x5077b0, 'ringnav_usb_config', 'usb_config'),
    'usb_detect': (0x502c20, 'ringnav_usb_detect', 'usb_detect'),
    'check_usb_status': (0x4f3da8, 'ringnav_usb_status', 'usb_status'),
    'createPlayListItem': (0x51ba8c, 'ringnav_playlist_create', None),
    'playlist_delete_click': (0x4b6438, 'ringnav_playlist_delete', None),
    'localmusic_playlistsmore_page_init': (0x4b6784, 'ringnav_playlistsmore', 'playlistsmore'),
    # Every playlist file opened, through the GOT: a path its stack copies have no room for fails (playlists.c)
    'toolsParseM3u8Format': (0x5d9ba4, 'ringnav_m3u_parse', 'm3u_parse'),
    # Every folder listed, through the GOT and the next-folder walk's bal: a folder too long is refused, a subfolder
    # stock gave no path taken out (playback.c)
    'toolsLoadDirectory': (0x5d8734, 'ringnav_load_directory', 'load_directory'),
    'on_wm_keydown_before_fun': (0x4f2b4c, 'ringnav_keydown', 'keydown'),
    'on_wm_keyup_before_fun': (0x4f2cf0, 'ringnav', 'keyup'),
    'on_wm_tsdown_before_fun': (0x4f306c, 'ringnav_touch', 'touch'),
    'widget_on_paint_border': (0x670bc0, 'ringnav_paint', 'paint'),
    'widget_dispatch': (0x67560c, 'ringnav_dispatch', 'dispatch'),
    'on_wm_keylong_fun': (0x4f2e74, 'ringnav_keylong', 'keylong'),
    'playset_equalizer_page_init': (0x4b9e04, 'peq_page_init', None),
    'set_equalizer_value': (0x5073e4, 'peq_stock_eq', 'eq'),
    'select_timezone': (0x507564, 'ringnav_timezone', 'timezone'),
    'timezone_row': (0x4c1c1c, 'ringnav_timezone_row', 'timezone_row'),  # autotime_page's row i (0: the switch)
    'home_page_init': (0x53866c, 'coverflow_home', 'home'),
    'localmusic_page_init': (0x538e54, 'ringnav_localmusic', 'localmusic'),
    # Library lists: an Unknown row with no songs is dropped
    'load_localclass_list': (0x51702c, 'ringnav_localclass', 'localclass'),
    # The page sliding out must not refresh its rows from the next page's showlist.
    'localmusic_album_on_timer': (0x4a4570, 'ringnav_album_timer', 'album_timer'),
    'localmusic_album_on_load_data': (0x4a57c8, 'ringnav_album_bind', 'album_bind'),
    'localmusic_artistinfo_on_timer': (0x4b073c, 'ringnav_artist_timer', 'artist_timer'),
    'localmusic_artistinfo_grid': (0x4ae53c, 'ringnav_artist_grid', 'artist_grid'),
    'localmusic_localclass_on_timer': (0x4b3030, 'ringnav_class_timer', 'class_timer'),
    'localmusic_localclass_row_bind': (0x4b3828, 'ringnav_class_row', 'class_row'),
    'localmusic_localclass_page_on_foreground': (0x4b30b4, 'ringnav_class_front', 'class_front'),
    'toolsQueryDbTableAndSort': (0x5deef4, 'ringnav_sorted_query', 'sorted_query'),
    'library_name_cmp_pinyin': (0x5d0808, 'ringnav_name_cmp_pinyin', 'name_cmp_pinyin'),
    'library_name_cmp': (0x5d1120, 'ringnav_name_cmp', 'name_cmp'),
    'toolsQueryDbTable': (0x5decc4, 'ringnav_library_query', 'dbquery'),
    'toolsReplceQuote': (0x5ddf08, 'ringnav_db_quote', None),
    # An artist's albums tab (getAlbumByAlbumArtist): the same album-artist rewrite
    'toolsQueryContentDbTable': (0x5df2bc, 'ringnav_content_query', 'content_query'),
    'keylock_rows': (0x4c9ed8, 'ringnav_keylock_rows', None),
    'quick_lock': (0x4a18a0, 'ringnav_quick_lock', None),
    'dialog_statusbar_dialog_init': (0x4a24b8, 'ringnav_quick_settings', 'quicksettings'),
    # An Albums row: the album it opens keeps only that album's songs
    'load_album_detaillist': (0x51765c, 'ringnav_album_detail', 'detail'),
    # An artist's tabs: its albums' art keys (library_pages.c ringnav_artist_list)
    'load_localartist_list': (0x517b0c, 'ringnav_artist_list', 'artist'),
    # The three songtable writers; Coverflow keeps its album list until one runs.
    'scanAllMusicFile': (0x50ada8, 'coverflow_scan_all', 'scan_all'),
    'scanSpecFolder': (0x50af84, 'coverflow_scan_folder', 'scan_folder'),
    'deleteMusicFromMusicDb': (0x50f244, 'coverflow_delete_song', 'delete_song'),
    # A song's added date: the card's creation stamp, not the access time (coverflow.c)
    'toolsGetFileCreateTime': (0x5d4904, 'ringnav_file_created', 'file_created'),
    'player_play_pause': (0x523ed0, 'ringnav_play_pause', 'pause'),
    # A user's seek stamps a press for hciplayer's wait for the DAC (docs/internals.md#wired-start)
    'player_seek_time': (0x522cf4, 'ringnav_seek_time', 'seek_time'),
    'player_seek_start': (0x522b50, 'ringnav_seek_start', 'seek_start'),
    'mclSetBtVol': (0x5c2f10, 'ringnav_btvol', 'btvol'),
    'mclSetOutputWay': (0x5c1044, 'ringnav_output', 'output'),
    'write_int_config': (0x50207c, 'ringnav_write_config', 'write_config'),
    'main_loop_sleep_default': (0x660420, 'ringnav_sleep', 'sleep'),
    # The screen's flush (patch/rotate.c): each changed rectangle turned into the framebuffer a word a pixel
    'rotate_bgra8888_image': (0x6e5150, 'ringnav_rotate', 'rotate'),
    # Text and pictures (patch/raster.c): glyph lookup and ink, and pictures that need blending
    'glyph_cache_lookup': (0x6b6ac4, 'ringnav_glyph_lookup', None),
    'lcd_mem_draw_glyph': (0x6a9ef4, 'ringnav_draw_glyph', 'draw_glyph'),
    'blend_image_bgra8888_rgba8888': (0x6ccd74, 'ringnav_blend', 'blend_rgba'),
    'blend_image_bgra8888_bgra8888': (0x6c9994, 'ringnav_blend', 'blend_bgra'),
    'systemset_about_page_init': (0x4c1500, 'ringnav_about', 'about'),
    # Network Update (patch/netupdate.c): the latest GitHub release to the card's update.tar
    'systemset_fwupdate_page_init': (0x4c89d0, 'ringnav_fwupdate', 'fwupdate'),
    # Podcasts and Audiobooks: folder_page opened at their folder, and Back there leaving it
    'folder_page_init': (0x5379d0, 'ringnav_folder', 'folder'),
    'folder_back': (0x516228, 'ringnav_folder_back', 'folder_back'),
    # Folder's roots: OTG only with a drive plugged in (g_otg_status)
    'folder_load_top': (0x515aa8, 'ringnav_folder_top', 'folder_top'),
    # Folder view's row click: a folder entered pushes its list in (library_pages.c)
    'folder_click': (0x535f14, 'ringnav_folder_click', 'folder_click'),
    # Every input event, before the window manager: the wheel, chord and wake gates, a card game's input (input_gates.c)
    'window_manager_dispatch_input_event': (0x6849fc, 'ringnav_input', 'input'),
    # SyncLink's (Eddict Player's) play/pause, previous and next pass the Buttons lock (#113)
    'main_loop_post_key_event': (0x6a2b5c, 'ringnav_post_key', 'post_key'),
    # Key Tone: no click while music plays, and none on the buzzer while headphones or Bluetooth listen
    'buzzeer_switch': (0x501df8, 'ringnav_buzzer', 'buzzer'),
    # Artists (PLAYSET ARTISTTYPE) without a saved choice is Album Artist
    'read_artistype_value': (0x502880, 'ringnav_read_artistype', None),
    # Tag reads: a FLAC's "ALBUM ARTIST" when stock's libtag finds no ALBUMARTIST
    'toolsGetMusicInfo': (0x5dcb48, 'ringnav_music_info', 'music_info'),
    'toolsFixId3ErrorCode': (0x5dc900, 'ringnav_tag_text', 'tag_text'),
    # Lyrics', CUE sheets' and DLNA's times (lyrics.c)
    'toolsTimeConvert': (0x5d2d54, 'ringnav_time', None),
    'tools_fix_kana_combining_marks': (0x5cbdcc, 'ringnav_kana', None),
    # Embedded art: none from stock's TagLib for an .ogg whose comment header is over OGG_TAGS_MAX (coverflow_art.c)
    'toolsGetAlbumCover': (0x5db04c, 'ringnav_album_cover', 'album_cover'),
    # ... and none from the PNG or JPEG thumbnailer it calls, for a picture demo would hold whole (coverflow_art.c)
    'png_thumb': (0x5cf170, 'ringnav_png_thumb', 'png_thumb'),
    'jpeg_thumb': (0x5cdc58, 'ringnav_jpeg_thumb', 'jpeg_thumb'),
    # Folder images and online covers: each picture's size, read before any decoder has it, none for one demo would
    # hold whole (coverflow_art.c ringnav_picture_info)
    'toolsGetTidalPictureInfo': (0x5db260, 'ringnav_picture_info', 'picture_info'),
    # ... and its twin, toolsThumbSpecCover's, the lock screen's and others' (coverflow_art.c ringnav_picture_probe)
    'toolsGetPictureInfo': (0x5cf430, 'ringnav_picture_probe', 'picture_probe'),
    # The picture beside a song (coverflow_art.c): a file name too long for its stack is cut
    'toolsGetExternCover': (0x5db5f0, 'ringnav_extern_cover', 'extern_cover'),
    # Every JSON reply (onlinematch.c): one cJSON would read or write past its end is none
    'cJSON_Parse': (0x51a478, 'ringnav_json_parse', None),
    # AirPlay's cover, through the GOT alone (0x5bd754): a name only as the receiver writes its covers (coverflow_art.c)
    'airplaySetArtcoverInfo': (0x5bd26c, 'ringnav_airplay_art', 'airplay_art'),
    # The output its receiver, which isn't root, is told to open: a USB DAC's nodes are its group's first (app_user.c)
    'airplaySendOutput': (0x5bdcd8, 'ringnav_airplay_output', 'airplay_output'),
    # Power gains Charge limit; Playback gains Artists (Album Artist)
    'systemset_sysset_page_init': (0x4d4240, 'ringnav_systemset', 'systemset'),
    'systemset_reset_page_init': (0x4cf1b0, 'ringnav_reset', 'reset'),
    # Languages (language.c): every stock text a key asks for, the card's translation first; the Language page's rows
    'locale_info_tr': (0x6601a4, 'ringnav_locale_tr', 'locale_tr'),
    'systemset_language_page_init': (0x4caeec, 'ringnav_language', 'language'),
    'systemset_display_page_init': (0x4c7268, 'ringnav_display', 'display'),
    # Network: card apps whose q2app says row=network (a VPN) after stock's rows (addon.c)
    'systemset_netservice_page_init': (0x4cd60c, 'ringnav_netservice', 'netservice'),
    # Network Services: on link loss, join the DLNA receiver off the UI thread (netservice.c).
    'dmr_mainscheduling': (0x514bb4, 'ringnav_dmr_poll', 'dmr_poll'),
    # Lock screen (patch/lockscreen.c): the built-in wallpapers in the picture list, the Lock screen
    # page's Clock row and the built-ins' thumbnails, and the lock window's wallpaper and Large clock
    'get_screensaver_image': (0x509144, 'lockscreen_images', 'saverlist'),
    'screensaver_rows': (0x4d05a0, 'lockscreen_rows', 'saverrows'),
    'saverscreen_page_init': (0x542f58, 'lockscreen_init', 'saver'),
    # The lock window's cover (unnamed, from its 20 ms timer): repainted once it changes
    'saver_cover': (0x542c2c, 'lockscreen_cover', 'savercover'),
    'save_memoryplay_info': (0x524b18, 'ringnav_savequeue', 'savequeue'),
    # A reboot saves the queue first, as power-off does (playback.c ringnav_reboot): Restart and
    # the firmware update's dialog, which stops the player before it flashes and reboots
    'device_reboot': (0x505a04, 'ringnav_reboot', 'reboot'),
    'dialog_checkfw_dialog_init': (0x4999ac, 'ringnav_checkfw', 'checkfw'),
    'mclLoadPlayList': (0x5c0ac8, 'ringnav_load', 'load'),
    'mclNextSong': (0x5c4170, 'ringnav_next', 'next'),
    # Lyrics: a local track without a .lrc takes its LYRICS tag (lyrics.c ringnav_lyric)
    'mclLoadExLyric': (0x5c0e84, 'ringnav_lyric', 'lyric'),
    # its .lrc's UTF-8 test, which read 6 bytes and no 4-byte character (lyrics.c ringnav_lrc_utf8)
    'mclIsUtf8WithoutBOM': (0x5bf74c, 'ringnav_lrc_utf8', None),
    # Now Playing's lyrics match (patch/onlinematch.c): LRCLIB alone, in place of stock's Kugou search
    'kugou_obtainlyric': (0x51eea4, 'ringnav_lyric_search', None),
    # its ⋯ page: Download Album Lyrics under stock's Download Cover & Lyrics (onlinematch.c)
    'playermore_page_init': (0x53da80, 'ringnav_playermore', 'playermore'),
    # Update Library's page: Full scan (library_scan.c)
    'updatemusic_page_init': (0x546014, 'ringnav_updatemusic', 'updatemusic'),
    # Classic's Search: its tabs' words, after stock's init writes them (classic_pages.c)
    'dialog_search_dialog_init': (0x4a00ec, 'ringnav_search_init', 'search_init'),
    # Search (stock_map.tsv's names): what a tab's query was asked and left; the dialog coming back on top, which
    # leaves the tab's rows alone while a new query would list the same records (library_lists.c search_kept);
    # and stock's confirm, whose own build is then the only one
    'search_load_results': (0x49caa4, 'ringnav_search_query', 'search_query'),
    'search_dialog_on_foreground': (0x49faa4, 'ringnav_search_foreground', 'search_foreground'),
    'search_run_query': (0x49fde8, 'ringnav_search_confirm', 'search_confirm'),
    # Sleep Timer's presets and its Custom fields (sleep_row.c)
    'systemset_sleepshutdown_page_init': (0x4d18c4, 'ringnav_sleeptimer', 'sleeptimer'),
    # Classic's Set Date and Set Time: the title and the selectors' changes, after stock's init (clock.c)
    'systemset_manualtime_page_init': (0x4cc93c, 'ringnav_manualtime', 'manualtime'),
    # Date & Time: a 24-Hour row after stock's two, on stock's TIME24H (clock.c)
    'systemset_datetime_page_init': (0x4c67d4, 'ringnav_datetime', 'datetime'),
    # any Tidal track asked for, from a queue or Now Playing, wakes its stream thread (tidal.c)
    'get_tidal_trackurl': (0x4840a8, 'ringnav_tidal_track', 'tidaltrack'),
    # its cover match: MusicBrainz/Cover Art Archive and iTunes candidates, then stock's Kugou search
    'kugou_obtaincover': (0x51fa24, 'ringnav_cover_search', 'kugoucover'),
    'mclPrevSong': (0x5c404c, 'ringnav_prev', 'prev'),
    'mclSetPlayMode': (0x5c1480, 'ringnav_mode', 'mode'),
    'mclSetPlaySpeed': (0x5c1510, 'ringnav_speed', 'speed'),
    'mcl_open_preload': (0x5beaf8, 'ringnav_open_preload', 'open_preload'),
    # Manual Next/Prev: at the queue ends stock wraps or loads the next folder without mclNextSong
    'player_change_music': (0x5237e4, 'ringnav_change', 'change'),
    'mcl_preload': (0x5bedcc, 'ringnav_preload', 'preload'),
    'memeory_startplayer': (0x524cb4, 'ringnav_memory', 'memory'),
    'systemset_powermanager_page_init': (0x4cdfd4, 'ringnav_powermanager', 'power'),
    # Standby limit: the suspend to RAM between the RTC wake alarm's set and clear
    'toolsIntoStandby': (0x5d50c0, 'ringnav_standby', 'standby'),
    # Standby's card driver reload: no removed and inserted toasts on the wake
    'check_cardmount_status': (0x4f41c4, 'ringnav_cardmount', 'cardmount'),
    # The card's volume for USB storage and the mount at its end: its largest partition (system.c)
    'get_mountdev': (0x506fe8, 'ringnav_mountdev', 'mountdev'),
    # The Standby page's row click, which has no symbol: turning Auto-standby or Auto-shutdown on asks first (system.c)
    'standby_row': (0x4d24e8, 'ringnav_standby_row', 'standby_row'),
    # Auto-shutdown's seconds by its mode: stock's four times, then six more (system.c, SHUTDOWN_TIMES)
    'setsavepower_time': (0x5024bc, 'ringnav_shutdown_time', None),
    # Every settings save: one at a time, on a copy that replaces the file by rename (system.c)
    'toolsWriteConfig': (0x5d4234, 'ringnav_config_write', 'config_write'),
    'playset_playset_page_init': (0x4bd640, 'ringnav_audioset', 'audioset'),
    # Bluetooth's list, rebuilt on every search and link change, gains Resume on connect
    'btmenu_rows': (0x4c4068, 'ringnav_btrows', 'btrows'),
    # Streaming's card app rows (home.c), and local music letting a source app or station go first
    'stream_page_init': (0x544bcc, 'ringnav_stream', 'stream'),
    'mclStartPlayer': (0x5c3c4c, 'ringnav_start_player', 'start_player'),
    # View Queue's row and Up Next's (playback.c): a picked queue index, kept in advanced play's order
    'player_start_queue': (0x5248b0, 'ringnav_start_queue', 'start_queue'),
    # A list pick of the playing file only asks (playback.c)
    'player_start': (0x52460c, 'ringnav_player_start', 'player_start'),
    # Card apps (patch/addon.c): USB mode's page, before it unmounts the card, ends them first
    'usbmode_page_init': (0x546968, 'ringnav_usbmode', 'usbmode'),
    # Tidal cache (patch/tidal.c): the stream URL thread's player start, with its song id in $s2
    'mcl_tidalStartPlayer': (0x5c347c, 'tidal_start', 'tidal'),
    # Tidal's playlist, album and favourite-tracks threads: every page, not stock's first 50 (tidal.c)
    'tidalPlaylistDetailThd': (0x48c2f8, 'ringnav_tidal_playlist', 'tidalplaylist'),
    'tidalAlbumDetailThd': (0x48c4bc, 'ringnav_tidal_album', 'tidalalbum'),
    'tidalColTracksThd': (0x4891f4, 'ringnav_tidal_favs', 'tidalfavs'),
    # and what empties their list, so that no thread left over adds to the next one (tidal.c)
    'init_infodata': (0x4e2f78, 'ringnav_tidal_open', 'tidal_open'),
    'tidal_collection_clear': (0x4df3a8, 'ringnav_tidal_collection', 'tidal_collection'),
    # Ratings (ratings.c rate_bind): Now Playing's heart, held, opens the picker
    'playing_page_init': (0x541e54, 'ringnav_playing', 'playing'),
    # Now Playing back in front after a window closed over it: a paused seek's target on the bar again, after stock's
    # refresh (now_playing.c ringnav_np_front)
    'playing_page_resume_timer': (0x541510, 'ringnav_np_front', 'np_front'),
    # The Wi-Fi signal (system.c ringnav_wifi_signal): the driver's rx_signal instead of an ioctl
    # that takes the radio out of power save; the status bar and the network monitor (a bal) poll it
    'networkGetWifiSignal': (0x5c6118, 'ringnav_wifi_signal', None),
    'playlist_rebuild': (0x4b55b4, 'ringnav_playlist', 'playlist'),
    'widget_on_paint_background': (0x673c9c, 'ringnav_paint_bg', 'paint_bg'),
    'bigcover_page_init': (0x531608, 'ringnav_bigcover', 'bigcover'),
    # Every window's asset (window_open's): Centred Now Playing's page (navigation.c ringnav_ui_load)
    'ui_loader_load_widget_with_parent': (0x66b2b4, 'ringnav_ui_load', 'ui_load'),
    # Status bar's 1 s tick: the payload's play state, before any paint (status_bar.c bar_sync)
    'systembar_showface': (0x5452d0, 'ringnav_showface', 'showface'),
    'style_get_color': (0x66148c, 'ringnav_style_color', 'color'),
    'image_manager_add': (0x65baf4, 'ringnav_image_add', 'image'),
    # Song rows: no format badge (library_pages.c ringnav_badge)
    'list_get_img_pic': (0x5100ac, 'ringnav_badge', None),
    # Every scrolling label's start: its delay and pace (marquee.c ringnav_hscroll_start)
    'hscroll_label_start': (0x5ff45c, 'ringnav_hscroll_start', 'hscroll_start'),
    # Drop a row's scrolling labels from the list's focus handlers before the row loses its parent.
    'widget_vtable_on_detach_parent': (0x67f7cc, 'ringnav_detach_parent', 'detach_parent'),
    # Smart Wi-Fi (smart_wifi.c smart_poll): the Wi-Fi page wakes the radio before it reads g_wififlag
    'systemset_wifi_page_init': (0x4d6e3c, 'ringnav_wifi_page', 'wifi_page'),
    # Smart Wi-Fi (smart_wifi.c smart_hold): stock actions that check the link once, held while the
    # radio comes back. Streaming's Tidal row (stream_page_init's row click), Network service's rows
    # (Wi-Fi transfer only) and Now Playing More's Download Cover & Lyrics (its row's case); none has
    # a symbol.
    'stream_row': (0x544a7c, 'ringnav_stream_row', 'stream_row'),
    'netservice_row': (0x4ccf64, 'ringnav_netservice_row', 'netservice_row'),
    'playermore_online': (0x53d134, 'ringnav_online_match', 'online_match'),
    # Scan Folders' row click: a tap on a folder with no folders inside ticks it (scan_folders.c)
    'specfolder_click': (0x5434b4, 'ringnav_specfolder_click', 'specfolder_click'),
    # ... and its ticks kept from folder to folder: taken as stock leaves a folder (into one, back out), put back on
    # the one it lists, dropped by Cancel and all scanned by the Scan button's click, which has no symbol
    'specfolder_enter': (0x516900, 'ringnav_specfolder_enter', 'specfolder_enter'),
    'specfolder_back': (0x516c68, 'ringnav_specfolder_back', 'specfolder_back'),
    'on_cancelchoice_onclick': (0x543124, 'ringnav_cancelchoice', 'cancelchoice'),
    'specfolder_scan': (0x544158, 'ringnav_specfolder_scan', 'specfolder_scan'),
}
# The payload's stock_<name>_trampoline, the hooks' third element, resumes each hook past its 3-word PIC
# prologue.
# Every audited stock PIC prologue resolves this GOT base.
GP = 0xa40120
# style_get_gradient has no PIC prologue. It is a leaf that null-checks the style and its
# vtable, then tail-calls get_gradient (+0x18); its first two words (beqz a0; nop) become the jump
# and the payload does the whole of it. The third word is pinned too, so the layout is the audited one.
GRADIENT_LEAF = ('style_get_gradient', 0x66145c, 'ringnav_style_gradient', (0x10800009, 0, 0x8c820000))
# glyph_cache_add's jalr time_now_ms, its $t9 loaded at the first address: the stamp ringnav_glyph_lookup's go by
GLYPH_ADDED = (0x6b69f0, 0x6b6aac)
# Stock's one-pixel blends, leaves with no $gp, for a pixel over a translucent one (raster.c): each one's first words
PIXEL_LEAVES = {'glyph_pixel_bgra8888': (0x00a01825, 0xafa30004, 0x00031e02),
                'blend_pixel_bgra8888': (0x90ae0003, 0x38c300ff, 0x90a90000)}
# window_manager_paint is a leaf too (null-checks the manager and its vtable at +0x94, then
# tail-calls paint, +0xc); the payload does the whole of it and skips it while a card game has the screen.
WM_PAINT_LEAF = ('window_manager_paint', 0x6849cc, 'ringnav_wm_paint', (0x10800009, 0, 0x8c820094))
# The UI loop's input queue has one way in, main_loop_queue_event, a leaf too (null-checks the loop, its
# queue_event slot at +0x18 and the request, then tail-calls the slot); the payload does the whole of it
# and keeps the touch thread's empty events out of the queue (playback.c ringnav_queue_event).
QUEUE_LEAF = ('main_loop_queue_event', 0x6603c8, 'ringnav_queue_event', (0x10800008, 0, 0x8c990018))
# font_get_glyph, a leaf too (null-checks the font and its get_glyph at +0x24, and the glyph, then tail-calls
# get_glyph): every glyph drawn or measured. The payload does the whole of it, a language pack's font giving
# GLYPH_FALLBACK's characters (script.c ringnav_font_glyph).
FONT_GLYPH_LEAF = ('font_get_glyph', 0x658890, 'ringnav_font_glyph', (0x10800008, 0, 0x8c990024))
# Right-to-left scripts (Hebrew to Arabic Extended-A, both blocks of presentation forms), which no face here
# has (font_quotes checks default.ttf), so a language pack's font draws them; and U+E7E0-EFFF, its shaped
# Tamil syllables (script.c tamil_cluster). Its Devanagari ones, from U+F0000, are script.c's DEVA_GLYPH.
# The zero-width, joining and direction controls FriBidi leaves in a visual string (U+FEFF its lam-alef
# filler) stay in the list for font_quotes, not the pack lookup: the build fails if stock's default.ttf maps
# any listed character, which is what proves that answering them early (ringnav_font_glyph) loses no glyph
# of stock's face.
GLYPH_FALLBACK = ((0x0590, 0x08ff), (0x200b, 0x200f), (0x2066, 0x2069), (0xe7e0, 0xefff), (0xfb1d, 0xfdff), (0xfe70, 0xfeff))
GLYPH_FALLBACK_MACRO = '#define GLYPH_FALLBACK_RANGES {' + ','.join(f'0x{u:x}' for r in GLYPH_FALLBACK for u in r) + '}'
# The station player's sound and a source app's sink (patch/video.c): a separate executable against the
# rootfs's own libraries, with display_logo's inode metadata.
HELPER, HELPER_LIKE = 'usr/bin/q2video', 'usr/bin/display_logo'
HELPER_LIBS = ['lib/libc-2.28.so', 'lib/libpthread-2.28.so', 'usr/lib/libasound.so.2.0.0']
# Dual boot (docs/boot.md#rockbox): S90play starts the takeover app whose id boot-target holds (Power's Boot to)
# when the card has it, its q2app still saying takeover=1, as the row lists them. Play/Pause held at power-on
# (patch/boot.c reads the key) or the app's exit (Rockbox's Boot stock OS) starts Q2 Pod for that session only.
# ponytail: the card's mount is awaited (up to 3 s without a card) once an app was asked for, as the card probe can't
# tell "no card" from "not yet". The app runs as a takeover does, its q2-<id> in its folder; demo starts when it exits, or
# when the card has none. demo keeps its argv[0], which checkappprocess.sh pgreps for. A takeover card app's row
# (addon.c takeover, docs/boot.md#apps-that-take-over-the-device) leaves its id in TAKEOVER_FLAG and kills demo:
# app() runs its q2-<id>, the watchdog stopped in case demo's kill was not reached, then demo once more. Any
# other end of demo ends the loop, so the watchdog reboots as stock's would. Wi-Fi is off while an app runs (WIFI_OFF).
BOOT = 'usr/bin/q2boot'
REMOTE = 'usr/bin/q2remote'
# Bluetooth track information (docs/internals.md#bluetooth-track-information): BOOT_HOOK's loop starts q2mpris beside
# each demo and ends it, its player withdrawn, before an app takes over.
MPRIS = 'usr/bin/q2mpris'
MPRIS_LIBS = ['lib/libc-2.28.so', 'lib/libpthread-2.28.so', 'usr/lib/libdbus-1.so.3.19.15']
# Wi-Fi transfer's server (docs/internals.md#safe-file-manager). thttpd runs a CGI for each request, for as
# long as the client takes, with no limit unless it is given one: past 16 at once it answers 503. Its log went to
# /tmp, which is RAM, a line for every request until the page closes: /dev/null is thttpd's own word for no log.
THTTPD_CONF = 'etc/thttpd.conf'
THTTPD_HOOK = (b'\nlogfile=/var/log/thttpd.log\n', b'\nlogfile=/dev/null\ncgilimit=16\n')
S90PLAY = 'etc/init.d/S90play'
BUSYBOX = b'bin/busybox'
TAKEOVER_FLAG = '/tmp/q2pod-takeover'
# Startup Screen. The picker saves a display-ready JPEG for both a picture and a clip's first
# frame. Both boot scripts use the same slot and skip the whole clip under Reduce Motion.
STARTUP = 'usr/bin/q2startup'
BOOT_PICK, BOOT_CLIP_S = '/mnt/data/startup-screen', 5
BOOT_CLIP_MS = BOOT_CLIP_S * 1000 + 2000  # two seconds for a cold start
BOOT_MEDIA = f'''s=
    [ -f {BOOT_PICK} ] && read s < {BOOT_PICK}
    case "$s" in
        a|b) s={BOOT_PICK}-$s
             if [ -f "$s.mp4" ] && grep -qx REDUCEMOTION=1 /mnt/data/config.ini 2>/dev/null; then s=; fi ;;
        *) s= ;;
    esac'''
# An app in demo's place has no Wi-Fi (Rockbox can't use it) and the radio costs battery, so app() below stops it.
# Nothing is saved or restored here: demo, which follows every app's exit, restarts Wi-Fi from WIFI in config.ini, which wifi_switch writes on
# every toggle. That covers a forced reset during the app too, and writing the config here would lose the user's choice.
# No rmmod 8733bs: that module also holds Bluetooth's power line, and Bluetooth must survive the hand-over.
# The rest ends as stock's networkStop does. wifi_connect.sh because demo may have just started it. No ifconfig wlan0
# 0.0.0.0: BusyBox brings a down interface up to set an address, which would wake a cold boot's radio; demo clears it.
# A takeover pauses first: a shell demo forked for one of these just before it died isn't named yet, and would
# start Wi-Fi under the app. demo is gone, so nothing new can start and a short wait is enough. Not a wait for Wi-Fi to
# finish starting: wifi_connect.sh exits before its /tmp/wpasupplicant_initsuccess without a saved network, and demo
# starts udhcpc later too. A second pass 2 s in, called off if the app has already left and demo is starting Wi-Fi
# again, catches a shell that took longer. ponytail: 300 ms and 2 s are guesses; a shell slower than 2 s still escapes.
WIFI_OFF = 'killall -9 wifi_connect.sh udhcpc wpa_supplicant 2>/dev/null; ifconfig wlan0 down 2>/dev/null'
BOOT_HOOK = (b'    /release/bin/demo &\n', f'''    (
        c=/mnt/data/q2-crash.log
        m=/mnt/data/q2-state
        [ -f $m ] && {{
            [ -f $c ] || {{
                echo "== date"; date
                echo "== demo did not end: a forced restart, or the battery ran out"
            }} > $c
            {{ echo "== last state"; ls -l $m; cat $m; }} >> $c
            # Coverflow's open never finished (coverflow.c cf_trace): the phase it reached
            [ -f /mnt/data/q2-cf-trace ] && {{ echo "== cover flow"; cat /mnt/data/q2-cf-trace; }} >> $c
            # The UI loop stalled (system.c stall_write): what its thread was doing
            [ -f /mnt/data/q2-stall ] && {{ echo "== stall"; cat /mnt/data/q2-stall; }} >> $c
            rm -f $m
        }}
        rm -f /mnt/data/q2-cf-trace /mnt/data/q2-stall
        [ -f $c ] && (
            i=0
            while [ $i -lt 60 ] && ! grep -q ' /mnt/mmc ' /proc/mounts; do usleep 500000; i=$((i+1)); done
            grep -q ' /mnt/mmc ' /proc/mounts || exit
            # the card keeps the two before it: q2-crash.log.1, then .2; they move only once the copy is
            # whole (a full card or a power cut leaves them, and the log stays on /mnt/data)
            l=/mnt/mmc/q2-crash.log
            cp $c $l.new && sync || {{ rm -f $l.new; exit; }}
            [ -f $l.1 ] && mv -f $l.1 $l.2
            [ -f $l ] && mv -f $l $l.1
            mv -f $l.new $l && sync && rm -f $c
        ) &
        portable() {{
            [ -f "$1/$2" ] && [ -f "$1/q2app" ] || return 1
            head -c 510 "$1/q2app" | grep -m1 '^relocatable=' | grep -qE "^relocatable=1$(printf '\\r')?$"
        }}
        # card folder .$1's binary $2 in demo's place, its log $2.log beside it
        app() {{
            [ ${{#1}} -le 15 ] || return
            d=/mnt/mmc/.$1
            n=/mnt/mmc/.q2/apps/$1
            case $d in
                */.coverflow|*/.downpic|*/.q2|*/.sldp|*/.tidal) return ;;
                */.rockbox) n= ;;  # fixed directory, shared with the themes
                *) if portable "$n" "$2"; then d=$n; fi ;;
            esac
            [ -f $d/$2 ] || return
            if [ "$3" = boot ]; then
                grep -qE '^takeover=0*1([^0-9]|$)' "$d/q2app" 2>/dev/null || return
                # Boot to runs before demo's first mount check. Move only this app, on a writable card.
                if [ "$n" ] && [ ! -e "$n" ] && [ ! -e /tmp/q2-$1 ] && portable "$d" "$2" &&
                   grep -q ' /mnt/mmc [^ ]* rw' /proc/mounts; then
                    mkdir -p /mnt/mmc/.q2/apps && mv "$d" "$n" && d=$n && sync  # as card_layout.c's moves
                fi
            fi
            /usr/bin/cmd_gpio set_func PE22 output0  # nothing drives the charge pin with demo gone, so the S12 inhibit would stay on
            # an app only starts here, so power-on and a takeover both lose Wi-Fi (build.py WIFI_OFF)
            {WIFI_OFF}
            l=$d/$2.log
            (: > $l) 2>/dev/null || l=/dev/null  # a card gone read-only: the shell runs nothing it can't redirect
            (cd $d && export Q2_APP_DIR=$d && exec ./$2) > $l 2>&1
            echo "exit $?" >> $l
            # demo starts Bluetooth afresh: stock closeBluetooth's daemon/ready-file cleanup and PD20 low,
            # without switchBluetooth's settings writes. Keep the radio module loaded: it also supplies Wi-Fi.
            killall -9 bluetoothd bluealsa rtk_hciattach 2>/dev/null
            rm -f /tmp/rtk_init_success /tmp/bt_startup
            /usr/bin/cmd_gpio set_func PD20 output0
        }}
        # Boot to's app: an id as valid_id passes it (addon.c), as it goes in a path; q2pod or else, Q2 Pod
        t=$(cat /mnt/data/boot-target 2>/dev/null)
        case $t in q2pod|*[!a-z0-9-]*|'') t= ;; esac
        # Read Play/Pause before the animation in case the button is released during playback.
        {BOOT_MEDIA}
        if [ "$s" ] && [ -f "$s.mp4" ]; then
            [ "$t" ] && /usr/bin/q2boot && t=
            /{STARTUP} "$s.mp4" & p=$!
            (usleep {BOOT_CLIP_MS * 1000}; kill -9 $p) 2>/dev/null & w=$!
            wait $p
            kill -9 $w 2>/dev/null
        fi
        if [ "$t" ] && ! /usr/bin/q2boot; then
            # the mount itself: stock's /tmp/mmc_add comes with the whole disk's event too, before the partition's mount
            for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
                grep -q ' /mnt/mmc ' /proc/mounts && break
                usleep 200000
            done
            # a takeover app's, as addon.c's number() reads takeover=1 and the row lists it
            app $t q2-$t boot
        fi
        mkdir -m 700 -p /tmp/q2-bt  # btmeta.c's record for q2mpris (MPRIS)
        # Every register in the kernel log when a signal ends demo or a helper (show_regs), where a fault otherwise
        # leaves its address, epc and ra alone; the crash log keeps the log's end (docs/boot.md#apps-that-take-over-the-device)
        echo 1 > /proc/sys/kernel/print-fatal-signals
        # A card app without root can leave a link in /tmp, where root opens files by fixed names: there a link is
        # followed only by its own user, or by all when it is root's, and no program can give a second name to a
        # file it may not write (docs/boot.md#apps-that-take-over-the-device)
        for v in symlinks hardlinks; do echo 1 > /proc/sys/fs/protected_$v; done
        # Card writes go out early and in small amounts, so a download doesn't hold up the playing song's reads
        # (docs/boot.md#apps-that-take-over-the-device)
        for v in dirty_background_bytes=2097152 dirty_bytes=8388608 watermark_boost_factor=0; do
            echo ${{v#*=}} > /proc/sys/vm/${{v%=*}}
        done
        # demo's stderr (docs/boot.md#apps-that-take-over-the-device): stock starts its Bluetooth and Wi-Fi helpers from demo,
        # so they inherit it and their reasons for failing land here, in RAM, instead of on the serial console;
        # emptied once a minute past 512 KB (O_APPEND keeps demo writing at its end), its tail goes in the crash
        # log. stdout stays on the console as stock's; --dev takes both (LOG_HOOK)
        (while sleep 60; do n=$(wc -c 2>/dev/null </tmp/q2-demo.err); [ "${{n:-0}}" -gt 524288 ] && : >/tmp/q2-demo.err; done) &
        while :; do
            /usr/bin/q2mpris 2>>/tmp/q2-demo.err &
            /release/bin/demo 2>>/tmp/q2-demo.err
            s=$?
            kill $! 2>/dev/null; wait $! 2>/dev/null
            rm -f /tmp/q2-bt/nowplaying
            [ -e {TAKEOVER_FLAG} ] || break
            id=$(cat {TAKEOVER_FLAG})
            rm -f {TAKEOVER_FLAG}
            killall checkappprocess.sh 2>/dev/null
            # demo is gone: what it just launched gets this long to reach a name WIFI_OFF kills (build.py)
            usleep 300000
            (usleep 2000000; {WIFI_OFF}) &
            # an id as valid_id passes it (addon.c), as it goes in a path; else demo again
            case $id in *[!a-z0-9-]*|'') ;; *) app $id q2-$id ;; esac
            kill $! 2>/dev/null
        done
        # 0 and 143 are a power-off's, but a clean end (ringnav_clean_end) removes $m first: still there, it wasn't one
        case $s in 0|143) [ -f $m ] || s= ;; esac
        if [ "$s" ]; then
            {{
                echo "== date"; date
                echo "== demo exit $s"
                # the OOM killer's own lines from all of dmesg: its task dump can push them out of the tail
                echo "== oom"; dmesg | grep -E 'invoked oom-killer|oom-kill:|Killed process|oom_reaper'
                echo "== dmesg"; dmesg | tail -n 200
                echo "== meminfo"; cat /proc/meminfo
                echo "== ps"; ps
                [ -f /tmp/q2-scan-file ] && {{ echo "== last scanned"; cat /tmp/q2-scan-file; }}
                [ -f /tmp/q2-scan.log ] && {{ echo "== scan"; tail -n 60 /tmp/q2-scan.log; }}
                [ -f /tmp/q2-art-file ] && {{ echo "== last art"; cat /tmp/q2-art-file; }}
                [ -f /tmp/q2-art.log ] && {{ echo "== art"; tail -n 60 /tmp/q2-art.log; }}
                [ -f /tmp/q2-demo.err ] && {{ echo "== stderr"; tail -n 60 /tmp/q2-demo.err; }}
                [ -f /tmp/q2-demo.log ] && {{ echo "== q2-demo.log"; tail -n 200 /tmp/q2-demo.log; }}
            # a stream's address can hold a login, and this goes to the card and into bug reports
            }} 2>&1 | sed 's#://.*#://...#' > $c.tmp; mv $c.tmp $c
            sync
        fi
    ) &
'''.encode())
# User boot logo (docs/boot.md#custom-boot-logo): demo copies the card's to /mnt/data, which
# S10mount_ubifs mounts before the splash; without it, the built-in one, or under Light Mode
# (LIGHT=1 in config.ini, also on /mnt/data) its light twin, which iPod builds of the default logo ship.
S11LOGO = 'etc/init.d/S11logo_display_shell'
LOGO, LOGO_LIGHT = 'release/assets/default/raw/images/xx/logo.jpg', 'release/assets/default/raw/images/xx/logo-light.jpg'
REMOTE_HOOK = (b'/usr/bin/dbus-daemon --config-file=/etc/dbus-1/system.conf\n',
               b'/usr/bin/dbus-daemon --config-file=/etc/dbus-1/system.conf\n/usr/bin/q2remote &\n')
# --dev only (docs/remote.md#log): demo's console output, and hciplayer's, which inherits it, in RAM, so
# emptied once a minute past 4 MB (O_APPEND keeps demo writing at its end), in place of the release's stderr
# file and its cap. In BOOT_HOOK's start path. The log is a link into an 8 MB tmpfs of its own, twice the trim, so a
# flood between trims fills that and not /tmp; a failed mkdir, mount or ln leaves no link and the file is /tmp's.
LOG_HOOK = (b'        (while sleep 60; do n=$(wc -c 2>/dev/null </tmp/q2-demo.err); [ "${n:-0}" -gt 524288 ] && : >/tmp/q2-demo.err; done) &\n'
            b'        while :; do\n            /usr/bin/q2mpris 2>>/tmp/q2-demo.err &\n            /release/bin/demo 2>>/tmp/q2-demo.err\n',
            b'        mkdir /tmp/q2-log && mount -t tmpfs -o size=8m q2-log /tmp/q2-log && ln -s /tmp/q2-log/demo.log /tmp/q2-demo.log\n'
            b'        (while sleep 60; do n=$(wc -c 2>/dev/null </tmp/q2-demo.log); [ "${n:-0}" -gt 4000000 ] && : >/tmp/q2-demo.log; done) &\n'
            b'        while :; do\n            /usr/bin/q2mpris >>/tmp/q2-demo.log 2>&1 &\n            /release/bin/demo >>/tmp/q2-demo.log 2>&1\n')
# --dev only: the stale-press notes (input_gates.c stale_note) go to /mnt/data/q2-wheel.log, which the next boot
# appends to the card's q2-wheel.log, when the card is up, up to 256 KB. In BOOT_HOOK's start path.
WHEEL_LOG_HOOK = (b'        # card folder .$1\'s binary $2 in demo\'s place, its log $2.log beside it\n',
                  b'        w=/mnt/data/q2-wheel.log\n'
                  b'        [ -f $w ] && (\n'
                  b'            i=0\n'
                  b"            while [ $i -lt 60 ] && ! grep -q ' /mnt/mmc ' /proc/mounts; do usleep 500000; i=$((i+1)); done\n"
                  b"            grep -q ' /mnt/mmc ' /proc/mounts || exit\n"
                  b'            c=/mnt/mmc/q2-wheel.log\n'
                  b'            n=$(wc -c 2>/dev/null <$c)\n'
                  b'            [ "${n:-0}" -lt 262144 ] || { rm -f $w; exit; }\n'
                  # renamed first: a flush after this makes a new file for the next boot
                  b'            mv -f $w $w.m && cat $w.m >> $c && sync && rm -f $w.m\n'
                  b'        ) &\n'
                  b'        # card folder .$1\'s binary $2 in demo\'s place, its log $2.log beside it\n')
BLUEALSA_APLAY = 'usr/bin/bluealsa-aplay'
BT_RECEIVE_BYTES = 128 * 1024  # aic_dma.c's maximum PCM buffer, zero-filled on demand
BLUEALSA = 'usr/bin/bluealsa'
# Its launcher: keep the A2DP transport open 5 s after hciplayer closes the PCM (a stop, a skip, a cold start), so
# a track change doesn't restart the stream (true-wireless buds started one ear first).
BLUEALSA2 = 'usr/bin/bluealsa2'
# Sizes in another device's answers to what it offers, SDP's lists and GATT's entries: one under 0 led
# back over the list, and one of 0 was divided by (docs/internals.md#bluetooth-service-answers).
REPLY_SIZES = ((0xb31b4, 0x7c0318a0, 0x3065ffff),  # andi $a1, $v1, 0xffff: the first two bytes of the big-endian list size
               (0xb31b8, 0x00231c02, 0x14a0fff4),  # bnez $a1, 0xb318c: sdp_extract_seqtype returns 0 if the list exceeds 65535
               (0xb31bc, 0xace30000, 0x00031c02),  # srl $v1, $v1, 16
               (0xb31c0, 0x03e00008, 0x1000000b),  # b 0xb31f0: store as for a two-byte size
               (0xb31c4, 0x27bd0020, 0x7c0318a0),  # wsbh $v1, $v1
               (0xe94b4, 0x00000000, 0x8f998f64),  # lw $t9, -0x709c($gp): read_by_type_cb, moved from 0xe9514
               (0xe9504, 0x026001f4, 0x2e620002),  # teq $s3, $zero, 0x7 -> sltiu $v0, $s3, 2
               (0xe9508, 0x00d3001b, 0x1440ffeb),  # bnez $v0, 0xe94b8: reject entries shorter than their handle before dividing
               (0xe950c, 0x00001010, 0x24a50001),  # addiu $a1, $a1, 1 in the branch delay slot
               (0xe9510, 0x1440ffe9, 0x00d3001b),  # divu $zero, $a2, $s3
               (0xe9514, 0x8f998f64, 0x00001010),  # mfhi $v0
               (0xe9518, 0x24a50001, 0x1440ffe7))  # bnez $v0, 0xe94b8
# Bluetooth → Receive Audio off (Q2POD BTRECEIVE=0) leaves out A2DP Sink, so a device that both plays and sends
# (an Amazon Echo) can only take the Q2's audio; read at each start, which openBluetooth runs at every Bluetooth on.
BT_KEEPALIVE = (b'bluealsa -c LDAC', b"grep -qx BTRECEIVE=0 /mnt/data/config.ini 2>/dev/null || sink='-p a2dp-sink'\n"
                b'bluealsa --keep-alive=5 $sink -c LDAC')
# The Bluetooth daemon, BlueZ 5.66: avdtp_new's "stream_setup = TRUE; dc_timeout = DISCONNECT_TIMEOUT", for a connection
# the other side opens. BlueZ's timeout is 1 s and stock's build has 30, so a car that leaves the stream to the Q2
# was silent for 30 s. Back to 1, here only; see docs/internals.md, Bluetooth stream setup.
BLUETOOTHD = 'usr/bin/bluetoothd'
# store_remote_sep writes a headphone's codec record as text into 256 bytes on its stack: 9 characters, then two for each byte of a
# record of up to 253. One too long is stored without its bytes, as one of none is (docs/internals.md#bluetooth-codec-records).
CODEC_RECORD = ((0x16e18, 0x8f858038, 0x92510001),  # lw $a1, -0x7fc8($gp) -> lbu $s1, 1($s2): the record's length
                (0x16e24, 0x24a5cc20, 0x26c5cc20),  # addiu $a1, $a1, -0x33e0 -> addiu $a1, $s6, -0x33e0
                (0x16e28, 0x24020002, 0x2622fffd),  # addiu $v0, $zero, 0x2 -> addiu $v0, $s1, -3
                (0x16e2c, 0x92430001, 0x2c42007b),  # lbu $v1, 0x1($s2) -> sltiu $v0, $v0, 123: 1 to 123 bytes of it
                (0x16e30, 0x10620011, 0x10400011))  # beq $v1, $v0, 0x16e78 -> beqz $v0, 0x16e78
# sw $v1, 0x45c($s0); li $v1, 30 or 1; ...; bal avdtp_connect_cb; sw $v1, 0x458($s0)
BT_GRACE = tuple(bytes.fromhex(f'5c0403ae {li} 25300002 180002ae 25202002 0c82998f d4393927 b2fe1104 580403ae')
                 for li in ('1e000324', '01000324'))
# A Bluetooth audio link that drops while it is being set up: BlueZ 5.66 went on with what had been freed (docs/internals.md#bluetooth-link-loss).
LINK_LOSS = ((0x2071c, 0x8f85820c, 0x8f99820c),  # lw $a1, -0x7df4($gp) -> lw $t9, -0x7df4($gp): connection_lost: the pending discovery first, with its setup still there
             (0x20720, 0x02003025, 0x02202825),  # move $a2, $s0 -> move $a1, $s1
             (0x20724, 0x8f999210, 0x2739036c),  # lw $t9, -0x6df0($gp) -> addiu $t9, $t9, 0x36c
             (0x20728, 0x8e040020, 0x0411ff10),  # lw $a0, 0x20($s0) -> bal 0x2036c
             (0x2072c, 0x0320f809, 0x02002025),  # jalr $t9 -> move $a0, $s0
             (0x20730, 0x24a52d10, 0x8fbc0018),  # addiu $a1, $a1, 0x2d10 -> lw $gp, 0x18($sp)
             (0x20734, 0x02202825, 0x8f85820c),  # move $a1, $s1 -> lw $a1, -0x7df4($gp): then the streams, whose release frees it
             (0x20738, 0x8fbc0018, 0x02003025),  # lw $gp, 0x18($sp) -> move $a2, $s0
             (0x2073c, 0x02002025, 0x8f999210),  # move $a0, $s0 -> lw $t9, -0x6df0($gp)
             (0x20740, 0x8f99820c, 0x8e040020),  # lw $t9, -0x7df4($gp) -> lw $a0, 0x20($s0)
             (0x20744, 0x2739036c, 0x0320f809),  # addiu $t9, $t9, 0x36c -> jalr $t9
             (0x20748, 0x0411ff08, 0x24a52d10),  # bal 0x2036c -> addiu $a1, $a1, 0x2d10
             (0x1ac74, 0x00000000, 0x8c830004),  # nop -> lw $v1, 4($a0): auto_config, the player's answer to a stream asked for: its session,
             (0x1ac90, 0x1040001f, 0x10600019),  # beqz $v0, 0x1ad10 -> beqz $v1, 0x1acf8: gone with the link
             (0x1ac98, 0x8e19001c, 0x1040001d),  # lw $t9, 0x1c($s0) -> beqz $v0, 0x1ad10
             (0x1ac9c, 0x13200006, 0x8e19001c),  # beqz $t9, 0x1acb8 -> lw $t9, 0x1c($s0)
             (0x1aca0, 0x00000000, 0x13200005),  # nop -> beqz $t9, 0x1acb8
             (0x1ad7c, 0x1000ffc6, 0x1000ffc7),  # b 0x1ac98 -> b 0x1ac9c
             (0x1ada8, 0x1000ffbb, 0x1000ffbc))  # b 0x1ac98 -> b 0x1ac9c
SCROBBLE_CA = 'etc/scrobble-ca.pem'
# Card apps without root (patch/app_user.c, docs/internals.md#card-apps): APP_UID runs them, and the card is mounted for
# it so they can still write it. q2mount mounts it for the mdev script (boot, a card put in, Standby's resume) and for USB
# storage's end; a mount that refuses the option is done as stock does it, ntfs-3g then mount, without one.
# A partition smaller than another on the card is left unmounted, with success so stock's lines don't mount it:
# stock's script mounts each partition at /mnt/mmc, so a card formatted on a Mac (GUID scheme) also had its 200 MB EFI
# partition there, and that alone showed when the volume itself didn't mount. The largest is also the one USB storage
# exports and remounts (patch/system.c ringnav_mountdev). awk's numbers are doubles: a 2 TB card's 1 KB blocks fit.
APP_UID = 1000
Q2MOUNT = 'usr/bin/q2mount'
Q2MOUNT_SH = f'''#!/bin/sh
# The card at /mnt/mmc for card apps (uid {APP_UID}: tools/build.py), else as stock mounts it; only its largest partition
p=${{1#/dev/}}
[ "$(awk -v p=$p 'BEGIN {{ d = p; sub(/p[0-9]+$/, "", d) }} $4 == p {{ s = $3 }}
    $4 ~ "^" d "p[0-9]+$" && $3 > m {{ m = $3 }} END {{ if (s != "" && s < m) print 1 }}' /proc/partitions 2>/dev/null)" ] && exit 0
o=uid={APP_UID},gid={APP_UID}
ntfs-3g -o $o "$1" /mnt/mmc 2>/dev/null || ntfs-3g "$1" /mnt/mmc 2>/dev/null ||
    mount -o $o "$1" /mnt/mmc 2>/dev/null || mount "$1" /mnt/mmc
'''.encode()
# The mdev script: q2mount first, then stock's own lines if it fails (its $? the ntfs-3g's, as before).
SD_MOUNT = 'etc/mdev/add_removesd.sh'
SD_MOUNT_HOOK = (b'\tntfs-3g /dev/$MDEV /mnt/mmc\n', b'\t/usr/bin/q2mount /dev/$MDEV || ntfs-3g /dev/$MDEV /mnt/mmc\n')
# usbmode_exit snprintfs this ntfs-3g line (the addiu at CARD_MOUNT_REF) for system(), and its own plain mount only
# when that fails: q2mount's line takes the same 20 bytes. Its tail "mnt/mmc" (0x78be04) is also the folder the TF card
# update unpacks update.tar into (the addiu at 0x4996f4), so q2mount's line keeps it and runs q2mount by name (PATH has
# /usr/bin, as for stock's ntfs-3g); q2mount reads only $1.
CARD_MOUNT_FMT, CARD_MOUNT_REF = 0x78bdf8, (0x5464dc, 0x24a5bdf8)  # addiu $a1, $a1, -0x4208
CARD_MOUNT_LINE = (b'ntfs-3g %s /mnt/mmc\0', b'q2mount %s /mnt/mmc\0')
# Stock's Wi-Fi passwords, root's alone: wpa_supplicant (v2.9, update_config=1) saves each join as a .tmp it renames,
# so the file takes its launcher's umask. wifi_connect.sh, the only one (demo runs it at each link-up), gives it 077 and
# tightens the file a Reset's template copy left.
# A supplicant whose first scan joins nothing can stay DISCONNECTED until a scan is asked. The watcher
# after it asks one scan at 15, 30 and 60 s while the state is DISCONNECTED or INACTIVE and a network with an SSID is
# saved; it ends at COMPLETED, or when the supplicant it started is no longer running (Wi-Fi off, a second start).
# Its stdio is /dev/null, so the script returns at once. ponytail: 15, 30 and 60 s are guesses at a first scan's wait.
WIFI_RESCAN = b'''	(
		p=$(pidof wpa_supplicant)
		for t in 15 15 30; do
			sleep $t
			[ -n "$p" ] && [ "$(pidof wpa_supplicant)" = "$p" ] || exit 0
			s=$(wpa_cli -i$INTERFACE status)
			echo "$s" | grep -qx 'wpa_state=COMPLETED' && exit 0
			echo "$s" | grep -Eqx 'wpa_state=(DISCONNECTED|INACTIVE)' || continue
			wpa_cli -i$INTERFACE list_networks | sed -n '2,$p' | cut -f2 | grep -q . || continue
			wpa_cli -i$INTERFACE scan > /dev/null
		done
	) </dev/null >/dev/null 2>&1 &
'''
WIFI_CONNECT = 'usr/bin/wifi_connect.sh'
# The chip's Wi-Fi side comes back first when q2wlan has it off or is switching it off now: its lock.
# WLAN_WANT goes if Wi-Fi is switched off again meanwhile (smart_wifi.c smart_config): stock's off has
# then already killed the supplicant, so none may start after it.
WLAN_WANT = '/tmp/q2-wlan.want'
WLAN_ON = f'''\t[ -e /sys/class/net/$INTERFACE ] && [ ! -e /tmp/q2-wlan.lock ] || {{
\t\t: > {WLAN_WANT}
\t\t/usr/bin/q2wlan on
\t\t[ -e {WLAN_WANT} ] || exit 0
\t}}
'''.encode()
WPA_HOOK = (b'\tifconfig $INTERFACE up\n\twpa_supplicant -Dnl80211 -i$INTERFACE -c$WPA_CONF -B\n',
            WLAN_ON + b'\tifconfig $INTERFACE up\n\tumask 077\n\tchmod 600 $WPA_CONF\n\twpa_supplicant -Dnl80211 -i$INTERFACE -c$WPA_CONF -B\n' + WIFI_RESCAN)
# Power for the radio chip's Wi-Fi side alone (docs/internals.md#wi-fi-chip-power). off: its SDIO function, then its slot,
# are unbound (MSC1, never the card's MSC2; patch_msc_remove makes that safe) and WL_DIS_N (PD01) goes low. on: the
# reverse, until wlan0 is there, with one more try. Bluetooth's line (PD20) stays as it is.
Q2WLAN = 'usr/bin/q2wlan'
Q2WLAN_SH = '''#!/bin/sh
# The Wi-Fi side of the radio chip: q2wlan off, q2wlan on (tools/build.py)
h=/sys/bus/platform/drivers/md_ingenic,sdhci
d=md_ingenic,sdhci.1
[ -d $h ] || exit 0 # Standby has the slots' driver out
i=0
until mkdir /tmp/q2-wlan.lock 2>/dev/null; do
	[ $i -lt 120 ] || break
	usleep 100000
	i=$((i+1))
done
trap 'rmdir /tmp/q2-wlan.lock 2>/dev/null' EXIT
cut() {
	for f in /sys/bus/sdio/drivers/*/mmc*:*:*; do
		[ -e $f ] && echo ${f##*/} > ${f%/*}/unbind
	done
	[ -e $h/$d ] && echo $d > $h/unbind
	/usr/bin/cmd_gpio set_func PD01 output0
}
case $1 in
off)
	[ -e $h/$d ] || exit 0
	pidof wifi_connect.sh wpa_supplicant udhcpc > /dev/null && exit 1
	read f 2>/dev/null < /sys/class/net/wlan0/flags || exit 1
	[ $(($f & 1)) = 0 ] || exit 1 # IFF_UP
	cut ;;
on)
	[ -e $h/$d ] && exit 0
	for t in 1 2; do
		/usr/bin/cmd_gpio set_func PD01 output1
		usleep 20000
		echo $d > $h/bind
		i=0
		while [ $i -lt 40 ]; do
			[ -e /sys/class/net/wlan0 ] && exit 0
			usleep 100000
			i=$((i+1))
		done
		cut
		usleep 100000
	done
	exit 1 ;;
esac
'''.encode()
# APP_UID's name, in video and audio: dbus-daemon (libdbus 1.12) takes a peer's groups from getpwuid and getgrouplist,
# not from the socket, so bluealsa.conf's group="audio" lets a card app play over Bluetooth only with these.
PASSWD, PASSWD_HOOK = 'etc/passwd', (b'/var/run/dbus:/bin/sh\n', f'/var/run/dbus:/bin/sh\napp:x:{APP_UID}:{APP_UID}:card apps:/tmp:/bin/false\n'.encode())
GROUP, GROUP_HOOK = 'etc/group', (b'\nvideo:x:28:\naudio:x:29:\n', b'\nvideo:x:28:app\naudio:x:29:app\n')
# After its options, stock's main turns both A2DP profiles on whatever -p said: sh 0x101 over a2dp_source and a2dp_sink.
# sb leaves a2dp_source on and a2dp_sink to -p, which the launcher passes unless Receive Audio is off.
BT_SINK_DEFAULT = (0x403efc, 0xa4451580, 0xa0451580)
# DROP is acknowledged before the encoder handles its signal. Flush in the control
# thread instead, so a delayed signal cannot discard the next track's first PCM.
BT_DROP = 0x40cb30
BT_DROP_HANDLER = 0x41478c
BT_DROP_PAYLOAD = 0x450000
# Return address -> PCM ffb_t offset from the caller's io state. The last caller
# is Q2's LDAC loop, which accumulates 256 samples in saved s6/s7 instead of ffb_t.
BT_PCM_CALLERS = ((0x40647c, 0x74), (0x4150bc, 0x34), (0x41744c, 0x98),
                  (0x4180f4, 0x34), (0x418c64, 0x60), (0x41a6cc, None))
# A skip left the encoder without PCM for ~400 ms and stock sent no packets, so the headset's buffer
# ran dry: tools/bt_silence.S, linked at BT_SILENCE, returns silence from Drain's timeout instead,
# for up to BT_SILENCE_SAMPLES (interleaved: 2 s at 48 kHz stereo, 1 s at 96 kHz) after real PCM.
BT_SILENCE, BT_SILENCE_SAMPLES = 0x450400, 192000
BT_SILENCE_STATE = 0x460000  # its two words
# (address, stock word, patched with: j or jal to a bt_silence.S symbol, or a word):
# poll's timeout, poll's timeout path (its delay slot takes the moved move a1,zero), the PCM read,
# and the signal jump table's PAUSE entry: demo pauses hciplayer before some skips, so PAUSE takes
# Drain's case (a 100 ms poll, then the fill) instead of polling again unbounded.
BT_SILENCE_SITES = ((0x41463c, 0x8e460030, 'j', 'timeout'), (0x414664, 0x00002825, 'j', 'fill'),
                    (0x414668, 0x0c10c2a8, None, 0x00002825), (0x414734, 0x0c10504b, 'jal', 'read'),
                    (0x42d07c, 0x0041461c, None, 0x00414780))
# tools/bt_suspend.S uses the same five-second keep-alive for a paused A2DP source as for a closed PCM.
BT_SUSPEND = 0x450600
BT_SUSPEND_SITES = ((0x40df54, 0x0c103290, 'arm'), (0x40bf78, 0x1622ffe6, 'idle'),
                    (0x40df40, 0x0c10329b, 'wake'), (0x40df00, 0x0c1032a7, 'drain'),
                    (0x40ce3c, 0x0c10c0e0, 'reuse'), (0x40cee0, 0x08103161, 'state_idle'))
# platform_init's crash watchdog forks pgrep every 2 s; 10 s is still quick to reboot a dead UI.
WATCHDOG = 'usr/bin/checkappprocess.sh'
DAC_CODEC = 'module_driver/codec_cs43131.ko'
DAC_NO_BOOST = 'module_driver/codec_cs43131_no_boost.ko'
DAC_LOADER = 'module_driver/codec_cs43131.sh'
# S10 has mounted /mnt/data. Only an explicit Off selects the quieter tables at S11.
DAC_HOOK = (b'insmod codec_cs43131.ko ',
            br'''dac=codec_cs43131.ko
boost=$(awk '/^\[/ {pod = ($0 == "[Q2POD]")} pod && /^DACBOOST=/ {print}' /mnt/data/config.ini 2>/dev/null)
[ "$boost" = DACBOOST=0 ] && dac=codec_cs43131_no_boost.ko
insmod "$dac" ''')
AIC = 'module_driver/soc_aic.ko'
MSC = 'module_driver/soc_msc.ko'
PTHRES = 'usr/lib/ts/pthres.so'
WATCHDOG_SLEEP = (b'\tsleep 2\n', b'\tsleep 10\n')
# The config a reset copies to /mnt/data: Enlarged Album Art (10 s wait) and Standby start off. So does stock's Wheel Function: Q2 Pod runs stock in Volume Mode whatever the key holds (WHEEL_MODE), and a Q2 reset here and returned to stock gets Menu Mode, the default stock's changelog names and a missing key gives (the shipped file says 1).
DEFAULT_CONFIG = 'release/assets/default/raw/config.ini'
# Auto-shutdown mode 4 is 10 minutes. Only a new config.ini gets these defaults.
DEFAULT_CONFIG_EDITS = ((b'COVERMODE=1', b'COVERMODE=0'), (b'STANDBYMODE=1', b'STANDBYMODE=0'),
                        (b'WHEELMODE=1', b'WHEELMODE=0'), (b'SAVEPOWERMODE=0', b'SAVEPOWERMODE=4'))
def default_config(config):
    for old, new in DEFAULT_CONFIG_EDITS:
        config, n = re.subn(rb'(?m)^%s$' % old, new, config)
        check(n == 1, 'Unexpected default config.ini')
    return config
# toolsSetRtcTime's command, with its padding; -u keeps the RTC in UTC. See docs/internals.md#clock.
RTC_WRITE = (b'hwclock -w\0\0', b'hwclock -wu\0')
# toolsGetRtcTime's boot read (platform_init, once select_timezone has exported TZ), with its padding: -u reads the
# RTC as the UTC RTC_WRITE keeps there, not as local time, which put the clock off by the zone's offset every boot.
RTC_READ = (b'hwclock -s\0\0', b'hwclock -su\0')
# network_checkstatus's command once Wi-Fi connects (its digit at file offset 0x389fdd): stock turns
# the radio's power save (LPS) off for the whole connection; 2 restores the driver's own default,
# PS_MODE_MAX. See docs/internals.md#battery.
WIFI_LPS = (b'rtwpriv wlan0 pm_set lps=0\0', b'rtwpriv wlan0 pm_set lps=2\0')
# Now Playing's info page: its one fill (0x53f798), a bal, becomes jal ringnav_np_info, which tidies the lines.
NP_INFO_CALL = 0x540e28
# Now Playing's 250 ms timer (0x541330): its call of the page update (0x540a28), a bal, becomes jal ringnav_np_tick,
# which skips it while the screen is off unless a flag the update consumes is set (now_playing.c).
NP_TICK = 0x541360
# Now Playing's A-B markers (0x53f5c4): its three calls of their x (0x53f4f8), each a bal, become jal ringnav_ab_x,
# which puts them on Classic's bar as ipod_times fitted it to the track.
AB_X_CALLS = (0x53f698, 0x53f714, 0x53f724)
# Songs' row bind (0x4ab378): a record with no artist gets stock's "Unknown Artist" through this getFormatString jalr,
# which becomes jal ringnav_song_unknown.
SONG_UNKNOWN_CALL = 0x4ab594
# An album's songs in stock's rows: the album page's one call of its row builder (0x4a80b4) and Go to Album's of its row
# bind (0x53be88), each a bal, become jals that add a disc's caption (discs.c).
DISC_ROWS = ((0x4a8edc, 'albuminfo_row', 'ringnav_album_row'), (0x53c7c4, 'songlist_row', 'ringnav_songlist_row'))
# table_client's load loop: its on_load_data jalr becomes jal ringnav_table_load, which calls it and
# then re-picks the row's faces for the text it bound (the load is lw t9, TABLE_LOAD_DATA(s4) at -0x14).
TABLE_LOAD_CALL = 0x5e0d5c
# Folder row names are text, not printf formats ("99% Invisible" crashes stock's formatter).
# tk_strncpy writes its terminator at n, so reserve the last byte of the 512-byte buffer.
FOLDER_NAME = ((0x5367b0, 0x24050200, 0x240601ff),  # a2 = 511
               (0x5367bc, 0x8f99a7c8, 0x8f99b034),  # tk_snprintf -> tk_strncpy
               (0x5367c4, 0x8e260008, 0x8e250008))  # a1 = record->name
# mclNextSong's shuffle pick; the payload calls the stock pick, then applies a pending Play next.
SHUFFLE_CALL = (0x5c43a4, 0x0411e7ca)  # bal mcl_shuffle_pick; its delay slot (a0=1) stays
# mclLoadPlayList has assigned the queue. Only the separate shuffle pool grows.
# Keep deque_size's result in s3 (the source list, last used by deque_assign).
SHUFFLE_FILL = ((0x5c0b58, 0x0222102b, 0x00409825),  # move s3,v0
                (0x5c0b5c, 0x14400008, 0x16330008),  # bne s1,s3,push
                (0x5c0b94, 0x1000ffed, 0x1000fff1),  # back to bne, which restores gp in its slot
                (0x5c0b98, 0x8fbc0010, 0x00001025))  # return 0, also when the last push clobbers v0
# Wi-Fi names (patch/wifi_name.c): the two calls of stock's \x-only decoder, networkGetWifiResult's (jalr, from the
# stack slot 0x31c) and networkGetConnectName's (bal), and networkGetSsidList's strchr for a saved name's and a saved
# password's closing quote (jalr, delay slot a0 stays). Each becomes a jal to its payload function, which takes the
# same arguments.
WIFI_NAME_CALLS = ((0x5c72ac, 0x0320f809, 'wifi_name_scan'), (0x5c66ec, 0x0411fac3, 'wifi_name_scan'),
                   (0x5c8a60, 0x0320f809, 'wifi_name_close'), (0x5c8bd4, 0x0320f809, 'wifi_name_close'))
# ... and networkGetWifiResult's fgets of a scan row, whose columns it copies to its stack at any length (jalr)
WIFI_ROW_CALL = (0x5c716c, 0x0320f809, 'wifi_scan_row')
# Hold Return: only on_wm_keylong_fun's final Home call (bal) changes; all stock gates and its release
# guard precede it. It becomes jal compact_now_playing (docs/ipod.md#hold-return).
HOLD_RETURN = (0x4f305c, 0x04111201)
# Hold Play/Pause and Return: input_device_status' long press is 1000 ms for every key but 232 (unused on the
# Q2). The key-down's lw $t9 timer_add becomes move $a3, $s3 (the key) and its jalr jal ringnav_hold_timer; the
# timer's bal input_device_status_find_key_long_press_info becomes jal ringnav_hold_info. Both give KEY_HOLD_MS
# to those two keys (patch/input_gates.c, docs/internals.md#queue-menu).
HOLD_KEYS = ((0x6b7608, 0x8f99b228, 0x02603825, None), (0x6b7618, 0x0320f809, None, 'ringnav_hold_timer'),
             (0x6b7968, 0x0411ffa4, None, 'ringnav_hold_info'))
# V1.39's input_device_status takes a key-down for a press it has ended (should_abort: the window in front changed
# under it) as a new press: it clears the key's record and times it again, where V1.32's kept the record and dropped the
# key until its release. The Q2's buttons repeat their down while held, so a hold that opened a window came back to life
# in it: its release was delivered there (Play/Pause played or paused under its own menu, #303) and the hold fired again
# once the new time had run. The branch past the clearing is taken always, as V1.32's code
# (docs/internals.md#queue-menu).
KEY_ABORTED = (0x6b75ac, 0x10400011, 0x10000011)
# The long-press timer marks a key's record emitted once its hold's dispatch returns. Centre's hold runs Shut Down?'s
# modal loop inside that dispatch and its release empties the record there, so the mark stayed on the empty record and
# the next key to take it had no hold, once. li $v0, 1 becomes lw $v0, 0($s5), the record's key: its nonzero code marks
# a record still in use and 0 leaves an empty one clear; the mark is only tested against 0
# (docs/internals.md#held-keys).
KEY_EMITTED = (0x6b7a78, 0x24020001, 0x8ea20000)
# device_standby's bal awake_screen after the resume from Standby becomes li $v0, 1: the screen stays dark,
# so the resuming key acts as it does dark (Play plays, centre wakes).
STANDBY_WAKE = (0x505ed8, 0x0411ff1d, 0x24020001)
# check_lowbattery_state's final msg_autoshutdown, just before stock opens poweroff_page.
LOW_BATTERY = (0x4f214c, 0x04111572)  # bal navigator_to_with_context
# Auto-shutdown's times past stock's four (docs/internals.md#auto-shutdown-times, SHUTDOWN_TIMES): config_init keeps a
# saved SAVEPOWERMODE only below 5 (sltiu $v1, $v0, 5), systemset_standby_rows makes time rows 2 to 5 (li $v0, 6 ends its
# loop), and systemset_standby_row strcpy's a row's label from six 64-byte keys on its stack ($s4) by the row ($s2 << 6):
# the strcpy goes to system.c ringnav_standby_label with the row and the six.
SHUTDOWN_KEEP = (0x5088d4, 0x2c430005)
SHUTDOWN_ROWS = (0x4d2420, 0x24020006)
SHUTDOWN_LABEL = ((0x4d1f80, 0x00122980, 0x02402821),  # sll $a1, $s2, 6 -> move $a1, $s2: the row
                  (0x4d1f94, 0x02852821, 0x02803021))  # addu $a1, $s4, $a1 -> move $a2, $s4: stock's six
SHUTDOWN_LABEL_CALL = 0x4d1f90  # jalr strcpy, between them
# config_init reads SYSSET NAVHIDE and WHEELMODE, V1.39's Show Navigation Bar and Wheel Function, into g_navhide_flag and
# g_wheelmode. Q2 Pod's themes own the bar and every list's box, and its wheel is built on stock's Volume Mode (1): NAVHIDE's
# sb stores $zero (the bar shown) and WHEELMODE's movz $v0, $zero, $v1 becomes li $v0, 1, whatever the keys hold. Neither
# key is written, and stock's two rows are not offered (settings.c ringnav_display, ringnav_systemset).
NAV_SHOWN = (0x50860c, 0xa0620000, 0xa0600000)  # the sb in the delay slot of config_init's 36th memset
WHEEL_MODE = (0x508650, 0x0003100a, 0x24020001)
# config_init reads SYSSET LANGUAGE (0 when missing, Simplified Chinese) with atoi into g_language, which awtk_configinit
# hands switch_language at boot. Q2 Pod's own text and a language pack's are keyed to stock's English table (language.c),
# so the atoi call becomes li $v0, 2, en_US's index, whatever an older version saved; the key is never written. Stock's
# first-boot guide, which a missing key asks for, never opens: coverflow_home clears g_guideflag, and Setup takes its place.
LANGUAGE_EN = (0x5082d0, 0x0320f809, 0x24020002)
# switch_language hands set_jplanguage 1 for Japanese, and while its byte (0xa55d5d) is set stock sorts by its Japanese
# comparators: 0x5d1120 for names (hooked, name_sort.c), 0x5ce954 for Songs by file name and 0x5cde34 for a folder's
# listing. toolsQueryDbTable, toolsQueryDbTableAndSort, toolsQueryContentDbTable, the format comparator and
# toolsLoadDirectory, the byte's only readers, choose by it. Those three are not orders libcstl's sort can rely on: each
# can answer that a name comes before itself. Q2 Pod boots in English (LANGUAGE_EN) and offers none of stock's other
# languages, so nothing hands set_jplanguage 1; its sb $a0 stores $zero all the same, so the byte can't be set.
JAPANESE_ORDER = (0x5cf42c, 0xa0445d5d, 0xa0445d5d & ~0x1f0000)  # sb $a0 -> sb $zero, the same byte
# V1.39's home_page_init binds a key-up of its own on Home (0x538574: Return opens Now Playing and stops there; its wheel and
# Centre act only outside Volume Mode). Home's keys are ringnav's and on_wm_keyup_fun's, as they were: the widget_on call goes.
HOME_KEYUP = (0x538728, 0x0320f809, 0)
# V1.39's Now Playing key-up handler takes Centre: the screen goes off 350 ms on, or at once on a second release
# (power_keyup_detect), and the release ends there. ringnav takes Centre on that page first, and what it passes on is for
# on_wm_keyup_fun: the screen-off of a single press, and stock's power-key rules (a boot key's or a held key's release,
# the guard after Standby), whose flags only that function clears. So the handler's test for Centre never matches (its
# bne is a b), and Centre is one more key it knows nothing of, as until V1.34.
NP_CENTRE = (0x5416cc, 0x1443000d, 0x1000000d)
# V1.34's Update Library dialog key-up (updatemusic_dialog_on_keyup) takes Centre as it takes Return: lit, it stops the scan
# and ends the release, so a Centre press during a scan leaves the screen on. Here Centre goes on to on_wm_keyup_fun, which
# turns the screen off (#455): its bne is a b, to the wheel's test, which passes it. Return and Cancel still stop the scan.
SCAN_CENTRE = (0x4a2c4c, 0x14430009, 0x10000009)
# V1.39's on_wm_keyup_before_fun applies Buttons lock on the lit lock window too (beqz g_lockscreen_pageflag past the lock).
# Buttons lock stays the dark screen's (settings.c lock_names), as V1.32's: the branch is taken always.
KEYLOCK_LIT = (0x4f2db8, 0x10400010, 0x10000010)
# Now Playing More's Artist info (0x53d41c) asks navigator_window_is_exist for "artistinfo_page" and "albuminfo_page", then
# closes "localmusic/artistinfo_page" and "localmusic/albuminfo_page", the names it opens them by: navigator_close finds a
# window by its own name (widget_child, a strcmp), which has no folder, so neither ever closed and a second artist page
# opened over the first. The artist page's record is one global its close frees (0x4aedc4), so the older page's close freed
# the newer's strings, and the newer's freed them again (#303). Each close takes the name its check asked for, the addiu's
# immediate (docs/internals.md#queue-menu). ponytail: only this handler opens an artist page over another (qm_goto's rows are
# left out while one is open); a new opener must close the old page first, or the page's init wants the guard.
# Each name is the tail of the path stock's word forms ("localmusic/" is 11 bytes), from the same register:
# the check's own "artistinfo_page" is out of an immediate's reach of the $s1 the open after it needs. The tails'
# addresses give the words their low halves, so a rebase carries them.
MORE_ARTIST_CLOSE = ((0x53d4f4, 0x26240cd8, 0x26240000 | 0x780ce3 & 0xffff), (0x53d520, 0x24840cbc, 0x24840000 | 0x780cc7 & 0xffff))
# Its row is deque_at of the playing one (the class stored in the delay slot): jal ringnav_more_artist, which names it by
# its album artist under Album Artist, as Go to Artist does (queue_menu.c artist_row).
MORE_ARTIST_ROW = (0x53d550, 0x0320f809)
# on_wm_idle_status, stock's idle callback (every UI pass), calls player_mainscheduling (jalr $t9), whose
# mclAutoChange asks hciplayer for its status and waits for the answer: 40 to 125 round trips a second.
# The call goes through ringnav_mainscheduling (ui_loop.c), which paces it (docs/internals.md#battery).
MAINSCHEDULING_CALL = (0x4f4ac4, 0x0320f809)
# screen_action(0)'s bal disable_fb: with the lock screen on and no lock window up, the framebuffer goes black first
# (lockscreen.c lockscreen_dark, docs/internals.md#lock-screen)
LOCK_DARK_CALL = (0x5059f0, 0x0411f0c2)
# saverscreen_battery_timer's jalr digit_clock_set_format(clock_time, "hh:mm"), the lock clock's one format (its
# delay slot, the format, stays): jal lock_clock_format, which gives H:mm, "5:07", with 24-Hour off, and colours the
# battery percent stock has just written while the bar shows charging (lockscreen.c)
LOCK_CLOCK_FORMAT = (0x542ba4, 0x0320f809)
# mclStartPlayer's wired mute and sleep from the idle player (crossfade.c start_mute, docs/internals.md#wired-start).
START_MUTE_CALL = (0x5c33f8, 0x0411fefa)  # bal mclSetMute; its delay slot (a0=1) stays
START_SLEEP_CALL = (0x5c3410, 0x0320f809)  # jalr usleep, a0=100000
# checkBluetoothStatus' jalr player_save_start once a headset's A2DP comes up (a0 0: the queue restarts
# unpaused, whatever it was doing). It becomes jal ringnav_bt_connect_start (docs/internals.md#resume-on-connect).
BT_CONNECT_START = (0x5016bc, 0x0320f809)
# platform_init's control thread start: install callbacks before it discovers boot connections.
BT_INIT = (0x520cf8, 0x0320f809)
BT_PARAMS = (0x501be4, 0x0411f5ef)  # config_bt_init's reset moves before the control thread too
# openBluetooth's jalr btctl_device_status_callback(0x4ffb80) registers headset_bt_status instead, and
# autoLinkBluetooth's bal checkPairDev also skips while the link list holds a connected link.
BT_STATUS = (0x4fe100, 0x0320f809)
BT_AUTOLINK = (0x4ff92c, 0x0411fd04)
# The track-start callback wakes the UI to publish the shared record (btmeta.c).
BT_TRACK = (0x4feab8, 0x0320f809)
# checkBluetoothStatus' two bal getBtService, after the Q2's link and after the other side's: jal headset_bt_service,
# which with Receive Audio off makes a device that plays and sends one the Q2 sends to (docs/internals.md).
BT_SERVICE = ((0x501164, 0x0411f6a0), (0x5013fc, 0x0411f5fa))
# on_wm_timer_dialog's bal navigator_to, the delay slot completing "bluetoothrecv_page".
BT_RECEIVE_OPEN = (0x4f5104, 0x04110992)
BT_PROMPT = 0x4fd738  # prompt callback, after the type 5 check
BT_PAIR_CODE = 0x4f563c  # on_wm_timer_dialog, msg_paircode's navigator_to_with_context
BT_PAIR_RESUME = 0x4f50b0  # reload gp after the common btctl_reply call and its delay slot
# player_parsecover_thd's jalr toolsGetExternCover (lw $t9 at 0x52177c; Now Playing's folder art, after its
# embedded art failed) becomes jal coverflow_player_cover, which gives ffmpeg what stock's decoder refuses.
PLAYER_COVER = (0x52178c, 0x0320f809)
# Stock's shared database connection is opened lazily by 0x5ccb00, and again after any exec error closes it: its
# jalr sqlite3_open (lw $t9 = GOT[-0x520] at 0x5ccb30; a1 = the handle in the jalr's delay slot) becomes jal
# stock_db_open, which sets a busy timeout on it, so stock's writers wait out playlist art's reader. Stock's own
# PRAGMA auto_vacuum on the new connection (since V1.36) runs after it as before.
STOCK_DB_OPEN = (0x5ccb34, 0x0320f809)
# player_get_id3info's jalr strcpy of the parsed path (lw $t9 at 0x523088), which every fresh parse reaches
# before Now Playing's lines, becomes jal ringnav_id3_path: a CUE track without sheet tags takes its file's.
ID3_PATH = (0x523090, 0x0320f809)
# The Now Playing timer's jalr scroll_view_scroll_to(scroll_lrc, 0, y, 10) (lw $t9 at 0x5411f4), its lyric
# follow, becomes jal ringnav_lyric_follow, which pads the content so the view's end is a row top.
LYRIC_FOLLOW = (0x541204, 0x0320f809)
# hscroll_label's timer, at a looping label's end of pass, adds its lull with jalr widget_add_timer (lw $t9 at
# 0x5ff904): jal ringnav_hscroll_lull, which holds the end MARQUEE_HOLD_MS and snaps the label back to its
# start when the lull ends, so the start's delay (ringnav_hscroll_start) holds there instead of at the end.
HSCROLL_LULL = (0x5ff908, 0x0320f809)
# slide_menu_scroll_to starts its glide with jalr widget_animator_start (lw $t9 at 0x60a328): jal ringnav_slide_start,
# which lands it at once under Reduce Motion. Nothing after the call reads its answer or $gp.
SLIDE_START = (0x60a32c, 0x0320f809)
# hscroll_label's two widget_draw_text_in_rect calls: stopped with ellipses, then running.
HSCROLL_DRAW = ((0x600010, 0x600024), (0x600144, 0x600148))
# A pass of a label that doesn't loop ends at once, its timer removed (bnez loop at 0x5ff820 falls through), so
# stock paints its start with the ellipsis the moment it reaches its end. The branch goes to the lull for
# every label (b 0x5ff8e0): ringnav_hscroll_lull holds the end, and its end stops a single pass there.
HSCROLL_ONCE = (0x5ff820, 0x1440002f, 0x1000002f)
# Since V1.36 set_hscroll_label_attribute gives a label a loop_interval_distance of its own width (widget_set_prop_int,
# its jalr): the text runs off the label and comes back in after that gap, without an end to hold. Q2 Pod's labels hold
# at the start and the end and snap back (ringnav_hscroll_start, ringnav_hscroll_lull), so the call goes and the
# distance stays at its default, -1, with which hscroll_label's range, timer and paint are V1.34's.
HSCROLL_GAP = (0x4f25dc, 0x0320f809, 0)
# The same function sets only_parent_focus in Menu Mode alone, and V1.36's Albums rows call it where V1.34's set a
# focus flag outright: the list row's artist line (only_focus) and each grid cell's title (only_parent_focus). With
# neither, those four labels would scroll by themselves as the page paints. Their calls (jalr, the lw $t9 before each)
# become jal ringnav_album_label, which sets the flag after stock's call (marquee.c).
ALBUM_LABELS = (0x4a6e28, 0x4a710c, 0x4a7354, 0x4a759c)
# V1.39 puts the focus back on the row that had it once the album page or Playlists has loaded its rows again, for
# Menu Mode: widget_set_focused, which scrolls the list to that row, on a row it judges in view by stock's 78 px
# pitch. Q2 Pod's selection is ringnav's and its rows are a theme's pitch, so neither page finds a focused row: the
# album page's beqz past the look is taken always, and Playlists' bnez to it never.
FOCUS_RESTORE = ((0x4a9054, 0x1040000c, 0x1000000c), (0x4b5ab8, 0x14400061, 0))
# The page refresh's bal to the lyric row builder (0x53f19c, which ends at offset 0) becomes jal
# ringnav_lyric_rows, which keeps the offset: Play/Pause no longer flicks the lyrics to the top.
LYRIC_ROWS = (0x540c2c, 0x0411f95b)
# Stock's .lrc loader (0x5bf8c8) opens the file it parses with jalr fopen (lw $t9 at 0x5bfe04): jal
# ringnav_lrc_open, which keeps a copy that ringnav_lyric reads again, without its blank lines and, for iPod's
# lyrics page, with its milliseconds and word stamps.
LYRIC_OPEN = (0x5bfe0c, 0x0320f809)
# parse_albumcovertask_thd's jalr toolsGetAlbumCover (Albums grids; Folder view's folder and track rows),
# each with its lw $t9, become jal coverflow_grid_cover, which gives ffmpeg the Ogg pictures stock skips;
# the Albums grid's (first, before stock's toolsGetExternCover) jal coverflow_album_cover, and the folder
# row's jal coverflow_folder_cover, which tries the folder's first song by name first.
GRID_COVER = ((0x4f8edc, 0x4f8ed8, 'coverflow_album_cover'), (0x4f9fd8, 0x4f9fc8, 'coverflow_folder_cover'),
              (0x4fa094, 0x4fa090, 'coverflow_grid_cover'))
# Folder's scroll handler clears the whole image cache at 25 MiB or less. Count reclaimable
# memory too. Its signed comparison still clears the cache on mem_available_kb's unknown (-1).
FOLDER_MEMORY = 0x536d44
# Stock's three libpng routines never test their _setjmp, so a libpng error's longjmp started the read or the write
# again, forever (coverflow_art.c, PNG_GUARD): the reader for an embedded PNG (0x5ccf8c), and toolsGrayPngConvRgbPng's
# read and write of a PNG cover file. Each row: the jalr png_init_io after the _setjmp, which becomes jal its
# guard; the words from the _setjmp's lw $t9 up to that jalr (nothing between them writes $v0); the guard; and the
# stock ending it sends an error to (patch/offsets.inc), with the words there.
PNG_GUARDS = (
    (0x5cd0bc, (0x8f99f974, 0x0320f809, 0xafa20020, 0x8fbc0010, 0x8fa40024, 0x8f99f8c8, 0x0320f809), 'png_read_guard',
     'PNG_READ_FAIL', (0xafa00028, 0x8f99fb2c, 0x00003025, 0x27a50020, 0x0320f809, 0x27a40024, 0x8fbc0010, 0x8f99faac,
                       0x0320f809, 0x8fa4002c, 0x1000ff7f)),
    (0x5cf85c, (0x8f99f974, 0x0320f809, 0xafa20040, 0x8fbc0028, 0x8fa40044, 0x8f99f8c8, 0x0320f809), 'png_gray_guard',
     'PNG_GRAY_FAIL', (0x8fbc0028, 0x8f99fb2c, 0x00003025, 0x27a50040, 0x0320f809, 0x27a40044, 0x1000ffac, 0x8fbc0028)),
    (0x5cfb0c, (0x8f99f974, 0x0320f809, 0xafa20038, 0x00008025, 0x8fbc0028, 0x8fa4003c, 0x8f99f8c8, 0x0320f809),
     'png_rgb_guard', 'PNG_RGB_FAIL', (0x8fbc0028, 0x8fa20054, 0x0202102a, 0x1440000f, 0x8fa3004c, 0x8f99f7b4, 0x0320f809,
                                       0x8fa4004c, 0x27a50038, 0x8fbc0028, 0x8f99fb28, 0x0320f809, 0x27a4003c, 0x8fbc0028,
                                       0x8f99faac, 0x0320f809, 0x8fa40058, 0x1000feec, 0x24020001)),
)
# What png_gray_guard reads of toolsGrayPngConvRgbPng's frame: sw $v0, 0x54($sp), the height, and sw $v0, 0x4c($sp),
# the rows' array after its malloc; and PNG_GRAY_FAIL's branch lands on fclose(the file) and the return of -1.
PNG_GRAY_WORDS = ((0x5cf8d4, (0xafa20054,)), (0x5cf9a4, (0xafa2004c,)),
                  (0x5cf7d0, (0x8f99faac, 0x0320f809, 0x8fa40048, 0x1000ffec, 0x2402ffff)))
SCAN_REFRESH = (0x5e0488, 0x0411fd8d)  # toolsLoadAllFile's existing-song check, each song's
# toolsLoadAllFile's call of itself for a subfolder (jalr) and its listing of the folder again after it (bal, its delay
# slot's move harmless), in the one deque all folders shared: ringnav_scan_subfolder gives each subfolder its own.
SCAN_SUBFOLDER = (0x5e0580, 0x0320f809)
SCAN_RELIST = (0x5e05ac, 0x0411e7c8)
# toolsLoadAllFile sleeps after each song (even unchanged) and each subfolder, in microseconds.
SCAN_SLEEPS = ((0x5e04c4, 1), (0x5e0590, 2))
AUDIO_EXTENSION_CALLS = (0x5d8c5c, 0x5da9ac)  # toolsLoadDirectory and recursive scan
# Each walker's CUE pass, audio suffix and four-byte fallback.
LISTING_SUFFIXES = ((0x5d8908, 0x5d8bd0, 0x5d8eb4), (0x5da668, 0x5da924, 0x5dabf4))
# Each walker's "%s" setup, CUE count and iterator step after a mismatch.
CUE_MATCHES = ((0x5d89fc, 0x5d8edc, 0x5d9194), (0x5da760, 0x5dac1c, 0x5daed4))
IMAGE_SUFFIX = 0x5d92b8  # Folder view reuses the suffix when the audio test misses
M3U_DIR_CALL = 0x51c218  # importPlayList's toolsGetDirectoryM3u8 listing (card apps' own imports)
# importPlayList: first deque_at, reload after deletion, create result, parser, song count and next file.
M3U_IMPORT = (0x51c264, 0x51c2b4, 0x51c2f4, 0x51c354, 0x51c37c, 0x51c390)
# toolsParseM3u8Format ignores these results. The feof in its loop must also stop on a read error.
M3U_IO = (('fclose', 'addon_m3u_close', 0x5d9d34, 0x5d9fa0, 0x5d9e8c),
          ('fopen', 'addon_m3u_open', 0x5d9ee8),
          ('system', 'addon_m3u_convert', 0x5d9dd0, 0x5d9f40),
          ('fseek', 'addon_m3u_seek', 0x5d9f70), ('feof', 'addon_m3u_end', 0x5d9e78))
EXPORT_CALL = 0x4b5e94  # localmusic_playlist_export_on_click's exportPlayList (jalr, its last argument in the delay slot)
M3U_NAME_CALL = 0x51bd14  # saveExternM3uFile's snprintf(path, 0x100, "%s/%s.m3u", folder, the playlist's name)
# toolsParseM3u8Format converts a UTF-16 file (either byte order: one call) and a GB18030 one for system() with
# sprintf(cmd, one of ICONV_FORMATS, path, "/tmp/tmploadm3u.txt"); mcl_parse_lrc_file a .lrc, out "/tmp/templyric", with
# one call for UTF-16 and GB18030 and one more for GB18030; tools_parse_cue_file a UTF-16 .cue, out "/tmp/tempcue.cue".
# Each row: the entry (playlists.c) its sprintf's jalr becomes jal to, the jalr, and the lw of sprintf on each way to it.
# Each entry puts the path in single quotes (folder_delete.c sh_quoted) within the bytes its name gives, its cmd's size:
# the playlist parser's 0x400, the lyrics loader's 0x600 and the CUE parser's 0x200.
ICONV_CMD_CALLS = (('ringnav_iconv_cmd_0x400', 0x5d9dc0, 0x5d9d9c), ('ringnav_iconv_cmd_0x400', 0x5d9f30, 0x5d9f28),
                   ('ringnav_iconv_cmd_0x600', 0x5bfcf4, 0x5bfcd4, 0x5bffa0), ('ringnav_iconv_cmd_0x600', 0x5c0038, 0x5c0034),
                   ('ringnav_iconv_cmd_0x200', 0x5d7084, 0x5d7060))
ICONV_FORMATS = (b'iconv -f unicodelittle -t utf-8 "%s" > %s', b'iconv -f unicodebig -t utf-8 "%s" > %s',
                 b'iconv -c -f GB18030 -t utf-8 "%s" > %s', b'iconv -f gb18030 -t utf-8 "%s" > %s')
# Each entry writes out as it is, and its bound must fit the cmd it fills: on each way to the calls, out's addiu a3
# (from the GOT's 0x790000 page) of "/tmp/templyric", "/tmp/tempcue.cue" or "/tmp/tmploadm3u.txt", and the memset of
# cmd's 0x600, 0x200 or 0x400 bytes (addiu a2, zero, n).
ICONV_WORDS = ((0x5bfcbc, 0x2627a7c4), (0x5bff88, 0x2627a7c4), (0x5c001c, 0x2627a7c4), (0x5d7068, 0x26471294),
               (0x5d9da4, 0x268713cc), (0x5d9f2c, 0x262713cc), (0x5bfcb0, 0x24060600), (0x5bff78, 0x24060600),
               (0x5c000c, 0x24060600), (0x5d7040, 0x24060200), (0x5d9d7c, 0x24060400), (0x5d9f00, 0x24060400),
               (0x5da054, 0x24060400))
# mcl_parse_lrc_file's copy of a UTF-8 .lrc to /tmp/templyric, and the JPEG (0x5cd908) and PNG (png_thumb) thumbnailers'
# of a picture already smaller than asked for: a cp command for system() that snprintf(cmd, n, fmt, from, to) builds,
# each jalr's delay slot the format's addiu (pinned). Each becomes jal ringnav_cover_copy (onlinematch.c), which copies
# the file itself and leaves cmd ":".
COPY_CALLS = ((0x5bfda4, 0x24c6fb5c), (0x5cdc24, 0x24c606ac), (0x5cf378, 0x24c606ac))
# localmusic_playlist_row_on_click's tk_thread_create(localmusic_playlist_add_selected, 0), the picker's add of the
# marked rows: jal ringnav_playlist_add (playlists.c), which adds one marked song on the UI thread.
PLAYLIST_ADD_THREAD = 0x4b4cd0
# The bal toolsTrimLeft on each name copy in the two library name comparators (0x5d0808, 0x5d1120, the
# Chinese and other-language sorts); they become jal ringnav_sort_key, which also drops a leading article.
SORT_TRIMS = (0x5d0900, 0x5d096c, 0x5d1218, 0x5d1284)
# utf8_to_pinyin: the ASCII and DEL tests with their appends, then the table byte's append.
PINYIN_APPENDS = (0x7740b8, 0x774120, 0x77423c)
# The two folder orders compare CUE paths before reaching the file name sort.
CUE_SORT_PATHS = (0x5cac78, 0x5cdf6c)  # strcmp load through the second copy's gp restore
# V1.39's two number scans per comparator. First strlen load, bytes back to
# the left index clear, then each loop's registers (index, digit count,
# position of the first digit, destination buffer), key and Japanese order.
SORT_DIGITS = (
    (0x5caf50, 40, (19, 20, 21, 22), (20, 22, 19, 23), 'folder', False),
    (0x5ce244, 40, (19, 20, 21, 22), (20, 22, 19, 23), 'folder', True),
    (0x5cb66c, 52, (20, 21, 19, 22), (21, 22, 20, 23), 'file', False),
    (0x5ceab0, 52, (20, 21, 19, 22), (21, 22, 20, 23), 'file', True),
    (0x5d09cc, 40, (21, 22, 19, 20), (21, 22, 20, 23), 'title', False),
    (0x5d12e4, 40, (21, 22, 19, 20), (21, 22, 20, 23), 'title', True),
)
# Every jalr algo_sort_if on a list just read becomes jal ringnav_record_sort (patch/record_sort.c).
# The query helpers and toolsLoadDirectory load t9 immediately before the call. getAllOftenRecord
# and the five getMusicByAlbum variants load it before setting up the first iterator.
RECORD_SORTS = {
    4: (0x5dee40, 0x5df078, 0x5df444, 0x5d9510),
    36: (0x50d894, 0x50df44, 0x50e198, 0x50e464, 0x50e730, 0x50e9fc),
}
# V1.39's queue builders: source size load, second deque_at load, toolsFreeStSongInfo call and the
# registers for the source deque's address, index and temporary stSongInfo, then the row's
# stack offset, destination deque and class (0 for sp+24). Selection, where present, gives
# the position, file name and CUE start registers (file path for memeory_startplayer).
QUEUE_ROWS = (
    (0x517d18, 0x517e18, 0x5181a8, 21, 18, 30, 24, 20, 17, (19, 22, 23)),  # load_searchsong_list
    (0x521dc4, 0x521ec4, 0x522254, 21, 18, 30, 24, 20, 17, (19, 22, 23)),  # player_load_songlist
    (0x522314, 0x5223dc, 0x522730, 21, 18, 22, 24, 17, 19, ()),  # player_refresh_playqueue
    (0x524dfc, 0x5250f8, 0x525498, 20, 21, 22, 3500, 18, 0, (17, 23, 30)),  # memeory_startplayer
    (0x529960, 0x5299cc, 0x529d5c, 20, 18, 30, 24, 19, 23, (17, 21, 22)),  # synclinkLoadSongList
)
# Destination memset load, row size and number of string fields starting at +4.
DEQUE_STRINGS = ((0x5ca224, 88, 11),  # stsonginfo_copy
                 (0x5c9f3c, 12, 2))   # albumcover_task_copy
# toolsLoadDirectory: name copy, path length check, path copy and buffer register.
DIRECTORY_STRINGS = ((0x5d8ce8, 0x5d8d34, 0x5d8de4, 21), (0x5d92f4, 0x5d9340, 0x5d93f0, 18))
DIRECTORY_BUFFER = 0x5d9210  # the other 1 KB buffer, used before building the row
DIRECTORY_FREE = 0x5d8e58  # both branches
# tools_scan_folder_list: readdir, row clear, shared release and the song's date lookup.
SCAN_STRINGS = (0x5da76c, 0x5daa1c, 0x5dab98, 0x5daff0)
# toolsGetDirectoryM3u8: suffix test, path setup, path and name copies, release.
M3U_STRINGS = (0x5d99a8, 0x5d9a14, 0x5d9a70, 0x5d9af8, 0x5d9b48)
# V1.39's SQLite row callbacks: the branch or strlen call with the id store in its delay
# slot, where the text copies end, the toolsFreeStSongInfo call, the register holding argv
# ($s0 or $s2), and the column for each stSongInfo string from REC_NAME to REC_ALBUM_ARTIST.
# Zero leaves that pointer clear. Stock also uses the composer slot for an album's artist.
# Field order: file name, path, title, album, artist, genre, composer, album artist.
ROW_STRINGS = (
    (0x509f38, 0x50a154, 0x50a220, 16, (1, 2, 6, 3, 4, 5, 7, 8)),  # song
    (0x50a2c8, 0x50a368, 0x50a388, 18, (0, 0, 1, 0, 1, 0, 0, 1)),  # album artist
    (0x50a434, 0x50a49c, 0x50a4bc, 18, (0, 0, 1, 0, 1, 0, 0, 0)),  # artist
    (0x50a568, 0x50a690, 0x50a6b0, 16, (0, 4, 1, 1, 2, 3, 0, 0)),  # genre's albums
    (0x50a75c, 0x50a7c4, 0x50a7e4, 18, (0, 0, 1, 0, 0, 0, 1, 0)),  # composer
    (0x50a890, 0x50a8f8, 0x50a918, 18, (0, 0, 1, 0, 0, 1, 0, 0)),  # genre
    (0x50aa08, 0x50ab24, 0x50ab44, 16, (0, 3, 1, 1, 2, 0, 2, 0)),  # album
    (0x50ac34, 0x50ad5c, 0x50ad7c, 16, (0, 3, 1, 1, 4, 0, 2, 0)),  # album artist's albums
)
# toolsReplceQuote's writers and duplicate checks pass the buffer size. The album and song
# lists and Search pass strlen instead. Each jalr strlen becomes li v0,size, so the move a1,v0
# in the quote call's delay slot passes the room stock cleared (first word and memset of the rest).
# The lists' strcpy into that buffer, 16 bytes before, goes to tags.c's ringnav_name_150 or _300; Search's snprintf has a size.
QUOTE_SIZES = {
    150: (0x50cd54,),  # getAlbumByGenre
    300: (0x50c074, 0x50c498, 0x50c8d8, 0x50d9b0, 0x50dad8, 0x50dc00, 0x50dd28, 0x50df80,
          0x50e0a0, 0x50e1f8, 0x50e230, 0x50e36c, 0x50e4c4, 0x50e4fc, 0x50e638, 0x50e790,
          0x50e7c8, 0x50e904, 0x50ea5c, 0x50ea94),
    512: (0x50eb98, 0x50eca8, 0x50edb4, 0x50eec0, 0x50efcc),  # Search
}
# SyncLink's replies start at the row its phone asks for, compared with the list's size as signed: a row before the first
# was read far outside the list. slt of the two becomes sltu, so it is past the end, and the reply has no rows.
SYNCLINK_ROWS = {
    0x0255102a: (0x5b3b58, 0x5b6abc, 0x5b6f18, 0x5b7374, 0x5b77d0, 0x5b7c2c, 0x5b8088, 0x5b84e4), 0x0296102a: (0x5b5530,),
    0x0295102a: (0x5b58c8, 0x5b5d4c, 0x5b61d0, 0x5b6654), 0x0215102a: (0x5b8940, 0x5b9300, 0x5b9568, 0x5b97d0), 0x0213102a: (0x5b8ba8, 0x5b90e8),
    0x0234102a: (0x5b8dc0, 0x5b9fa8), 0x02fe102a: (0x5ba3a4,), 0x0211102a: (0x5ba6b4, 0x5ba890), 0x0217102a: (0x5ba778,),
}
# responseBrowseFolder keeps its std::string constructor (0x5b14d0) in a stack slot (lw, addiu) for a row's name and path,
# and it ends demo on none, which an artist's or an album's row has. The two words load netservice.c's ringnav_text.
SYNCLINK_TEXT = ((0x5b5518, 0x8f82a6b8), (0x5b551c, 0x244214d0))
# toolsGetMusicInfo's genre strcpy (dst info+0x200 at 0x5dced8, the 0x80-byte style field before
# title at +0x280) becomes jal ringnav_genre_copy. Its delay slot still loads the joined genre into
# a1; bounding this one copy covers both the library scan and the player's tag reads.
GENRE_COPY = (0x5dcee4, 0x0320f809)
# toolsGetMusicInfo's taglib_tag_year(tag) (lw t9 of its GOT slot, jalr, the tag into a0 in the delay slot)
# becomes jal ringnav_tag_year(tag, file): the lw becomes move a1,s3, the TagLib file since taglib_file_new.
TAG_YEAR = (0x5dd020, 0x8f99f634)
# The CUE sheet parser (the unnamed function after toolsFreeStSongInfo) ran each field through the same
# toolsIconvConvert(field, "utf-8", "gbk"); its seven bal become jal ringnav_cue_text.
CUE_TEXT = (0x5d72d8, 0x5d739c, 0x5d7454, 0x5d7510, 0x5d77d0, 0x5d7b8c, 0x5d7f14)
# ... and its strrchr for the last ':' of an INDEX's time (jalr) becomes jal ringnav_cue_colon (lyrics.c)
CUE_COLON = 0x5d8034
# dialog_modal (0x6566cc) ends by queueing its dialog's close (0x65618c) with idle_add(close, dialog): a
# bare pointer, so a dialog freed before that idle ran was read from freed memory. Its bal (the close in
# its delay slot) becomes jal ringnav_dialog_close (system.c), which closes only a dialog still open.
DIALOG_CLOSE = 0x656824
# The library scan's folder walk (tools_scan_folder_list, which toolsLoadAllFile runs) skips
# ".", "..", .LOST.DIR, lost+found and the like by name; its first strcmp (jalr, with "." in its delay
# slot) becomes jal ringnav_scan_dir, which skips every hidden folder, as Folder view's list does: a card
# app's own (q2-deezer's stream cache) never joins the Library.
SCAN_DIRS = (0x5da814, 0x0320f809)
# An artist's albums tab (getAlbumByAlbumArtist, Album Artist mode) finds its albums by albumsonger like the name,
# case aside, as Artists groups the names (COLLATE NOCASE). Its row callback (0x50ab70) then kept a row only if
# strcmp(name, the row's albumsonger) was 0, so an album artist spelled "Florence + the Machine" on some albums and
# "Florence + The Machine" on others showed one spelling's albums. The callback's lw $25 of strcmp's GOT slot
# becomes a load of strcasecmp's slot, which demo already imports, so the match is case aside.
ARTIST_ALBUM_MATCH = (0x50abe4, 0x8f99f900)  # lw $25, -0x700($gp)
# Library Albums' cover cache names (library_pages.c art_key): the row renderer's snprintf of the name,
# with a2 the row (addiu a2,"%s" becomes move a2,s3), the Albums page's albumcoverinfo_init calls
# and the album page's big cover snprintf become jal to the payload; so do an artist page's albums
# renderer (its row in s2) and albumcoverinfo_init calls on tab entry, return and init.
ALBUM_ART = ((0x4a542c, 'ringnav_art_name'), (0x4a5d70, 'ringnav_albumcovers'), (0x4a5dd8, 'ringnav_albumcovers'),
             (0x4a76ec, 'ringnav_albumcovers'), (0x4a927c, 'ringnav_art_header'),
             (0x4adcbc, 'ringnav_artist_art_name'), (0x4aece0, 'ringnav_artist_covers'),
             (0x4b0960, 'ringnav_artist_covers'), (0x4b141c, 'ringnav_artist_covers'))
ALBUM_ART_ROW = ((0x4a5430, 0x24c6fb64, 0x02603025), (0x4adcc0, 0x24c6fb64, 0x02403025))
# Cover tasks: deque_size load, name load and null check, push load, loop back and its slot.
COVER_ROWS = (
    (0x4f8104, 0x4f8168, 'REC_ALBUM', 0x1040001a, 0x4f8258, 0x4f826c, 0x8fbc0010),  # albumcoverinfo_init
    (0x4f82f4, 0x4f8378, 'REC_NAME', 0x14400031, 0x4f8404, 0x4f843c, 0x26100001),   # foldercoverinfo_init
)
# get_ablumcover_info's strcpy of a cover task's name (jalr, the name into a1 in its delay slot) becomes jal
# ringnav_cover_name.
COVER_NAME_CALL = 0x4f8548
# Library Artists rows: the row bind's bal to class_icon becomes jal ringnav_class_icon, which hides the head.
CLASS_ICON = 0x4b3954
# Library Genres: after deque_at, pass {class, row} to album_page as Artists does to artistinfo_page.
# load_album_list takes 0xf006 to the genre's albums (0xff03), including the Unknown genre.
GENRE_ALBUMS = ((0x4b21fc, 0x24060080, 0xafa2001c),   # sw v0,28(sp) (row), then stock restores gp
                (0x4b2204, 0x00408825, 0x8e420000),   # lw v0,0(s2) (g_class_type)
                (0x4b2208, 0x3402ff09, 0xafa20018),   # sw v0,24(sp)
                (0x4b220c, 0x2604030d, 0x27a50018),   # addiu a1,sp,24
                (0x4b2210, 0x00002825, 0x8f84a6b4),   # lw a0,-22860(gp) as at 0x4b21ac
                (0x4b2214, 0x8f99f8bc, 0x1000ffe7),   # b 0x4b21b4 (navigator_to_with_context)
                (0x4b2218, 0x0320f809, 0x24846610))   # addiu a0,a0,0x6610 (localmusic/album_page)
# Album grids' and Songs' scroll start no longer pauses the cover worker (sw $3,0($2) -> nop); see docs/internals.md.
COVER_PAUSE = ((0x4acfc0, 0xac430000, 0), (0x4a3aa0, 0xac430000, 0), (0x4a9d90, 0xac430000, 0))
# Albums' list form binds a row only while its index is under the showlist's size, as the grid form does: stock's
# on_load_data (0x4a57c8) bound one past the end (sltu $2,size,index; beqz). See docs/internals.md#albums-row-bound.
# The class page guards its rows in ringnav_class_row while a genre's albums own the showlist.
ALBUM_ROW_BOUND = ((0x4a5818, 0x0050102b, 0x0202102b),   # sltu $2,$2,$16 -> sltu $2,$16,$2
                   (0x4a581c, 0x10400009, 0x14400009))   # beqz $2,bind -> bnez $2,bind
# The playlist, album and favourite-tracks threads' done store (sb $3,0($2) -> nop): their hooks
# (tidal.c tidal_pages) run them once per page and set the page's flag after the last.
TIDAL_PAGE_DONE = ((0x48c49c, 0xa0430000, 0), (0x48c62c, 0xa0430000, 0), (0x489354, 0xa0430000, 0))
# The stream-URL thread calls mcl_tidalStartPlayer, so tidal.c's tidal_start, even with no URL (beqz $2 past the
# call -> nop): Download All's song (tidal.c tidal_poll) has its answer either way. tidal_play starts nothing then.
TIDAL_NO_URL = (0x487ca0, 0x10400006, 0)
# Stock's three requests to Tidal's API over plain http, the login token in their headers: https, as its other requests to
# that host. The s takes a byte of the padding after each string; each is formatted into 255 bytes.
# ponytail: httpRequest (0x484df0) checks no certificate, so this keeps the token from who listens, not from who answers.
TIDAL_HTTP = ((0x77f008, b'://api.tidal.com/v1/users/%u/subscription'),
              (0x77f118, b'://api.tidal.com/v1/tracks/%lld/playbackinfopostpaywall?playbackmode=STREAM&assetpresentation=FULL'
                         b'&audioquality=%s'),
              (0x77f97c, b'://api.tidal.com/v1/albums/%u/tracks?offset=%d&limit=%d&countryCode=%s'))
# The words at TIDAL_ALL_RET (patch/offsets.inc), where tidal_start sends the thread after a song Download All asked
# for: its id's free and its loop (lw $t9, free's slot; jalr; move $a0, $s2; b the poll; lw $gp), past the ending
# for a song started.
TIDAL_ALL_RET_WORDS = (0x8f99f7b4, 0x0320f809, 0x02402025, 0x1000fd83, 0x8fbc0020)
# An artist's albums scroll end divides yoffset by its 160 px rows, not 256; see docs/internals.md.
ARTIST_COVER_ROW = ((0x4b0c4c, 0x244400ff, 0x240400a0),   # addiu $4,$2,0xff -> li $4,160
                    (0x4b0c54, 0x28430000, 0x0044001a),   # slti $3,$2,0 -> div $zero,$2,$4
                    (0x4b0c58, 0x0043200a, 0),            # movz $4,$2,$3 -> nop
                    (0x4b0c60, 0x00042203, 0x00002012))   # sra $4,$4,8 -> mflo $4
# switchBtPriority sends LDAC quality 0x16 (SQ, 660 kbps) for both HQ (row 0) and Standard (row 1).
# The dispatch keeps 0x15 + row in its free 0x14($sp) slot, so HQ sends 0x15 (990 kbps); see docs/internals.md.
LDAC_TABLE = 0x24427b10  # stock's addiu $2,$2,<its jump table's low half>, which the lw that replaces it keeps
LDAC_HQ = ((0x4fe45c, 0x00042080, 0x00041880),   # sll $3,$4,2
           (0x4fe460, LDAC_TABLE, 0x00431021),   # addu $2,$2,$3
           (0x4fe464, 0x00442021, 0x8c420000 | LDAC_TABLE & 0xffff),   # lw $2,<the table's low half>($2)
           (0x4fe468, 0x8c820000, 0x24840015),   # addiu $4,$4,0x15
           (0x4fe474, 0x00000000, 0xafa40014),   # sw $4,0x14($sp), jr's delay slot
           (0x4fe480, 0x24040016, 0x8fa40014))   # lw $4,0x14($sp), was li $4,0x16
# check_mem_thd (platform_init's detached thread) returns NULL on entry: it never opens drop_caches,
# writes 3 to it or wakes each second. lui/addiu $gp -> jr $ra; move $v0,$zero.
DROP_CACHES = ((0x5207b0, 0x3c1c0052, 0x03e00008), (0x5207b4, 0x279cf970, 0x00001025))
# Stock V1.39's main loop starts a thread of its own on /dev/input/event4, BlueZ's AVRCP keys, and posts Play and Pause
# alike as the Play button, Next and Previous as the skip buttons. patch/headset.c's worker reads that device already,
# and tells Play from Pause, holds a connecting headset's Play for Resume on Connect and sends the keys to the player
# that has the sound, so each press would act twice. btinput_thread_run returns NULL on entry, as DROP_CACHES' thread
# does, which its caller (0x639760) takes as no such device: the thread never starts.
BT_INPUT = ((0x63d2d0, 0x3c1c0040, 0x03e00008), (0x63d2d4, 0x279c2e50, 0x00001025))
# Stock V1.39's home_page_init adds a 200 ms timer (on_wm_timer_uartpoll) whose host_uart_poll opens /dev/ttyUSB0 when a
# USB serial adapter is there and acts on its AT commands: outputs, Bluetooth connect and pair, a yes to every pairing code
# (bt_auto_pair), volume, power, Wi-Fi. Each would change what Q2 Pod's own systems set, so the timer_add call goes.
HOST_UART = (0x5389c0, 0x0320f809, 0)
# Two threads started at boot polled a start flag with usleep(10000) for the life of the player: Baidu
# Pan's (baidu_pthread_playurl) and Tidal's URL worker (after tidalGetFavoritesIdsThd). Each poll call
# (jalr $25) becomes jal to its payload function (tidal.c), which parks the thread: Tidal's wakes once
# per track URL asked for, Baidu's never.
STREAM_POLL_CALLS = ((0x480738, 'ringnav_baidu_poll'), (0x487324, 'ringnav_tidal_poll'))
# device_standby's and usbmode_page_init's system("umount /mnt/mmc"), whose result stock ignores before rmmod soc_msc
# and while a computer has the card: each jalr goes to system.c's ringnav_card_umount, the command still in $a0 from
# the delay slot.
CARD_UMOUNTS = (0x505e5c, 0x546b48)
# dmr_mainscheduling's bal of dmrRenderQplayQueueInsert(start) and dmrRenderQplayQueueRemoveRange(start, end), as the UI thread takes a
# QPlay request: netservice.c's, which check the place against the queue as it is then.
QPLAY_INSERT, QPLAY_REMOVE = 0x5155bc, 0x515594
# switch_wifitransport's toolsSystemd("thttpd -C /etc/thttpd.conf"), as the Wi-Fi transfer page opens, and its
# system("killall -9 thttpd") as it closes: each jalr goes to system.c's ringnav_transfer_open or _close, the command
# still in $a0 from the delay slot.
TRANSFER_OPEN, TRANSFER_CLOSE = 0x51d60c, 0x51d638
# airplayStartService's toolsSystemd(shairport ...): its bal goes to app_user.c's ringnav_airplay_start, the command still in $a0.
AIRPLAY_START = 0x5bd8d8
# The Tidal stream thread's strcpy of the manifest's urls[0] (jalr $25, $a0 = its 1,024-byte buffer, the buffer's first
# byte cleared in the delay slot) goes to tidal.c's ringnav_tidal_url, which leaves a URL too long for the player empty.
TIDAL_URL_COPY = 0x487c48
# ... and its cJSON_GetObjectItem(manifest, "urls") before that, which reads a manifest that is no JSON: tidal.c's ringnav_tidal_urls
TIDAL_URLS = 0x487c14
# get_onlineid3info's player_set_coverinfo(REC_COVER, REC_NAME, type) for a 0xf1 record: its jalr, the
# REC_COVER load in its delay slot, and the stub that adds the record ($s1) for tidal.c app_coverinfo
COVERINFO_CALL = (0x493888, 0x8e240028, 'app_coverinfo_call')
# Stock routines tidal.c's URL queues call at their addresses (not FUNCTIONS, whose names test/patch.py
# stands in for everywhere: these run as stock's in its scenarios). Checked against the ELF's symbols.
APP_URL_CALLS = {'mclSetPause': 0x5c12f8, 'tidal_playurl': 0x5c0414, 'curl_stop_httpget': 0x509c18,
                 'toolsFreeStSongInfo': 0x5d6dc0, 'player_set_coverinfo': 0x5212bc}
# curl_http_request's curl_easy_setopt(handle, CURLOPT_TIMEOUT, 5): its jalr goes to onlinematch.c's
# ringnav_http_options, the handle still in $a0 from the delay slot.
COVER_GET_CALL = 0x509db0
# The jalr usleep (lw $t9,-0x4b4($gp)) of mclSyncPlayerStatus' 200 ms loop becomes jal ringnav_dark_usleep
# (its argument set in the delay slot): at least DARK_POLL_US while ringnav_sleep finds the Q2 dark, quiet and
# the DAC off, else stock's. parse_albumcovertask_thd's 50 ms and player_parsecover_thd's 100 ms waits become
# jal ringnav_dark_cover_usleep: at least DARK_POLL_US whenever the screen is off, playing or not.
DARK_POLLS = ((0x5bf73c, 'ringnav_dark_usleep'), (0x4f8ba0, 'ringnav_dark_cover_usleep'),
              (0x52171c, 'ringnav_dark_cover_usleep'))
# Download Cover & Lyrics' accept (0x539a44) snprintfs cp -rf /tmp/oslyric_N "/mnt/mmc/.downpic/<name>" for
# system(); that jalr snprintf becomes jal ringnav_lyric_save (onlinematch.c), which writes the lyrics beside
# the song instead. The word before it, addiu $a2,$a2,-0x4af0 (the format at 0x78b510), is pinned.
LYRIC_SAVE_CALL, LYRIC_SAVE_FMT = 0x539fa8, (0x539fa4, 0x24c6b510)
# The same function's other command, no lyrics chosen: rm -rf "/mnt/mmc/.downpic/<name>" for the same system().
# Its jalr snprintf becomes jal ringnav_lyric_drop (onlinematch.c), which unlinks the copy itself. The call's delay
# slot, addiu $a2,$a2,-0x4acc (the format at 0x78b534), is pinned.
LYRIC_DROP_CALL, LYRIC_DROP_FMT = 0x53a02c, (0x53a030, 0x24c6b534)
# player_parsecover_thd snprintfs cp -f "/mnt/mmc/.downpic/<file name>.jpg" '/tmp/externpic.jpg' for system() when
# that pick exists. Its jalr snprintf becomes jal ringnav_cover_copy (onlinematch.c), which copies the file itself.
# The delay slot, addiu $a2,$a2,0x6954 (the format at 0x786954), is pinned.
COVER_PICK_CALL, COVER_PICK_FMT = 0x5215d4, (0x5215d8, 0x24c66954)
# airplaySetArtcoverInfo (HOOKS, coverflow_art.c ringnav_airplay_art) keeps its name as snprintf(0xa55988, 0x100,
# "%s/%s", "/tmp/dirairplay", name): the folder's addiu a3 (0x5bd2e8) and the format's addiu a2 (0x5bd2f0, the tail of
# "asset://%s/%s"). The AirPlay page sets that path's copy as the cover thread's type 1: player_set_coverinfo(0xa54080,
# 0, 1), its a2 (0x530278), the bal (0x530288) and a0 in the delay slot (0x53028c).
AIRPLAY_ART_WORDS = ((0x5bd2e8, 0x24e7f8fc), (0x5bd2f0, 0x24c68638), (0x530278, 0x24060001), (0x530288, 0x0411c40c),
                     (0x53028c, 0x26044080))
# The AirPlay receiver's reading of a request (docs/internals.md#airplay): a line that ends in a CR looked at the byte after it, the last
# line's too, and went on from past the end; the length a sender gives was taken whole into RAM.
AIRPLAY_REQUESTS = ((0x405990, 0x28c20011, 0x2cc20011),  # slti $v0, $a2, 0x11 -> sltiu $v0, $a2, 0x11: an Apple-Challenge that decodes to nothing has the length -1
                    (0x40463c, 0x10000005, 0x10000004),  # b 0x404654 -> b 0x404650: ANNOUNCE's lines
                    (0x404650, 0x00000000, 0x2406000a),  # nop -> addiu $a2, $zero, 0xa
                    (0x404660, 0x2406000a, 0x1445fff8),  # addiu $a2, $zero, 0xa -> bne $v0, $a1, 0x404644
                    (0x404664, 0x1445fff7, 0x26100001),  # bne $v0, $a1, 0x404644 -> addiu $s0, $s0, 1
                    (0x404668, 0x26100001, 0x12040003),  # addiu $s0, $s0, 0x1 -> beq $s0, $a0, 0x404678: the CR was the last byte
                    (0x40466c, 0x80640001, 0),  # lb $a0, 0x1($v1) -> nop
                    (0x404670, 0x2402000a, 0x80650001),  # addiu $v0, $zero, 0xa -> lb $a1, 1($v1)
                    (0x404674, 0x10820021, 0x10a60021),  # beq $a0, $v0, 0x4046fc -> beq $a1, $a2, 0x4046fc
                    (0x4053b0, 0x10000005, 0x10000004),  # b 0x4053c8 -> b 0x4053c4: SET_PARAMETER's lines, the same
                    (0x4053c4, 0x00000000, 0x2405000a),  # nop -> addiu $a1, $zero, 0xa
                    (0x4053d4, 0x2405000a, 0x1444fff8),  # addiu $a1, $zero, 0xa -> bne $v0, $a0, 0x4053b8
                    (0x4053d8, 0x1444fff7, 0x26100001),  # bne $v0, $a0, 0x4053b8 -> addiu $s0, $s0, 1
                    (0x4053dc, 0x26100001, 0x12060003),  # addiu $s0, $s0, 0x1 -> beq $s0, $a2, 0x4053ec
                    (0x4053e0, 0x80640001, 0),  # lb $a0, 0x1($v1) -> nop
                    (0x4053e4, 0x2402000a, 0x80640001),  # addiu $v0, $zero, 0xa -> lb $a0, 1($v1)
                    (0x4053e8, 0x10820046, 0x10850046),  # beq $a0, $v0, 0x405504 -> beq $a0, $a1, 0x405504
                    # The header scanner advances $s5 before testing the end. Both the LF and CR branches
                    # keep the previous byte's address in $a0. Neither delay slot reads the next byte.
                    (0x406614, 0x00000000, 0x26a4ffff),  # addiu $a0, $s5, -1
                    (0x406628, 0x02a02025, 0x2406000a),  # li $a2, 10
                    (0x40662c, 0x2406000a, 0x1445fff8),  # bne $v0, $a1, 0x406610
                    (0x406630, 0x1445fff7, 0x26b50001),  # addiu $s5, $s5, 1
                    (0x406634, 0x26b50001, 0x12a7ffc0),  # beq $s5, $a3, 0x406538
                    (0x406638, 0x80850001, 0x26a4ffff),  # addiu $a0, $s5, -1
                    (0x40663c, 0x2402000a, 0x80850001),  # addiu $v0, $zero, 0xa -> lb $a1, 1($a0)
                    (0x406640, 0x10a20035, 0x10a60035),  # beq $a1, $v0, 0x406718 -> beq $a1, $a2, 0x406718
                    (0x4066e8, 0x02202025, 0x001715c2),  # move $a0, $s1 -> srl $v0, $s7, 23: Content-Length: 8 MB and more
                    (0x4066ec, 0x0320f809, 0x14400008),  # jalr $t9 -> bnez $v0, 0x406710: ends the connection
                    (0x4066f0, 0x02e02825, 0x02202025),  # move $a1, $s7 -> move $a0, $s1
                    (0x4066f4, 0x8fbc0018, 0x0320f809),  # lw $gp, 0x18($sp) -> jalr $t9
                    (0x4066f8, 0x14400078, 0x02e02825),  # bnez $v0, 0x4068dc -> move $a1, $s7
                    (0x4066fc, 0x00408825, 0x8fbc0018),  # move $s1, $v0 -> lw $gp, 0x18($sp)
                    (0x406700, 0x8f848020, 0x14400076),  # lw $a0, -0x7fe0($gp) -> bnez $v0, 0x4068dc
                    (0x406704, 0x8f9980a4, 0x00408825),  # lw $t9, -0x7f5c($gp) -> move $s1, $v0
                    (0x406708, 0x041104fb, 0),  # bal 0x407af8 -> nop
                    (0x40670c, 0x248454a0, 0))  # addiu $a0, $a0, 0x54a0 -> nop
# remove_file snprintfs rm -rf "<folder>" for system(). Its jalr snprintf becomes jal ringnav_folder_rm
# (folder_delete.c), which single-quotes the path. The delay slot, addiu $a2,$a2,0x7cd8 (the format at 0x787cd8), is pinned.
FOLDER_RM_CALL, FOLDER_RM_FMT = 0x503af0, (0x503af4, 0x24c67cd8)
# The AirPlay receiver's own name server walks as many questions as a packet says it has, wherever that led (docs/internals.md#airplay).
AIRPLAY_QUERIES = (
    # The return from recv must include the 12-byte header. $s5 leaves room for type and class.
    (0x40e2a0, 0x1040ff99, 0x2c43000c),  # sltiu $v1, $v0, 12
    (0x40e2a4, 0x02e01025, 0x1460ff97),  # bnez $v1, 0x40e104
    (0x40e2ac, 0x95220000, 0x0122a821),  # addu $s5, $t1, $v0
    (0x40e2b0, 0x1440ff95, 0x95220000),  # lhu $v0, 0($t1)
    (0x40e2b4, 0x02e01025, 0x1440ff93),  # bnez $v0, 0x40e104
    (0x40e2e4, 0x0000a825, 0x26b5fffc),  # addiu $s5, $s5, -4
    # Walk the labels before matching a name. The stock five-label limit stays at 0x40e328.
    (0x40e2f8, 0x26c268dc, 0x1000000b),  # b 0x40e328
    (0x40e2fc, 0xafa200bc, 0x02804025),  # move $t0, $s4
    (0x40e324, 0x0000b025, 0x1000006f),  # b 0x40e4e4
    (0x40e32c, 0x02961021, 0x0115102b),  # sltu $v0, $t0, $s5
    (0x40e330, 0x240500c0, 0x1040ff74),  # beqz $v0, 0x40e104
    (0x40e338, 0x80420000, 0x91020000),  # lbu $v0, 0($t0)
    (0x40e33c, 0x10400069, 0x1040000c),  # beqz $v0, 0x40e370
    (0x40e340, 0x24460001, 0x25080001),  # addiu $t0, $t0, 1
    (0x40e344, 0x304200c0, 0x2c430040),  # sltiu $v1, $v0, 64
    (0x40e348, 0x10450072, 0x10600005),  # beqz $v1, 0x40e360
    (0x40e34c, 0x8f9980ac, 0x2c4300c0),  # sltiu $v1, $v0, 192
    (0x40e354, 0x02c6b021, 0x01024021),  # addu $t0, $t0, $v0
    (0x40e358, 0x8f858020, 0x1000ff6a),  # b 0x40e104
    (0x40e35c, 0x24040001, 0x00000000),  # nop
    # A compression pointer needs its second byte. Reserved label forms end the search.
    (0x40e360, 0x8f9980ac, 0x1460ff68),  # bnez $v1, 0x40e104
    (0x40e364, 0x0411e60a, 0x0115102b),  # sltu $v0, $t0, $s5
    (0x40e368, 0x24a568f8, 0x1040ff66),  # beqz $v0, 0x40e104
    (0x40e36c, 0x00003025, 0x25080001),  # addiu $t0, $t0, 1
    # Save the next position over the old debug string. Match only a literal first label.
    (0x40e370, 0x8fbc0018, 0x92960000),  # lbu $s6, 0($s4)
    (0x40e374, 0x24040001, 0x26c2ffff),  # addiu $v0, $s6, -1
    (0x40e378, 0x8f9980ac, 0x2c42003f),  # sltiu $v0, $v0, 63
    (0x40e37c, 0x0411e604, 0x10400059),  # beqz $v0, 0x40e4e4
    (0x40e380, 0x8fa500c0, 0xafa800bc),  # sw $t0, 188($sp)
    (0x40e384, 0x1000ff5f, 0x1000ffdf),  # b 0x40e304
    (0x40e388, 0x8fbc0018, 0x00000000),  # nop
    # On a miss, skip the four bytes after the name and count down the remaining questions.
    (0x40e39c, 0x1440ffe1, 0x14400051),  # bnez $v0, 0x40e4e4
    (0x40e4e4, 0x26c70001, 0x8fb400bc),  # lw $s4, 188($sp)
    (0x40e4e8, 0x24e70004, 0x26940004),  # addiu $s4, $s4, 4
    (0x40e4ec, 0x26b50001, 0x2631ffff),  # addiu $s1, $s1, -1
    (0x40e4f0, 0x16b1ff83, 0x1620ff8d),  # bnez $s1, 0x40e328
    (0x40e4f4, 0x0287a021, 0x02804025),  # move $t0, $s4
)
# The encoder thread's ts_read call (jalr $t9) becomes jal ringnav_ts_read, which makes the wheel's
# ticks from the samples (playback.c wheel_sample).
WHEEL_TS_READ = (0x63c9fc, 0x0320f809)
# alac_decode_frame in the AirPlay receiver: a packet can carry its own number of samples. Stock decoded that many into buffers made for
# one frame, and any other number than the frame's ended it (docs/internals.md#airplay).
# player_put_packet marks the buffer ready even after a short or skipped packet. Clear the negotiated
# frame before the channel split. The store in the branch-likely slot only runs inside the frame.
# The first readbits call is local and uses no $t9, leaving its two setup words for the split.
AIRPLAY_FRAMES = ((0x40af90, 0x00e06025, 0x90ab0000),  # lbu $t3, 0($a1)
                  (0x40afc8, 0xac800004, 0x8c91002c),  # lw $s1, 44($a0)
                  (0x40afd0, 0x8c91002c, 0x70511002),  # mul $v0, $v0, $s1
                  (0x40afd4, 0x90ab0000, 0x000b5942),  # srl $t3, $t3, 5
                  (0x40afdc, 0x70511002, 0x00c21821),  # addu $v1, $a2, $v0
                  (0x40afe0, 0xac850004, 0xace20000),  # sw $v0, 0($a3)
                  (0x40afe4, 0x000b5942, 0x2463fffc),  # addiu $v1, $v1, -4
                  (0x40afe8, 0x116000a5, 0x0066102b),  # sltu $v0, $v1, $a2
                  (0x40afec, 0xace20000, 0x5040fffd),  # beqzl $v0, 0x40afe4
                  (0x40aff0, 0x24020001, 0xac600000),  # sw $zero, 0($v1)
                  (0x40aff4, 0x15620096, 0x116000a2),  # beqz $t3, 0x40b280
                  (0x40aff8, 0x00000000, 0xac850004),  # sw $a1, 4($a0)
                  (0x40affc, 0x8f998020, 0x15620094),  # bne $t3, $v0, 0x40b250 ($v0 is 1 on loop exit)
                  (0x40b000, 0x2739a6e0, 0),  # nop
                  (0x40baa8, 0x8fc40010, 0x0222202b),  # lw $a0, 0x10($fp) -> sltu $a0, $s1, $v0: stereo: more samples than the frame has?
                  (0x40baac, 0x00408825, 0x1480fde8),  # move $s1, $v0 -> bnez $a0, 0x40b250: then the packet is left out
                  (0x40bab4, 0x70822002, 0x00408825),  # mul $a0, $a0, $v0 -> move $s1, $v0
                  (0x40bab8, 0xad840000, 0),  # sw $a0, 0x0($t4) -> nop: the frame keeps its size for player_play's assert
                  (0x40be34, 0x8fc40010, 0x0222202b),  # lw $a0, 0x10($fp) -> sltu $a0, $s1, $v0: mono, the same
                  (0x40be38, 0x00408825, 0x1480fd05),  # move $s1, $v0 -> bnez $a0, 0x40b250
                  (0x40be40, 0x70822002, 0x00408825),  # mul $a0, $a0, $v0 -> move $s1, $v0
                  (0x40be48, 0xad840000, 0))  # sw $a0, 0x0($t4) -> nop
# Smart Wi-Fi (smart_wifi.c smart_ready): networkStart and networkStop act only when initNetworkModule's
# type, the unnamed word NET_TYPE (patch/offsets.inc), is 2: lw $v1,0x5d14($v0) off GOT page 0xa50000;
# li $v0,2.
NET_TYPE_READS = ((0x5c58ac, 0x8c435d14), (0x5c58b0, 0x24020002), (0x5c5bb8, 0x8c435d14), (0x5c5bbc, 0x24020002))
# The AirPlay receiver ended itself over a session it can't play: SETUP with no ANNOUNCE before it, a second SETUP, or a format with numbers
# missing or other than 16 bits at 44.1 kHz. It answers 400 now (docs/internals.md#airplay).
AIRPLAY_SETUP = ((0x4048c4, 0x2406000a, 0x1040001d),  # addiu $a2, $zero, 0xa -> beqz $v0, 0x40493c: ANNOUNCE's format: a number that isn't there leaves the answer 400
                 (0x4048cc, 0x00002825, 0x2406000a),  # move $a1, $zero -> addiu $a2, $zero, 0xa
                 (0x4048d0, 0x8f998310, 0x00002825),  # lw $t9, -0x7cf0($gp) -> move $a1, $zero
                 (0x4048d4, 0x0320f809, 0x8f998310),  # jalr $t9 -> lw $t9, -0x7cf0($gp)
                 (0x4048d8, 0x00402025, 0x0320f809),  # move $a0, $v0 -> jalr $t9
                 (0x4048dc, 0x8fbc0010, 0x00402025),  # lw $gp, 0x10($sp) -> move $a0, $v0
                 (0x4048e0, 0xae020000, 0x8fbc0010),  # sw $v0, 0x0($s0) -> lw $gp, 0x10($sp)
                 (0x4048e8, 0x1650fff3, 0x1650fff2),  # bne $s2, $s0, 0x4048b8 -> bne $s2, $s0, 0x4048b4
                 (0x4048ec, 0x8f998460, 0xae02fffc),  # lw $t9, -0x7ba0($gp) -> sw $v0, -4($s0)
                 (0x404c98, 0x00402025, 0x8e630030),  # move $a0, $v0 -> lw $v1, 0x30($s3): SETUP: the sample size
                 (0x404c9c, 0x8f998354, 0x8e650050),  # lw $t9, -0x7cac($gp) -> lw $a1, 0x50($s3): and the rate
                 (0x404ca4, 0x0320f809, 0x38630010),  # jalr $t9 -> xori $v1, $v1, 0x10
                 (0x404ca8, 0x2405003d, 0x38a5ac44),  # addiu $a1, $zero, 0x3d -> xori $a1, $a1, 0xac44
                 (0x404cac, 0x2406000a, 0x00a32825),  # addiu $a2, $zero, 0xa -> or $a1, $a1, $v1
                 (0x404cb0, 0x8fbc0018, 0x14a00019),  # lw $gp, 0x18($sp) -> bnez $a1, 0x404d18: not 16 bits at 44100 Hz: 400
                 (0x404cb4, 0x00002825, 0x2406000a),  # move $a1, $zero -> addiu $a2, $zero, 0xa: $a1 is 0 here
                 (0x404cc0, 0x24440001, 0x2444000c),  # addiu $a0, $v0, 0x1 -> addiu $a0, $v0, 0xc: past timing_port=, without strchr
                 (0x408774, 0x8f848020, 0x24030001),  # lw $a0, -0x7fe0($gp) -> addiu $v1, $zero, 1: rtp_setup with a stream open: no port, so SETUP answers 400
                 (0x408778, 0x8f998058, 0x1000fff5),  # lw $t9, -0x7fa8($gp) -> b 0x408750
                 (0x40877c, 0xafa600e0, 0x00008025))  # sw $a2, 0xe0($sp) -> move $s0, $zero
# English labels renamed, as an iPod words them: Now Playing More's queue, which stock calls "Playlists"
# (player_playlist, used nowhere else); the Library's plural categories; settings rows in title case
# and plain words; the Lock screen help; and Baidu without its (BETA).
LABELS = tuple((k.encode(), o.encode(), n.encode()) for k, o, n in (
    ('msg_playlistfull', 'Playlist Is Full', 'Could not create playlist'),
    ('player_playlist', 'Playlists', 'Queue'), ('system_powermanager', 'Idle', 'Power'),
    ('powerm_deep_off', 'standby/shutdown', 'Standby'),
    ('local_recentplay', 'Recent', 'Recently Played'), ('recentplay', 'Recent', 'Recently Played'),
    ('local_songer', 'Artist', 'Artists'), ('local_album', 'Album', 'Albums'),
    ('local_allsongs', 'All Songs', 'Songs'), ('local_playlist', 'Playlist', 'Playlists'),
    ('local_fav', 'My Fav', 'Favourites'), ('fav', 'My Fav', 'Favourites'),
    ('playset_bootvol', 'Default Vol', 'Default Volume'),
    ('playset_covermode', 'Enlarged album art(10s wait)', 'Enlarged Album Art'),
    ('playset_filter', 'Digital filters', 'Digital Filters'),
    ('playset_memplay', 'Memory playback', 'Memory Playback'),
    ('playset_noplay', 'Headphones required for playback', 'Require Output'),
    ('replaygain_track', 'Audio', 'Song'),
    ('small_playset', 'Playback Setting', 'Playback'), ('small_sysset', 'System Setting', 'System'),
    ('system_wifiset', 'Wireless Setting', 'Wireless'), ('system_display', 'Display setting', 'Display'),
    ('system_netservice', 'Network Service', 'Network Services'), ('system_time', 'Date and time', 'Date & Time'),
    ('netservice_wifitrans', 'Wi-Fi file transfer', 'Wi-Fi File Transfer'),
    ('system_keylock', 'Buttons lock', 'Buttons Lock'), ('system_keytone', 'Key tone', 'Key Tone'),
    ('system_carmode', 'In-Vehicle mode', 'In-Vehicle Mode'), ('system_reset', 'Reset settings', 'Backup & Reset'),
    ('reset_initset', 'Reset only settings', 'Reset Settings Only'),
    ('reset_factory', 'Full factory reset', 'Full Factory Reset'),
    ('display_lighttime', 'Screen off time', 'Screen Off Time'), ('display_screenlock', 'Lock screen', 'Lock Screen'),
    ('screenlock_timeshow', 'Lockscreen Time Display', 'Show Time'),
    ('screenlock_about', 'Custom lock screen', 'Custom Lock Screen'),
    ('screenlock_info1', '1.Custom lock screen:Images must be stored in "lockscreenimage" folder,located in root folder of micro SD card;',
     '1. Put the pictures in a folder named "lockscreenimage" at the top of the card.'),
    ('screenlock_info2', '2.Supports PNG and JPG，resolution exactly 375 x 320，under 1MB;',
     '2. PNG or JPG, exactly 375 x 320 pixels, under 1 MB each.'),
    ('screenlock_info3', '3.Maximum of 5 images in folder.', '3. Up to 5 pictures.'),
    ('about_sn', 'Serial number', 'Serial Number'), ('about_version', 'FW. Version', 'Version'),
    ('list_baidu', 'Baidu Netdisk(BETA)', 'Baidu Netdisk'), ('msg_poweroff', 'Confirm Shutdown?', 'Shut Down?'),
    ('msg_lowarn', 'Line Out sets max volume,continue?', 'Line Out sets max volume, continue?'),
    ('msg_noheadset', 'Playback is disabled without headphones.Please insert headphones.',
     'Playback is disabled without headphones. Please insert headphones.'),
    ('msg_no_storage', "Storage is full.Some songs couldn't be added.", "Storage is full. Some songs couldn't be added."),
    ('msg_actionnotsupport', 'Non-local songs,not currently supported', 'Non-local songs, not currently supported'),
    ('system_prove', 'Technical Proof', 'Certification'),  # Settings' FCC ID row, in plain words
    ('genre', 'Genres', 'Genre'), ('player_era', 'Era', 'Year'), ('batch_addplaylist', 'Add to playlist', 'Add to Playlist'),
    ('msg_importplaylist', 'Import Playlist?', 'Import Playlists?'),  # it imports the whole folder
    ('scan_startscan', 'Scanning', 'Scan')))  # Scan specified folders' button; wifi_scan keeps its "Scanning"

# Wi-Fi transfer's web page (stock thttpd on :8888): in English, an Upload Folder button, and a folder,
# picked or dropped, keeps its tree: each file names its folder, and q2cgi's upload makes it and its parents.
# The formats Q2 Pod's pages read, and videos and books, are allowed too.
WEB = {
  'usr/share/web/index.html': [
    ('山灵音乐', 'Shanling Q2'),
    ('<meta charset="utf-8">', '<meta charset="utf-8"><script>if(top!==self){stop();document.documentElement.remove()}</script>'),
    ('支持音频格式:ISO,DFF,DSF,APE,FLAC,AIF,AIFF,WAV,M4A,AAC,MP2,AC3,DTS,MP3,OGG,WMA,CUE,M3U,M3U8<br/>图片格式:PNG,JPG,JPEG<br/>歌词格式:LRC<br/>固件升级包:BIN',
     'Audio: ISO, DFF, DSF, APE, FLAC, AIF, AIFF, WAV, M4A, M4B, AAC, MP2, AC3, DTS, MP3, OGG, WMA, CUE, M3U, M3U8<br/>'
     'Pictures: PNG, JPG, JPEG<br/>Lyrics: LRC<br/>Videos: MP4, M4V, MKV, WEBM, AVI, MOV, MPG, MPEG, WMV, FLV, TS, M2TS, 3GP, OGV<br/>Books: TXT, EPUB, MOBI, PRC'),
    ('''上传文件
          <input id="fileupload" type="file" name="files[]" multiple>
        </button>''', '''Upload Files
          <input id="fileupload" type="file" name="files[]" multiple>
        </button>
        <button type="button" class="btn btn-primary fileinput-button" id="upload-folder">
          <span class="glyphicon glyphicon-folder-open"></span> Upload Folder
          <input id="folderupload" type="file" name="files[]" multiple webkitdirectory>
        </button>'''),
    ('创建文件夹', 'New Folder'), ('返回上一级', 'Up'), ('正在进行文件上传', 'Uploading'), ('新建文件夹', 'New Folder'),
    ('请输入要创建的文件夹的名称:', 'Folder name:'), ('取消', 'Cancel'), ('移动项目', 'Move'), ('请输入此项的新位置:', 'New location:'),
    ('<p class="edit">', '<p>')],  # stock's click-to-rename posts to a `move` neither stock nor q2cgi has
  'usr/share/web/js/index.js': [
    ('"LRC","BIN"];', '"LRC","BIN","M4B","MP4","M4V","MKV","WEBM","AVI","MOV","MPG","MPEG","WMV","FLV","TS","M2TS","3GP","OGV","TXT","EPUB","MOBI","PRC"];'),
    ('''  $("#upload-file").click(function(event) {
    $("#fileupload").click();
  });
''', '''  $("#upload-file").click(function(event) {
    $("#fileupload").click();
  });
  $("#upload-folder").click(function(event) {
    $("#folderupload").click();
  });
'''),
    ('$("#fileupload").click(function(event) {', '$("#fileupload, #folderupload").click(function(event) {'),
    ('    dropZone: $(document),', '    fileInput: $("#fileupload, #folderupload"),\n    dropZone: $(document),'),
    ('''      var file = data.files[0];
      if(_isValidFileType(file.name)) {
        data.formData = {
          path: _path
        };
        data.context = $(tmpl("template-uploads", {
          path: _path + file.name
        })).appendTo("#uploads");''', '''      var file = data.files[0];
      // a dropped folder's files carry relativePath ("Album/CD1/"), a picked one's webkitRelativePath ("Album/CD1/01.flac")
      var dir = _path + (file.relativePath || (file.webkitRelativePath || "").replace(/[^\\/]*$/, ""));
      if (dir != _path && file.name.charAt(0) == ".")
        return;  // .DS_Store, macOS's ._ copies
      if(_isValidFileType(file.name)) {
        data.formData = {
          path: dir
        };
        data.context = $(tmpl("template-uploads", {
          path: dir + file.name
        })).appendTo("#uploads");'''),
    ('"无法获取列表内容 - \\""', '"Can\'t list \\""'),
    ('"无法创建\\"" + name + "\\"到\\""', '"Can\'t create \\"" + name + "\\" in \\""'), ('"无法移动\\""', '"Can\'t move \\""'), ('"\\"到\\""', '"\\" to \\""'),
    ('"无效的命名 - \'\'"', '"Invalid name - \'\'"'), ('"你确定要删除吗?"', '"Delete this item?"'),
    ('"没有权限删除\\""', '"Not allowed to delete \\""'), ('"无法删除\\""', '"Can\'t delete \\""'),
    ('"没有权限上传内容到\\""', '"Not allowed to upload to \\""'), ('"不支持上传此类型文件 - \\""', '"Unsupported file type - \\""'),
    ('"上传文件失败 \\"" + file.name + "\\" to \\"" + _path', '"Can\'t upload \\"" + file.name + "\\" to \\"" + data.formData.path'),
    ('"没有权限添加内容到\\""', '"Not allowed to add to \\""'), ('"新建文件夹"', '"New Folder"'),
    ('"没有权限移动内容到此目录 - \\""', '"Not allowed to move to \\""'), ('"当前已是顶级目录"', '"Already at the top folder"'),
    # the breadcrumb: a folder's name is text there, as the listing's templates ({%=, which escapes) have it
    ("""'<li data-path="' + subpath + '"><a style="cursor:pointer">' + components[i] + '</a></li>'""",
     """'<li data-path="' + tmpl.encode(subpath) + '"><a style="cursor:pointer">' + tmpl.encode(components[i]) + '</a></li>'"""),
    ("""'<li class="active">' + components[components.length - 1] + '</li>'""",
     """'<li class="active">' + tmpl.encode(components[components.length - 1]) + '</li>'"""),
    ('//去掉后面的/', '// drop the trailing /'), ('//得到上一级目录，/结束', '// the parent folder, ending in /')],
  'usr/share/web/js/jquery.fileupload.js': [
    # q2cgi saves the multipart filename as sent. encodeURI turns spaces into literal %20 on the card.
    ('encodeURI(file.uploadName || file.name)', 'file.uploadName || file.name'),
    # A dropped folder's entries: Chromium's readEntries gives at most 100 a call, so read until it gives none.
    ('''                dirReader.readEntries(function (entries) {
                    that._handleFileTreeEntries(
                        entries,
                        path + entry.name + '/'
                    ).done(function (files) {
                        dfd.resolve(files);
                    }).fail(errorHandler);
                }, errorHandler);''', '''                var all = [], readEntries = function () {
                    dirReader.readEntries(function (entries) {
                        if (entries.length) {
                            all = all.concat(Array.prototype.slice.call(entries));
                            return readEntries();
                        }
                        that._handleFileTreeEntries(
                            all,
                            path + entry.name + '/'
                        ).done(function (files) {
                            dfd.resolve(files);
                        }).fail(errorHandler);
                    }, errorHandler);
                };
                readEntries();''')]}

def patch_web(path, data):
    text = data.decode()
    for old, new in WEB[path]:
        check(old in text, f'Unexpected {path}: {old[:40]!r}')
        text = text.replace(old, new)
    check(not CJK.search(text), f'Chinese left in {path}')
    return text.encode()

# Stock's UI assets carry Chinese text (docs/internals.md#english), most of it designers' placeholders that
# stock replaces, but some shows through in every language (Search's tabs, Now Playing's info labels, Folder's
# title, Quick Settings' row names, the test-mode pages). Every Chinese text in them is given in English
# (english_ui); a per-asset entry wins over the shared one. The T9 keyboard, whose only Chinese is its keys,
# gets its own pages instead (t9_layout).
CJK = re.compile('[\u3000-\u9fff\uff00-\uffef]')
ENGLISH = {
    '文件夹': 'Folder', '正在播放': 'Now Playing', '本地音乐': 'Library', '更多': 'More', 'AB复读': 'A-B Repeat',
    '倍速': 'Speed', '*仅对含48KHz以下有效': '*Only for 48 kHz and below', '无歌词': 'No lyrics', '专辑': 'Album',
    '风格': 'Genre', '大小': 'Size', '年代': 'Year', '编码': 'Format', '位深': 'Bit Depth', '比特率': 'Bit Rate',
    '采样率': 'Sample Rate', '位置': 'Location', '流媒体': 'Streaming', '自动扫描音乐': 'Auto Scan',
    '立即更新曲库': 'Update Library Now', '指定文件夹扫描': 'Scan Folders', '确认': 'OK', '确定': 'OK',
    '取消': 'Cancel', '单曲': 'Songs', '歌手': 'Artists', '蓝牙': 'Bluetooth', '按键锁': 'Key Lock',
    '低增益': 'Low Gain', 'USB存储': 'USB Storage', '播放设置': 'Playback', '设置': 'Settings',
    '自定义': 'Custom', '重置': 'Reset', '在浏览器输入以下网址:': 'Open this address in a browser:',
    '下载中': 'Downloading', '已下载': 'Downloaded', '百度网盘': 'Baidu Netdisk', '退出登录': 'Sign Out',
    '登录': 'Sign In', '请使用百度网盘或百度App扫码登录': 'Scan with the Baidu app to sign in',
    '百度加密技术保护您的隐私安全': 'Baidu encryption protects your privacy',
    '蓝牙定频测试,请操作电脑连接': 'Bluetooth RF test: connect from a computer', '按下一曲退出': 'Press Next to exit',
    '亮度测试': 'Brightness Test', '下一步': 'Next', '蓝牙测试': 'Bluetooth Test', '右': 'Right', '左': 'Left',
    '下': 'Down', '上': 'Up', '左滑': 'Swipe Left', '右滑': 'Swipe Right', '按键测试': 'Key Test',
    '耳机输出测试': 'Headphone Test', '请插单端耳机': 'Plug in single-ended headphones',
    '播放(男左女右)': 'Play (left male, right female)', '蓝牙接收测试': 'Bluetooth Receiver Test', '完成': 'Done',
    '电池检测': 'Battery Test', '当前电量：': 'Battery:', '充电状态：': 'Charging:', 'TF测试': 'microSD Test',
    '触摸测试': 'Touch Test', 'wifi测试': 'Wi-Fi Test', '太阳之子': 'Album', '周杰伦': 'Artist',
    '播放全部': 'Play All', '导入歌单': 'Import Playlists', '导出歌单': 'Export Playlists', '测试歌单': 'Playlist',
    '共0首': '0 songs',
}
ENGLISH_IN = {'testmode/test_key.bin': {'中': 'Centre'},
              'dialog/search_dialog.bin': {'专辑': 'Albums', '风格': 'Genres'}}

# The T9 keyboard (stock's kb_default_t9, every text box's), rebuilt page by page: three rows of four keys
# (five on the symbols page) over the inset bottom row, which clears the screen's rounded corners as stock's
# did. Stock's 40 px candidate strip is hidden and its rows grow to 60 px over the whole keyboard, the last
# ending where stock's did; with a Chinese pack language.c puts the strip and stock's 50 px rows back, as
# pinyin shows its candidates there (t9_strip). The letter pages' EN key, which opened pinyin in stock and was
# a second case key here, goes: the arrow is the one case key. The letter pages' @?%, _ and . keys and the 123
# page's +- and */ keys go, their characters on the symbols page, which keeps every stock group (its \&*/ key's
# name now has the & its label shows); the letter pages' top-left key types . @ _ - and the 123 page's bottom
# row is ., abc and space (stock's: abc, sym, space). Each key is a stock image key (its bg_image names it), a
# page key (name, label) or a key named as stock names one, its label the name past opt:. The pinyin page keeps
# its key:2 to key:9 and its own key back to lower case. A stock keyboard with other keys than T9_STOCK's (each
# button's name and label, page by page, hashed) is refused, as these pages would drop them.
T9_STOCK = 'd821844ed1466ad7215b66b3a3a754d111ae799667b5321dfc2f8a3fa007923f'
T9_ROWS, T9_H, T9_W = (4, 68, 132, 196), 60, 375
T9_PAGES = {
    'lower': (('opt:.@_-', 'opt:abc', 'opt:def', 'keyboard_del'),
              ('opt:ghi', 'opt:jkl', 'opt:mno', 'keyboard_lower'),
              ('opt:pqrs', 'opt:tuv', 'opt:wxyz', 'keyboard_enter'),
              (('page:symbol', 'sym'), ('page:symnum', '123'), 'keyboard_space')),
    'upper': (('opt:.@_-', 'opt:ABC', 'opt:DEF', 'keyboard_del'),
              ('opt:GHI', 'opt:JKL', 'opt:MNO', 'keyboard_upper'),
              ('opt:PQRS', 'opt:TUV', 'opt:WXYZ', 'keyboard_enter'),
              (('page:symbol', 'sym'), ('page:symnum', '123'), 'keyboard_space')),
    'symnum': (('1', '2', '3', 'keyboard_del'),
               ('4', '5', '6', '0'),
               ('7', '8', '9', 'keyboard_enter'),
               ('.', ('page:lower', 'abc'), 'keyboard_space')),
    'symbol': (('opt:<=>', 'opt:()|', 'opt:[]_', 'opt:{}~', 'keyboard_del'),
               ('opt:!?%', 'opt:\\&*/', 'opt:«»', 'opt:$@#', 'opt:.,'),
               ('opt:^"', "opt:'`", 'opt:+-', 'opt::;', 'keyboard_enter'),
               (('page:lower', 'abc'), ('page:symnum', '123'), 'keyboard_space')),
    'chinese': (('opt:.@_-', ('key:2', 'ABC'), ('key:3', 'DEF'), 'keyboard_del'),
                (('key:4', 'GHI'), ('key:5', 'JKL'), ('key:6', 'MNO'), ('page:lower', 'abc')),
                (('key:7', 'PQRS'), ('key:8', 'TUV'), ('key:9', 'WXYZ'), 'keyboard_enter'),
                (('page:symbol', 'sym'), ('page:symnum', '123'), 'keyboard_space')),
}
T9_BOTTOM = 55, 266, (68, 68, 120)  # the inset row's x, width and keys' widths, stock's
# A Japanese pack's keyboard, ui/kb_kana.bin: kb_default_t9's tree with the kana pages after T9_PAGES', its root
# still named kb_default_t9. The load hook (navigation.c ringnav_ui_load) opens it in kb_default_t9's place only when
# the language in use is Japanese (language.c language_ja), so no other language loads its pages; language.c starts
# it on 'kana' and the capitals' arrow leads there. A page a row of the kana table, so no kana takes a second press of
# a key and nothing waits on a timer. Each page is four rows of five keys across, the symbols page's size. Rows 1 and
# 2 are its set's row keys, page keys labelled with each row's first kana (the marked set's last is 123); row 3 is the
# page's own row, a key a character, which types it on one press, as the 123 page's digits do (stock's click commits
# a plain key's name, 0x5f49d0), and the page stays; row 4 is the row's toggle, a page key labelled with the first
# kana of the row it opens (a row's voiced or small kana,
# the ー row from な, ま, ら and わ, and from those a plain row: KANA_FLIP), カナ (the
# same row in katakana; abc from katakana), space, delete and enter. Rows 1 and 2's keys and the toggle have Minimal's
# muted grey (SUDO_MUTED) for their label, so they read apart from the kana where every key has stock's one style
# (Classic paints its own, kb_paint_key); the glass's rounded corners hide the fourth row's outer corners, not their
# labels.
# KANA_ROWS' first ten rows are the plain set, the rest the marked; page i is 'kana' then kana1, kana2 and on, and
# katakana's 'kata', kata1 and on. KANA_FLIP: where the toggle goes from each row, by its first kana.
KANA_UI = 'kb_kana.bin'
KANA_ROWS = ('あいうえお', 'かきくけこ', 'さしすせそ', 'たちつてと', 'なにぬねの', 'はひふへほ', 'まみむめも', 'や「ゆ」よ',
             'らりるれろ', 'わをんー〜', 'がぎぐげご', 'ざじずぜぞ', 'だぢづでど', 'ばびぶべぼ', 'ぱぴぷぺぽ', 'ぁぃぅぇぉ',
             'っゃゅょゎ', 'ー、。・〜', '！？～ゐゑ')
KANA_FLIP = dict(zip('あかさたなはまやらわがざだばぱぁっー！', 'ぁがざだーばーっーーかさたははあやわわ'))


def kana_pages():
    """T9_KANA: the hiragana pages, then the katakana (hiragana's code points + 0x60; ヴヵヶヰヱ for ！？～ゐゑ). A key
    (name, label, 1) has the muted label."""
    kata = [''.join(chr(ord(c) + 0x60) if 'ぁ' <= c <= 'ゖ' else c for c in row) for row in KANA_ROWS[:-1]]
    heads = [row[0] for row in KANA_ROWS]
    pages = {}
    for script, rows, other in (('kana', KANA_ROWS, 'kata'), ('kata', (*kata, 'ヴヵヶヰヱ'), '')):
        name = [script + (str(i) if i else '') for i in range(len(rows))]
        row_keys = [(f'page:{n}', row[0], 1) for n, row in zip(name, rows)] + [('page:symnum', '123', 1)]
        for i, row in enumerate(rows):
            keys = row_keys[:10] if i < 10 else row_keys[10:]
            pages[name[i]] = (tuple(keys[:5]), tuple(keys[5:]), tuple(row),
                              (row_keys[heads.index(KANA_FLIP[heads[i]])],
                               (f'page:{other}{i or ""}', 'カナ') if other else ('page:lower', 'abc'),
                               'keyboard_space', 'keyboard_del', 'keyboard_enter'))
    return pages


T9_KANA = kana_pages()
T9_KANA_TEXT = {k[1] if isinstance(k, tuple) else k for rows in T9_KANA.values() for r in rows for k in r}


# Only one extra layout is loaded with English. Off keeps both original keyboards.
KEYBOARDS = {f'kb_{code}{"_full" if full else ""}.bin': (code == 'ja', code, full)
             for code in keyboards.CODES for full in (False, True)}
KEYBOARDS.update({KANA_UI: (True, '', False), 'kb_full.bin': (False, '', True), 'kb_full_kana.bin': (True, '', True)})


def t9_layout(root, kana=False, code='', full=False):
    """Stock's kb_default_t9 tree with the chosen letter pages, and with kana T9_KANA's after
    them. Its strip is hidden and stock's image keys keep their props."""
    from ipod import inc, walk
    check(root[2].get('name') == 'kb_default_t9' and [n[2].get('name') for n in root[3]] == ['candidates', 'panel'],
          'Unexpected T9 keyboard')
    strip, panel = root[3]
    pages = {page[2].get('name'): page for page in panel[3]}
    check(list(pages) == list(T9_PAGES) and pages['chinese'][2].get('lang') == 'zh_cn' and
          panel[2].get('self_layout') == 'default(x=0,y=40,w=100%,h=221)', 'Unexpected T9 pages')
    check(all([r[1] for r in page[3]] == [[0, 4, T9_W, 50], [0, 58, T9_W, 50], [0, 112, T9_W, 50],
                                          [T9_BOTTOM[0], 166, T9_BOTTOM[1], 50]] for page in panel[3]),
          'Unexpected T9 rows')
    keys = [(n[2].get('name'), n[2].get('text')) for n in walk(panel) if n[0] == 'button']
    check(sha(repr(keys).encode()) == T9_STOCK, 'Unexpected T9 keys')
    images = {}
    for n in walk(panel):
        if n[0] == 'button' and n[2].get('style:normal:bg_image'):
            images.setdefault(n[2]['style:normal:bg_image'], n[2])

    def key(spec, w=0, suffix=''):
        if spec in images:
            props = dict(images[spec])
            if spec in ('keyboard_upper', 'keyboard_lower'):
                props['name'] += suffix
        else:
            name, text, *muted = spec if isinstance(spec, tuple) else (spec, spec.removeprefix('opt:'))
            check(not name.startswith('keyboard_'), f'T9 has no {name} key')
            if len(text) == 1 and unicodedata.category(text) == 'Mn':
                text = '◌' + text  # show the position of a Thai or Arabic mark, type just the mark
            props = {'name': name, 'style': 's_btn_kb_item', 'text': text}
            # normal's and over's, both on stock's black key; a press keeps stock's white on its pressed colour
            props.update({f'style:{s}:text_color': f'#{inc("SUDO_MUTED"):06X}' for s in ('normal', 'over') if muted})
        return ['button', [0, 0, w, 0], props, []]

    def row(page, y, keys, bottom):
        gap = 2 if len(keys) > 5 and not bottom else 5
        suffix = page[5:] if page.startswith(('lower', 'upper')) else ''
        if bottom:
            x, w, widths = T9_BOTTOM
            if len(keys) > 3:
                x, w = 18, 339
                widths = {4: (68, 120, 68, 68), 5: (55, 60, 96, 54, 54) if keys[2] == 'keyboard_space' else (60, 96, 54, 54, 55),
                          6: (46, 46, 80, 46, 46, 50)}[len(keys)]
        elif len(keys) == 12 and keys[-1] == 'keyboard_del':
            # Stock's delete mark is 32 px across, wider than one of the twelve Russian letters.
            x, w, widths = 6, 363, (31, *(27,) * 10, 40)
        else:
            props = {'children_layout': f'default(c={len(keys)},r=1,xm=6,s={gap})'}
            return ['view', [0, y, T9_W, T9_H], props, [key(k, suffix=suffix) for k in keys]]
        check(len(keys) == len(widths) and sum(widths) + gap * (len(keys) - 1) == w, f'{page}: keyboard row width')
        props = {'visible': 'true', 'enable': 'true', 'children_layout': f'default(r=1,c=0,s={gap})'}
        return ['view', [x, y, w, T9_H], props, [key(k, kw, suffix) for k, kw in zip(keys, widths)]]

    layouts = keyboards.letter_pages(T9_PAGES, code, full)
    if code == 'ja':
        # A dedicated EN key even in hiragana. Keep the same row across script changes.
        for name, body in T9_KANA.items():
            flip, _, space, delete, enter = body[3]
            script = ('page:kata' + name[4:], 'カナ') if name.startswith('kana') else ('page:kana' + name[4:], 'かな')
            layouts[name] = (*body[:3], (('page:lower', 'EN'), flip, space, script, delete, enter))
    if code == 'zh':
        page = T9_PAGES['chinese']
        layouts['chinese'] = (page[0], (*page[1][:3], ('page:lower', 'EN')), page[2], page[3])
    for name, rows in {**layouts, **(T9_KANA if kana and not code else {})}.items():
        if name not in pages:
            pages[name] = copy.deepcopy(pages['lower'])
            pages[name][2]['name'] = name
            panel[3].append(pages[name])
        pages[name][3] = [row(name, y, r, name in layouts and y == T9_ROWS[-1]) for y, r in zip(T9_ROWS, rows)]
    strip[2]['visible'] = 'false'
    panel[1] = [0, 0, 100, T9_ROWS[-1] + T9_H + 4]
    panel[2]['self_layout'] = f'default(x=0,y=0,w=100%,h={panel[1][3]})'
    return root


def english_ui(rel, data):
    """rel's widgets' Chinese text in English. Each keyboard starts with the stock T9 tree.
    Keep kana and jamo on their respective keyboards."""
    from ipod import decode, encode, walk
    root = decode(data)
    check(encode(root) == data, f'{rel}: UI round trip differs')
    input_labels = set()
    if rel == 'kb_default_t9.bin' or rel in KEYBOARDS:
        options = KEYBOARDS.get(rel, (False, '', False))
        root = t9_layout(root, *options)
        if options[0]:
            input_labels = T9_KANA_TEXT | {'かな'}
        if options[1] == 'ko':
            input_labels = {chr(c) for c in range(0x3131, 0x3164)}
    for n in walk(root):
        props = n[2]
        text = props.get('text', '')
        if not CJK.search(text) or text in input_labels:
            continue
        if rel == 'systemset/screensaver_about.bin':  # Polish, with a full-width comma
            props['text'] = text.replace('，', ', ')
        else:
            props['text'] = ENGLISH_IN.get(rel, {}).get(text) or ENGLISH[text]
            props['tr_text'] = props['text']  # a language pack's line for it (language.c)
    check(not any(CJK.search(t) and t not in input_labels for t in (n[2].get('text', '') for n in walk(root))),
          f'Chinese left in {rel}')
    return encode(root)

# Fonts, the build's half of patch/script.c (docs/internals.md#themes, Scripts), down to classic_light_font:
# what the bundled faces keep of each script (FACE_RANGES), what stock's font gains (font_quotes,
# font_letters), and the faces' cuts and notices.

# The stock font (Arial merged with a CJK font) gives curly quotes the CJK em advance, a wide gap
# inside words wherever a tag has one; its cmaps map them to the straight glyphs instead. Its hearts
# mix too: the ratings' ♡ (CJK: smaller, higher, the em advance) is fitted to Arial's ♥ box, both a wider advance.
FONT = 'release/assets/default/raw/fonts/default.ttf'
QUOTES = {0x2018: 0x27, 0x2019: 0x27, 0x201c: 0x22, 0x201d: 0x22}

def font_bytes(font):
    out = io.BytesIO()
    font.save(out, reorderTables=False)
    return out.getvalue()

def font_quotes(data):
    """Map the curly quotes and fit the hollow heart to the filled one.
    Recalculate just the changed glyph here. Both final cuts recompute the font bounds."""
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(data), lazy=True, recalcTimestamp=False, recalcBBoxes=False)
    for table in font['cmap'].tables:
        if table.isUnicode():
            check(all(c in table.cmap for c in QUOTES.values()), 'Font without straight quotes')
            table.cmap.update({c: table.cmap[q] for c, q in QUOTES.items()})
    glyf, hmtx, cmap = font['glyf'], font['hmtx'], font.getBestCmap()
    check(not any(a <= u <= b for u in cmap for a, b in GLYPH_FALLBACK), 'Font maps a GLYPH_FALLBACK character')
    full, empty = glyf[cmap[0x2665]], glyf[cmap[0x2661]]
    check(not empty.isComposite() and empty.xMin == 2 and empty.yMax == 159, 'Unexpected ♡ glyph')
    sx, sy = (full.xMax - full.xMin) / (empty.xMax - empty.xMin), (full.yMax - full.yMin) / (empty.yMax - empty.yMin)
    empty.coordinates.transform(((sx, 0), (0, sy)))
    empty.coordinates.translate((full.xMin - round(empty.xMin * sx), full.yMin - round(empty.yMin * sy)))
    empty.coordinates.toInt()
    empty.recalcBounds(glyf)
    hmtx[cmap[0x2661]] = hmtx[cmap[0x2665]] = (hmtx[cmap[0x2665]][0] + 32, full.xMin)  # a gap between hearts
    return font_bytes(font)

FACE_RANGES = (       # what the two bundled faces keep of their sources: a row per script
    (0x20, 0x52f),    # Latin, Greek, Cyrillic
    (0x1ea0, 0x1ef9), # Vietnamese's letters with tone marks
    (0x2000, 0x21ff), # punctuation, arrows
)
# Letters stock's font lacks but can build from its own base letters and combining marks (font_letters):
# stock draws one font with no fallback, so they were left out on every screen. A row per script.
STOCK_LETTERS = (
    (0x1ea0, 0x1ef9),  # Vietnamese's letters with tone marks
    (0x1a0, 0x1a1),    # Ơ ơ
    (0x1af, 0x1b0),    # Ư ư
    (0x218, 0x21b),    # Ș ș Ț ț with the Romanian comma below
)
# Stock's combining marks have no advance: their ink is centred MARK_CX units left of the pen.
MARK_CX = -71
MARK_GAP, MARK_GAP_CAP = 16, 8  # a first mark above sits this far over a lowercase or a capital base's top
MARK_STACK = 3                  # a second mark stacked over the first
MARK_BESIDE = (-6, 12)          # a second mark beside the first: from its right edge, x in and y up; the grave mirrored, on its left
GRAVE_BESIDE = (-14, 24)        # the grave beside a circumflex: further in and higher, clear of the letter before it (đầu, Về)
MARK_TOP = 256                  # no mark above passes stock's own Â
HORN_ADVANCE = 14               # ơ ư: the horn widens its letter
DOT_Y = 24                      # the dot below ỵ sits this far right, under y's stem

def font_letters(data):
    """STOCK_LETTERS that stock's font (data) lacks, added: each a composite glyph of the plain base
    letter of its NFD (never stock's precomposed â ê ô ă, a different design from its ASCII and marks) and
    each mark, at an offset from the base's box; i under a mark above is dotless ı. A letter already in
    the font is left alone. head keeps its stock timestamp, as in font_quotes, and post keeps no glyph names (format
    3.0), which stb_truetype, finding glyphs by cmap's ids, never reads."""
    # ponytail: marks sit at fixed offsets from the base's box (stb_truetype reads no GPOS), tuned on stock
    # V1.36's font; a new base font needs them looked at again.
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import TTFont
    # As in font_quotes, each new glyph gets its own recalcBounds below.
    font = TTFont(io.BytesIO(data), recalcTimestamp=False, recalcBBoxes=False)
    glyf, hmtx, cmap = font['glyf'], font['hmtx'], font.getBestCmap()
    horn, dot, grave, circumflex, tilde = '\u031b', '\u0323', '\u0300', '\u0302', '\u0303'
    for m in (circumflex, dot):
        g = glyf[cmap[ord(m)]]
        check(g.xMin + g.xMax == 2 * MARK_CX, 'Unexpected combining marks')
    o_top = glyf[cmap[ord('o')]].yMax
    for cp in (u for lo, hi in STOCK_LETTERS for u in range(lo, hi + 1) if u not in cmap):
        base, *marks = list(unicodedata.normalize('NFD', chr(cp)))
        if base == 'i' and set(marks) - {horn, dot}: base = '\u0131'
        if any(ord(c) not in cmap for c in (base, *marks)): continue  # left to the check below
        name = cmap[ord(base)]
        b = glyf[name]
        top, cx, advance = b.yMax, (b.xMin + b.xMax) / 2 - MARK_CX, hmtx[name][0]
        pen, first = TTGlyphPen(glyf), None
        pen.addComponent(name, (1, 0, 0, 1, 0, 0))
        for m in marks:
            g = glyf[cmap[ord(m)]]
            if m == horn:
                x, y = advance, top - o_top
                advance += HORN_ADVANCE
            elif m == dot or m == '\u0326':
                x, y = cx + (DOT_Y if base == 'y' else 0), 0
            else:
                check(g.yMin > 0, f'No rule for U+{ord(m):04X}')  # what follows places a mark above
                if first is None:
                    x, y = cx, top + (MARK_GAP_CAP if base.isupper() else MARK_GAP) - g.yMin
                elif m != tilde and (first[0] == circumflex or base.isupper()):
                    # ponytail: Ằ's grave keeps the mirror, level with Ắ's acute: any higher it runs into the breve's horn
                    dx, dy = GRAVE_BESIDE if (m, first[0]) == (grave, circumflex) else MARK_BESIDE
                    x = first[4] - dx - g.xMax if m == grave else first[1] + dx - g.xMin
                    y = first[2] + dy - g.yMin
                else:
                    x, y = cx, first[3] + MARK_STACK - g.yMin
                y = min(y, MARK_TOP - g.yMax)
                if first is None: first = (m, x + g.xMax, y + g.yMin, y + g.yMax, x + g.xMin)
            pen.addComponent(cmap[ord(m)], (1, 0, 0, 1, round(x), round(y)))
        letter = f'uni{cp:04X}'
        glyf[letter] = glyph = pen.glyph()
        glyph.recalcBounds(glyf)
        hmtx[letter] = (advance, glyph.xMin)
        for table in font['cmap'].tables:
            if table.isUnicode(): table.cmap[cp] = letter
    check(all(u in font.getBestCmap() for lo, hi in STOCK_LETTERS for u in range(lo, hi + 1)), "Font without its letters' parts")
    font['post'].formatType = 3.0
    return font_bytes(font)

PLAY_MARK = 0x25b6

def play_mark(font):
    """U+25B6 drawn into font, a face without one: the mark before View Queue's playing title
    (row_layout.c stock_row_style), which a row could otherwise only show in stock's face. A triangle on
    the middle of the capitals, 78% of their height, its left edge a pixel in at a Classic row's size."""
    cap = font['OS/2'].sCapHeight
    x0, x1, y0, y1 = round(cap * .073), round(cap * .773), round(cap * .11), round(cap * .89)
    name, points = 'uni25B6', [(x0, y0), (x0, y1), (x1, (y0 + y1) // 2)]  # clockwise, as glyf's contours are
    def drawn(pen, points):
        pen.moveTo(points[0])
        for point in points[1:]: pen.lineTo(point)
        pen.closePath()
        return pen
    if 'CFF ' in font:
        from fontTools.pens.t2CharStringPen import T2CharStringPen
        cff = font['CFF '].cff
        top = cff.topDictIndex[0]
        pen = drawn(T2CharStringPen(x0 + x1 - top.Private.nominalWidthX, None), points[::-1])
        top.CharStrings.charStringsIndex.append(pen.getCharString(top.Private, cff.GlobalSubrs))
        top.CharStrings.charStrings[name] = len(top.CharStrings.charStringsIndex) - 1
        top.charset.append(name)
    else:
        from fontTools.pens.ttGlyphPen import TTGlyphPen
        font['glyf'][name] = drawn(TTGlyphPen(None), points).glyph()
    font['hmtx'][name] = (x0 + x1, x0)
    for table in font['cmap'].tables:
        if table.isUnicode(): table.cmap[PLAY_MARK] = name

def subset_font(src, family, ranges_macro, notice=None):
    """src given a play mark (play_mark), then cut to FACE_RANGES (its Latin, Vietnamese, Greek, Cyrillic
    and punctuation) and that mark, renamed family (its own name is the font's reserved name under OFL and GUST alike): the font's
    bytes and ranges_macro listing exactly what it keeps. notice, if any, goes in its description (name
    ID 10)."""
    from fontTools import subset
    from fontTools.ttLib import TTFont
    font = TTFont(src, recalcTimestamp=False)
    old = font['name'].getDebugName(1)
    label = ranges_macro.split('_')[0].title()
    have = sorted(u for u in font.getBestCmap() if any(a <= u <= b for a, b in FACE_RANGES))
    play_mark(font)
    have.append(PLAY_MARK)
    options = subset.Options()
    options.hinting = False  # stb_truetype, which draws the faces, runs no hints
    if notice: options.name_IDs.append(7)  # the trademark notice, as its licence asks
    sub = subset.Subsetter(options)
    sub.populate(unicodes=have)
    sub.subset(font)
    check(sorted(font.getBestCmap()) == have, f'{label} font subset lost characters')
    # A subset is a Modified Version: it may not carry the Reserved Font Name (its names; the notices
    # are the licence files FONT_NOTICES ships beside it)
    for rec in font['name'].names:
        if rec.nameID in (1, 3, 4, 6, 16, 17, 18, 21, 22):
            rec.string = str(rec).replace(old, family).replace(old.replace(' ', ''), family.replace(' ', ''))
            check(old.split()[0] not in str(rec), f'{label} font name {rec.nameID} keeps {old.split()[0]}')
    if notice:
        font['name'].setName(notice, 10, 3, 1, 0x409)
    if 'CFF ' in font:  # the outlines' own names (PostScript FontName, FullName, FamilyName)
        cff = font['CFF '].cff
        top = cff.topDictIndex[0]
        cff.fontNames = [n.replace(old, family).replace(old.replace(' ', ''), family.replace(' ', '')) for n in cff.fontNames]
        for key in ('FullName', 'FamilyName'):
            setattr(top, key, getattr(top, key).replace(old, family).replace(old.replace(' ', ''), family.replace(' ', '')))
        check(old.split()[0] not in ''.join(cff.fontNames + [top.FullName, top.FamilyName]), f'{label} font CFF name keeps {old.split()[0]}')
    runs = []
    for u in have:
        if runs and runs[-1][1] + 1 == u: runs[-1][1] = u
        else: runs.append([u, u])
    return font_bytes(font), f'#define {ranges_macro} {{' + ','.join(f'0x{u:x}' for r in runs for u in r) + '}'

# The bold face (theme_fonts.c theme_font; Modern's Now Playing title, Classic's fallback where its own lacks a character): Liberation Sans Bold (OFL, assets/fonts), cut to its Latin
# (Vietnamese's letters with tone marks too), Greek, Cyrillic and punctuation, with a play mark (play_mark). BOLD_RANGES, from the same cmap, lists exactly what it keeps, so a
# label holding anything else (CJK, say) keeps the stock font.
BOLD_TTF = 'release/assets/default/raw/fonts/bold.ttf'

def bold_font():
    return subset_font(ROOT/'assets/fonts/LiberationSans-Bold.ttf', 'Q2 Pod Sans', 'BOLD_RANGES')

# Classic's font (theme_fonts.c theme_font): TeX Gyre Heros Bold (GUST Font License, assets/fonts), the same cut.
# The LPPL asks a modified font to say so itself, and where the original is: assets/fonts/README-classic-light.txt
CLASSIC_LIGHT_TTF = 'release/assets/default/raw/fonts/classic-light.ttf'
# OFL 2 asks each copy to hold its licence, and the subsets' name tables don't: these ship beside the fonts
FONT_NOTICES = ('LiberationSans-OFL.txt', 'GUST-FONT-LICENSE.txt', 'README-classic-light.txt')
CLASSIC_LIGHT_NOTICE = ("Modified version of TeX Gyre Heros Bold 2.004: cut to part of its Latin, including Vietnamese's letters with tone marks, part of its Greek, and its punctuation, its layout features to frac, liga and locl, its hints removed, a play mark added at U+25B6, and renamed. "
               'The original: https://www.gust.org.pl/projects/e-foundry/tex-gyre/heros')

def classic_light_font():
    return subset_font(ROOT/'assets/fonts/texgyreheros-bold.otf', 'Q2 Pod Classic Light', 'CLASSIC_LIGHT_RANGES', CLASSIC_LIGHT_NOTICE)

# The CJK characters the firmware's default.ttf keeps. CJK_KEEP is 'common' (the default), 'minimal' (stock's
# string tables alone: 0.29 MB of font) or 'full' (no cut). 'common' keeps each character of CJK_BLOCKS that
# GB2312, JIS X 0208, KS X 1001 or Big5 level 1 decodes, and each in stock's own string tables, so stock's
# Chinese, Japanese and Korean screens and the first-start language list still draw. Every character outside
# the blocks is kept. A language pack's cjk.ttf (BUILD/cjk.ttf) has every character of the blocks, whatever this is.
CJK_KEEP = 'common'
CJK_BLOCKS = ((0x1100, 0x11ff), (0x2e80, 0x2fdf), (0x3040, 0x30ff), (0x3100, 0x312f), (0x3130, 0x318f), (0x31a0, 0x31ff),
              (0x3200, 0x33ff), (0x3400, 0x4dbf), (0x4e00, 0x9fff), (0xa960, 0xa97f), (0xac00, 0xd7ff), (0xf900, 0xfaff),
              (0x20000, 0x3ffff))
CJK_CODECS = (('gb2312', range(0xa1, 0xf8), range(0xa1, 0xff)), ('euc_jp', range(0xa1, 0xf5), range(0xa1, 0xff)),
              ('euc_kr', range(0xa1, 0xfe), range(0xa1, 0xff)),
              ('big5', range(0xa4, 0xc7), [*range(0x40, 0x7f), *range(0xa1, 0xff)]))
# The bitmap of the blocks' characters the cut drops (script.c cjk_dropped): bit c - CJK_DROP[0], LSB first, over
# U+1100-U+FAFF, the blocks below U+10000, each distinct page of 256 stored once (cjk_drop_pages). Nothing at
# U+10000 and up is kept, so the rest is a range test there.
CJK_DROP = (0x1100, 0xfb00)

def in_cjk(c):
    return any(a <= c <= b for a, b in CJK_BLOCKS)

def cjk_codec_chars():
    """Every character CJK_CODECS decodes from a two-byte sequence in the lead and trail ranges it names."""
    chars = set()
    for name, leads, trails in CJK_CODECS:
        for lead in leads:
            for trail in trails:
                try: chars.add(ord(bytes([lead, trail]).decode(name)))
                except UnicodeDecodeError: pass
    return chars

def string_chars(data):
    """The code points of a strings/*.bin's keys and texts, in relabel's layout: a u16 0, a u16 pair count, then a u32
    offset to each key and text, each a NUL-terminated UTF-8 string."""
    from langpack import read_table  # not at the top: test/unit/conftest.py loads build before langpack
    return {ord(c) for k, v in read_table(data) for c in k + v}

def cjk_keep(strings):
    """A predicate: whether the firmware's default.ttf keeps character c, for CJK_KEEP. strings is string_chars of
    stock's string tables. Outside CJK_BLOCKS every character is kept."""
    check(CJK_KEEP in ('common', 'minimal', 'full'), f'Unknown CJK_KEEP {CJK_KEEP}')
    if CJK_KEEP == 'full': return lambda c: True
    kept = set(strings) | (cjk_codec_chars() if CJK_KEEP == 'common' else set())
    return lambda c: c in kept or not in_cjk(c)

def cut_font(data, keep):
    """data's TrueType font cut to the characters keep(c) is true for, by fontTools: the glyphs nothing else uses go,
    every table stays, and the name table stays whole, as it holds Microsoft's notices."""
    from fontTools import subset
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(data), recalcTimestamp=False)
    options = subset.Options()
    options.name_IDs, options.name_languages, options.name_legacy = ['*'], ['*'], True
    options.passthrough_tables = True  # a table fontTools can't cut (FFTM) is kept as it is
    sub = subset.Subsetter(options)
    sub.populate(unicodes=[c for c in font.getBestCmap() if keep(c)])
    sub.subset(font)
    return font_bytes(font)

def font_names(data):
    from fontTools.ttLib import TTFont
    return [(r.nameID, r.platformID, r.platEncID, r.langID, r.toBytes()) for r in TTFont(io.BytesIO(data), lazy=True)['name'].names]

def cjk_fonts(post, strings):
    """post: stock's font after font_quotes and font_letters. Returns (default.ttf's cut, cjk.ttf, the CJK_DROPPED macro):
    cjk.ttf is every character of the blocks in post, with the same glyphs, and the bitmap is the blocks' characters the
    cut lacks, read back as the payload reads it and checked against the cut's cmap. Both keep post's name table."""
    from fontTools.ttLib import TTFont
    cmap = TTFont(io.BytesIO(post), lazy=True).getBestCmap()
    cut = cut_font(post, cjk_keep(strings))
    cut_cmap = TTFont(io.BytesIO(cut), lazy=True).getBestCmap()
    check(all(c in cut_cmap for c in strings if c in cmap), 'A stock string character is cut from default.ttf')
    check(CJK_KEEP == 'full' or not any(c >= 0x10000 and in_cjk(c) for c in cut_cmap),  # cjk_dropped's range test
          'default.ttf keeps a CJK character above U+FFFF')
    pack = cut_font(post, in_cjk)
    pack_cmap = TTFont(io.BytesIO(pack), lazy=True).getBestCmap()
    check(set(pack_cmap) == {c for c in cmap if in_cjk(c)}, 'cjk.ttf is not every character of the blocks')
    check(font_names(cut) == font_names(post) == font_names(pack), 'A cut changed the name table')
    base, end = CJK_DROP
    bits = cjk_drop_bits(lambda c: c not in cut_cmap)
    index, pages = cjk_drop_pages(bits)
    for c in range(base, end):
        d = c - base
        check((pages[index[d >> 8]][d >> 3 & 31] >> (d & 7) & 1) == (in_cjk(c) and c not in cut_cmap), f'U+{c:04X}: CJK_DROPPED differs')
    return cut, pack, cjk_drop_macro(bits)

def cjk_drop_bits(absent):
    """The CJK_DROP bitmap (LSB first) of the blocks' characters absent(c) is true for, and no other character's bit."""
    base, end = CJK_DROP
    bits = bytearray((end - base) // 8)
    for c in range(base, end):
        if in_cjk(c) and absent(c): bits[(c - base) >> 3] |= 1 << ((c - base) & 7)
    return bytes(bits)

def cjk_drop_pages(bits):
    """bits in pages of 256 characters (32 bytes): each page's index among the distinct pages, and those pages."""
    pages = [bits[i:i + 32] for i in range(0, len(bits), 32)]
    distinct = list(dict.fromkeys(pages))
    return [distinct.index(p) for p in pages], distinct

def cjk_drop_macro(bits):
    """CJK_DROPPED, bits' distinct pages, and CJK_PAGES, each page's index in it (fewer than 256 pages: a byte)."""
    index, pages = cjk_drop_pages(bits)
    return ('#define CJK_DROPPED {' + ','.join('{' + ','.join(f'0x{b:x}' for b in p) + '}' for p in pages) + '}\n'
            '#define CJK_PAGES {' + ','.join(map(str, index)) + '}')

def relabel(data):
    """A strings/*.bin value replaced: after a u16 0 and a u16 pair count, a u32 offset to each key and
    value, in file order; the offsets past each change move with it."""
    for key, old, new in LABELS:
        at = data.find(b'\0' + key + b'\0' + old + b'\0')
        check(at > 0 and data.count(b'\0' + key + b'\0') == 1, f'Unexpected {key.decode()} label')
        at += len(key) + 2
        n = 2 * struct.unpack_from('<H', data, 2)[0]
        offsets = [o + len(new) - len(old) if o > at else o for o in struct.unpack_from(f'<{n}I', data, 4)]
        data = bytearray(data[:at] + new + data[at + len(old):])
        struct.pack_into(f'<{n}I', data, 4, *offsets)
    return bytes(data)

# demo's .pdr section (offset, size): MIPS procedure descriptors past every LOAD segment, which nothing
# reads at run time. Zeroed, they pack to almost nothing, which keeps the rootfs within stock's size.
PDR = (0x62fe9c, 0x6b920)

def run(*args):
    return subprocess.check_output([str(a) for a in args], text=True)
def sha(b): return hashlib.sha256(b).hexdigest()

def source_sha256():
    """Hash every build input, so a test run cannot silently use a stale output directory."""
    h = hashlib.sha256()
    manual = [ROOT/'docs/manual'/f for f in ('build.py', 'guide.html')]
    for path in sorted([ROOT/'LICENSE', *(p for p in ROOT.glob('assets/**/*') if p.is_file()), *ROOT.glob('patch/*'),
                        *ROOT.glob('tools/*.py'), *ROOT.glob('tools/*.S'), *manual]):
        h.update(str(path.relative_to(ROOT)).encode() + b'\0')
        h.update(path.read_bytes())
    return h.hexdigest()

def dev_build():
    """The next --dev build number, past the untracked .build-number's and the one in the git directory
    every worktree of this checkout shares, so a second worktree's first build is not the first's V001i.
    Each file is replaced whole. A missing or malformed counter counts as 0. Other read errors stop the build."""
    import fcntl
    counters = [ROOT/'.build-number']
    if (ROOT/'.git').exists():  # not an enclosing repo's, for a source archive unpacked inside one
        common = run('git', '-C', ROOT, 'rev-parse', '--git-common-dir').strip()
        counters.append(ROOT/common/'build-number')
    def read(counter):
        try: return int(counter.read_text())
        except (FileNotFoundError, ValueError): return 0
    # A stable sibling of the shared counter (the local one in a source archive) survives both replacements.
    with counters[-1].with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        number = max(map(read, counters)) + 1
        for counter in reversed(counters):
            temp = counter.with_name(counter.name + '.tmp')
            temp.write_text(f'{number}\n')
            temp.replace(counter)
        return number

def j(addr): return 0x08000000 | addr >> 2  # MIPS j
def jal(addr): return 0x0c000000 | addr >> 2  # MIPS jal
def check(condition, message):
    if not condition: raise ValueError(message)
_T = TypeVar('_T')  # not PEP 695's need[T]: tools/ parses on Python 3.10 and 3.11, which can't read it
def need(value: _T | None, message: str) -> _T:
    """value, or check's ValueError(message) where a search or lookup came back None."""
    if value is None: raise ValueError(message)
    return value
def jpeg_size(b):
    """Validate the splash's supported JPEG frame header and return its dimensions."""
    check(b[:2] == b'\xff\xd8', 'Logo must be a JPEG')
    i = 2
    while i < len(b):
        check(b[i] == 0xFF, 'Malformed JPEG')
        while i < len(b) and b[i] == 0xFF: i += 1
        check(i < len(b), 'Truncated JPEG marker')
        marker = b[i]
        i += 1
        if marker in (0xD9, 0xDA): break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7: continue
        check(marker not in (0, 0xD8), 'Malformed JPEG marker')
        check(i + 2 <= len(b), 'Truncated JPEG segment')
        size = struct.unpack_from('>H', b, i)[0]
        check(size >= 2 and i + size <= len(b), 'Invalid JPEG segment length')
        if marker in (0xC0,0xC1,0xC2,0xC3,0xC5,0xC6,0xC7,0xC9,0xCA,0xCB,0xCD,0xCE,0xCF):
            check(size >= 8 and size == 8 + 3 * b[i+7], 'Invalid JPEG frame length')
            # Stock display_logo indexes decoded pixels as RGB triples (0x400ec0 onward),
            # but leaves libjpeg's output color space unchanged. Grayscale/CMYK are unsafe.
            check(marker == 0xC0 and b[i+2] == 8 and b[i+7] == 3,
                  'Logo must be an 8-bit, three-component baseline JPEG (not grayscale/CMYK)')
            h, w = struct.unpack_from('>HH', b, i+3)
            check(w > 0 and h > 0, 'Invalid JPEG dimensions')
            return w, h
        i += size
    raise ValueError('No JPEG size marker')
def symbols(p, table=None):
    out = {}
    for line in (table or run('readelf', '-Ws', p)).splitlines():
        s = line.split()
        if len(s) >= 8 and s[0].endswith(':'):
            try: out[s[7]] = int(s[1], 16)
            except ValueError: pass
    return out

def got(p, syms):
    """Each GOT slot's offset from gp, by name: an import's as readelf -A names it, a stock function's by its address."""
    at, slots = {v: k for k, v in syms.items() if v}, {}
    for w in map(str.split, run('readelf', '-AW', p).splitlines()):
        if len(w) > 2 and w[1].endswith('(gp)'):
            name = w[-1].split('@')[0] if len(w) > 6 else at.get(int(w[2], 16))
            if name: slots[name] = int(w[1][:-4])
    return slots

def segments(b):
    phoff = struct.unpack_from('<I', b, 28)[0]
    size, num = struct.unpack_from('<HH', b, 42)
    check(size == 32, 'Unexpected ELF program header size')
    return [(phoff+i*size, struct.unpack_from('<8I', b, phoff+i*size)) for i in range(num)]
def fileoff(b, a):
    for _, (t, o, v, _, f, _, _, _) in segments(b):
        if t == 1 and v <= a < v+f: return o+a-v
    raise ValueError(f'Unmapped address {a:x}')
def word(d, a): return struct.unpack_from('<I', d, fileoff(d, a))[0]

PSEUDO_MARKER = b'# START OF DATA - DO NOT MODIFY\n#\n'

def pseudo_inodes(stream):
    """Read just the inode list, ignoring file sizes and offsets that change on repack."""
    marker, end = PSEUDO_MARKER.splitlines(keepends=True)
    rows = []
    for line in stream:
        if line == marker:
            check(stream.readline() == end, 'Incomplete root.pseudo data marker')
            return sorted(rows)
        if line.strip() and not line.startswith(b'#'):
            rows.append(line.split()[:6])
    raise ValueError('Missing root.pseudo data marker')

def pseudo_files(image):
    """The editable inode list and each regular file's byte range in unsquashfs -pf output.
    R offsets count from the end of the marker, even after the list changes length."""
    at = image.find(PSEUDO_MARKER)
    check(at >= 0, 'Missing root.pseudo data marker')
    data = at + len(PSEUDO_MARKER)
    header = bytes(image[:data])
    files = {}
    for m in re.finditer(rb'^(\S+) R \d+ \d+ \d+ \d+ (\d+) (\d+) \d+$', header, re.M):
        start = data + int(m[3])
        end = start + int(m[2])
        check(end <= len(image), f'Truncated pseudo file: {m[1].decode()}')
        files[m[1].decode()] = slice(start, end)
    check(files, 'No stock file data in root.pseudo')
    return header, files

def pdr_span(b, name):
    """The isolated .pdr section of an ELF32 little-endian executable or shared library.
    Kernel modules keep theirs until the Q2's module loader is known to skip it."""
    if b[:6] != b'\x7fELF\1\1' or struct.unpack_from('<H', b, 16)[0] not in (2, 3): return None
    shoff, = struct.unpack_from('<I', b, 32)
    size, num, names = struct.unpack_from('<HHH', b, 46)
    if not num: return None
    check(size == 40, f'{name}: unexpected ELF section header size')
    sections = [struct.unpack_from('<10I', b, shoff+i*size) for i in range(num)]
    strings = sections[names][4]
    pdr = [s for s in sections if b[strings+s[0]:strings+s[0]+5] == b'.pdr\0']
    if not pdr: return None
    _, kind, flags, _, off, length, *_ = pdr[0]
    segs = segments(b)
    used = [(0, max([52] + [o+32 for o, _ in segs])), (shoff, shoff+num*size), *((p[1], p[1]+p[4]) for _, p in segs),
            *((s[4], s[4]+s[5]) for s in sections if s is not pdr[0] and s[1] != 8)]  # the headers; 8: SHT_NOBITS
    check(len(pdr) == 1 and kind == 1 and not flags & 2 and off+length <= len(b) and
          all(end <= off or off+length <= at for at, end in used),
          f'{name}: .pdr is not a section of its own outside every segment')
    return slice(off, off+length)

def zero_pdr(b, name):
    span = pdr_span(b, name)
    if span is None: return b
    return b[:span.start] + bytes(span.stop-span.start) + b[span.stop:]

def rewrite_pseudo(image, data_start, header, files):
    """Zero only the descriptors, then shift the embedded files together as the inode list changes."""
    for path, span in files.items():
        with memoryview(image)[span] as data:
            section = pdr_span(data, path)
            if section:
                data[section] = bytes(section.stop-section.start)
    length = len(image) - data_start
    if len(header) > data_start: image.resize(len(header) + length)
    image.move(len(header), data_start, length)
    if len(header) < data_start: image.resize(len(header) + length)
    image[:len(header)] = header

# Every saved g_time_zone index, in stock's order (0-26) then the additions: its label and TZ. Labels
# are literal, short enough for the 246 px row at 24 px; the offset is the standard one. The
# rows show the one in effect now instead, daylight saving included (ringnav_timezone_row). POSIX rules stand in where the rootfs tzdata is out of date: Mexico City
# and Tehran dropped DST in 2022, Fiji suspended it. Stock's GMT-12 row was Kwajalein, which is +12;
# its +6 Almaty is +5 since 2024, so that row is Dhaka.
TIMEZONES = (
    ('GMT-12 Baker Island', '<-12>12'), ('GMT-11 Midway', 'Pacific/Midway'),
    ('GMT-10 Honolulu', 'Pacific/Honolulu'), ('GMT-9 Anchorage', 'America/Anchorage'),
    ('GMT-8 Los Angeles', 'America/Los_Angeles'), ('GMT-7 Denver', 'America/Denver'),
    ('GMT-6 Mexico City', 'CST6'), ('GMT-5 New York', 'America/New_York'),
    ('GMT-4 Halifax', 'America/Halifax'), ("GMT-3:30 St. John's", 'America/St_Johns'),
    ('GMT-3 Buenos Aires', 'America/Argentina/Buenos_Aires'), ('GMT-1 Azores', 'Atlantic/Azores'),
    ('GMT+0 London', 'Europe/London'), ('GMT+1 Amsterdam', 'Europe/Amsterdam'),
    ('GMT+2 Bucharest', 'Europe/Bucharest'), ('GMT+3 Kuwait', 'Asia/Kuwait'),
    ('GMT+3:30 Tehran', '<+0330>-3:30'), ('GMT+4 Muscat', 'Asia/Muscat'),
    ('GMT+4:30 Kabul', 'Asia/Kabul'), ('GMT+5 Karachi', 'Asia/Karachi'),
    ('GMT+6 Dhaka', 'Asia/Dhaka'), ('GMT+7 Bangkok', 'Asia/Bangkok'),
    ('GMT+8 Shanghai', 'Asia/Shanghai'), ('GMT+9 Tokyo', 'Asia/Tokyo'),
    ('GMT+9:30 Adelaide', 'Australia/Adelaide'), ('GMT+10 Sydney', 'Australia/Sydney'),
    ('GMT+12 Fiji', '<+12>-12'),
    ('GMT-9:30 Marquesas', 'Pacific/Marquesas'), ('GMT-2 South Georgia', 'Atlantic/South_Georgia'),
    ('GMT+5:30 Colombo', 'Asia/Colombo'), ('GMT+5:45 Kathmandu', 'Asia/Kathmandu'),
    ('GMT+6:30 Yangon', 'Asia/Yangon'), ('GMT+8:45 Eucla', 'Australia/Eucla'),
    ('GMT+10:30 L. Howe', 'Australia/Lord_Howe'), ('GMT+11 Noumea', 'Pacific/Noumea'),
    ('GMT+12:45 Chatham', 'Pacific/Chatham'), ('GMT+13 Tongatapu', 'Pacific/Tongatapu'),
    ('GMT+14 Kiritimati', 'Pacific/Kiritimati'),
    ('GMT-6 Chicago', 'America/Chicago'), ('GMT-7 Phoenix', 'America/Phoenix'),
    ('GMT+5:30 Kolkata', 'Asia/Kolkata'), ('GMT+10 Brisbane', 'Australia/Brisbane'),
    ('GMT+12 Auckland', 'Pacific/Auckland'),
)
# LIGHT=2 goes by the wall clock, as demo's Auto: the boot shell has no TZ, so the saved index picks it.
# One missing or out of range is config_init's: index 22. Compare HHMM as decimal numbers, with
# the same defaults, invalid times and midnight crossing as nightshift.c's time_key and auto_within.
LOGO_ZONES = ' '.join(f"{i}) z='{zone}';;" for i, (_, zone) in enumerate(TIMEZONES)) + f" *) z='{TIMEZONES[22][1]}';;"
LOGO_HOOK = (b'   \tdisplay_logo /release/assets/default/raw/images/xx/logo.jpg\n',
             rf'''    {BOOT_MEDIA}
    l=/mnt/data/boot-logo.jpg
    [ "$s" ] && [ -s "$s.jpg" ] && l=$s.jpg
    if [ ! -f $l ]; then
        l=/{LOGO}
        cfg=/mnt/data/config.ini
        pick=/mnt/data/q2pod-theme.pick
        bg=
        if [ -f "$pick" ] && grep -q '^THEME_ID=.' "$cfg" 2>/dev/null; then
            if grep -qx 'boot dark[[:space:]]*' "$pick"; then
                bg=000000
            elif [ ! -s "$pick.pair" ]; then
                # One palette fixes the page. Match card_theme.c's background and page_half.
                bg=$(awk '{{ sub(/\r$/, "") }}
                    /^color bg #[0-9a-fA-F]+$/ && length($0) == 16 {{ bg=substr($0,11) }}
                    END {{ print bg }}' "$pick")
            fi
        fi
        light=0
        if [ -n "$bg" ]; then
            c=$((0x$bg))
            light=$(( (c >> 16)*299 + ((c >> 8) & 255)*587 + (c & 255)*114 >= 125000 ))
        elif grep -qx LIGHT=1 "$cfg" 2>/dev/null; then
            light=1
        elif grep -qx LIGHT=2 "$cfg" 2>/dev/null; then
            case $(sed -n s/^TIMEZONE=//p "$cfg") in {LOGO_ZONES} esac
            awk -v now="$(TZ=$z date +%H%M)" '
                function valid(t) {{ return t ~ /^[0-9]+$/ && length(t) <= 4 && t+0 < 2400 && t%100 < 60 }}
                BEGIN {{ a=700; b=1900 }}
                /^LIGHTFROM=/  {{ sub(/^LIGHTFROM=/, ""); if (valid($0)) a=$0+0 }}
                /^LIGHTUNTIL=/ {{ sub(/^LIGHTUNTIL=/, ""); if (valid($0)) b=$0+0 }}
                END {{ if (!valid(now)) exit 1
                      exit !(a < b ? now >= a && now < b : a > b && (now >= a || now < b)) }}
            ' "$cfg" && light=1
        fi
        [ $light = 1 ] && [ -f /{LOGO_LIGHT} ] && l=/{LOGO_LIGHT}
    fi
    display_logo $l
'''.encode())
def timezone_offset(label):
    sign, h, m = need(re.match(r'GMT([+-])(\d+)(?::(\d+))?', label), f'Unexpected time zone {label}').groups()
    return (1 if sign == '+' else -1) * (int(h) * 60 + int(m or 0))
# The rows, west to east: the saved index each row shows.
TIMEZONE_ORDER = sorted(range(len(TIMEZONES)), key=lambda i: (timezone_offset(TIMEZONES[i][0]), TIMEZONES[i][0]))

def patch_filter_page(demo):
    from ipod import patch_word
    # The row builder copies this whole table onto its stack. Fit all five
    # labels there, keeping the four translated keys and their saved indices.
    start = fileoff(demo, 0x781f20)
    keys = (b'filter_fast', b'filter_slow', b'filter_delayfast', b'filter_delayslow')
    check(demo[start:start+256] == b''.join(k.ljust(64, b'\0') for k in keys), 'Unexpected DAC filter labels')
    demo[start:start+256] = b''.join(k.ljust(32, b'\0') for k in (*keys, b'NOS')).ljust(256, b'\0')
    for address, old, new in (
        (0x4ba7c4, 0x00122980, 0x00122940),  # label stride
        (0x4baea0, 0x24020004, 0x24020005),  # create the rows
        (0x4ba568, 0x2e030004, 0x2e030005),  # accept the click
        (0x4ba610, 0x24020004, 0x24020005),  # move the checkmark
        (0x507e80, 0x2c440004, 0x2c440005),  # restore PLAYSET FILTER at boot
    ):
        patch_word(demo, address, old, new, 'Digital Filters: NOS')

def patch_timezones(demo):
    # Keep the stock indices so saved zones survive; fit the extra rows in the existing table.
    start = fileoff(demo, 0x782f90)
    original = demo[start:start+28*64]
    labels = [original[i:i+64].split(b'\0')[0] for i in range(0, len(original), 64)]
    check(labels[0] == b'timedate_auto' and labels[-1] == b'timezone_gmt+12', 'Unexpected timezone labels')
    labels = labels[:1] + [label.encode() for label, _ in TIMEZONES]
    check(len(labels)*32 <= len(original) and all(len(label) < 32 for label in labels), 'Timezone labels exceed stock table')
    demo[start:start+len(original)] = b''.join(label.ljust(32, b'\0') for label in labels).ljust(len(original), b'\0')
    for address, old, new in (
        (0x4c1d48, 0x00102980, 0x00102940),  # label stride: 64 -> 32
        (0x4c2048, 0x2402001c, 0x24020000 | len(labels)),
        (0x4c2564, 0x2402001c, 0x24020000 | (len(labels)-1)),
        (0x508998, 0x2c43001b, 0x2c430000 | (len(labels)-1)),  # boot accepts saved additions
    ):
        off = fileoff(demo, address)
        check(struct.unpack_from('<I', demo, off)[0] == old, f'Unexpected timezone code at {address:x}')
        struct.pack_into('<I', demo, off, new)

FUNCTIONS = {
 'toolsSystemd': ('void', 'const char *'),
 '_create_vector': ('void *', 'const char *'),
 'vector_init': ('void', 'void *'),
 'exportPlayList': ('int', 'int, void *, void *'),
 '_vector_push_back': ('void', 'void *, ...'),
 'sqlite3_open': ('int', 'const char *, void **'),
 'sqlite3_close': ('int', 'void *'),
 'sqlite3_exec': ('int', 'void *, const char *, int (*)(void *, int, char **, char **), void *, char **'),
 'getMusicByPlayList': ('int', 'int'),
 'sort_playlist_addtime': ('int', 'int'),
 'getAllPlayList': ('int', 'void'),  # every playlist's header, into tools_pdeq_directory (coverflow.c's playlists)
 'checkPlayListExist': ('int', 'void *, int'),
 'toolsSetTimeZone': ('int', 'const char *'),
 'widget_on': ('unsigned', 'widget_t *, unsigned, int (*)(void *, event_t *), void *'),
 'widget_set_visible': ('int', 'widget_t *, int, int'),
 'widget_set_opacity': ('int', 'widget_t *, unsigned'),
 'widget_set_enable': ('int', 'widget_t *, int'),
 # Crossfade's page (crossfade.c): stock's Boot volume slider, its value a double
 'slider_set_min': ('int', 'widget_t *, double'), 'slider_set_max': ('int', 'widget_t *, double'),
 'slider_set_step': ('int', 'widget_t *, double'), 'slider_set_value': ('int', 'widget_t *, double'),
 'widget_set_text_utf8': ('int', 'widget_t *, const char *'),
 'text_selector_count_options': ('unsigned', 'widget_t *'),
 'text_selector_set_selected_index': ('int', 'widget_t *, unsigned'),
 'widget_use_style': ('int', 'widget_t *, const char *'),
 'style_get_int': ('int', 'void *, const char *, int'),
 'widget_set_name': ('int', 'widget_t *, const char *'),
 'widget_set_sensitive': ('int', 'widget_t *, int'),
 'widget_to_local': ('int', 'widget_t *, void *'),
 'widget_dispatch_event_to_target_recursive': ('int', 'widget_t *, event_t *'),
 'label_create': ('widget_t *', 'widget_t *, int, int, int, int'),
 'label_resize_to_content': ('int', 'widget_t *, unsigned, unsigned, unsigned, unsigned'),  # Classic's toast (dialogs.c toast_paint)
 'stock_search': ('int', 'void *, event_t *'),
 'search_track_highlight_playing': ('int', 'widget_t *'),
 'artist_refresh_covers': ('int', 'widget_t *'),
 'get_albumcover_listsize': ('int', 'void'),  # the cover list's rows
 'local_songercover_task': ('int', 'int, int'),  # covers asked for the cover list's rows from a row on, a count
 'local_albumsmallcover_task': ('int', 'int, int'),
 'search_timer_start': ('int', 'widget_t *'),
 'widget_set_children_layout': ('int', 'widget_t *, const char *'),
 'widget_get_canvas': ('canvas_t *', 'widget_t *'),  # the lyrics page measures its lines (lyrics.c)
 'widget_resize': ('int', 'widget_t *, int, int'),
 'widget_layout_children': ('int', 'widget_t *'),
 'widget_lookup': ('widget_t *', 'widget_t *, const char *, int'),
 'widget_lookup_by_type': ('widget_t *', 'widget_t *, const char *, int'),
 'scroll_bar_scroll_to': ('int', 'widget_t *, int, unsigned'),
 'navigator_back_to_home': ('int', 'void'),
 'navigator_switch_to_with_context': ('int', 'const char *, const void *, int'),
 'window_manager': ('widget_t *', 'void'),
 'window_manager_get_top_window': ('widget_t *', 'widget_t *'),
 'window_manager_is_animating': ('int', 'widget_t *'),
 'window_manager_get_pointer_pressed': ('int', 'widget_t *'),
 'main_loop': ('void *', 'void'),  # +LOOP_PRESSED: the touch thread's own down flag (input_gates.c stale_note)
 'widget_get_visible': ('int', 'widget_t *'),
 'widget_get_prop_bool': ('int', 'widget_t *, const char *, int'),
 'widget_get_prop_int': ('int', 'widget_t *, const char *, int'),
 'widget_get_prop_str': ('const char *', 'widget_t *, const char *, const char *'),
 'widget_get_text': ('const unsigned *', 'widget_t *'),
 'widget_get_text_utf8': ('int', 'widget_t *, char *, unsigned'),
 'widget_get_type': ('const char *', 'widget_t *'),
 'widget_count_children': ('unsigned', 'widget_t *'),
 'widget_get_child': ('widget_t *', 'widget_t *, unsigned'),
 'widget_set_prop_int': ('int', 'widget_t *, const char *, int'),
 'widget_set_prop_str': ('int', 'widget_t *, const char *, const char *'),
 'pages_set_active_by_name': ('int', 'widget_t *, const char *'),
 'edit_set_select': ('int', 'widget_t *, unsigned, unsigned'),
 'edit_set_cursor': ('int', 'widget_t *, unsigned'), 'edit_get_cursor': ('unsigned', 'widget_t *'),
 'text_edit_set_caret_visible': ('int', 'void *, int'),  # an edit's EDIT_MODEL
 'text_edit_width': ('unsigned', 'void *, const unsigned *, unsigned, unsigned, canvas_t *'),
 'widget_invalidate_force': ('int', 'widget_t *, void *'),
 'widget_animator_start': ('int', 'widget_animator_t *'),
 'widget_animator_prop_create': ('widget_animator_t *', 'widget_t *, unsigned, unsigned, int, const char *'),  # Home's Settings slide
 'widget_animator_prop_set_params': ('int', 'widget_animator_t *, double, double'),
 'widget_animator_scroll_set_params': ('int', 'widget_animator_t *, int, int, int, int'),
 'slide_menu_set_value': ('int', 'widget_t *, int'),
 'slide_menu_item_width': ('int', 'widget_t *'),
 'slide_menu_on_scroll_done': ('int', 'void *, event_t *'),
 'widget_animator_scroll_create': ('widget_animator_t *', 'widget_t *, unsigned, unsigned, int'),
 'widget_animator_on': ('unsigned', 'widget_animator_t *, unsigned, int (*)(void *, event_t *), void *'),
 'widget_set_focused': ('int', 'widget_t *, int'),
 'input_method': ('input_method_t *', 'void'),
 'input_method_request': ('int', 'input_method_t *, widget_t *'),
 'input_method_set_lang': ('int', 'input_method_t *, const char *'),
 'input_method_commit_text': ('int', 'input_method_t *, const char *'),
 'widget_animator_pause': ('int', 'widget_animator_t *'),
 'widget_animator_destroy': ('int', 'widget_animator_t *'),
 'easing_get': ('void *', 'int'),  # Coverflow's glides set a reused animator's easing
 'canvas_get_clip_rect': ('int', 'canvas_t *, void *'),
 'canvas_set_clip_rect': ('int', 'canvas_t *, const void *'),
 'canvas_set_fill_color': ('int', 'canvas_t *, unsigned'),
 'canvas_set_stroke_color': ('int', 'canvas_t *, unsigned'),
 'canvas_stroke_rect': ('int', 'canvas_t *, int, int, int, int'),
 'canvas_fill_rect': ('int', 'canvas_t *, int, int, int, int'),
 'canvas_draw_icon': ('int', 'canvas_t *, void *, int, int'),
 'canvas_set_font': ('int', 'canvas_t *, const char *, unsigned'),
 'canvas_set_text_color': ('int', 'canvas_t *, unsigned'),
 'canvas_draw_text_in_rect': ('int', 'canvas_t *, const unsigned *, unsigned, const void *'),
 'canvas_draw_text': ('int', 'canvas_t *, const unsigned *, unsigned, int, int'),  # lyrics.c, navigation.c
 'canvas_measure_text': ('float', 'canvas_t *, const unsigned *, unsigned'),
 'widget_draw_text_in_rect': ('int', 'widget_t *, canvas_t *, const unsigned *, unsigned, const void *, int'),
 # AWTK's bidi, as its widgets draw text (bidi_text.c, navigation.c draw_in_face)
 'canvas_draw_text_bidi_in_rect': ('int', 'canvas_t *, const unsigned *, unsigned, const void *, const char *, int'),
 'bidi_type_from_name': ('int', 'const char *'),
 'bidi_init': ('void *', 'void *, int, int, int'),
 'bidi_log2vis': ('int', 'void *, const unsigned *, unsigned'),
 'bidi_deinit': ('int', 'void *'),
 'fribidi_log2vis': ('int', 'const unsigned *, int, unsigned *, unsigned *, int *, int *, signed char *'),
 # A language pack's font for what no face has (script.c ringnav_font_glyph)
 'font_manager': ('font_manager_t *', 'void'),
 'font_manager_get_font': ('font_t *', 'font_manager_t *, const char *, unsigned'),  # (manager, a face's name, px): loaded once
 'font_stb_create': ('font_t *', 'const char *, const void *'),  # (name, the TTF's bytes, kept): 0x68cdd4 makes it non-mono
 'stbtt_FindGlyphIndex': ('int', 'const void *, int'),  # (a face's stbtt_fontinfo, STB_INFO; a character): its glyph, 0 none (theme_fonts.c)
 'canvas_fill_rounded_rect': ('int', 'canvas_t *, const void *, const void *, const void *, unsigned'),
 'canvas_stroke_rounded_rect': ('int', 'canvas_t *, const void *, const void *, const void *, unsigned, unsigned'),
 # The PEQ curve (peq_ui.c) and the visualizer (visualizer.c): AWTK's software nanovg, float_t float, color_t by value
 'canvas_get_vgcanvas': ('vgcanvas_t *', 'canvas_t *'),
 'vgcanvas_save': ('int', 'vgcanvas_t *'), 'vgcanvas_restore': ('int', 'vgcanvas_t *'),
 'vgcanvas_translate': ('int', 'vgcanvas_t *, float, float'),
 'vgcanvas_begin_path': ('int', 'vgcanvas_t *'), 'vgcanvas_close_path': ('int', 'vgcanvas_t *'),
 'vgcanvas_move_to': ('int', 'vgcanvas_t *, float, float'), 'vgcanvas_line_to': ('int', 'vgcanvas_t *, float, float'),
 'vgcanvas_arc': ('int', 'vgcanvas_t *, float, float, float, float, float, int'),
 'vgcanvas_fill': ('int', 'vgcanvas_t *'), 'vgcanvas_stroke': ('int', 'vgcanvas_t *'),
 'vgcanvas_set_fill_color': ('int', 'vgcanvas_t *, unsigned'), 'vgcanvas_set_stroke_color': ('int', 'vgcanvas_t *, unsigned'),
 'vgcanvas_set_fill_linear_gradient': ('int', 'vgcanvas_t *, float, float, float, float, unsigned, unsigned'),
 'vgcanvas_set_line_width': ('int', 'vgcanvas_t *, float'), 'vgcanvas_set_line_cap': ('int', 'vgcanvas_t *, const char *'),
 'pointer_event_init': ('event_t *', 'void *, int, widget_t *, int, int'),
 'on_wm_tsmove_fun': ('int', 'void *, event_t *'),
 'time_now_ms': ('unsigned', 'void'),
 'sleep_ms': ('int', 'unsigned'),
 'timer_add': ('unsigned', 'int (*)(const void *), void *, unsigned'),
 'idle_add': ('unsigned', 'int (*)(const void *), void *'),
 'timer_remove': ('int', 'unsigned'),
 'timer_modify': ('int', 'unsigned, unsigned'),  # its interval, counted from now
 'tk_strcmp': ('int', 'const char *, const char *'),
 'tk_sha256_init': ('int', 'void *'),
 'tk_sha256_hash': ('int', 'void *, const void *, unsigned'),
 'tk_sha256_done': ('int', 'void *, unsigned char *'),
 'slide_menu_scroll_to_next': ('int', 'widget_t *'),
 'slide_menu_scroll_to_prev': ('int', 'widget_t *'),
 'table_client_stop_animator_scroll': ('int', 'widget_t *'),
 'table_client_set_yoffset': ('int', 'widget_t *, int'),
 'table_client_set_rows': ('int', 'widget_t *, unsigned'),
 'table_row_of': ('widget_t *', 'widget_t *'),  # the table row holding a widget, or 0
 'widget_dispatch_simple_event': ('int', 'widget_t *, unsigned'),
 'scroll_view_set_offset': ('int', 'widget_t *, int, int'),
 'scroll_view_scroll_to': ('int', 'widget_t *, int, int, int'),
 'table_client_scroll_to': ('int', 'widget_t *, int'),
 'table_client_get_virtual_h': ('int', 'widget_t *'),
 'scroll_view_scroll_delta_to': ('int', 'widget_t *, int, int, int'),
 'widget_destroy_children': ('int', 'widget_t *'),
 'widget_destroy': ('int', 'widget_t *'),  # Streaming's Baidu Netdisk row (home.c ringnav_stream)
 'list_item_create': ('widget_t *', 'widget_t *, int, int, int, int'),
 'hscroll_label_create': ('widget_t *', 'widget_t *, int, int, int, int'),
 'hscroll_label_cast': ('widget_t *', 'widget_t *'),
 'set_hscroll_label_attribute': ('void', 'widget_t *'),
 'hscroll_label_set_only_focus': ('int', 'widget_t *, int'),
 'hscroll_label_set_only_parent_focus': ('int', 'widget_t *, int'),
 'hscroll_label_set_ellipses': ('int', 'widget_t *, int'),
 'hscroll_label_set_xoffset': ('int', 'widget_t *, int'),
 'hscroll_label_start': ('int', 'widget_t *'),
 'hscroll_label_stop': ('int', 'widget_t *'),
 'widget_add_timer': ('unsigned', 'widget_t *, int (*)(const void *), unsigned'),
 'widget_set_text': ('int', 'widget_t *, const unsigned *'),
 'widget_off_by_func': ('int', 'widget_t *, unsigned, void *, void *'),
 'widget_off_by_tag': ('int', 'widget_t *, unsigned'),
 'widget_off_by_ctx': ('int', 'widget_t *, void *'),  # Home's Library list (home.c library_rows)
 'on_home_music_onclick': ('int', 'void *, event_t *'),  # stock's Library card, which Home's Full keeps (coverflow_home.c home_library)
 'on_home_stream_onclick': ('int', 'void *, event_t *'),  # stock's Streaming card, the same (coverflow_home.c home_streaming)
 'window_close': ('int', 'widget_t *'),
 'dialog_quit': ('int', 'widget_t *, unsigned'),  # quick settings' close, as its swipe up ends (0x4a2158)
 'window_manager_close_window_force': ('int', 'widget_t *, widget_t *'),
 'disable_fb': ('int', 'void'),  # FBIOBLANK powerdown (lockscreen.c lockscreen_dark)
 'saver_unlock': ('int', 'widget_t *, void *'),  # the lock window's slide handler: the window first, the second never read (lock_glance.c unlock)
 'navigator_to': ('int', 'const char *'),
 'navigator_to_with_context': ('int', 'const char *, const void *'),
 'window_manager_get_input_device_status': ('char *', 'widget_t *'),
 'airplayGetFlag': ('int', 'void'),
 'tk_snprintf': ('int', 'char *, unsigned, const char *, ...'),
 'toolsTimeItoa': ('int', 'char *, int'),
 'getMusicByAlbum': ('int', 'const char *'),
 'getMusicByAlbumAndSonger': ('int', 'const char *, const char *, int'),
 'getMusicByAlbumAndAlbumSonger': ('int', 'const char *, const char *, int'),
 'toolsLoadDirectory': ('int', 'const char *'),
 'toolsCheckTypeDeque': ('int', 'void *, int'),
 'get_specfolderurl': ('void', 'int, char *, int'),
 'get_specfoldersize': ('int', 'void'),  # the folders Scan Folders lists
 'clear_specfoldervariate': ('void', 'void'),  # frees that list, its path and its scroll stack
 # Artist/composer/genre queries (navigation.c, library_pages.c), then My Fav and the batch selection record (queue_menu.c, ratings.c)
 'getMusicBySonger': ('int', 'const char *'),
 'getMusicByAlbumArtist': ('int', 'const char *'),
 'getMusicByComposer': ('int', 'const char *'),
 'getMusicByGenre': ('int', 'const char *'),
 'getMusicByAlbumAndComposer': ('int', 'const char *, const char *, int'),
 'getMusicByAlbumAndGenre': ('int', 'const char *, const char *, int'),
 'checkFavExist': ('int', 'void *'),
 'getAllFav': ('int', 'void'),
 # Long Songs (library_lists.c): a file's length, probed once, as stock's scanner reads tags
 'taglib_file_new': ('void *', 'const char *, int'),
 'taglib_file_tag': ('void *', 'void *'),
 'taglib_tag_year': ('unsigned', 'void *'),  # tags.c ringnav_tag_year
 'toolsCheckItemExist': ('int', 'void *, const char *, int'),
 'toolsGetMusicInfo': ('int', 'int, char *, const char *'),
 'toolsFixId3ErrorCode': ('void', 'int, const char *, char *, char *, int'),  # tags.c ogg_music_info
 'toolsUpdateDbTable': ('int', 'const char *, const char *'),
 'toolsTrimRight': ('void', 'char *'),
 'toolsHanziToPinyin': ('int', 'const char *, char *'),
 'toolsInitDatabase': ('int', 'const char *, const char *, int, int'),  # library_scan.c: db, table, drop, 0
 'toolsClearDbCount': ('void', 'void'),
 'toolsLoadAllFile': ('int', 'const char *, const char *, int'),  # dir, table, check; scan_subfolder.c too
 'toolsDatabaseCommit': ('void', 'void'),
 'toolsGetFreeSpace': ('int', 'const char *'),  # over 1 MB
 'toolsGetUserStop': ('int', 'void'),  # toolsStopUpdateMusic's flag: the scan dialog's Back
 'taglib_file_audioproperties': ('void *', 'void *'),
 'taglib_file_free': ('void', 'void *'),
 'deleteMusicFromFav': ('int', 'void *'),
 'batch_init_selectrecord': ('int', 'int'),
 'batch_set_selectitem': ('int', 'int'),
 'batch_get_selectitem': ('int', 'int'),
 'batch_add_file': ('int', 'int, int, void *, void *, int'),
 'tk_thread_create': ('tk_thread_t *', 'void *(*)(void *), void *'),  # the picker's add of more than a song (playlists.c ringnav_playlist_add)
 'navigator_window_is_exist': ('int', 'const char *'),
 'mclStartPlayer': ('int', 'void'),
 'player_start_queue': ('int', 'int'),
 'mclStop': ('int', 'void'),
 'mclGetPlayTime': ('int', 'int *, int *'),
 'mclSetStartSeekTime': ('int', 'int'),
 'mcl_open_preload': ('int', 'void'),
 'mclLoadPlayList': ('int', 'void *, int, int'),
 'mcl_shuffle_pick': ('int', 'int'),
 'getAllAlbum': ('int', 'void'),
 # Shuffle Songs (library_lists.c): every song, shuffle saved as the play-mode setting does, a random start
 'getAllMusic': ('int', 'int'),
 # Top-level Library lists (library_pages.c class_load)
 'getAllArtist': ('int', 'void'),
 'GetAllAlbumArtist': ('int', 'void'),
 'getAllComposer': ('int', 'void'),
 'getAllGenre': ('int', 'void'),
 'getAlbumByGenre': ('int', 'const char *'),
 'getAllHr': ('int', 'void'),
 'getAllRecentRecord': ('int', 'void'),
 'getAllOftenRecord': ('int', 'void'),
 'getAllRecentAddRecord': ('int', 'void'),
 'music_nagvation_title': ('int', 'int'),
 'mclGetPlayM3uFlag': ('int', 'void'),  # stock ignores Folder Skip on an M3U (playback.c change_restarts)
 'config_playmode': ('int', 'int, int'),
 'toolsRandnum': ('int', 'int'),
 'widget_restack': ('int', 'widget_t *, unsigned'),
 'widget_remove_child': ('int', 'widget_t *, widget_t *'),
 'widget_add_child': ('int', 'widget_t *, widget_t *'),
 'widget_index_of': ('int', 'widget_t *'),  # Centred Now Playing's column back in its place (np_lyrics.c np_full)
 'toolsThumbSpecCover': ('int', 'const char *, const char *, int, int'),
 'toolsGetAlbumCover': ('int', 'const char *, const char *, int, int'),
 'toolsGetExternCover': ('int', 'const char *, const char *, int, int'),
 'window_create': ('widget_t *', 'widget_t *, int, int, int, int'),
 'widget_factory': ('widget_factory_t *', 'void'),
 'widget_factory_create_widget': ('widget_t *', 'widget_factory_t *, const char *, widget_t *, int, int, int, int'),
 'image_create': ('widget_t *', 'widget_t *, int, int, int, int'),
 'image_set_draw_type': ('int', 'widget_t *, int'),
 'image_base_set_image': ('int', 'widget_t *, const char *'),
 'widget_load_image': ('int', 'widget_t *, const char *, void *'),
 'widget_unload_image': ('int', 'widget_t *, void *'),
 'list_view_create': ('widget_t *', 'widget_t *, int, int, int, int'),
 'scroll_view_create': ('widget_t *', 'widget_t *, int, int, int, int'),
 'navigator_back': ('int', 'void'),
 'write_int_config': ('int', 'int, const char *, const char *'),
 'toolsWriteConfig': ('int', 'const char *, const char *, const char *, const char *'),
 'toolsMakeQrcode': ('int', 'const char *, const char *'),  # URL to PNG, through stock libqrencode: > 0 written, -1 not
 'toolsReadConfig': ('int', 'const char *, const char *, const char *, char *, const char *'),
 'toolsMd5String': ('void', 'const char *, char *, int'),  # stock album artwork filenames
 'toolsCopyFile': ('int', 'const char *, const char *'),  # the bytes read, -1 when either can't open (system.c)
 'button_create': ('widget_t *', 'widget_t *, int, int, int, int'),
 'widget_move_resize': ('int', 'widget_t *, int, int, int, int'),
 # The artist page's toolbar (library_pages.c artist_bar): its tabs move down under it
 'widget_set_self_layout_params': ('int', 'widget_t *, const char *, const char *, const char *, const char *'),
 'widget_layout': ('int', 'widget_t *'),
 'tk_str_end_with': ('int', 'const char *, const char *'),
 'tk_str_start_with': ('int', 'const char *, const char *'),
 'image_manager': ('image_manager_t *', 'void'),
 'image_manager_unload_all': ('int', 'image_manager_t *'),
 'image_manager_unload_bitmap_by_name': ('int', 'image_manager_t *, const char *'),
 'bitmap_get_line_length': ('unsigned', 'void *'),
 'bitmap_lock_buffer_for_write': ('unsigned char *', 'void *'),
 'bitmap_unlock_buffer': ('int', 'void *'),
 # Coverflow depth (coverflow.c): its frame bitmap, reading decoded covers, and the slide_menu stride
 'bitmap_create_ex': ('void *', 'unsigned, unsigned, unsigned, unsigned'),
 'bitmap_destroy': ('int', 'void *'),
 'bitmap_lock_buffer_for_read': ('const unsigned char *', 'void *'),
 # raster.c and rotate.c read these as stock's own blend and rotate do
 'bitmap_get_physical_width': ('unsigned', 'void *'),
 'bitmap_get_physical_line_length': ('unsigned', 'void *'),
 'bitmap_get_physical_height': ('unsigned', 'void *'),
 'system_info': ('void *', 'void'),
 'lcd_mem_get_line_length': ('unsigned', 'void *'),
 'glyph_pixel_bgra8888': ('void', 'void *, unsigned, unsigned'),  # (the pixel, its value, the ink as color_t, its alpha the coverage)
 'blend_pixel_bgra8888': ('void', 'void *, const void *, unsigned, int'),  # (the pixel, the source's, the alpha, premultiplied)
 'canvas_draw_image': ('int', 'canvas_t *, void *, const void *, const void *'),
 'canvas_draw_image_patch9': ('int', 'canvas_t *, void *, const void *'),  # a picked theme's select.png (theme_pictures.c)
 'widget_paint': ('int', 'widget_t *, canvas_t *'),  # the system bar, under a dialog that covers it (classic_pages.c search_paint)
 # Cover Flow's flip paints the tracks panel to a bitmap as stock's window snapshots do (coverflow.c flip_capture)
 'canvas_offline_create': ('canvas_t *', 'unsigned, unsigned, unsigned'),
 'canvas_offline_begin_draw': ('int', 'canvas_t *'),
 'canvas_offline_end_draw': ('int', 'canvas_t *'),
 'canvas_offline_destroy': ('int', 'canvas_t *'),
 'canvas_translate': ('int', 'canvas_t *, int, int'),
 # A theme's anim="split" (window_split.c): stock's window animator factory, given one more animator, and the
 # snapshot blit its slides draw with (a canvas's lcd, a bitmap, rectf_t source and destination)
 'window_animator_factory': ('window_animator_factory_t *', 'void'),
 'window_animator_factory_register': ('int', 'window_animator_factory_t *, const char *, window_animator_t *(*)(int, void *)'),
 'window_animator_create': ('window_animator_t *', 'int, const void *'),
 'lcd_draw_image': ('int', 'void *, void *, const void *, const void *'),
 'widget_vtable_on_paint_self': ('int', 'widget_t *, canvas_t *'),  # native foreground for fallback weight
 'widget_on_paint_children': ('int', 'widget_t *, canvas_t *'),  # a wallpaper thumbnail's check badge (lockscreen.c)
 'slide_menu_set_spacer': ('int', 'widget_t *, int'),
 'playing_timer_start': ('int', 'widget_t *'),
 'playing_timer_clear': ('int', 'widget_t *'),
 'player_seek_time': ('int', 'int'),
 'player_playtime': ('int', 'void'),
 'prev_quick_click': ('int', 'void'), 'next_quick_click': ('int', 'void'),
 'player_mainscheduling': ('int', 'void'),
 'player_playtime_and_length': ('int', 'int *, int *'),  # elapsed, total: track seconds; -1 none
 'player_start': ('int', 'void *, int, int, int'),
 'buzzeer_switch': ('int', 'int'),  # the stock key click; it reads g_keytone_flag
 # Require Output (g_block_withoutphone_flag) with no output: toasts (0) and returns 1, as before each stock start
 'check_forbid_play_no_headset': ('int', 'int'),
 'on_wm_keyup_fun': ('int', 'void *, event_t *'),  # stock key-up: np_single replays a centre release
 'get_wifisignal': ('int', 'void'),  # the status bar's Wi-Fi bars, 1-4; -1 when not connected
 'get_tfcard_memory': ('void', 'void'),  # refresh the card's space for About and the cover worker
 'fwupdate_tf': ('int', 'void'),  # System Update's TF card update: battery check, confirm, flash
 'widget_set_tr_text': ('int', 'widget_t *, const char *'),
 'digit_clock_set_format': ('int', 'widget_t *, const char *'),  # the lock clock's (lockscreen.c lock_clock_format)
 # Podcasts and Audiobooks (library_pages.c): folder_page's reload of g_folder_path, title and list rebuild
 'folder_reload_data': ('int', 'void'),
 'folder_reset_variable': ('int', 'void'),  # a fresh visit: layer 0, no path, enter history or CUE
 'folder_reinit_navbarname': ('int', 'void'),
 'folder_refresh': ('int', 'widget_t *'),
 'album_covermode': ('int', 'void *, event_t *'),  # album_page's list/grid switch's click (library_lists.c album_view_toggle)
 # a sound helper's start (output_volume.c output_device, dac_take): the output in use, the music stopped, the DAC's power, and the standby timeouts held off
 'mclGetOutputWay': ('int', 'void'),
 'mclGetGainMode': ('int', 'void'),  # Playback and Quick Settings: 0 Low, 1 High
 'mclSetGainMode': ('int', 'int, int'),  # gain, remember (config_gainmode)
 'awake_screen': ('int', 'void'),  # the screen lit if dark, no lock window (a card app's wake)
 'mclGetLyricSize': ('int', 'void'),  # the playing track's lyric lines, 0 without
 'player_play_pause': ('int', 'void'),
 'player_next_music': ('int', 'void'), 'player_prev_music': ('int', 'void'),
 'getBtLinkSize': ('int', 'void'), 'getBtLinkItem': ('int', 'int, int *, char *'),
 'getBtLinkStatus': ('int', 'char *'), 'addBtLinkItem': ('void', 'char *, int'),
 'updateBtLinkStatus': ('int', 'int, char *'), 'checkPairDev': ('int', 'char *'),
 'getBtService': ('int', 'char *'),
 'btctl_create_daemon_thread': ('int', 'void *'),
 'sendBtHeadsetPlayInfo': ('int', 'void'),  # no payload call: test/q2emu.py answers it for stock's
 'initBluetoothParam': ('void', 'void'),
 'btctl_set_prompt_callback': ('void', 'void *, void *'),
 'btctl_device_status_callback': ('void', 'void *, void *'),
 'btctl_set_a2dp_callback': ('void', 'void *, void *'),
 'btrecvA2dpFunc': ('int', 'int, void *, void *'),
 'mclGetCueFlag': ('int', 'void'),  # the playing record has a CUE start or end
 'mclGetPlayStatus': ('int', 'void'),  # 1 stopped, 2 playing, 3 paused (mclStop, mclSetResume, mclSetPause)
 'player_stop': ('int', 'void'),
 'player_save_stop': ('int', 'void'),  # a playing or paused queue stopped, its status and place kept for player_save_start; nothing when stopped
 'mclOrderStop': ('int', 'void'),  # {mcl-orderstop}, whatever the status (mclStop sends nothing when demo isn't playing): hciplayer closes a PCM left open (output_volume.c player_off)
 'player_save_start': ('int', 'int'),  # pause: mclStartPlayer at the saved seek, then paused if set
 'mclSetSavePlayStatus': ('int', 'int'),  # what player_save_start resumes: 2 playing, 3 paused, 1 nothing (0x5c2458)
 'mclGetSavePlayStatus': ('int', 'void'),  # player_save_stop's mclGetPlayStatus, unless that was 1
 'save_memoryplay_info': ('int', 'void'),  # Memory playback's queue and position, as into_poweroff saves them
 'mclSetDacPwr': ('int', 'int'),
 'reset_poweroptions_timer': ('int', 'int, int, int'),
 'toolSetBackLight': ('int', 'int'),  # the panel's level, 1 its lowest; config_lightness gives it g_lightness + 1
 'btmenu_setting_row_build': ('void', 'widget_t *, int'),  # Bluetooth Options keeps the native controls
 'btctl_transport_get_volume': ('int', 'void'),
 'btctl_transport_set_volume': ('int', 'int'),
 'device_set_volume': ('int', 'int, int'),  # volume, notify: the DAC's or hciplayer's, as the volume dialog
 # dac_take (output_volume.c): the headphone output as a headset insert sets it, then PCM mode and unmuted, as AirPlay's page
 'config_outputchannel': ('int', 'int, int'),  # g_headset_output, 2
 'mclSetPcmMode': ('int', 'void'),
 'mclSetMute': ('int', 'int'),
 'mclSetGaplessMode': ('int', 'int'),  # Crossfade turns stock's Gapless on as its row does (crossfade.c gapless_on)
 'toolsTrimLeft': ('void', 'char *'),
 'switch_charge_enable': ('int', 'int'),  # 1 charges: the active-low charge enable on GPIO PE22 (usbmode_page_init)
 'toolsGetChargeStatus': ('int', 'void'),  # battery/status now, including -1 for Discharging
 'toolsGpioSetValue': ('int', 'const char *, int'),
 'toolsGpioGetValue': ('int', 'const char *'),  # USB charge inhibit readback, not a current measurement
 # Coverflow's Sort: another ORDER BY over getAllAlbum's grouping, filled by its own row callback
 'toolsQueryDbTable': ('int', 'const char *, const char *, void *, int'),  # db, sql, row, name sort
 'album_row': ('int', 'void *, int, char **, char **'),
 'db_song_row_callback': ('int', 'void *, int, char **, char **'),  # select * rows of songtable: a song record each (songs_by_path)
 'albumcoverinfo_init': ('int', 'void *'),  # a list's cover tasks, each a copy of its row's name and path
 'class_icon': ('int', 'widget_t *, int'),  # Artists, Composers and Genres rows' img_icon (CLASS_ICON)
 'albuminfo_row': ('int', 'widget_t *, int'),  # the album page's row i in a list_item (ringnav_album_row)
 'songlist_row': ('int', 'widget_t *, int'),  # Go to Album's row i bound to a pooled button (ringnav_songlist_row)
 'np_info': ('int', 'widget_t *'),  # Now Playing's info page labels (ringnav_np_info)
 'ab_x': ('int', 'int'),  # an A-B marker's x for a point (ringnav_ab_x)
 'getFormatString': ('int', 'const char *, char *, int'),  # a string's label in the language: key, out, size
 # Lyrics and cover search (onlinematch.c): demo's cJSON, a node's valuestring at +16
 'cJSON_Parse': ('void *', 'const char *'), 'cJSON_ParseWithOpts': ('void *', 'const char *, const char **, int'), 'cJSON_Delete': ('void', 'void *'),
 'cJSON_GetArraySize': ('int', 'void *'), 'cJSON_GetArrayItem': ('void *', 'void *, int'),
 'cJSON_GetObjectItem': ('void *', 'void *, const char *'),
 'online_getkeyword_info': ('void', 'char *'),  # stock's lyric keywords (0x600 bytes), copied under its lock
 # the cover match's candidate URLs (onlinematching_page shows each), under the same lock
 'online_addcoverlist': ('void', 'const char *'), 'online_getsize_coverlist': ('int', 'void'),
 # Tidal's list replies (tidal.c tidal_pages): /tmp/tidal_<thread> parsed into stTidalTracks
 'parseTidalPlaylistDetailJson': ('int', 'const char *'), 'parseTidalAlbumDetailJson': ('int', 'const char *'),
 'parseTidalColTracksJson': ('int', 'const char *'),
 # A card app's library update (addon_library.c): stock's Import Playlists, and its folder listing
 'importPlayList': ('int', 'void'), 'toolsGetDirectoryM3u8': ('int', 'const char *, void *'),
 'mclSetSeek': ('int', 'int'),  # the player's seek in file seconds; it plays on from there, or on Play once paused
 # Smart Wi-Fi (smart_wifi.c smart_poll): stock's Wi-Fi switch, a toggle of g_wififlag (its callers pass 1,
 # the background connect), the link and the queue's type
 'wifi_switch': ('int', 'int'),
 'synclink_string': ('void', 'void *, const char *'),
 'networkGetConnectStatus': ('int', 'void'),  # 0 no link (networkStop), above 0 connected
 'mclGetPlayType': ('int', 'void'),  # the queue's type: 2, 3, 0xf1 and 0xf2 stream (on_wm_timer_networkstatus)
 'dmrStopService': ('int', 'void'),  # netservice.c: the worker after a disconnect
 # QPlay's queue (netservice.c ringnav_qplay_insert): its size, the waiting tracks put in at a place or dropped, a range taken out
 'dmrRenderQplayQueueSize': ('int', 'void'), 'dmrRenderQplayQueueInsert': ('void', 'int'), 'dmrRenderClearQPlayList': ('void', 'void'),
 'dmrRenderQplayQueueRemoveRange': ('void', 'int, int'),
}
# Local stock routines in the SHA-256-pinned V1.39 executable.
PRIVATE_FUNCTIONS = {
    'localmusic_album_on_timer': HOOKS['localmusic_album_on_timer'][0],
    'localmusic_album_on_load_data': HOOKS['localmusic_album_on_load_data'][0],
    'localmusic_artistinfo_on_timer': HOOKS['localmusic_artistinfo_on_timer'][0],
    'localmusic_artistinfo_grid': HOOKS['localmusic_artistinfo_grid'][0],
    'artist_refresh_covers': 0x4b05ac,
    'localmusic_localclass_on_timer': HOOKS['localmusic_localclass_on_timer'][0],
    'localmusic_localclass_row_bind': HOOKS['localmusic_localclass_row_bind'][0],
    'localmusic_localclass_page_on_foreground': HOOKS['localmusic_localclass_page_on_foreground'][0],
    'text_edit_width': 0x664870,
    'synclink_string': 0x5b14d0,  # std::string(const char *), responseBrowseFolder's (netservice.c ringnav_text)
    'tools_fix_kana_combining_marks': HOOKS['tools_fix_kana_combining_marks'][0],
    'library_name_cmp_pinyin': 0x5d0808,
    'library_name_cmp': 0x5d1120,
    "playlist_delete_click": 0x4b6438,
    'keylock_rows': HOOKS['keylock_rows'][0],
    'timezone_row': HOOKS['timezone_row'][0],
    'quick_lock': HOOKS['quick_lock'][0],
    "playlist_rebuild": HOOKS['playlist_rebuild'][0],  # picker init and re-entry rebuild all rows
    "stock_search": 0x538bf4,
    'tidal_collection_clear': HOOKS['tidal_collection_clear'][0],
    'playing_page_resume_timer': HOOKS['playing_page_resume_timer'][0],
    'search_load_results': HOOKS['search_load_results'][0],
    'search_dialog_on_foreground': HOOKS['search_dialog_on_foreground'][0],
    'search_run_query': HOOKS['search_run_query'][0],
    'search_track_highlight_playing': 0x49c838,  # the Songs tab's rows restyled, the playing song's as playing (widget_foreach)
    'search_timer_start': 0x49df14,  # the dialog's 500 ms refresh timer, started if none is stored
    "slide_menu_item_width": 0x609e80,
    "slide_menu_on_scroll_done": 0x60a494,
    "mcl_preload": HOOKS['mcl_preload'][0],
    "mcl_open_preload": HOOKS['mcl_open_preload'][0],
    "btmenu_setting_row_build": 0x4c3b58,
    "btmenu_rows": HOOKS['btmenu_rows'][0],  # systemset_bluetooth_page's list: rows, paired, found
    "mcl_shuffle_pick": 0x5be2d0,
    "album_row": 0x50a944,  # getAllAlbum's sqlite3_exec callback: id, album, songer, fileurl to a record
    "db_song_row_callback": 0x509ed8,  # select * rows' sqlite3_exec callback: a song record from each songtable row
    "folder_refresh": 0x5359fc,  # folder_page's navbar and table from p_deque_showlist (its init, back)
    # album_page's btn_albumswitch click (its window as ctx): flips album_modetype, saves PLAYSET ALBUMTYPE, forgets the
    # table's kept focus and scroll, rebuilds it at the other row height and clamps the scroll
    "album_covermode": 0x4a49d4,
    "class_icon": 0x4b23d8,  # a category row's picture: the head for Artists, a genre icon, else .downpic
    "screensaver_rows": HOOKS['screensaver_rows'][0],  # the Lock screen page's rows and picture grid
    "folder_click": HOOKS['folder_click'][0],  # folder_page's row click (folder_enter, then a file's queue)
    "saver_cover": HOOKS['saver_cover'][0],  # the lock window's img_playcover from the playing track
    "saver_unlock": 0x542788,  # the lock window's app_gesture slide (event 0x2004): ends its timer, window_close
    "albuminfo_row": 0x4a80b4,  # the album page's song row builder (DISC_ROWS)
    "songlist_row": 0x53be88,  # Go to Album's row bind (DISC_ROWS)
    "np_info": 0x53f798,  # Now Playing's info page labels, from the track (NP_INFO_CALL)
    "ab_x": 0x53f4f8,  # an A-B marker's x, on the boot set's np_bar_x and np_bar_w (AB_X_CALLS)
    "fwupdate_tf": 0x4c7fb4,  # systemset_fwupdate_page's row 0 click (0x4c85cc): stock's TF card update
    'lcd_mem_draw_glyph': HOOKS['lcd_mem_draw_glyph'][0],
    'lcd_mem_get_line_length': 0x6a9100,
    'glyph_pixel_bgra8888': 0x6a9be4,
    'blend_pixel_bgra8888': 0x6c90f0,
    "stbtt_FindGlyphIndex": 0x688144,  # stb_truetype's, static: font_stb's get_glyph (0x68c054) calls it at 0x68c140
    # Smart Wi-Fi's held stock actions (smart_wifi.c smart_hold)
    "stream_row": HOOKS['stream_row'][0],  # Streaming's Tidal row: atoi of the button's name
    "netservice_row": HOOKS['netservice_row'][0],  # Network service's DLNA, AirPlay and Wi-Fi transfer
    "playermore_online": HOOKS['playermore_online'][0],  # More's Download Cover & Lyrics: (window)
    "specfolder_click": HOOKS['specfolder_click'][0],  # Scan Folders' row click
    "specfolder_scan": HOOKS['specfolder_scan'][0],  # ... and its Scan button's (btn_startscan)
    "standby_row": HOOKS['standby_row'][0],  # the Standby page's row click: the hook's address check reads it here
    "png_thumb": HOOKS['png_thumb'][0],  # stock's PNG and JPEG thumbnailers (coverflow_art.c embedded_big)
    "jpeg_thumb": HOOKS['jpeg_thumb'][0],
}
GLOBALS = ['tidal_albuminfo_thread_run', 'tidal_collection_thread_run',  # 2: a Tidal list loaded
           'addplaylists_flag',  # My Collection is choosing a playlist regardless of the selected tab
           'savestartbt', 'transposition', 'tidalfurlstart',  # a stream to start paused; 1 arms Now Playing's online tick (tidal.c app_start)
           'isFav_playing',  # Now Playing's heart on a 0xf1 track: 1 a favourite (tidal.c app_fav)
           'g_time_zone','g_playspeed_mode', 'g_time24h_flag', 'g_backlight_status', 'g_lockscreen_pageflag', 'g_testmode_flag',
           'g_keylock_flag', 'g_keylock_mode', 'g_screensaver_mode', 'g_lightness',
           'g_bluetoothflag', 'g_btcoding', 'bt_linkstatus', 'g_guideflag', 'g_poweroff_state', 'g_usblink_status', 'bt__recv_pageflag',
           'g_power_longkey', 'g_ingore_bootkey_flag', 'g_equalizer_flag', 'g_navbar_status', 'g_playcover_type',
           'g_keytone_flag', 'g_folder_layer', 'g_otg_status', 'g_delete_flag', 'g_volume', 'g_maxvolume',
           'g_sleepflag',  # the Sleep Timer's switch: 1 while its count (g_sleep_time) runs (sleep_row.c)
           'g_standbyflag',  # Auto-standby's switch (SYSSET STANDBYMODE): 1 on (system.c ringnav_standby_row)
           'g_output_way',  # the headphone jacks' output: 1 Line Out (systembar_showface's "LO")
           'g_po_status', 'g_bal_status',  # 3.5 mm and 4.4 mm jacks: 1 plugged (check_headset_status)
           # one-shot flags Now Playing's update consumes: a track change, a forced refresh, the cover parsed (ringnav_np_tick)
           'g_autochange_flag', 'g_forcerefresh_flag', 'g_playcover_finishflag',
           'g_usbvol_mode',  # USB DAC volume: 0 fixed, else the volume (config_usbvolmode, device_set_volume)
           'g_usbdac_chargeflag',  # USB mode's charge choice, which switch_charge_enable gets there
           'g_savepower_mode',  # Auto-shutdown's time: 0 off, 1 to SHUTDOWN_TIMES (system.c ringnav_standby_row)
           'g_memory_play', 'g_carmode', 'g_carmode_state',  # In-Vehicle Mode (pod_click)
           'g_block_withoutphone_flag',  # Require Output (check_forbid_play_no_headset's switch)
           'g_bigcovermode', 'g_foldercover_flag',  # Enlarged Album Art (1 on) and Folder Album Cover (pod_click)
           'g_headset_output',  # the output config_outputchannel sets: 0, 1 the jacks, 2 Bluetooth
           'g_usbmode',  # USB mode: 1 Audio and DAC, else USB Storage (usbmode_page_init)
           'g_usbdet_value',  # 1 while a USB cable is in (USB mode's scan prompt outlives it)
           'g_last_otgid',  # 1 while check_otg_status powers a USB device (PE22 off, PC20's 5 V out on)
           # Smart Wi-Fi (smart_wifi.c smart_poll): the Wi-Fi switch's state and stock's own gates on
           # toggling it (wifi_initstatus 0, wifi_connectstatus not 1, connecting), Network service's
           # AirPlay and DLNA, SyncLink (2: over Wi-Fi) and its session, Wi-Fi transfer and a pending time sync
           'g_wififlag', 'wifi_initstatus', 'wifi_connectstatus', 'g_airplayflag', 'g_dlnaflag',
           'g_synclinkflag', 'g_syncLink_status', 'g_wifitransport_flag', 'g_syncnettime_flag',
           'g_allselect_flag']  # a multi-select page's select-all picture: 1 with every row ticked (scan_folders.c)
# Audited stock browsing state, deque pointers, art locks, the status bar widget
# (system_bar_init stores it), the playing cover's track path and the playing track's tags as
# player_get_id3info parsed them; sizes are checked against the ELF.
CONTEXT_DATA = {'bt_showcoding': 4, 'bt_a2dp_direction': 4, 'g_memory_info': 3476, 'g_folder_path': 1024, 'g_class_type': 4,
                'g_local_classinfo_save': 912, 'g_artist_type': 4, 'album_modetype': 4, 'g_sort_flag': 4,
                'g_playlistsort_flag': 4,  # a playlist's Sort (PLAYLISTSORT): 0 by name, else Time added
                'p_deque_playlist': 4, 'p_deque_showlist': 4, 'tools_pdeq_directory': 4, 'mcl_pdeqplaylist': 4,
                'p_deque_searchshowlist': 4, 'g_historical_record': 256,  # Search's list and the text it was asked for
                'parse_cover_mutex': 24, 'g_playcover_mutex': 24, 'system_bar': 4, 'g_lastcover_url': 1024,
                'g_dacoff_time': 4, 'p_vector_select_record': 4,
                'g_backlight_time': 4,  # Screen Off Time: seconds remaining, check_to_poweroption
                'g_play_id3_info': 2716,
                'g_song_name': 512, 'g_song_artist': 256,  # the title and artist Now Playing's update draws
                # Artists' source (PLAYSET ARTISTTYPE, the artist page's switch: 1 album artist);
                # the battery level (0-100) and the charger's state (1, 2 charging), get_battery_capacity's
                'artist_type': 4, 'g_power_capacity': 4, 'g_power_chargestate': 4,
                'pdeq_albumcoverlist': 4, 'aclist_mutex': 24,
                'tidalStreamingLevelNow': 4,  # the quality the Tidal URL thread asked for
                # Download All (tidal.c tidal_poll) asks the thread for a song as get_tidal_trackurl does: the
                # Streaming quality it will ask at, the id it copies and the mutex it copies it under
                'tidalStreamingLevelNext': 4, 'tidalsongid': 1024, 'tidalmutex': 24,
                'stTidalTracks': 16,  # a Tidal track list: total, limit, offset, its deque
                'selection_collection': 4,  # My Collection's tab, 3 for Tracks
                'g_pressdown_y': 4,  # the touch's start, the window manager's pointer-down writes it
                'g_dropdown_menu_state': 4,  # Quick Settings: 1, 2 while it slides or follows a swipe, 3 open
                # the lock screen's picture (SYSSET SCREENSAVERPATH) and the picker's list
                'g_screensaver_picture': 256, 'p_deque_screensaverlist': 4,
                'localBtName': 256,  # Bluetooth Name, filled when the radio is ready
                'promptinfo_bt': 40,  # pending byte, prompt type and text
                'bt_connectstatus': 4,  # a link thread runs (1), ended (2), checked (3)
                'bt_initstatus': 4,  # Bluetooth's start-up status: -102 is stock's "Bluetooth abnormal" (system.c reboot_record)
                'g_sleep_time': 4}  # the Sleep Timer's seconds left: OK sets it, check_to_poweroption counts it down
# Windows the payload creates at runtime (window_create), so no rootfs asset names them.
PAYLOAD_WINDOWS = {'playlistedit_page', 'chapters_page', 'coverflow_page', 'games_page', 'cardapps_page', 'mostplayed_page', 'shuffle_page', 'upnext_page', 'ratings_page', 'era_page', 'era_albums_page', 'rated_page', 'longsongs_page',
                   'streamconf_page', 'tidal_downloads', 'apps_page',
                   'addon_page', 'sourcenp_page', 'app_songs', 'qrcode_page', 'battery_page', 'setup_page'}
ICONS = [f'menu_{c}{s}.png' for c in ('coverflow', 'rockbox') for s in ('', 'down')]
# The stock EQ preset page and the images only it and the stock equalizer page show: the PEQ
# editor clears that page's widgets on init and never binds the preset button, so none can load.
STOCK_EQ = ['release/assets/default/raw/ui/playset/preseteq_page.bin'] + [
    f'release/assets/default/raw/images/xx/{n}.png' for n in
    ['eq_bg', 'eq_off', 'eq_sidebg', 'eqbox'] + [f'eq_{p}{s}' for p in
    ('blues', 'classical', 'custon', 'dance', 'jazz', 'metal', 'pop', 'rock', 'scene') for s in ('', '_select')]]
# Stock V1.39's Album Wall, spectrum and VU pages, and the images only they and the buttons that open them show.
# Q2 Pod offers none: tools/ipod.py takes their Home card and their two Now Playing buttons out of the assets, and
# only those widgets' click handlers name the pages (on_home_coverflow_onclick, and Now Playing's two in
# tools/stock_map.tsv, playing_page_vu_on_click and playing_page_spectrum_on_click), so nothing can load them.
STOCK_PAGES = [f'release/assets/default/raw/ui/{n}_page.bin' for n in ('coverflow', 'spectrum', 'vu')] + [
    f'release/assets/default/raw/images/xx/{n}.png' for n in
    ['default_album_coverflow', 'play_spectrum', 'play_spectrumdown', 'play_vu', 'play_vudown', 'spectrum_back', 'spectrum_bar',
     *(f'spectrum_point{i}' for i in range(12)), 'vu_back', 'vu_dot', 'vu_left', 'vu_right']]
# Superseded library versions (the unversioned and soname links already resolve to the newer ones)
# and on-device debugging tools; nothing in the rootfs names them.
OBSOLETE = ['usr/lib/libdbus-1.so.3.19.8', *(f'usr/lib/lib{n}-2.0.so.0.5400.3' for n in
            ('gio', 'glib', 'gmodule', 'gobject', 'gthread')),
            *(f'usr/bin/{n}' for n in ('strace', 'strace-log-merge', 'sqlite3', 'hcidump'))]

# Left out, though each makes the payload smaller, because LLVM can miscompile with them on MIPS:
# -mllvm -disable-mips-df-succbb-search=false (16 KB) can copy the instruction after an atomic's LL/SC loop into its
# SC-retry delay slot, which runs it again each time an SC fails; -mllvm -enable-tail-merge=true (8 KB) adds jumps
# LLVM treats as overwriting $at while the merged code still reads it, so a later pass can drop the value.
FLAGS = ['--target=mipsel-linux-gnu','-march=mips32r2','-mabi=32','-mfp64',
         '-mno-abicalls','-fno-pic','-G0','-ffreestanding','-fno-builtin',
         '-fno-stack-protector','-fno-unwind-tables','-fno-asynchronous-unwind-tables',
         '-Oz','-Wall','-Wextra','-Werror','-Wno-unused-parameter',
         # Every payload unit and helper builds clean with these. Left out: -Wcast-align (P() on stock's structs),
         # -Wsign-conversion, -Wcomma, -Wmissing-prototypes (the hooks are entry points stock's code calls).
         '-Wshadow','-Wimplicit-int-conversion','-Wconditional-uninitialized','-Wmissing-variable-declarations',
         '-Wvla','-Wundef']
# navigation.c and the files split out of it (patch/navigation.h), each its own object, linked in this order.
NAVIGATION = ['navigation.c', 'dialogs.c', 'marquee.c', 'theme_images.c', 'cover_blur.c', 'lock_glass.c', 'library_query.c', 'hires.c', 'theme_engine.c', 'playlists.c', 'classic_pages.c', 'home.c', 'np_bar.c', 'volume.c', 'smart_wifi.c', 'wifi_name.c', 'system.c', 'card_layout.c', 'usb_charge.c', 'tags.c', 'scrobble_ui.c', 'lastfm_link.c', 'library_lists.c', 'list_position.c', 'play_all.c', 'durations.c', 'library_scan.c', 'script.c', 'coverflow_position.c', 'ratings.c', 'scan_folders.c', 'scan_subfolder.c', 'folder_delete.c', 'battery.c', 'setup.c', 'settings_backup.c', 'np_lyrics.c', 'quick_settings.c', 'flat.c', 'glass.c', 'clock.c', 'queue_menu.c', 'playlist_range.c', 'np_marks.c', 'np_centred.c', 'rotate.c', 'raster.c', 'netservice.c', 'addon_bar.c', 'side_seek.c', 'language.c', 'kb_cursor.c', 'typing.c', 'hangul.c', 'bidi_text.c', 'card_theme.c', 'card_rules.c', 'sleep_row.c', 'shortcut_pick.c', 'accent_pick.c', 'startup_pick.c', 'theme_pick.c', 'theme_memory.c', 'theme_fonts.c', 'theme_pictures.c', 'theme_motion.c', 'name_sort.c', 'record_sort.c', 'album_sort.c', 'discs.c', 'album_header.c', 'window_split.c', 'bt_handover.c', 'bt_volume.c', 'btmeta.c', 'samplerate.c', 'albumskip.c', 'tag_split.c', 'playlist_repair.c', 'resume.c', 'row_layout.c', 'setting_edit.c', 'library_pages.c', 'settings.c', 'status_bar.c', 'now_playing.c', 'carousel.c', 'chapters_page.c', 'output_volume.c', 'ui_loop.c', 'input_gates.c', 'centre_return.c', 'sound_panel.c', 'source.c', 'station.c']

def lastfm_app(out):
    """Q2 Pod's own Last.fm API pair, which scrobble.c takes for a card whose file has none, as
    out/lastfm_app.h: from the file Q2_LASTFM names, else ~/.config/q2-pod/lastfm.ini (API_KEY= and
    API_SECRET= lines), never from the repo. Each is XORed with a pad made from the pair, so a build
    comes out the same every time and neither is found by a string search (no more than that:
    docs/internals.md#scrobbling). Without both, no header: the build has no pair of its own."""
    path = pathlib.Path(os.environ.get('Q2_LASTFM', '~/.config/q2-pod/lastfm.ini')).expanduser()
    pair = dict(re.findall(r'^[ \t]*(API_KEY|API_SECRET)[ \t]*=[ \t]*(\S+)', path.read_text(), re.M)) if path.is_file() else {}
    if len(pair) < 2:
        (out/'lastfm_app.h').unlink(missing_ok=True)  # a retry after a failed build may have a previous pair
        if pair:
            missing = 'API_SECRET' if 'API_KEY' in pair else 'API_KEY'
            print(f'{path} has no {missing}: no Last.fm pair built in')
        return
    key, secret = pair['API_KEY'].encode(), pair['API_SECRET'].encode()
    check(all(re.fullmatch(rb'[0-9a-f]{32}', v) for v in (key, secret)), f'{path}: API_KEY and API_SECRET are 32 hex digits')
    pad = hashlib.sha256(key + secret).digest()
    rows = [pad, bytes(a ^ b for a, b in zip(key, pad)), bytes(a ^ b for a, b in zip(secret, pad))]
    (out/'lastfm_app.h').write_text('static const unsigned char fm_app[3][32] = {' +
                                    ', '.join('{' + ','.join(map(str, r)) + '}' for r in rows) + '};\n')

def compile_all(commands):  # pragma: no mutate block
    """Run each compile, Q2_JOBS (4) at a time."""
    with concurrent.futures.ThreadPoolExecutor(int(os.getenv('Q2_JOBS', '4'))) as pool:
        list(pool.map(lambda command: run(*command), commands))

# The payload's files that read what a server, an app or a song sends. Their functions that keep a char array have the
# stack guard (docs/internals.md#stack-guard); the whole payload's would take 18 KB of its room, these take 7.5.
GUARDED = {'addon.c', 'addon_library.c', 'addon_player.c', 'airplay.c', 'app_store.c', 'btmeta.c', 'card_rules.c', 'card_theme.c', 'chapters.c', 'coverflow_art.c',
           'lastfm_link.c', 'lyrics.c', 'netupdate.c', 'onlinematch.c', 'playlist_repair.c', 'playlists.c', 'q2spot.c', 'scrobble.c', 'secrets.c', 'settings_backup.c',
           'station.c', 'tag_split.c', 'tags.c', 'theme_pictures.c', 'tidal.c', 'xiph.c'}

def guard(name):
    """The payload file's flags for the stack guard, after FLAGS, which leave it off."""
    return ['-fstack-protector'] if name in GUARDED else []

def compile_payload(out):  # pragma: no mutate block
    """Compile and link the payload."""
    from peq import compile_common
    lastfm_app(out)
    extra = compile_common(out, out/'stock-demo')  # also writes the libc/libcstl imports navigation.c uses
    nav = [out/f'{name[:-2]}.o' for name in NAVIGATION]
    compile_all(('clang', *FLAGS, *guard(name), '-I', out, '-c', ROOT/'patch'/name, '-o', o) for name, o in zip(NAVIGATION, nav))
    # A stock function used as a value takes its stub's address, not stock's, unless peq.py's STOCK_BY_ADDRESS names it.
    for o in [*nav, *extra]:
        for line in run('readelf','-rW',o).splitlines():
            if 'stock_call_' in line: check('R_MIPS_26' in line, f'{o.name} uses {line.split()[-1]} as a value: add it to STOCK_BY_ADDRESS')
    asm = ['.set noreorder', '.text']
    resume = {x: address for address, _, x in HOOKS.values() if x}
    for x, address in resume.items():
        asm += [f'.globl stock_{x}_trampoline', f'stock_{x}_trampoline:', f'lui $gp, {GP >> 16}',
                f'ori $gp, $gp, {GP & 65535}', f'j 0x{address + 12:x}', 'nop']
    (out/'trampoline.S').write_text('\n'.join(asm)+'\n')
    run('clang',*FLAGS,'-c',out/'trampoline.S','-o',out/'trampoline.o')
    run('ld.lld','-m','elf32ltsmip','--gc-sections','-O2','--icf=safe','-T',ROOT/'patch/link.ld','-e','ringnav',
        *[f'--undefined={name}' for _, name, _ in HOOKS.values()], f'--undefined={GRADIENT_LEAF[2]}', '--undefined=ringnav_lrc_open',
        '--undefined=ringnav_sort_numbers', '--undefined=ringnav_sort_copy', '--undefined=ringnav_sort_file', '--undefined=ringnav_listing_name',
        '--undefined=ringnav_listing_path', '--undefined=ringnav_listing_suffix', '--undefined=ringnav_playlist_row',
        '--undefined=ringnav_cover_name',
        '--undefined=ringnav_cue_colon',
        '--undefined=ringnav_find_cue', '--undefined=ringnav_row_number', '--undefined=edit_caret_width',
        '--undefined=ringnav_name_150', '--undefined=ringnav_name_300',
        '--undefined=addon_m3u_at', *[f'--undefined={e}' for _, e, *_ in M3U_IO],
        '--undefined=ringnav_export',
        '--undefined=ringnav_tidal_urls',
        f'--undefined={WM_PAINT_LEAF[2]}', f'--undefined={QUEUE_LEAF[2]}', f'--undefined={FONT_GLYPH_LEAF[2]}', '--undefined=ringnav_glyph_added', '--undefined=ringnav_audio_extension', '--undefined=ringnav_record_sort', '--undefined=start_mute', '--undefined=start_sleep', '--undefined=lock_clock_format', '--undefined=ringnav_genre_copy', '--undefined=ringnav_lyric_save', '--undefined=ringnav_lyric_drop', '--undefined=ringnav_cover_copy','--undefined=ringnav_folder_rm','--undefined=ringnav_bootmode', '--undefined=lockscreen_access','--undefined=lockscreen_dark','--undefined=ringnav_ts_read',
        '--undefined=ringnav_text',
        '--undefined=ringnav_baidu_poll', '--undefined=ringnav_tidal_poll', '--undefined=ringnav_tidal_url', '--undefined=addon_m3u_dir', '--undefined=ringnav_m3u_name', *[f'--undefined={e}' for e in sorted({e for e, *_ in ICONV_CMD_CALLS})], '--undefined=ringnav_playlist_add', f'--undefined={COVERINFO_CALL[2]}',
        '--undefined=ringnav_http_options',
        '--undefined=ringnav_qplay_insert', '--undefined=ringnav_qplay_remove',
        '--undefined=coverflow_player_cover', '--undefined=coverflow_grid_cover', '--undefined=coverflow_album_cover', '--undefined=coverflow_folder_cover', '--undefined=headset_bt_init',
        '--undefined=headset_status_register', '--undefined=headset_bt_autolink', '--undefined=headset_bt_service', '--undefined=headset_bt_receive', '--undefined=headset_pair_prompt', '--undefined=headset_pair_code', '--undefined=btmeta_refresh', '--undefined=ringnav_scan_subfolder', *[f'--undefined={guard[2]}' for guard in PNG_GUARDS],
        '--undefined=ringnav_transfer_open',
        '--undefined=ringnav_airplay_start',
        *[f'--undefined={name}' for *_, name in WIFI_NAME_CALLS],
        f'--undefined={WIFI_ROW_CALL[2]}',
        *nav,out/'trampoline.o',*extra,'-o',out/'patch.elf')
    run('llvm-objcopy','-O','binary','-R','.data',out/'patch.elf',out/'patch.bin')
    run('llvm-objcopy','-O','binary','-j','.data',out/'patch.elf',out/'patch.data')
    return symbols(out/'patch.elf')

def check_layout(payload, ps):
    """The payload at BASE ends by SCRATCH, and its scratch state starts there and fills at most SCRATCH_MAX."""
    check(len(payload) <= SCRATCH-BASE, 'Payload overlaps its scratch page')
    check(ps['__scratch_start'] == SCRATCH, 'Scratch state moved')
    check(ps['__scratch_end'] <= SCRATCH + SCRATCH_MAX, 'Scratch state exceeds its 256 KB')

def check_rootfs_size(size, stock_size):
    """The repacked rootfs image is no larger than stock's, and leaves ROOTFS_FREE_MIN bytes of that size unused."""
    check(size <= stock_size, 'Repacked rootfs exceeds stock size')
    free = stock_size - size
    check(free >= ROOTFS_FREE_MIN, f'Repacked rootfs leaves {free:,} bytes of stock size free, '
                                   f'{ROOTFS_FREE_MIN - free:,} short of ROOTFS_FREE_MIN ({ROOTFS_FREE_MIN:,})')

def patch_avrcp(out, daemon):
    """V1.39 Bluetooth service replies, stream setup, Now Playing attributes and position subscriptions."""
    from ipod import patch_word
    start, end = 0x3bf74, 0x3c260
    check(sha(daemon) == '75282531b4c8f7ad5bfaa41a50b5ed0ab0b4c0974136df13b456300f2a2da6ee',
          'Unexpected bluetoothd for GetItemAttributes')
    obj = out/'btitem.o'
    subprocess.check_call(['clang', *[f for f in FLAGS if f not in ('-mno-abicalls', '-G0', '-fno-pic')],
                           '-fPIC', '-mabicalls', '-mnan=2008', '-mabs=2008', '-c',
                           ROOT/'patch/btitem.c', ROOT/'patch/btposition.c'], cwd=out)
    check('.rel.text' not in run('readelf', '-rW', obj), 'btitem needs relocation')
    run('llvm-objcopy', '-O', 'binary', '--only-section=.text', obj, out/'btitem.bin')
    code = (out/'btitem.bin').read_bytes()
    check(0 < len(code) <= end - start, 'GetItemAttributes outgrew its handler')
    data = bytearray(daemon)
    data[start:start + len(code)] = code
    for edits, name in ((CODEC_RECORD, 'stored codec record'), (LINK_LOSS, 'link loss during setup'), (REPLY_SIZES, 'service reply size')):
        for at, old, new in edits:
            patch_word(data, at, old, new, name)
    def jump(pc, dest, op=0x10000000):
        return op | (((dest - pc - 4) // 4) & 0xffff)
    # Debug logging uses a3, the incoming length. Save it in the free word
    # above the dispatcher's gp spill and restore it after the log call.
    struct.pack_into('<I', data, 0x3ec44, jump(0x3ec44, 0x3c298, 0x14400000))
    struct.pack_into('<I', data, 0x3ed30, jump(0x3ed30, 0x3c2a0))
    struct.pack_into('<4I', data, 0x3c298, jump(0x3c298, 0x3ece8), 0xafa7001c,
                     jump(0x3c2a0, 0x3ec4c), 0x8fa7001c)
    obj = out/'btposition.o'
    payload = bytearray()
    for name, start in [('disconnect', 0), ('subscribe', 0x100), ('tick', 0x500), ('change', 0x900), ('elements', 0xd00), ('items', 0xf00)]:
        path = out/(name + '.bin')
        check('.rel.' + name not in run('readelf', '-rW', obj), name + ' needs relocation')
        run('llvm-objcopy', '-O', 'binary', '--only-section=.' + name, obj, path)
        code = path.read_bytes()
        check(0 < len(code) <= 1024 and len(payload) <= start, 'position hook size')
        payload.extend(bytes(start-len(payload)) + code)
    # In the unused tail of the replaced browsing handler call change(session, event)
    # before stock checks the event mask. Preserve the loop's gp and return address.
    dispatch = [
        0x27bdffe0, 0xafbf001c, 0xafbc0018,  # frame, ra, gp
        0x279924e0,                          # t9 = gp + 0x24e0 (change)
        0x02202025, 0x0320f809, 0x02c02825,  # jalr with s1, s6
        0x8fbc0018, 0x8fbf001c, 0x27bd0020,
        0x03e00008, 0x9622002e,              # displaced lhu v0,0x2e(s1)
    ]
    struct.pack_into('<12I', data, 0x3c260, *dispatch)
    # V1.39 relocates the handler table entry. Both frees use the same
    # destructor at gp (0x13e420) + 0x1be0, the start of the new LOAD.
    for offset, old, new in [
            (0x11f6dc, 0x38c14, 0x140100),
            (0x3d0bc, 0x24040044, 0x24040058),  # g_malloc0, 20 extra bytes
            (0x3d260, 0x8f9995b0, 0x27991be0),  # disconnect: addiu t9,gp,0x1be0
            (0x39c38, 0x8f8595b0, 0x27851be0),  # adapter: addiu a1,gp,0x1be0 for g_slist_free_full
            (0x3e930, 0x8e110000, jump(0x3e930, 0x3c260, 0x04110000)),
            (0x3e934, 0x9622002e, 0x8e110000),  # move lw s1 into delay slot
            (0x39ac8, 0x24490009, 0x24040004),  # addiu $t1, $v0, 0x9 -> addiu $a0, $zero, 4: the settings a player says it has: four, the room on the stack
            (0x39acc, 0x2463ffff, 0x2c690005),  # addiu $v1, $v1, -0x1 -> sltiu $t1, $v1, 5
            (0x39ad0, 0x306300ff, 0x0089180a),  # andi $v1, $v1, 0xff -> movz $v1, $a0, $t1
            (0x39ad4, 0x00694821, 0x24420008),  # addu $t1, $v1, $t1 -> addiu $v0, $v0, 8
            (0x39ad8, 0x24420008, 0x00434821),  # addiu $v0, $v0, 0x8 -> addu $t1, $v0, $v1
            (0x3e2c0, 0x10400018, 0x1040fff1),  # beqz $v0, 0x3e324 -> beqz $v0, 0x3e288: an event past the 13 a session has room for: none of ours
            (0x3e270, 0x10920041, 0x1092003f),  # beq $a0, $s2, 0x3e378 -> beq $a0, $s2, 0x3e370
            (0x3e370, 0x027e1821, 0x2fc2000e),  # addu $v1, $s3, $fp -> sltiu $v0, $fp, 14: and one refused
            (0x3e374, 0x03c01025, 0x1040ffc4),  # move $v0, $fp -> beqz $v0, 0x3e288
            (0x3e378, 0x24040001, 0x027e1821),  # addiu $a0, $zero, 0x1 -> addu $v1, $s3, $fp
            (0x3e388, 0x00441004, 0x03c21004),  # sllv $v0, $a0, $v0 -> sllv $v0, $v0, $fp
            (0x36b50, 0x8f828548, 0x278228e0),  # lw $v0, -0x7ab8($gp) -> addiu $v0, $gp, 0x28e0: GetElementAttributes' answer: elements
            (0x36b5c, 0x2442ba14, 0),  # addiu $v0, $v0, -0x45ec -> nop
            (0x3e538, 0x8f878548, 0x27872ae0),  # lw $a3, -0x7ab8($gp) -> addiu $a3, $gp, 0x2ae0: GetItemAttributes': items
            (0x3e548, 0x24e7b90c, 0),  # addiu $a3, $a3, -0x46f4 -> nop
            (0x3d474, 0x34440106, 0x34440126),  # capability masks
            (0x3d488, 0x34422106, 0x34422126)]:
        check(struct.unpack_from('<I', data, offset)[0] == old, 'position hook mismatch')
        struct.pack_into('<I', data, offset, new)
    append_payload(data, payload, 0x140000, 'AVRCP position')
    return bytes(data)

def compile_helper(out, cat, src, name, rels):
    """Link patch/{src}.c and start.c as name against the stock rootfs's libraries rels, with the stack guard
    (tools/thirdparty.py ARCH), whose value is ld.so's."""
    libs = []
    for rel in [*rels, 'lib/ld-2.28.so']:
        libs.append(out/rel.rsplit('/', 1)[-1])
        libs[-1].write_bytes(cat(rel))
    objs = [out/f'{s}.o' for s in (src, 'start')]
    for o in objs:
        run('clang', *[f for f in FLAGS if f not in ('-mno-abicalls', '-G0')], '-mnan=2008', '-mabs=2008',
            '-mabicalls', '-fstack-protector-strong', '-c', ROOT/'patch'/f'{o.stem}.c', '-o', o)
    run('ld.lld', '-m', 'elf32ltsmip', '-e', '__start', '--dynamic-linker', '/lib/ld-linux-mipsn8.so.1',
        '--image-base=0x400000', '-z', 'noexecstack', '--gc-sections', '-s', '--hash-style=sysv', '--build-id=none',
        *objs, *libs, '-o', out/name)
    return (out/name).read_bytes()

def append_payload(image, payload, base, label, state=None):
    """Map payload at base through the image's final PT_NULL header, readable and executable, never writable.
    Its static state, if any, is (address, initial bytes, size in memory): a second LOAD, writable and never
    executable, for which PT_NOTE goes (Linux and MIPS's ld.so make no use of a program's) and the headers
    after it move up one."""
    segs = segments(image)
    nulls = [(o,p) for o,p in segs if p[0] == 0]
    check(len(nulls) == 1 and nulls[0][0] == segs[-1][0], f'{label}: no final PT_NULL slot')
    check(all(p[2]+p[5] < base for _,p in segs if p[0] == 1), f'{label}: payload mapping overlaps')
    at, loads = nulls[0][0], [(base, payload, len(payload), 5)]
    if state:
        notes = [o for o,p in segs if p[0] == 4]
        check(len(notes) == 1, f'{label}: no single PT_NOTE to replace')
        check(base+len(payload) <= state[0] and state[0]%65536 == 0, f'{label}: state not on a 64 KB boundary past its payload')
        image[notes[0]:at] = image[notes[0]+32:at+32]
        at -= 32
        loads.append((*state, 6))
    for address, data, memsz, flags in loads:
        off = (len(image)+65535)&~65535
        image.extend(bytes(off-len(image)))
        image.extend(data)
        struct.pack_into('<8I',image,at,1,off,address,address,len(data),memsz,flags,65536)
        at += 32

TAG_C = 'usr/lib/libtag_c.so.2.0.1'
TAG_C_SHA = 'b00f06c20b33b1238d095fcbcd9e9e04594e715b44e8a9e1a0aa9e3962e8b2b1'

def patch_m4b_cover(raw):
    """Extend the pinned TagLib cover dispatcher with its existing MP4 extractor: tools/m4b_cover.S."""
    from ipod import branch, patch_word
    check(sha(raw) == TAG_C_SHA, 'Unexpected TagLib cover library')
    image = bytearray(raw)
    base, site = 0x30000, 0x125ac
    payload = assemble('m4b_cover', base, f'-DBASE={base:#x}')[0]
    append_payload(image, payload, base, 'TagLib cover')
    patch_word(image, site, 0x1040004a, branch(0x10000000, site, base), 'TagLib M4A cover branch')
    return bytes(image)

TAGLIB = 'usr/lib/libtag.so.2.0.1'
TAGLIB_SHA = 'bed4f26432393acfe8d11bb089e5c03f9532c872b26863a0e7547395a7fecb84'

def patch_lengths(image):
    """TagLib's readers of a DSDIFF, a WavPack, a FLAC, a FLAC or Ogg comment and an MP4 item, 30 words. All but the FLAC's took
    a length from the file that led back to bytes it had read: a chunk of negative size, a block whose size wraps to 0, a
    field whose length wraps the position, a data atom under its own 16 bytes, whose rest read as all that follows. So a
    file of a few bytes or KB never ended, or filled RAM with copies. Files with true lengths read as before."""
    from ipod import patch_word
    # DSDIFF::File::read, the root's loop, then DST's, PROP's and DIIN's: tell() + size is under the end. The high halves
    # are ORed, not added, and compared unsigned, so a negative size is past any end. ponytail: in a file over 4 GB the OR
    # can be under the sum, and a size that ends past the file is then met at the file's end instead.
    for at, old, new in ((0x10155c, 0x00759021, 0x00759025), (0x101570, 0x00529021, 0x00529025),  # or s2,v1,s5; or s2,v0,s2
                         (0x101ee4, 0x02c32021, 0x02c32025), (0x101eec, 0x00641821, 0x00641825),  # or a0,s6,v1; or v1,v1,a0
                         (0x101ef0, 0x03c3202a, 0x03c3202b),                                      # sltu a0,s8,v1
                         (0x102148, 0x02832021, 0x02832025), (0x102150, 0x00641821, 0x00641825), (0x102154, 0x03c3202a, 0x03c3202b),
                         (0x102714, 0x02c32021, 0x02c32025), (0x10271c, 0x00641821, 0x00641825), (0x102720, 0x03c3202a, 0x03c3202b)):
        patch_word(image, at, old, new, 'DSDIFF chunk: its size is never negative')
    # WavPack::Properties::read: a block with no samples went on to the next before its size was checked. The check is
    # first now, blockSize - 24 under 1 MB, which stock had 23 bytes lower: two words fewer make room for the move.
    for at, old, new in ((0xbf014, 0x1220ffb4, 0x8fa30030),                                    # lw v1,48(sp)
                         (0xbf01c, 0x8fa30030, 0x2464ffe8), (0xbf020, 0x2471ffe8, 0x00041d02),  # addiu a0,v1,-24; srl v1,a0,20
                         (0xbf024, 0x3c03000f, 0x14600042), (0xbf028, 0x3463ffe9, 0x8fa30044),  # bnez v1,0xbf130; lw v1,68(sp)
                         (0xbf02c, 0x0223182b, 0x1220ffae), (0xbf030, 0x1060003f, 0x00808825),  # beqz s1,0xbeee8; move s1,a0
                         (0xbf034, 0x8fa30044, 0)):
        patch_word(image, at, old, new, 'WavPack block: its size is checked first')
    # FLAC::File::scan: Shanling's leaves the blocks from one over half the free memory unread, and the file valid. As the
    # first block, its STREAMINFO of 34 bytes, that left read() to use a block that isn't there. Over 4 KB it is no FLAC now.
    for at, old, new in ((0xb90a8, 0x16e0ffdc, 0x16e0ffdb), (0xb90ac, 0x8f9983cc, 0x2602ffff),  # bnez s7,0xb9018; addiu v0,s0,-1
                         (0xb90b0, 0x1200ffdb, 0x2c421000), (0xb90b4, 0x00002825, 0x1040ffd8)):  # sltiu v0,v0,4096; beqz v0,0xb9018
        patch_word(image, at, old, new, 'FLAC: its first block is 1 to 4096 bytes')
    # Ogg::XiphComment::parse: the field just cut from the block is as long as its length says, or it is the last
    patch_word(image, 0x92ebc, 0x02402025, 0x02602025, "Xiph comment: the field's own size")  # move a0,s3
    patch_word(image, 0x92ec0, 0x0050102b, 0x0051102b, 'Xiph comment: under its length')       # sltu v0,v0,s1
    # MP4::ItemFactory::parseData2, a data atom's text: length - 16, now 0 when that is negative. The room is the call after
    # it, stock's second copy of the one a name atom's text goes through (0xefbf4): the arguments go to the first.
    for at, old, new in ((0xefcd0, 0x26060010, 0x28e20000), (0xefcd4, 0x02402825, 0x0002380b),  # slti v0,a3,0; movn a3,zero,v0
                         (0xefcd8, 0x0320f809, 0x02402825), (0xefcdc, 0x02a02025, 0x1000ffc5),  # move a1,s2; b 0xefbf4
                         (0xefce0, 0x8fbc0010, 0x26060010)):                                    # addiu a2,s0,16
        patch_word(image, at, old, new, 'MP4 data atom: no text under 16 bytes')

# The DLNA library reads requests from the network as root, inside demo: each of these ended the UI, or wrote past a buffer
# (docs/internals.md#dlna-requests).
DLNA = 'usr/lib/libdmr.so'
DLNA_SHA = 'ab84f9a9ef558917d4f277ed8608cf91d650b6a7ce114e061d4d46ae8920ef3c'
DLNA_REQUESTS = (
    # JSON strings (cJSON): a backslash at the end of the text is refused, and an escape without its four digits is no longer stepped over, closing quote and all
    (0xec184, 0x00000000, 0x8fc20018),  # nop -> lw $v0, 0x18($fp)
    (0xec188, 0x8fc20018, 0x80430000),  # lw $v0, 0x18($fp) -> lb $v1, 0x0($v0)
    (0xec18c, 0x24420001, 0x10600010),  # addiu $v0, $v0, 0x1 -> beqz $v1, 0xec1d0: the text ends after a backslash: no string
    (0xec190, 0xafc20018, 0x24420001),  # sw $v0, 0x18($fp) -> addiu $v0, $v0, 0x1
    (0xec198, 0x00000000, 0xafc20018),  # nop -> sw $v0, 0x18($fp)
    # parse_hex4 leaves $a0 pointing to the first digit. Clear it on each bad digit so a valid
    # \u0000 still advances to the last digit, even though both cases return zero in $v0.
    (0xebd78, 0x00000000, 0x00002025),  # move $a0, $zero
    (0xebe80, 0x00000000, 0x00002025),  # move $a0, $zero
    (0xebf88, 0x00000000, 0x00002025),  # move $a0, $zero
    (0xec090, 0x00000000, 0x00002025),  # move $a0, $zero
    (0xec348, 0x8fc20018, 0x10800002),  # beqz $a0, 0xec354
    (0xec34c, 0x24420004, 0x24820003),  # addiu $v0, $a0, 3
    (0xec408, 0x8fc20018, 0x10800002),  # beqz $a0, 0xec414 (second half of a surrogate pair)
    (0xec40c, 0x24420006, 0x24820003),  # addiu $v0, $a0, 3
    # npupnp's answer_to_connection: a request's body ends at 2,048,000 bytes, the size the library is set to, where std::string's own 1 GB was the limit
    (0x1527f4, 0x3c023fff, 0x3c02001f),  # lui $v0, 0x3fff -> lui $v0, 0x1f
    (0x152f3c, 0x3442ffff, 0x34424000),  # ori $v0, $v0, 0xffff -> ori $v0, $v0, 0x4000
    (0x1538f0, 0x8f848034, 0x1000fc80),  # lw $a0, -0x7fcc($gp)   -> b 0x152af4: MHD_NO, which closes the connection
    (0x1538f4, 0x8f99c4bc, 0x00008825),  # lw $t9, -0x3b44($gp)   -> move $s1, $zero
    # npupnp's queryvalues_cb: an argument without a value is skipped
    (0x154324, 0x10800069, 0x10e00069),  # beqz $a0, 0x1544cc -> beqz $a3, 0x1544cc
    # expat: no document has a DTD, as SOAP's and DIDL-Lite's never do: the keyword DOCTYPE has a byte no XML can hold
    (0x267994, 0x54434f44, 0x54434f01),  # ? -> .word 0x54434f01
    # parseDmrMetaData: metadata without an item is refused as text that is no XML is, and an item without a <res> has no length
    (0xfac3c, 0x27c200b0, 0x8fc200bc),  # addiu $v0, $fp, 0xb0 -> lw $v0, 0xbc($fp)
    (0xfac40, 0x2442000c, 0x8fc300c0),  # addiu $v0, $v0, 0xc -> lw $v1, 0xc0($fp)
    (0xfac44, 0x00002825, 0x1043fffa),  # move $a1, $zero -> beq $v0, $v1, 0xfac30
    (0xfac4c, 0x8f8299cc, 0x10000004),  # lw $v0, -0x6634($gp)   -> b 0xfac60
    (0xfb180, 0x8fc20018, 0x8fc30018),  # lw $v0, 0x18($fp) -> lw $v1, 0x18($fp)
    (0xfb184, 0x24420088, 0x8c620088),  # addiu $v0, $v0, 0x88 -> lw $v0, 0x88($v1)
    (0xfb188, 0x00002825, 0x8c63008c),  # move $a1, $zero -> lw $v1, 0x8c($v1)
    (0xfb18c, 0x00402025, 0x10430075),  # move $a0, $v0 -> beq $v0, $v1, 0xfb364
    (0xfb190, 0x8f82a5ec, 0),  # lw $v0, -0x5a14($gp)   -> nop
    (0xfb198, 0x041114ef, 0),  # bal 0x100558 -> nop
    # std::stoi: what strtol gives, where text without digits and a number out of range threw past every handler
    (0xa2228, 0x14620006, 0x10000006),  # bne $v1, $v0, 0xa2244 -> b 0xa2244
    (0xa229c, 0x10400006, 0x10000006),  # beqz $v0, 0xa22b8 -> b 0xa22b8
    # QPlay's tracks: a field that is missing or is no text is left empty
    (0xf10dc, 0xafc20028, 0x00402025),  # sw $v0, 0x28($fp) -> move $a0, $v0
    (0xf10e4, 0x8fc40028, 0x10400014),  # lw $a0, 0x28($fp) -> beqz $v0, 0xf1138
    (0xf110c, 0x8fc20058, 0x8c430010),  # lw $v0, 0x58($fp) -> lw $v1, 0x10($v0)
    (0xf1110, 0x8c430010, 0x10600009),  # lw $v1, 0x10($v0) -> beqz $v1, 0xf1138
    (0xf1168, 0x8fc2002c, 0x8c430010),  # lw $v0, 0x2c($fp) -> lw $v1, 0x10($v0)
    (0xf116c, 0x8c430010, 0x10600009),  # lw $v1, 0x10($v0) -> beqz $v1, 0xf1194
    (0xf11c4, 0x8fc20030, 0x8c430010),  # lw $v0, 0x30($fp) -> lw $v1, 0x10($v0)
    (0xf11c8, 0x8c430010, 0x10600009),  # lw $v1, 0x10($v0) -> beqz $v1, 0xf11f0
    (0xf1220, 0x8fc20034, 0x8c430010),  # lw $v0, 0x34($fp) -> lw $v1, 0x10($v0)
    (0xf1224, 0x8c430010, 0x10600009),  # lw $v1, 0x10($v0) -> beqz $v1, 0xf124c
    (0xf127c, 0x8fc20038, 0x8c430010),  # lw $v0, 0x38($fp) -> lw $v1, 0x10($v0)
    (0xf1280, 0x8c430010, 0x10600009),  # lw $v1, 0x10($v0) -> beqz $v1, 0xf12a8
    (0xf12d8, 0x8fc2003c, 0x8c430010),  # lw $v0, 0x3c($fp) -> lw $v1, 0x10($v0)
    (0xf12dc, 0x8c430010, 0x10600009),  # lw $v1, 0x10($v0) -> beqz $v1, 0xf1304
    (0xf1334, 0x8fc20040, 0x8c430010),  # lw $v0, 0x40($fp) -> lw $v1, 0x10($v0)
    (0xf1338, 0x8c430010, 0x10600009),  # lw $v1, 0x10($v0) -> beqz $v1, 0xf1360
    (0xf1390, 0x8fc20044, 0x8c430010),  # lw $v0, 0x44($fp) -> lw $v1, 0x10($v0)
    (0xf1394, 0x8c430010, 0x10600009),  # lw $v1, 0x10($v0) -> beqz $v1, 0xf13bc
)

def patch_dlna(raw):
    from ipod import patch_word
    check(sha(raw) == DLNA_SHA, 'Unexpected DLNA library')
    image = bytearray(raw)
    for at, old, new in DLNA_REQUESTS:
        patch_word(image, at, old, new, 'DLNA request')
    return bytes(image)

def patch_id3_frames(raw):
    """TagLib's tag readers, nine words. ID3v2, five: a zero-size frame is kept and the tag goes on past it (stock returned at
    the frame's size check, and again at its size-zero check), and the frames inside a chapter aren't read. A v2.2 PIC converted to APIC keeps its payload size
    less 4, so its 10-byte v2.4 header plus that size is the 6-byte header plus payload on disk. APEv2, four: a tag
    over 30 MB is none, the size over which Shanling's TagLib skips an ID3v2 one, as it is read into RAM whole."""
    from ipod import patch_word
    check(sha(raw) == TAGLIB_SHA, 'Unexpected TagLib library')
    image = bytearray(raw)
    patch_word(image, 0x5d2a0, 0x0040b825, 0x24570001, 'ID3v2 frame: a zero-size frame is accepted')
    patch_word(image, 0x62d0c, 0x1040005c, 0, 'ID3v2 tag: a zero-size frame no longer ends the tag')
    # ponytail: a data-length frame of 4 bytes is read as empty (stock refuses it); a converted PIC under 4 bytes
    # wraps its size, and the cursor still lands on the next frame.
    # In AttachedPictureFrameV22's constructor (0x704cc): move $a1, $v0, frameSize() into the APIC's setFrameSize
    patch_word(image, 0x705d4, 0x00402825, 0x2445fffc, 'ID3v2 converted PIC: size less 4, its v2.2 header is 6 bytes')
    # ChapterFrame's and TableOfContentsFrame's parseFields read the frames inside by the call that read them, so a chapter in
    # a chapter in a chapter took demo's stack to its end. Their return for too few bytes left is now always taken, as
    # nothing asks TagLib for a chapter (chapters.c has ffmpeg's): bnez v0 is b.
    patch_word(image, 0x83ff0, 0x1440ffa3, 0x1000ffa3, 'ID3v2 chapter: no frames inside')
    patch_word(image, 0x87550, 0x1440ff70, 0x1000ff70, 'ID3v2 table of contents: no frames inside')
    # APE::Tag::read (0x9d344) goes on when Footer::size(), 32, is under the footer's tagSize, in $v0 here. Now when
    # tagSize - 33 is under 30 MB, unsigned: the call's lw, jalr, delay slot and sltu make room, as 32 is a constant.
    for at, old, new in ((0x9d440, 0x8f998f5c, 0x2442ffdf), (0x9d444, 0x0320f809, 0x3c0301e0),  # addiu v0,v0,-33; lui v1,0x1e0
                         (0x9d448, 0x00408825, 0x0043102b), (0x9d44c, 0x0051102b, 0)):           # sltu v0,v0,v1; nop
        patch_word(image, at, old, new, 'APEv2 tag: 30 MB at most')
    patch_lengths(image)
    return bytes(image)

def assemble(src, base, *defines):
    """tools/{src}.S linked at base, with clang's defines (-DNAME=value): its bytes and symbols."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        run('clang', '--target=mipsel-linux-gnu', '-march=mips32r2', '-mno-abicalls', '-fno-pic',
            *defines, '-c', ROOT/f'tools/{src}.S', '-o', d/'s.o')
        run('ld.lld', '-m', 'elf32ltsmip', f'-Ttext={base:#x}', '-e', f'{base:#x}', d/'s.o', '-o', d/'s.elf')
        run('llvm-objcopy', '-O', 'binary', '-j', '.text', d/'s.elf', d/'s.bin')
        return (d/'s.bin').read_bytes(), symbols(d/'s.elf')

CSTL = 'usr/lib/libcstl.so.2.2.0'

def patch_deque(raw):
    """V1.39's deque_size and deque_at, each a leaf in its original slot."""
    check(sha(raw) == '91d6c02ceb93bea8eb1a7e980668223bdb89e8eadfb19ea15fb0b0ad73ae615a',
          'Unexpected libcstl')
    code, syms = assemble('deque', 0x10000)
    split = syms['deque_at'] - 0x10000
    image = bytearray(raw)
    for start, end, body in ((0x391f4, 0x39284, code[:split]), (0x3ab04, 0x3abbc, code[split:])):
        check(0 < len(body) <= end-start, 'Deque patch exceeds its slot')
        image[start:end] = body.ljust(end-start, b'\0')
    return bytes(image)

def patch_pthres(raw):
    """V1.39 tslib: keep the last point and press in each reader, so a screen tap can't release the wheel."""
    check(sha(raw) == 'ff1d42f0f25ce1b0ea17d4bad93c21f00a765e85e6877207b02837c9b6692055',
          'Unexpected tslib pressure filter')
    image = bytearray(raw)
    # mod_init: append y, x, down to the 24-byte instance. Reuse a1 (vars) to get
    # the operations table 24 bytes above it, freeing a slot to clear down.
    struct.pack_into('<I', image, 0x968, 0x24040024)  # malloc(36)
    struct.pack_into('<I', image, 0x9b4, 0xac400020)  # sw zero,32(v0)
    struct.pack_into('<I', image, 0x9c0, 0x24a30018)  # addiu v1,a1,24
    # read: base the three .bss accesses (0xbe0..0xbe8) on s4, the instance.
    for at, reg in ((0x86c, 21), (0x874, 23), (0x87c, 22)):
        struct.pack_into('<I', image, at, 0x26800000 | reg << 16 | ((24 - 0xbe0) & 0xffff))
    return bytes(image)

# SyncLink's servers, over Wi-Fi (libWL.so) and Bluetooth (libSL.so): a message's 12-byte header gives the length of what follows, which
# each takes memory for before it comes. 1 MiB or more is refused now: a request holds names and numbers. A lost connection also emptied the
# list of messages, but not the list of events that each take one from it (docs/internals.md#synclink-messages).
SYNCLINK_LIBRARIES = {
    'usr/lib/libWL.so': ('c0cc848ab3121904f20dca7ba25d91a7103130be45a232385bff327c8ab99d30', (
        (0x3230, 0xba320004, 0x8e220010),  # swr $s2, 0x4($s1) -> lw $v0, 0x10($s1): recvMsgFun, a header read whole: the length of what follows it
        (0x3234, 0x8a220013, 0x3c030010),  # lwl $v0, 0x13($s1) -> lui $v1, 0x10
        (0x3238, 0x9a220010, 0x0043182b),  # lwr $v0, 0x10($s1) -> sltu $v1, $v0, $v1
        (0x323c, 0x2444000c, 0x1060ffee),  # addiu $a0, $v0, 0xc -> beqz $v1, 0x31f8: 1 MiB or more: stock's end for a lost connection
        (0x3240, 0xaa240003, 0x2444000c),  # swl $a0, 0x3($s1) -> addiu $a0, $v0, 0xc
        (0x3390, 0x8a220013, 0x1000ffa7),  # lwl $v0, 0x13($s1) -> b 0x3230: a header that came in one read: the same check
        (0x4588, 0x0320f809, 0))),  # jalr $t9 -> nop: handleProbufMsgEv, a lost connection: clearSockMsgList left out
    'usr/lib/libSL.so': ('abebb75dbe7dd9da27c1b658d0bcf23f92d6949f2de791216e7da064aeff1da4', (
        (0x19670, 0x0320f809, 0),  # jalr $t9 -> nop: BleThreadFun, a lost connection: clearSockMsgList left out
        (0x1b040, 0xba170004, 0x8e040010),  # swr $s7, 0x4($s0) -> lw $a0, 0x10($s0): recvBleMsg, a header read whole: the length
        (0x1b044, 0x8a040013, 0x3c020010),  # lwl $a0, 0x13($s0) -> lui $v0, 0x10
        (0x1b04c, 0x9a040010, 0x0082102b),  # lwr $a0, 0x10($s0) -> sltu $v0, $a0, $v0
        (0x1b050, 0x2484000c, 0x104000b0),  # addiu $a0, $a0, 0xc -> beqz $v0, 0x1b314: the message is dropped
        (0x1b054, 0xaa040003, 0x2484000c),  # swl $a0, 0x3($s0) -> addiu $a0, $a0, 0xc
        (0x1b1c8, 0x8a24000b, 0x3c040010),  # lwl $a0, 0xb($s1) -> lui $a0, 0x10: a header at the start of a write: its length, read once
        (0x1b1d8, 0x9a240008, 0x9a220008),  # lwr $a0, 0x8($s1) -> lwr $v0, 0x8($s1)
        (0x1b1dc, 0x9a220008, 0x0044202b),  # lwr $v0, 0x8($s1) -> sltu $a0, $v0, $a0
        (0x1b1e0, 0x8f998348, 0x10800087),  # lw $t9, -0x7cb8($gp)   -> beqz $a0, 0x1b400
        (0x1b1e4, 0x2484000c, 0x8f998348),  # addiu $a0, $a0, 0xc -> lw $t9, -0x7cb8($gp)
        (0x1b1e8, 0xaa040003, 0x2444000c),  # swl $a0, 0x3($s0) -> addiu $a0, $v0, 0xc
        (0x1d850, 0xba320004, 0x8e220010),  # swr $s2, 0x4($s1) -> lw $v0, 0x10($s1): recvBlueMsg, as libWL.so's
        (0x1d854, 0x8a220013, 0x3c030010),  # lwl $v0, 0x13($s1) -> lui $v1, 0x10
        (0x1d858, 0x9a220010, 0x0043182b),  # lwr $v0, 0x10($s1) -> sltu $v1, $v0, $v1
        (0x1d85c, 0x2444000c, 0x1060ffee),  # addiu $a0, $v0, 0xc -> beqz $v1, 0x1d818
        (0x1d860, 0xaa240003, 0x2444000c),  # swl $a0, 0x3($s1) -> addiu $a0, $v0, 0xc
        (0x1d9b0, 0x8a220013, 0x1000ffa7),  # lwl $v0, 0x13($s1) -> b 0x1d850
        (0x1e054, 0x0320f809, 0))),  # jalr $t9 -> nop: handleRfcommEventEv
}
def patch_synclink(raw, path):
    from ipod import patch_word
    digest, words = SYNCLINK_LIBRARIES[path]
    check(sha(raw) == digest, f'Unexpected {path}')
    image = bytearray(raw)
    for at, old, new in words:
        patch_word(image, at, old, new, 'SyncLink message')
    return bytes(image)

def dac_no_boost(module):
    """Clear only +1dB_EN in both HP_OUT_CTL_1 entries, before the headphone drivers power up."""
    image = bytearray(module)
    for at in (0x2ee0, 0x2fe8):
        check(struct.unpack_from('<2I', module, at-4) == (0x80000, 0x31), 'Unexpected CS43131 output level')
        image[at] = 0x30
    return bytes(image)

def patch_dac_filter(raw):
    """V1.39 only. Retain the module's layout, stock I²C helper and both callers of dac_set_filter."""
    check(sha(raw) == '43c95bb3f92e07f9461007b5de3b304fe3670025bbe6c2226d18864b3d3101f5',
          'Unexpected CS43131 module')
    image = bytearray(raw)
    # codec_cs43131_ioctl compares the unsigned filter number with 4. The fifth
    # entry (0x22) already exists in the driver's table at .rodata + 0x80.
    text, start = 0x70, 0x12ec
    struct.pack_into('<I', image, text+0x1b5c, 0x2c820005)  # sltiu v0,a0,5
    code, syms = assemble('dac_filter', 0x10000)
    check(len(code) <= 0x1400-start, 'DAC filter exceeds its slot')
    image[text+start:text+0x1400] = code.ljust(0x1400-start, b'\0')
    # Replace only this function's first 21 .rel.text entries. Four HI16/LO16
    # pairs, then R_MIPS_NONE. The unused last instruction at 0x1400 supplies
    # the LO16 paired with another function's HI16 at 0x18b0. Keep both.
    pairs = (('state', 0x12), ('delay', 0xc2), ('filters', 0x0a), ('writer', 3))
    for i, (label, symbol) in enumerate(pairs):
        at = start + syms[label] - 0x10000
        struct.pack_into('<4I', image, 0x6294+i*16, at, symbol<<8 | 5, at+4, symbol<<8 | 6)
    image[0x6294+len(pairs)*16:0x633c] = bytes((21-2*len(pairs))*8)
    # cs43131_shutdown (.text.unlikely+0x38) only logged. aic_shutdown
    # releases the clocks, so clear mclk_enable until the next hw_params.
    # lui v0,%hi(.bss); jr ra; sb zero,%lo(.bss+0x61)(v0)
    image[0x1f28:0x1f48] = struct.pack('<3I', 0x3c020000, 0x03e00008, 0xa0400061).ljust(32, b'\0')
    # .rel.text.unlikely: one HI16/LO16 pair against .bss and four R_MIPS_NONE.
    image[0x6a3c:0x6a6c] = struct.pack('<4I', 0x38, 0x1205, 0x40, 0x1206).ljust(48, b'\0')
    return bytes(image)

SHAIRPORT = 'usr/bin/shairport'

def airplay_words(raw, words, purpose):
    """The AirPlay receiver with these instructions, (address, stock's, new), changed."""
    from ipod import patch_word
    image = bytearray(raw)
    for at, old, new in words:
        patch_word(image, at, old, new, purpose)
    return bytes(image)

def patch_airplay_items(raw):
    """Stock's AirPlay receiver: no item of a sender's song information is longer than what was sent: tools/airplay_items.S."""
    check(sha(raw) == '9c8a98d65fd07467f5ded4c5a9b17146cd7299ad21c1a06137c6728eb960dc89', 'Unexpected AirPlay receiver')
    raw = airplay_words(raw, AIRPLAY_REQUESTS, 'AirPlay request')
    start, end = 0x5010, 0x5090  # loaded at 0x400000
    raw = airplay_words(raw, AIRPLAY_FRAMES, 'AirPlay sound packet')
    code = assemble('airplay_items', 0x400000+start, f'-DBASE={0x400000+start:#x}')[0]
    raw = airplay_words(raw, AIRPLAY_SETUP, 'AirPlay session')
    check(len(code) <= end-start, 'AirPlay item patch exceeds its slot')
    raw = airplay_words(raw, AIRPLAY_QUERIES, 'AirPlay name query')
    return raw[:start] + code.ljust(end-start, b'\0') + raw[end:]

def patch_msc_remove(raw):
    """V1.39's SD and SDIO slots: one unbound leaves the driver's list before it is freed, so it can be bound again."""
    check(sha(raw) == 'f251ccd853ca737cfb36c23ddf787fe6209e9545ce2e7bfdd33f8fa8ece30faf',
          'Unexpected SD slot module')
    start, end = 0x280, 0x2e8  # up to the free_irq path, which stays
    code, syms = assemble('msc_remove', 0x10000)
    check(len(code) <= end-start, 'SD slot patch exceeds its slot')
    image = bytearray(raw)
    image[0x70+start:0x70+end] = code.ljust(end-start, b'\0')
    # .rel.text: remove's four gpio_free (368) pairs become the loop's one; the rest R_MIPS_NONE.
    at = start + syms['free_hi'] - 0x10000
    struct.pack_into('<4I', image, 0x88d8, at, 368<<8 | 5, at+4, 368<<8 | 6)
    image[0x88e8:0x8918] = bytes(0x30)
    return bytes(image)

def patch_aic_clocks(raw):
    """Balance the V1.39 AIC's gate and direction clocks, including failed opens."""
    check(sha(raw) == '97b141982aa39a0551aa0505cbf041ab4001d4a136bc3b5637ca11a1292d591c',
          'Unexpected AIC module')
    code, syms = assemble('aic_clocks', 0x10000)
    check(len(code) == 0x1504, 'Unexpected AIC clock patch size')
    image = bytearray(raw)
    # Keep shutdown's final clk_disable_unprepare, startup's epilogue and
    # clk_set_rate. The two callers of acquire share the same relocations.
    for start, end in ((0x540, 0x5a4), (0x1410, 0x1448), (0x1464, 0x14a8), (0x14c4, len(code))):
        image[0x70+start:0x70+end] = code[start:end]
    # .rel.text: keep aic_datas at 0x55c and the calls at 0x5a4 and 0x5b4.
    # Replace startup's pairs with R_MIPS_HI16/LO16, unused slots with R_MIPS_NONE.
    image[0x4f08:0x4f38] = bytes(0x30)
    image[0x55c0:0x55f8] = bytes(0x38)
    image[0x5608:0x5638] = bytes(0x30)
    for i, (label, symbol) in enumerate((('prepare', 146), ('enable', 192), ('undo', 196))):
        at = syms[label] - 0x10000
        struct.pack_into('<4I', image, 0x55c0+i*16, at, symbol<<8 | 5, at+4, symbol<<8 | 6)
    return bytes(image)

def bt_silence():
    """tools/bt_silence.S linked at BT_SILENCE: its bytes and symbols."""
    return assemble('bt_silence', BT_SILENCE, f'-DBUDGET={BT_SILENCE_SAMPLES}', f'-DSTATE={BT_SILENCE_STATE:#x}')

def patch_bt_receive(raw):
    """Mute the jacks over bluealsa-aplay's idle close and reopen."""
    from ipod import patch_word
    check(sha(raw) == 'b23d32462cf3a8537ae257349b25934ace806fefb08710151b6505eeb3320b3a',
          'Unexpected bluealsa-aplay')
    image = bytearray(zero_pdr(raw, BLUEALSA_APLAY))
    base, state = 0x420000, 0x430000
    code, syms = assemble('bt_receive', base, f'-DSILENCE_BYTES={BT_RECEIVE_BYTES}', f'-DSTATE={state:#x}')
    # held (-1: no jack held), then the silence from the next 16 bytes on
    append_payload(image, code, base, 'bluealsa-aplay', (state, struct.pack('<i', -1), 16 + BT_RECEIVE_BYTES))
    patch_word(image, 0x406948, jal(0x409020), jal(syms['idle']), 'Bluetooth receiver idle close')
    patch_word(image, 0x406b88, jal(0x4092d0), jal(syms['ready']), 'Bluetooth receiver PCM ready')
    return bytes(image)

# Keep the AAC sender's pause offsets in both RTP fields, as in 2.1.3 (docs/internals.md).
def patch_bluealsa(raw):
    """Leave the A2DP sink to -p, flush DROP, bridge skips and suspend on a long pause."""
    from ipod import patch_word
    image = bytearray(raw)
    address, old, new = BT_SINK_DEFAULT
    patch_word(image, address, old, new, 'Bluetooth profile default')
    # tools/bt_drop.S: DROP's flush in the control thread, and the rewind for each audited caller.
    for caller, _ in BT_PCM_CALLERS:
        check(word(raw, caller-8) == 0x0c10516c,
              'Bluetooth PCM caller mismatch')
    callers = ';'.join(f'caller {caller:#x}' + (f', {offset:#x}' if offset is not None else '')
                       for caller, offset in BT_PCM_CALLERS)
    drop, dsym = assemble('bt_drop', BT_DROP_PAYLOAD, f'-DCALLERS={callers}')
    check(len(drop) <= BT_SILENCE - BT_DROP_PAYLOAD, 'Bluetooth DROP payload too long')
    code, sym = bt_silence()
    check(len(code) <= BT_SUSPEND - BT_SILENCE, 'Bluetooth silence payload too long')
    suspend, ssym = assemble('bt_suspend', BT_SUSPEND)
    payload = drop.ljust(BT_SILENCE - BT_DROP_PAYLOAD, b'\0') + code
    payload = payload.ljust(BT_SUSPEND - BT_DROP_PAYLOAD, b'\0') + suspend
    append_payload(image, payload, BT_DROP_PAYLOAD, 'bluealsa', (BT_SILENCE_STATE, bytes(8), 8))
    struct.pack_into('<2I', image, fileoff(raw, BT_DROP), j(dsym['drop']), 0)
    # Never flush the new track's FIFO from this asynchronously handled signal.
    struct.pack_into('<2I', image, fileoff(raw, BT_DROP_HANDLER), j(dsym['reset']), 0)
    for address, old, op, target in BT_SILENCE_SITES:
        new = {'j': j, 'jal': jal}[op](sym[target]) if op else target
        patch_word(image, address, old, new, 'Bluetooth silence site')
    for address, old, target in BT_SUSPEND_SITES:
        patch_word(image, address, old, j(ssym[target]), 'Bluetooth suspend site')
    return bytes(image)

STOCK_VERSION = 'V1.39'

def stock_header(context, ranges, themes, dev=0, repo=REPO):
    """stock.h, which the payload's C includes: context maps each CONTEXT_DATA name to the C address of
    its data (demo's symbol on the Q2; test/fw/host.py's own array), ranges are the fonts' range macros
    (subset_font) and themes theme.builtins()'s."""
    from ipod import SETTINGS_ICONS
    from theme import theme_keys
    header = [f'#define RING_STEP {RING_STEP}', *ranges]
    header.append('#define TIMEZONE_NAMES {' + ','.join(json.dumps(zone) for _, zone in TIMEZONES) + '}')
    header.append('#define TIMEZONE_ORDER {' + ','.join(map(str, TIMEZONE_ORDER)) + '}')
    header.append('#define TIMEZONE_CITIES {' + ','.join(json.dumps(label.split(' ', 1)[1]) for label, _ in TIMEZONES) + '}')
    header += [f'#define {name} ((const unsigned char *){context[name]})' for name in CONTEXT_DATA]
    # iPod's image hook leaves the settings icons' category colours alone (theme_images.c settings_icon).
    names = ''.join(n.removesuffix('.png') + '\\0' for n in SETTINGS_ICONS)
    header.append(f'#define SETTINGS_ICON_NAMES "{names}"')
    header.append(f'#define WLAN_WANT "{WLAN_WANT}"')  # smart_wifi.c, for wifi_connect.sh
    header.append(f'#define TAKEOVER_FLAG "{TAKEOVER_FLAG}"')  # a takeover app's id, for S90play
    header += [f'#define BOOT_PICK "{BOOT_PICK}"', f'#define BOOT_CLIP_S {BOOT_CLIP_S}']  # startup_pick.c
    header.append(f'#define APP_UID {APP_UID}')  # card apps' uid (app_user.c), the card's at each mount
    # About: the stock firmware's version on its own row, and this build's on the CFW. Version row.
    header += [f'#define STOCK_VERSION "{STOCK_VERSION}"', f'#define Q2POD_VERSION "{RELEASE_TAG}{f" dev {dev}" if dev else ""}"',
               f'#define Q2POD_TAG "{"" if dev else RELEASE_TAG}"',  # netupdate.c: the release tag, none when --dev
               f'#define Q2POD_DEV {1 if dev else 0}',  # input_gates.c stale_note
               f'#define Q2POD_REPO "{repo}"',  # netupdate.c: the repo whose latest release it fetches
               f'#define Q2POD_UA "Q2Pod/{VERSION} (https://github.com/DiamondBond/q2-pod)"']  # onlinematch.c, as MusicBrainz asks
    header.append(f'#define THEME_N {len(themes)}')  # theme_engine.c setting_counts[]
    header.append(f'#define THEME_KEYS {len(theme_keys(themes))}')  # navigation.c st.own[], themes.inc theme_keys[]
    from art import corner_table, qs_lit
    header.append(f'#define ROUND_COVER {corner_table()}')  # navigation.c paint_round_rows
    header.append(f'#define QS_LIT "{qs_lit()}"')  # quick_settings.c quick_page: Classic's buttons that are on
    return '\n'.join(header)+'\n'

def check_words(data, start, expected, purpose):
    check(struct.unpack_from(f'<{len(expected)}I', data, fileoff(data, start)) == expected,
          f'{start:#x}: unexpected {purpose}')

def check_kana(data, lw, syms):  # pragma: no mutate block
    """Pin the entire V1.39 loop before hooking it for both file names and tags."""
    from ipod import branch
    at = syms['tools_fix_kana_combining_marks']
    check_words(data, at, (
        0x3c1c0047, 0x279c4354, 0x0399e021, 0x27bdffd8, lw['strlen'], 0xafbc0010, 0xafb00018,
        0x00008025, 0xafb1001c, 0xafb20020, 0xafbf0024, 0x0320f809, 0x00808825, 0x8fbc0010,
        0x00409025, 0x0212102b, 0x14400007, 0x26030002, 0x8fb00018, 0x8fb1001c, 0x8fb20020,
        0x8fbf0024, 0x03e00008, 0x27bd0028, 0x0072202b, 0x1080001e, 0x26020001, 0x02302021,
        0x240500e3, 0x90860000, 0x14c50019, 0x02222821, 0x90a60000, 0x24050082, 0x14c50015,
        0x02231821, 0x24050099, 0x90630000, 0x14650013, 0x2405009a, 0x1200000f, 0x24020001,
        0x2602ffff, 0x02221021, 0x90430000, 0x24630001, 0x2646fffe, lw['memmove'], 0x26050003,
        0xa0430000, 0x00d03023, 0x02252821, 0x0320f809, 0x2652fffd, 0x02001025, 0x8fbc0010,
        0x1000ffd6, 0x00408025, 0x1465fffd, 0, 0x1200fffb, 0x24020001, 0x2602ffff,
        0x02221021, 0x90430000, 0x1000ffec, 0x24630002), 'kana composition')
    call = 0x5dcaa0
    check_words(data, call, (branch(0x04110000, call, at), 0x02402025), 'kana composition on the UTF-8 tag')

def patch_pinyin(data, lw, syms):  # pragma: no mutate block
    """Copy ASCII runs and keep utf8_to_pinyin's output cursor in its saved second argument."""
    from ipod import branch
    start, delete, table = PINYIN_APPENDS
    multi, loop = delete + 104, table + 56
    check(start == syms['utf8_to_pinyin'] + 56 and delete == start + 104, 'unexpected pinyin input loop')
    check_words(data, start - 32,
                (0x03a0f025, 0xafbc0010, 0xafc40030, 0xafc50034, 0x8fc20030, 0xafc20018,
                 branch(0x10000000, start - 8, loop), 0), 'pinyin arguments')
    # The loop test leaves the signed byte in v0. Stock handles 1..126 and DEL separately.
    append = (0x8fc40034, 0x8f820000 | (lw['strlen'] & 0xffff), 0x0040c825, 0x0320f809, 0,
              0x8fdc0010, 0x00401825, 0x8fc20034, 0x00431021)
    for at, gate, skip in ((start, 0x18400017, 0x10620012), (delete, 0x10400006, 0x14620012)):
        check_words(data, at, (
            0x8fc20018, 0x80420000, gate, 0, 0x8fc20018, 0x80430000, 0x2402007f, skip, 0,
            *append, 0x8fc30018, 0x80630000, 0xa0430000, 0x8fc20018, 0x24420001, 0xafc20018,
            branch(0x10000000, at + 96, loop), 0), 'pinyin ASCII append')
    check_words(data, table, (*append, 0x93c30020, 0xa0430000, 0x8fc20018, 0x24420003, 0xafc20018,
                              0x8fc20018, 0x80420000, branch(0x14400000, loop + 8, start), 0),
                'pinyin table append and loop test')

    # Walk a run of positive signed bytes (1..127) with v1=input and t0=output.
    # Seek a NUL before each store, even if the caller left text past the previous NUL.
    # A high byte takes stock's three-byte path with the input still on that byte.
    code = (branch(0x18400000, start, multi), 0x8fc30018, 0x8fc80034,
            0x91090000, branch(0x15200000, start + 16, start + 12), 0x25080001,  # while (*t0++)
            0xa102ffff, 0x80620001, branch(0x1c400000, start + 32, start + 12), 0x24630001,
            0xafc80034, j(loop), 0xafc30018)
    struct.pack_into(f'<{len(code)}I', data, fileoff(data, start), *code)
    # Keep stock's table byte and store. A zero byte leaves that same position free.
    code = (0x8fc20034, 0x90430000, branch(0x14600000, table + 8, table + 4), 0x24420001,
            0x2442ffff, branch(0x10000000, table + 20, table + 36), 0xafc20034)
    struct.pack_into(f'<{len(code)}I', data, fileoff(data, table), *code)

def patch_sort_buffers(data, lw, start, key, trim, ps):  # pragma: no mutate block
    """Only titles need private copies. Keep the trim and blank-title fallback in place."""
    from ipod import branch, patch_word
    title, folder = key == 'title', key == 'folder'
    setup = start - (264 if title else 160)
    if folder:
        check_words(data, setup - 4, (lw['memset'],), 'folder sort clear')
    else:
        # Both paths through the record type checks load memset for the first clear.
        check_words(data, setup - 92, (lw['memset'],), 'song sort clear')
        check_words(data, setup - 68, (lw['memset'], 0x8ca30034, 0x1462000f, 0x27b01060),
                    'song sort clear for type 8')

    zeros = tuple(range(0xafa01680, 0xafa016a0, 4))
    if title:
        # The title sorts interleave the old loop's register setup with the eight stores.
        zeros = (0x0000b025, zeros[0], 0x0000a825, zeros[1], 0x2413ffff, zeros[2], 0x27b40028, *zeros[3:])
    entry = start - 4 * len(zeros)
    check_words(data, entry, zeros, 'sort digit buffers')

    if title:
        # Each title goes through toolsTrimLeft. Only an empty result loads the file name.
        def fallback(at, row, arg, load):
            return (0x8fbc0020, lw['toolsTrimLeft'], branch(0x04110000, at, trim), arg,
                    load, 0x14400008, 0x8fbc0020, lw['snprintf'], 0x2666fb64, row, 0x24050400,
                    0x0320f809, arg, 0x8fbc0020)
        check_words(data, setup, (
            0x27b01060, 0x24060400, 0x00002825, 0x0320f809, 0x02002025, 0x24050400, 0x8fbc0020,
            0x02002025, 0x8e270010, 0x8f938020, lw['snprintf'], 0x0320f809, 0x2666fb64,
            *fallback(setup + 60, 0x8e270008, 0x02002025, 0x83a21060),
            lw['memset'], 0x27b10c60, 0x24060400, 0x00002825, 0x0320f809, 0x02202025,
            0x2666fb64, 0x8fbc0020, 0x24050400, 0x8e870010, lw['snprintf'], 0x0320f809, 0x02202025,
            *fallback(setup + 168, 0x8e870008, 0x02202025, 0x83a20c60)), 'sort title buffers')
        for offset in (12, 124):
            patch_word(data, setup + offset, 0x0320f809, 0, 'the sort copy terminates the key')
        for offset in (44, 96, 152, 204):
            patch_word(data, setup + offset, 0x0320f809, jal(ps['ringnav_sort_copy']), 'copy the title sort key')
    else:
        check_words(data, setup, (
            0x27b01060, 0x24060400, 0x00002825, 0x0320f809, 0x02002025, 0x24050400, 0x8fbc0020,
            0x02002025, 0x8e270008, 0x27b10c60, 0x2415ffff if folder else 0x0000a825, 0x27b60028,
            0x8f948020, lw['snprintf'], 0x0320f809, 0x2686fb64, 0x24060400, 0x8fbc0020, 0x00002825,
            lw['memset'], 0x0320f809, 0x02202025, 0x2686fb64, 0x8fbc0020, 0x24050400, 0x8e670008,
            0x02202025, 0x0000a025, lw['snprintf'], 0x0320f809, 0x00009825 if folder else 0x2413ffff,
            0x8fbc0020), 'sort file name buffers')
        # Both entries have s0 = sp+4192 at setup+4. Keep the returned keys in
        # s0 and s1 for the digit scan and every subsequent string comparison.
        file = jal(ps['ringnav_sort_file'])
        code = (0x8e250008, file, 0x02002025, 0x00408025,  # s0 = file(s0, s1->name)
                0x8e650008, file, 0x27a40c60, j(entry), 0x00408825)  # s1 = file(sp+3168, s3->name)
        struct.pack_into(f'<{len(code)}I', data, fileoff(data, setup + 4), *code)
    return entry

def patch_sort_digits(data, lw, syms, ps):  # pragma: no mutate block
    """Check both V1.39 scans and their consumers before sharing name_sort.c's prefix test."""
    from ipod import branch, patch_word
    def step(reg): return 0x24000001 | reg << 21 | reg << 16  # addiu reg,reg,1

    # lw s3 or s4,-32736(gp) and addiu a2,s3 or s4,-1180 in each comparator.
    fmt = fileoff(data, word(data, GP - 32736) - 1180)
    check(data[fmt:fmt+3] == b'%s\0', 'unexpected sort format')
    # Two CUE tracks with different paths use those paths as pinyin inputs.
    # Keep strcmp's same-file exit and both 1,563-byte output clears.
    for at in CUE_SORT_PATHS:
        check_words(data, at, (
            lw['strcmp'], 0x8e30000c, 0x8e65000c, 0x0320f809, 0x02002025, 0x1040ffde, 0x8fbc0020,
            lw['memset'], 0x27b61060, 0x24060400, 0x00002825, 0x0320f809, 0x02c02025,
            0x02003825, 0x8fbc0020, 0x24050400, 0x02c02025, 0x27b50c60, 0x27b10028,
            0x8f908020, lw['snprintf'], 0x0320f809, 0x2606fb64, 0x24060400, 0x8fbc0020,
            0x00002825, lw['memset'], 0x0320f809, 0x02a02025, 0x2606fb64, 0x8fbc0020,
            0x24050400, 0x8e67000c, 0x02a02025, lw['snprintf'], 0x0320f809, 0x27b00644,
            0x2406061b, 0x8fbc0020), 'CUE sort path buffers')
        # The two path inputs live in s6 and s5. Stock still writes its pinyin
        # output at sp+1604 and sp+40 and restores gp after the second call.
        file = jal(ps['ringnav_sort_file'])
        code = (0x02002825, file, 0x27a41060, 0x0040b025,  # s6 = file(sp+4192, s0)
                0x8e65000c, file, 0x27a40c60, 0x0040a825,  # s5 = file(sp+3168, s3->path)
                0x27b10028, j(at + 148), 0x27b00644)
        struct.pack_into(f'<{len(code)}I', data, fileoff(data, at + 28), *code)
    for start, clear, left, right, key, jp in SORT_DIGITS:
        folder = key == 'folder'
        entry = patch_sort_buffers(data, lw, start, key, syms['toolsTrimLeft'], ps)
        # Guard the entire original block, including the two loop backs and their slots.
        x, _, first, _ = left
        y, _, second, _ = right
        check_words(data, start - clear, (x << 11 | 0x25,), 'left sort index')
        check_words(data, start + 100, (0x1000ffe6, step(x), 0x2402ffff, 0x1002fffc | first << 21, 0),
                    'left sort loop back')
        check_words(data, start + 120, (0x0000b025, y << 11 | 0x25, 0x2400ffff | second << 16,
                                        0x10000012, 0x27b70028), 'right sort index')
        check_words(data, start + 204, (step(y),), 'right sort step')
        check_words(data, start + 244, (0x10000005, 0, 0x2402ffff, 0x1002fff3 | second << 21,
                                        step(y), step(y) | 0xffff), 'right sort loop back')
        # The left digit test follows the bounds check. The right one precedes it.
        for at, base, regs, test, end, offset in (
                (start, 16, left, start + 36, start + 120, 0x1668),
                (start + 208, 17, right, start + 140, start + 268, 0x1658)):
            index, digits, pos, buf = regs
            address = base << 21 | index << 16 | 0x1821  # addu v1, name, index
            limit = 0x2802000a | digits << 21  # slti v0, digits, 10
            gate = branch(0x10400000, at + 28, end) if base == 16 else branch(0x14400000, at + 28, test)
            check_words(data, at, (lw['strlen'], 0x0320f809, base << 21 | 0x2025, index << 21 | 0x2102b,
                                   branch(0x10400000, at + 16, end), 0x8fbc0020, limit, gate, lw['__ctype_b_loc']),
                        'sort digit bounds')
            check_words(data, test, (0x0320f809, 0, address, 0x8c420000, 0x80630000, 0x00032040,
                                     0x00441021, 0x94420000, 0x30420800,
                                     0x10400008 if base == 16 else 0x10400012, 0x8fbc0020),
                        'sort digit test')
            check_words(data, test + 44, (pos << 16 | 0x1027, index << 21 | pos << 11 | 0x2000a,
                                          buf << 21 | digits << 16 | 0x1021, step(digits),
                                          0xa0430000 | offset), 'sort digit copy')

        # No common prefix before a number: resume at blez first with first = 0.
        # Otherwise skip strncmp and both atoi calls. Stock compares s3 and v0
        # and handles ties separately in each order.
        skip = (28 if folder else 32) - jp
        slots = (0x93a21060, 0x93a30c60) if folder else (0x93a51060, 0x93a20c60)
        if jp: slots = (0x93a31060, 0x2404ffdf)
        unequal = 0x16750000 if folder else 0x16740000  # bne s3,s5 or bne s3,s4
        convert = (0x00409825, lw['atoi'], 0x0320f809, 0) if folder and not jp else (
            lw['atoi'], 0x0320f809, 0x00409825)
        check_words(data, start + 268, (
            0x18000000 | first << 21 | skip, slots[0], unequal | (skip - 1), slots[1],
            lw['strncmp'], 0x02603025, 0x02202825, 0x0320f809, 0x02002025, 0x14400000 | (skip - 10),
            0x8fbc0020, lw['atoi'], 0x0320f809, 0x27a41690, 0x27a41680, 0x8fbc0020, *convert, 0x0053182a),
            'sort prefix and number comparison')
        if key != 'title':
            # With first = 0 the branch takes its left initial from the delay
            # slot, then the right at the target (one word later in Japanese).
            right_byte = 0x93a20c60 if jp else slots[1]
            patch_word(data, start + 272, slots[0], 0x92000000 | (slots[0] & 0x1f0000), 'left sort initial from s0')
            patch_word(data, start + 272 + 4 * (skip + jp), right_byte, 0x92200000 | (right_byte & 0x1f0000),
                       'right sort initial from s1')
        compare = start + 332 + 4 * len(convert)
        code = (0x02002025, 0x02202825, jal(ps['ringnav_sort_numbers']), 0x27a61680,  # a0=s0, a1=s1, a2=old digit buffer
                0x8fbc0020, branch(0x10400000, entry + 20, start + 268), first << 11 | 0x25,
                0x8fb31680, j(compare), 0x8fa21684)  # s3=left number, v0=right number
        struct.pack_into(f'<{len(code)}I', data, fileoff(data, entry), *code)

    for address in SORT_TRIMS:
        patch_word(data, address, branch(0x04110000, address, syms['toolsTrimLeft']),
                   jal(ps['ringnav_sort_key']), 'sort without a leading article')

def patch_listing_suffixes(data, lw, ps):  # pragma: no mutate block
    """Use each dirent's own NUL-terminated tail for the CUE and audio tests."""
    from ipod import branch
    call = 0x0320f809
    base = word(data, GP - 32736)
    chars, fmt = fileoff(data, base + 2152), fileoff(data, base - 1180)
    check(data[chars:chars+7] == b'char *\0' and data[fmt:fmt+3] == b'%s\0', 'unexpected CUE deque or format')
    for scan, ((cue, start, four), site) in enumerate(zip(LISTING_SUFFIXES, AUDIO_EXTENSION_CALLS, strict=True)):
        gp = 0x8fbc0038 if scan else 0x8fbc0040
        # Both walkers make a char * deque, whose push copies the name before readdir.
        name, buf = (30, 20) if scan else (23, 18)
        src, dst = name << 21, buf << 21
        sheets, copy, format_reg = (18, 21, 22) if scan else (20, 19, 21)
        buffers = ((0x8f968020, 0x27b40d34, 0x27b50440, 0x26d6fb64) if scan else
                   (0x8f958020, 0x27b20da4, 0x27b30448, 0x26b5fb64))
        check_words(data, cue - 104, (
            0x8f848020, lw['_create_deque'], call, 0x24840868, gp, 0x00402025, lw['deque_init'], call,
            0x00400025 | sheets << 11, gp, lw['opendir'], call, 0x02202025, gp, 0x1040003a, 0x00408025, *buffers,
            lw['readdir'], call, 0x02002025, gp, 0x1040002c, 0x00409825 if scan else 0x0040f025,
            lw['strlen'], 0x2440000b | name << 16, 0xac000000 | dst, src | 0x2025, call, 0xac000004 | dst,
            0x24060004, gp, 0x2445fffc, dst | 0x2025, lw['strncpy'], call, src | 0x52821, dst | 0x2825,
            gp, lw['strstr'], call, 0x02e02025 if scan else 0x02c02025, 0x1040ffe7, gp,
            0x9263000a if scan else 0x93c3000a, 0x24020008, 0x1462ffe4, lw['readdir'], lw['memset'],
            0x24060400, 0x00002825, call, copy << 21 | 0x2025, 0x24050400, gp, src | 0x3825,
            format_reg << 21 | 0x3025, lw['snprintf'], call, copy << 21 | 0x2025, copy << 21 | 0x2825, gp,
            lw['_deque_push_back'], call, sheets << 21 | 0x2025, 0x1000ffd0, gp), 'CUE suffix and push')
        # Keep length < 1024 in the old suffix register across strstr. Longer
        # names still go through stock's bounded snprintf before the push.
        struct.pack_into('<7I', data, fileoff(data, cue + 8), call, src | 0x2025, gp,
                         0x2c400400 | buf << 16, 0x2445fffc, j(cue + 60), src | 0x52821)
        struct.pack_into('<4I', data, fileoff(data, cue + 96),
                         branch(0x14000000 | dst, cue + 96, cue + 152), src | 0x2825, j(cue + 124), 0x24050400)

        # The second pass saves the suffix in s7 (Folder view) or s6 (scan).
        # Pin both lengths, both copy paths and every consumer up to the format test.
        reg, offset = (22, 3372) if scan else (23, 3484)
        kind = site - 32
        setup = (0x2405002e, 0xafa00d2c) if scan else (0x2650000b, 0xafa00d9c, 0x2405002e)
        check(kind == start + (104 if scan else 108), 'unexpected audio suffix layout')
        check_words(data, start, (
            0x27a00000 | reg << 16 | offset, lw['strrchr'], *setup, 0x02002025, call,
            0xac000004 | reg << 21, gp, branch(0x10400000, kind - 72, four), 0x00402025,
            lw['strlen'], call, 0, 0x24030005, branch(0x14430000, kind - 48, four), gp,
            lw['strlen'], call, 0x02002025, 0x24060005, gp, 0x2445fffb, lw['strncpy'], 0x02052821,
            call, reg << 21 | 0x2025, 0x24020008, 0x16820004 if scan else 0x16a20004, gp,
            0x83a20000 | offset, 0x1040ff74 if scan else 0x1040ff70, lw['readdir'], lw['strstr'],
            reg << 21 | 0x2825, call, 0x8fa40d64 if scan else 0x8fa40dd4,
            0x14400096 if scan else 0x1440009a, gp), 'audio suffix test')
        check_words(data, four, (lw['strlen'], call, 0x02002025, 0x24060004, gp,
                    branch(0x10000000, four + 20, kind - 16), 0x2445fffc), 'four-byte suffix fallback')
        if scan:
            check_words(data, site + 16, (0x24020004, 0x1682ff6b, lw['readdir']), 'scan format miss')
        else:
            check_words(data, site + 16, (0x24020004, branch(0x16a20000, site + 20, IMAGE_SUFFIX),
                        0x24020008), 'directory format miss')
            check_words(data, IMAGE_SUFFIX, (0x16a2fdd5, lw['readdir'], lw['strstr'], 0x02e02825,
                        call, 0x8fa40dd0, 0x1040fdce, gp), 'image format test on the same suffix')
        # Keep the name in s0 for later and test the first byte through the borrowed pointer.
        code = (() if scan else (0x2650000b,)) + (jal(ps['ringnav_listing_suffix']),
                0x02602025 if scan else 0x02402025, j(kind), 0x00400025 | reg << 11)
        struct.pack_into(f'<{len(code)}I', data, fileoff(data, start), *code)
        struct.pack_into('<I', data, fileoff(data, kind + 12), 0x80020000 | reg << 21)

def patch_cue_matches(data, lw, ps):  # pragma: no mutate block
    """Match borrowed names in deque order. Keep stock's copy before deque_erase."""
    from ipod import branch, patch_word
    call = 0x0320f809
    fmt = fileoff(data, word(data, GP - 32736) - 1180)
    check(data[fmt:fmt+3] == b'%s\0', 'unexpected CUE name format')
    for scan, ((setup, size, step), site) in enumerate(zip(CUE_MATCHES, AUDIO_EXTENSION_CALLS, strict=True)):
        # Same two loops, different stack slots and saved registers.
        if scan:
            gp, buf, saved = 0x8fbc0038, 64, 3432
            sheets, audio, path, result = 18, 22, 20, 23
            end, temp, end_arg = 3344, 3392, 3444
            formats = (0x245efb64, 0xafa20d78)
            load, fmt_arg = 0x8fa20d78, 0x03c03025
        else:
            gp, buf, saved = 0x8fbc0040, 72, 3544
            sheets, audio, path, result = 20, 23, 21, 30
            end, temp, end_arg = 3456, 3504, 3560
            formats = (0xafa20dec, 0x2442fb64, 0xafa20de4)
            load, fmt_arg = 0x8fa20dec, 0x8fa60de4
        check_words(data, setup, (0x8f828020, *formats), 'CUE format setup')
        it = buf + 3072
        fail = site + 28  # no sheets, or no matching name
        copy = size + 412
        check(step == copy + 284, 'unexpected CUE loop layout')
        a0, a1 = sheets << 21 | 0x2025, sheets << 21 | 0x2825
        song, cue = audio << 21 | 0x2025, path << 21 | 0x2025
        path_buf = 0x27a00000 | path << 16 | (buf + 1024)
        out = 0x27a00000 | result << 16 | temp
        cut = (0x2405002e, gp, lw['strrchr'], call)
        nul = (0x10400002, gp, 0xa0400000)
        # iterator_equal and iterator_get_pointer take the same seven words by value.
        args = (0x8fa40000 | it, 0x8fa50000 | (it + 4), 0x8fa60000 | (it + 8))
        tail = (0x8fa70000 | (it + 12), 0xafa20010, 0x8fa20000 | (it + 20), 0xafa20014,
                0x8fa20000 | (it + 24), call, 0xafa20018)
        get = (0x8fa20000 | (it + 16), gp, *args, lw['iterator_get_pointer'], *tail)
        check_words(data, size, (
            lw['deque_size'], call, a0, branch(0x10400000, size + 12, fail), gp,
            lw['memset'], 0x27a00000 | audio << 16 | buf, 0x24060400, 0x00002825, call, song,
            0x24050400, gp, 0x02003825, load, song, lw['snprintf'], call, 0x2446fb64, *cut, song, *nul,
            0x27a20000 | it, lw['deque_begin'], a1, 0x00402025, call, 0xafa20000 | saved,
            0x27a20000 | end, gp, path_buf, 0xafa20000 | (saved + 4), 0x27a2001c, out, 0xafa20000 | end_arg,
            lw['deque_end'], a1, call, 0x8fa40000 | (saved + 4), 0x00001025, gp, 0x2c43001c, 0x14600096,
            0x8fa40000 | (saved + 4), 0x8fa20000 | (it + 16), lw['iterator_equal'], *args, *tail,
            branch(0x14400000, size + 244, fail), gp, lw['memset'], 0x24060400, 0x00002825, call, cue,
            *get, 0x24050400, gp, 0x00403825, fmt_arg, lw['snprintf'], call, cue, *cut, cue, *nul,
            lw['strcmp'], path << 21 | 0x2825, call, song, 0x27a30010, 0x14400048, gp), 'CUE name search')
        target = 0x27a00000 | audio << 16 | (buf + 2560)
        check_words(data, copy, (
            lw['memset'], target, 0x24060200, 0xafa30000 | saved, 0x00002825, call, song, *get,
            0x24050200, gp, 0x00403825, fmt_arg, lw['snprintf'], call, song, 0x00001025, gp,
            0x27a50000 | (it + 8), 0x8fa30000 | saved, 0x2c440014, 0x14800021, 0x00a23021,
            lw['deque_erase'], a1, 0x8fa70000 | (it + 4), result << 21 | 0x2025, call, 0x8fa60000 | it),
            'CUE copy and erase')
        # Stock builds the path from the saved copy, then calls tools_parse_cue_file.
        check_words(data, copy + 160, (
            0x24060400, gp, 0x00002825, lw['memset'], call, cue, 0x24050400, gp, 0x02203825,
            0x8fa60000 | (saved + 8), cue, lw['snprintf'], call, 0xafa00010 | audio << 16,
            0x24070001 if scan else 0x00003825, gp, 0x02003025, path << 21 | 0x2825,
            0x8f99c2d8, 0x27396efc, 0x0411f014 if scan else 0x0411f764, 0x02202025,
            branch(0x18400000, copy + 248, fail), gp, 0x1000fe2d if scan else 0x1000fe25, lw['readdir'],
            0x00622021, 0x24420001, 0x90c60000, 0x1000ffd9, 0xa0860000), 'CUE path and erase arguments')
        check_words(data, step, (
            0x00001025, 0x27a50000 | (it + 12), 0x2c440010, 0x1480000f, 0x00a23021, lw['iterator_next'],
            result << 21 | 0x2025, 0x8fa50000 | it, 0x8fa60000 | (it + 4), call, 0x8fa70000 | (it + 8),
            0x2406001c, gp, result << 21 | 0x2825, lw['memcpy'], call, 0x8fa40000 | saved, 0x1000ff68, gp,
            0x00622021, 0x24420001, 0x90c60000, 0x1000ffeb, 0xa0860000, 0x8fa30000 | end_arg,
            0x00822021, 0x00621821, 0x24420001, 0x90840000, 0x1000ff62, 0xa0640000), 'CUE iterator step')

        # The size is still in v0. Return the matched name there and leave its
        # iterator on the stack for stock to erase after the 512-byte copy.
        start = size + 20
        code = (a0, 0x02002825, 0x00403025, jal(ps['ringnav_find_cue']), 0x27a70000 | it,
                branch(0x10400000, start + 20, fail), gp, path_buf, out, 0x27a30010,
                0xafa30000 | saved, target, j(copy + 88), 0x24050200)
        struct.pack_into(f'<{len(code)}I', data, fileoff(data, start), *code)
        patch_word(data, copy + 100, call, jal(ps['ringnav_sort_copy']), 'copy the CUE name before erasing it')

def patch_listing_strings(data, lw, syms, ps):  # pragma: no mutate block
    """Borrow listing strings until the push. Only the deque copies own them."""
    from ipod import branch
    call = 0x0320f809

    def check_copy(start, src, field, gp):
        expected = (lw['strlen'], call, src << 21 | 0x2025, gp, lw['malloc'], call, 0x24440001,
                    src << 21 | 0x2825, gp, 0x00402025, lw['strcpy'], call, 0xafa20000 | field)
        check_words(data, start, expected, 'listing string copy')
        return start + 4 * len(expected)

    def check_release(at, slot, loop, gp):
        check_words(data, at - 4, (lw['toolsFreeStSongInfo'], branch(0x04110000, at, syms['toolsFreeStSongInfo']),
                                   slot, branch(0x10000000, at + 8, loop), gp), 'listing release and loop back')

    def check_path(start, path, reg, buf, field, gp):
        # Both walkers test the lengths, join into a 1 KB buffer and copy that path.
        check(path == start + 176, 'unexpected listing path layout')
        resume = check_copy(path, reg, field, gp)
        arg = reg << 21 | 0x2025  # move a0,reg
        both = reg << 21 | reg << 16
        check_words(data, start, (
            lw['strlen'], call, 0x02202025, 0x02002025, gp, lw['strlen'], call, 0x00400025 | reg << 11,
            reg << 21 | 0x20021 | reg << 11, 0x24000002 | both, 0x28000400 | both,
            branch(0x10000000 | reg << 21, start + 44, resume + 4), gp,
            lw['memset'], 0x27a00000 | reg << 16 | buf, 0x24060400, 0x00002825, call, arg,
            0x02202825, gp, lw['strcpy'], call, arg, gp, lw['strlen'], call, 0x02202025,
            0x02221021, 0x8043ffff, 0x2402002f, 0x10620007, gp, 0x8f858020, arg, lw['strcat'],
            call, 0x24a5b950, gp, lw['strcat'], 0x02002825, call, arg, gp), 'listing path setup')
        check_words(data, resume, (gp,), 'listing path return')
        return resume

    # Stock composes kana in the name, while the path needs the original dirent bytes.
    gp, loop = 0x8fbc0040, 0x5d8a0c
    check_words(data, DIRECTORY_BUFFER, (lw['memset'], 0x24060400, 0x27a40448, call, 0x00002825),
                'second directory buffer at sp+1096')
    slash = fileoff(data, word(data, GP - 32736) - 18096)
    check(data[slash:slash+2] == b'/\0', 'unexpected listing separator')
    for name, start, path, reg in DIRECTORY_STRINGS:
        row = 23 if reg == 21 else 21
        check_words(data, name - 28, (lw['memset'], 0x27a00c48 | row << 16, 0x24060058,
                                      0x00002825, call, row << 21 | 0x2025, gp), 'directory row clear')
        check_copy(name, 16, 3152, gp)
        kana = syms['tools_fix_kana_combining_marks']
        check_words(data, name + 52, (gp, 0x8f99c2d8, 0x27390000 | (kana & 0xffff),
                                     branch(0x04110000, name + 64, kana), 0x00402025, gp),
                    'kana composition on the listing copy')
        resume = check_path(start, path, reg, 72, 3156, gp)
        # ringnav_listing_name(s1, s0, sp+72, &row.path) returns the writable display name.
        # Keep stock's kana call on that copy. The path already has the original bytes.
        code = (0x02202025, 0x02002825, 0x27a60048, jal(ps['ringnav_listing_name']), 0x27a70c54,
                branch(0x10400000, name + 20, loop), gp, j(name + 56), 0xafa20c50)
        struct.pack_into(f'<{len(code)}I', data, fileoff(data, name), *code)
        struct.pack_into('<II', data, fileoff(data, start), j(resume), 0)
    song, file = 0x5d92b0, 0x5d9428
    check_words(data, DIRECTORY_FREE - 60, (0x9242000a, 0x8e640000, 0xafa00c90, 0xafa20c7c,
                0x24020004, 0xafa00c94, 0x9243000a, branch(0x14620000, DIRECTORY_FREE - 32, song),
                0x02e02825, lw['_deque_push_front'], call, 0, 0x02e02025, gp), 'folder type and push')
    check_words(data, song, (branch(0x10000000, song, DIRECTORY_FREE - 20), lw['_deque_push_back']), 'song push')
    check_words(data, file, (lw['_deque_push_back'], 0x24020001, 0x8e640000, 0x02a02825,
                             0xafa20c7c, 0xafa00c90, call, 0xafa00c94, 0x02a02025,
                             branch(0x10000000, file + 36, DIRECTORY_FREE - 4), gp), 'file push')
    check_release(DIRECTORY_FREE, 0, loop, gp)
    # Both branches have restored gp. Skip the release and go straight to readdir.
    struct.pack_into('<II', data, fileoff(data, DIRECTORY_FREE - 4), j(loop), 0)

    # tools_scan_folder_list pushes the unmodified dirent name before the next readdir.
    # Both pushes share a call. Only a song first asks for the joined path's creation time.
    loop, start, release, song = SCAN_STRINGS
    gp = 0x8fbc0038
    check_words(data, loop, (lw['readdir'], call, 0x02a02025, gp, 0x10400225, 0x00409825, 0x2450000b),
                'scan directory entry and name')
    check_words(data, start, (lw['memset'], 0x27b60c40, 0x24060058, 0x00002825, call, 0x02c02025, gp),
                'scan row clear')
    name = start + 28
    end = check_copy(name, 16, 3144, gp)
    check_words(data, end, (gp,), 'scan name return')
    path = end + 4
    resume = check_path(path, path + 176, 20, 64, 3148, gp) + 4
    check(resume + 64 == release, 'unexpected scan push layout')
    check_words(data, resume, (0x9262000a, 0xafa00c88, 0xafa00c8c, 0xafa20c74, 0x24020004, 0x9263000a,
                branch(0x14620000, resume + 24, song), lw['toolsGetFileCreateTime'], 0x8fa20d60, 0x02c02825,
                lw['_deque_push_front'], 0x8c445d58, call, 0, gp), 'scan type and folder push')
    check_words(data, song, (branch(0x04110000, song, syms['toolsGetFileCreateTime']), 0x8fa40c4c,
                0x02c02825, gp, 0xafa20c90, 0x8fa20d60, lw['_deque_push_back'],
                branch(0x10000000, song + 28, release - 16), 0x8c445d58), 'scan date and song push')
    check_release(release, 0x02c02025, loop, gp)
    # Reuse strlen(s0) in v0. The joined path at sp+64 and s0 live through the push.
    code = (0xafb00c48, 0x02202025, 0x02002825, 0x27a60040, jal(ps['ringnav_listing_path']),
            0x00403825, gp, j(resume), 0xafa20c4c)
    struct.pack_into(f'<{len(code)}I', data, fileoff(data, name + 12), *code)
    struct.pack_into('<II', data, fileoff(data, release - 4), j(loop), 0)

    # Both extension checks leave strrchr's result at sp+624, just past the cleared row.
    suffix, start, path, name, at = M3U_STRINGS
    gp, loop = 0x8fbc0010, 0x5d9984
    check_words(data, suffix, (
        lw['strrchr'], 0x2451000b, 0x2405002e, call, 0x02202025, gp, 0x1040fff0, 0x00402025,
        lw['strcasecmp'], 0x02a02825, call, 0xafa20270, 0x10400008, gp, 0x8f858020, lw['strcasecmp'],
        0x8fa40270, call, 0x24a513c4, 0x1440ffe3, gp, lw['memset'], 0x27be0218, 0x24060058,
        0x00002825, call, 0x03c02025), 'playlist extension and row')
    check_words(data, start, (
        0x27b00018, gp, 0x24060200, 0x00002825, lw['memset'], call, 0x02002025,
        0x02802825, gp, lw['strcpy'], call, 0x02002025, 0x02c02825, gp, lw['strcat'], call,
        0x02002025, 0x02202825, gp, lw['strcat'], call, 0x02002025, gp), 'playlist path')
    end = check_copy(path, 16, 548, gp)
    check_words(data, end, (
        0x24060200, gp, 0x00002825, lw['memset'], call, 0x02002025, 0x26e6fb64, gp, 0x24050200,
        0x02203825, lw['snprintf'], call, 0x02002025, 0x2405002e, gp, lw['strrchr'], call,
        0x02002025, 0x10400002, gp, 0xa0400000), 'playlist title')
    resume = check_copy(name, 16, 544, gp)
    check_words(data, resume, (0x03c02825, gp, lw['_deque_push_back'], call, 0x02602025, gp),
                'playlist push')
    check_release(at, 0x03c02025, loop, gp)
    # s0=sp+24 points to the path, cleared row and saved dot. Push while the title is live.
    code = (0x02802025, 0x02202825, 0x02603025, jal(ps['ringnav_playlist_row']), 0x02003825,
            j(loop), gp)
    struct.pack_into(f'<{len(code)}I', data, fileoff(data, start + 8), *code)

def patch_m3u_import(data, lw, ps):
    """Parse each file before checkPlayListByName can lead to a deletion."""
    from ipod import branch, patch_word
    first, reload, result, parse, songs, advance = M3U_IMPORT
    call, gp = 0x0320f809, 0x8fbc0010
    check_words(data, first, (lw['deque_at'], 0x02802825, call, 0x02202025, gp, lw['checkPlayListByName']),
                'playlist file lookup')
    check_words(data, advance, (lw['load_localclass_list'], 0x3404f00b, 0x0411eb24, 0x26940001),
                'playlist reload and next file')
    # Pass s1 (files), s4 (index) to the checked lookup. A null row skips this file.
    struct.pack_into('<4I', data, fileoff(data, first), 0x02802825, jal(ps['addon_m3u_at']),
                     0x02202025, branch(0x10400000, first + 12, advance))
    # Reloading the headers here would empty tools_pdeq_directory. Our create queries the
    # database itself. Keep the reload after the songs, and on failure before stock's exit.
    patch_word(data, reload, 0x0411eb5d, 0, 'keep the parsed songs through playlist creation')
    patch_word(data, result, branch(0x16a20000, result, parse), branch(0x10000000, result, parse),
               'check the playlist id in place of the second parse')
    check_words(data, parse, (lw['deque_at'], 0x02802825, call, 0x02202025, gp, lw['toolsParseM3u8Format'],
                              0x8f92a95c, call, 0x8c44000c, gp, lw['deque_size']), 'playlist parse and song count')
    # s5 is the new id. Load s2 (the address of tools_pdeq_directory) in the delay slot.
    struct.pack_into('<6I', data, fileoff(data, parse), branch(0x06a10000, parse, songs), 0x8f92a95c,
                     jal(ps['ringnav_localclass']), 0x3404f00b, j(result + 8), gp)
    for name, entry, *calls in M3U_IO:
        for at in calls:
            offset = {'fseek': 12, 'fopen': 16}.get(name, 4)
            check(word(data, at - offset) == lw[name], f'playlist parser: expected {name}')
            patch_word(data, at, call, jal(ps[entry]), f'playlist parser: check {name}')

def patch_row_count(data, lw, size, body, back, slot, arg, index, saved):  # pragma: no mutate block
    """Only the destination grows. Save the source size once, then loop to the comparison."""
    from ipod import branch, patch_word
    check((word(data, size), word(data, size + 4), word(data, size + 8)) == (lw['deque_size'], 0x0320f809, arg)
          and word(data, size + 20) == 0x8fbc0010 and word(data, body) == lw['deque_at']
          and word(data, back + 4) == slot, f'{size:#x}: unexpected source loop')
    patch_word(data, size + 12, index << 21 | 0x0002102b, 0x00400025 | saved << 11, 'save the source count')
    test = size + 16
    patch_word(data, test, branch(0x14400000, test, body),
               branch(0x14000000 | index << 21 | saved << 16, test, body), 'compare index with source count')
    patch_word(data, back, branch(0x10000000, back, size), branch(0x10000000, back, test), 'reuse the source count')

def patch_deque_strings(data, lw):  # pragma: no mutate block
    """V1.39's temporary queue rows borrow strings. Only the deque copies own them."""
    from ipod import branch, patch_word
    call, gp = 0x0320f809, 0x8fbc0010  # jalr t9, lw gp,16(sp)

    def check_copies(first, count, stack=0):
        # The same strlen/malloc/strcpy sequence copies s0 into a stack row or
        # s1 into an owning row at s0. Check even the instructions we jump over.
        src, dst = (16, 29) if stack else (17, 16)
        for i in range(count):
            field, start = (i + 1) * 4, first + i * 64
            test = start - (4 if i else 8)  # the first null check restores gp in its delay slot
            restore = stack != 0 or i + 1 < count
            resume = start + (56 if restore else 52)
            expected = (0x8c040000 | src << 21 | field, branch(0x10800000, test, resume),
                        *((gp,) if not i else ()), lw['strlen'], call, 0, gp, lw['malloc'], call,
                        0x24440001, gp, 0x00402025, 0xac020000 | dst << 21 | (stack + field),
                        lw['strcpy'], call, 0x8c050000 | src << 21 | field, *((gp,) if restore else ()))
            check_words(data, test - 4, expected, 'deque string copy')
        return resume

    for size, at, release, source, index, row, stack, dest, kind, select in QUEUE_ROWS:
        # The first deque_at already returned the record in v0. Compare its type against
        # t0 instead of overwriting v0. Stock skips non-songs and fills +48..84 itself,
        # including the queue's own class at +56. Clear the id and the flag's padding.
        load = (lw['deque_at'], index << 21 | 0x2825, call, 0x8c040000 | source << 21)
        first = at + 56  # first strlen after the second deque_at and memset
        resume = check_copies(first, 11, stack)
        check_words(data, at - 32, (*load, 0x8c430034, 0x24020008, branch(0x14620000, at - 8, release + 12),
                                     gp, *load, 0x24060058, gp, 0x00408025, 0x00002825, lw['memset'],
                                     call, row << 21 | 0x2025), 'queue row lookup and clear')
        # The push duplicates the strings. Stock then reads the borrowed name and
        # either the CUE start or the borrowed path to find the first matching song.
        arg = dest << 21 | 0x2025
        push = [0x8e020030, row << 21 | 0x2825, lw['_deque_push_back'], arg,
                0xafa20000 | (stack + 48), 0x8e020034]
        if kind:
            push += [0xafa00000 | kind << 16 | (stack + 56), 0xafa20000 | (stack + 52)]
        else:
            push += [0xafa20de0, 0x8fa20018, 0xafa20de4]
        for field in range(60, 84, 4):
            push += [0x8e020000 | field, 0xafa20000 | (stack + field)]
        push += [0x82020054, call, 0xa3a20000 | (stack + 84)]
        if select:
            pos, name, other = select
            push += [0x04010000 | pos << 21 | (15 if kind else 18), gp, lw['strcmp'],
                     name << 21 | 0x2025, call, 0x8fa50000 | (stack + 8),
                     0x14400009 if kind else 0x1440000c, gp]
            if kind:
                push += [0x8fa20060, 0x14400007 | other << 16, lw['toolsFreeStSongInfo']]
            else:
                push += [lw['strcmp'], other << 21 | 0x2025, call, 0x8fa50db8, 0x14400006, gp]
            push += [lw['deque_size'], call, arg, gp, 0x2440ffff | pos << 16]
        else:
            push += [gp]
        check(resume + 4*len(push) == release - 4, 'unexpected queue push layout')
        check_words(data, resume, tuple(push), 'queue push and selection')
        check_words(data, release - 4, (lw['toolsFreeStSongInfo'], call, row << 21 | 0x2025, gp), 'queue release')
        # Address the temporary row from sp, leaving its saved register (s6 or s8)
        # for the loop bound. The selected position still uses the destination size.
        increment = 0x24000001 | index << 21 | index << 16
        patch_row_count(data, lw, size, at - 32, release + 12, increment, load[3], index, row)
        patch_word(data, resume + 4, row << 21 | 0x2825, 0x27a50000 | stack, 'pass the stack row to the push')
        # Copy all eleven aligned pointers, including NULLs, without a trip through memcpy.
        # Load a pair into t0 and t1 before storing either. The last store fills the jump slot.
        code = [0x24080008, branch(0x14680000, at - 8, release + 12), gp, 0x00408025,
                0xafa00000 | stack, 0xafa00000 | (stack + 84)]
        for field in range(4, 44, 8):
            code += [0x8e080000 | field, 0x8e090000 | (field + 4),
                     0xafa80000 | (stack + field), 0xafa90000 | (stack + field + 4)]
        code += [0x8e08002c, j(resume), 0xafa80000 | (stack + 44)]
        struct.pack_into(f'<{len(code)}I', data, fileoff(data, at - 12), *code)
        # Branch straight back in place of the release, incrementing in the delay
        # slot. A CUE mismatch used to enter at the call itself, one word later.
        if select and kind:
            patch_word(data, release - 32, 0x14400007 | other << 16, 0x14400006 | other << 16,
                       'CUE mismatch skips the queue release')
        struct.pack_into('<II', data, fileoff(data, release - 4),
                         branch(0x10000000, release - 4, size + 16), increment)

    for start, size, count in DEQUE_STRINGS:
        # Stock tests each old pointer before freeing it. Clear it in the free's
        # delay slot: a0 still holds the allocation, and a skipped slot was NULL.
        # The first test saves the result pointer in s2 and reads through a0.
        releases = [0x00808025, 0xafb1001c, 0x00a08825, 0xafb20020, 0xafbf0024,
                    0x8c840004, 0x10800005, 0x00c09025]
        slots = {}
        for field in range(4, count * 4 + 1, 4):
            if field > 4:
                releases += [0x8e040000 | field, 0x10800004]
            releases += [lw['free'], call, 0, gp]
            slots[field] = len(releases) - 2
        first = start - len(releases)*4
        check_words(data, first, tuple(releases), 'deque destination releases')
        check_words(data, start, (lw['memset'], 0x24060000 | size, 0x00002825, call, 0x02002025),
                    'deque destination clear')
        resume = check_copies(start + 32, count)
        # Only the flags share a word with padding. Stock overwrites every other
        # scalar in full, except that copying a row onto itself reads the cleared row.
        if size == 88:
            numbers = range(48, 84, 4)
            tail = [0x8e220000, 0x8fbf0024, 0xae020000]
            for offset in numbers:
                tail += [0x8e220000 | offset, 0xae020000 | offset]
            tail += [0x82220054, 0x8fb1001c, 0xa2020054]
            check_words(data, resume, tuple(tail), 'deque song numbers and flag')
            clear = [0xae000000 | offset for offset in (0, *numbers)]
            code = [0x16110000 | (len(clear) + 1), 0xae000054, *clear]  # bne s0,s1,copies
        else:
            check_words(data, resume, (0x92220001, 0x8fbf0024, 0xa2020001, 0x92220000, 0x8fb1001c, 0xa2020000),
                        'deque cover flags')
            code = [0xae000000]
        for field, slot in slots.items():
            patch_word(data, first + slot*4, 0, 0xae000000 | field, 'clear the freed pointer')
            copy = (lw['strdup'], call, 0, gp, 0xae020000 | field)
            code += [0x8e240000 | field, 0x10800000 | len(copy), *copy]  # lw a0,field(s1); beqz a0,next
        code += [j(resume), 0]
        check(start + len(code)*4 <= resume, 'deque string copies overrun their block')
        struct.pack_into(f'<{len(code)}I', data, fileoff(data, start), *code)

def patch_library_rows(data, lw, ps):  # pragma: no mutate block
    """Borrow SQLite's text through the push and read the numbers with ringnav_row_number."""
    from ipod import branch, inc
    call, gp, store_id = 0x0320f809, 0x8fbc0010, 0xafa20018
    number = jal(ps['ringnav_row_number'])
    first = 24 + inc('REC_NAME')
    for start, resume, release, reg, columns in ROW_STRINGS:
        song = columns[0] != 0
        row = 17 if song or reg == 18 else 18
        name = 16 if reg == 18 else 17
        # Pin the setup, all the old copies in their original order and the push.
        # The song has eight nullable columns. Grouped rows keep a repeated value
        # in s0 or s1 and spill a one-off value at sp+112 across strlen and malloc.
        if song:
            save = (0xafb10080, 0x27b10018, 0xafb0007c, 0x00c08025)
            get_id = (lw['atoi'], call, 0x8e040000)
            setup = (lw['memset'], 0x00002825, *save, 0x24060058, 0xafbc0010, 0xafbf0084,
                     call, 0x02202025, gp, *get_id, 0x8e050004, gp)
            order = (0, 1, 3, 4, 5, 2, 6, 7)
            at = start - 4*len(setup)
            code = [*save, 0xafbc0010, 0xafbf0084]
            unused = (4, 40, 44, 56, 84)  # including the flag's padding
        else:
            get_id = (0x8c040000 | reg << 21, lw['atoi'], call, 0xafa2004c)
            setup = (lw['memset'], 0x27a00018 | row << 16, 0x24060058, 0x00002825, call,
                     row << 21 | 0x2025, 0x24020004, gp, *get_id, name << 21 | 0x2025, gp, lw['strlen'])
            if reg == 16:  # album, title, metadata and finally path
                order = (3, 2, 4, 5, 6, 1)
            else:
                order = (7, 2, 4) if columns[7] else (4, 5, 6, 2)
            # Album filters can branch to either the row address or the next word.
            # Keep the address in place and start at that common entry.
            at = start - 4*len(setup) + 8
            if columns[1] == 3:  # the two album queries with a path in column 3
                check_words(data, at - 72, (
                    branch(0x10800000, at - 72, at - 4), lw['memset'], 0x80820000,
                    branch(0x10400000, at - 60, at - 4), 0, 0x8cc50000 | columns[4]*4,
                    branch(0x10a00000, at - 48, at), 0x27b20018, 0x80a20000,
                    branch(0x10400000, at - 36, at), 0), 'album filter row entries')
            code = [0x24020004, 0xafa2004c]  # type 4
            fields = {inc('REC_NAME') + 4*i for i, col in enumerate(columns) if col}
            fields.add(inc('REC_TYPE'))
            unused = [off for off in range(4, inc('REC_SIZE'), 4) if off not in fields]
        check_words(data, start - 4*len(setup), setup, 'library row setup')
        copies = []
        previous = 0
        for i in order:
            col = columns[i]
            if not col: continue
            store = 0xafa20000 | (first + 4*i)
            if not song and columns.count(col) > 1:
                if not previous:
                    copies += [call, store_id]
                else:
                    copies += [gp]
                    if col != previous: copies += [0x8e000000 | name << 16 | col*4]
                    copies += [lw['strlen'], call, name << 21 | 0x2025]
                copies += [gp, lw['malloc'], call, 0x24440001, name << 21 | 0x2825, gp,
                           0x00402025, lw['strcpy'], call, store]
            else:
                if not previous:
                    copies += [0x10a00010, store_id]
                else:
                    copies += [gp, 0x8e050000 | col*4]
                    if song: copies += [0x10a0000f]
                copies += [lw['strlen'], 0x00a02025, call, 0xafa50070, gp, lw['malloc'], call,
                           0x24440001, gp, 0x00402025, 0x8fa50070, lw['strcpy'], call, store]
            previous = col
        check(start + 4*len(copies) == resume, 'unexpected library row copy length')
        check_words(data, start, tuple(copies), 'library row copies')
        # One load per distinct column. The deque still duplicates each field separately.
        code += [number, 0x8c040000 | reg << 21, store_id]
        code.extend(0xafa00000 | (24 + off) for off in unused)
        for col in sorted(set(columns) - {0}):
            code.append(0x8c080000 | reg << 21 | col*4)
            code.extend(0xafa80000 | (first + 4*i) for i, c in enumerate(columns) if c == col)

        pass_row = row << 21 | 0x2825  # move a1,row
        tail = [pass_row, gp]
        restore = resume + 4
        if song:
            # Direct calls need no GOT loads or gp restores between columns. The delay
            # slot stores the previous result, including the flag byte on the last call.
            numbers = [gp, lw['atoi'], call, 0x8e040024]
            code += [number, 0x8e040024]
            for col, store in enumerate((0xafa20048, 0xafa20054, 0xafa20058, 0xafa20060,
                                         0xafa20064, 0xafa20068, 0xa3a2006c), 10):
                load = 0x8e040000 | col*4
                numbers += [gp, load, lw['atoi'], call, store]
                code += [load, number, store]
            restore += 4*len(numbers)
            tail = [*numbers, *tail, 0x7c420200, 0xafa2005c, 0x24020008, 0xafa2004c]
        tail += [0x8f82a95c, lw['_deque_push_back'], call, 0x8c440000, gp,
                 lw['toolsFreeStSongInfo'], call, row << 21 | 0x2025]
        check(resume + 4*len(tail) == release + 8, 'unexpected library row tail length')
        check_words(data, resume, tuple(tail), 'library row numbers, push and release')

        code += [j(restore), pass_row]  # stock restores gp and extracts bit 8 of the bit depth
        check(at + len(code)*4 <= resume, 'library row copies overrun their block')
        struct.pack_into(f'<{len(code)}I', data, fileoff(data, at), *code)
        struct.pack_into('<II', data, fileoff(data, release - 8), j(release + 8), gp)

def patch_cover_rows(patched, lw):  # pragma: no mutate block
    """Read each source row once. Only the pushed cover task owns its strings."""
    from ipod import branch, inc
    call, gp = 0x0320f809, 0x8fbc0010
    lookup = (lw['deque_at'], 0x02002825, call, 0x02202025)

    def copy(src, dst):
        # Stock looks up a field for strlen, allocates a copy, then looks it up again for strcpy.
        return (*lookup, gp, lw['strlen'], call, 0x8c440000 | src, gp, lw['malloc'], call, 0x24440001,
                0x02002825, gp, 0x02202025, 0xafa20000 | dst, lw['deque_at'], call, 0x00409825,
                0x02602025, gp, lw['strcpy'], call, 0x8c450000 | src)

    for size, start, field, test, push, back, slot in COVER_ROWS:
        # Only the cover list grows. The skipped string copies were the only users
        # of saved s3, so keep the source count there across deque_at and the push.
        body = size + 72
        patch_row_count(patched, lw, size, body, back, slot, 0x02202025, 16, 19)
        name, path = inc(field), inc('REC_PATH')
        folder = field == 'REC_NAME'
        # Folder view branches past the loop back for the name. Both paths rejoin at the path lookup.
        check(start == body + (60 if folder else 28) and push == start + (140 if folder else 240)
              and back == push + (56 if folder else 20), 'unexpected cover loop layout')
        check_words(patched, start - 28, (lw['deque_at'], 0x02002825, 0x02202025, 0xafa00018,
                                          0xafa0001c, call, 0xafa00020), 'cover task setup')
        first = () if folder else (*copy(name, 28), gp)
        check_words(patched, start, (
            0x8c420000 | name, test, gp, *first, *lookup, 0x8c420000 | path, 0x1040001a, gp,
            *copy(path, 32), gp, lw['_deque_push_back'], 0x02802825), 'cover task strings')
        if folder:
            check_words(patched, body, (*lookup, 0x8c430034, 0x24020004, 0x14620031, gp), 'folder type')
            check_words(patched, push + 8, (call, 0x8e440000, 0x10000009, gp, *lookup,
                                            0x8c430034, 0x24020008, 0x1062ffc9, gp), 'folder cover push')
            check_words(patched, back + 8, (*copy(name, 28), 0x1000ffb7, gp), 'folder cover name')
            # Test both types against t0, keeping the first deque_at result in v0.
            load = (*lookup, 0x8c430034, 0x24080004, 0x10680004, gp, 0x24080008,
                    branch(0x14680000, body + 36, back), 0)
        else:
            check_words(patched, push + 8, (0x8e440000, call, 0x26100001), 'album cover push')
            load = (*lookup, gp)
        # Clear just the flags. Always write both pointers, including NULL, before the push.
        code = (*load, 0xafa00018, 0x8c480000 | name, 0x8c490000 | path, 0xafa8001c, j(push), 0xafa90020)
        struct.pack_into(f'<{len(code)}I', patched, fileoff(patched, body), *code)

def read_stock(zip_path, sq):
    """Read the verified ZIP in one pass through its tar, streaming the rootfs to disk.
    中文版：也直接吃山灵官方 V1.39 的 update.tar，同一底座。"""
    raw = zip_path.read_bytes()
    if zip_path.suffix.lower() == '.zip':
        check(sha(raw) == ZIP_SHA, 'Unsupported ZIP: SHA-256 differs from audited original')
        z = zipfile.ZipFile(io.BytesIO(raw))
        source = z.open('Q2 Firmware V1.39/update.tar')
    else:  # 中文版：山灵官方的 update.tar（V1.39）直接作为输入
        check(sha(raw) == TAR_SHA, 'Unsupported update.tar: SHA-256 differs from the audited V1.39')
        z = None
        source = io.BytesIO(raw)
    blobs = {}
    with source, tarfile.open(fileobj=source, mode='r|', bufsize=1 << 18) as t:
        for m in t:
            if not m.isfile(): continue
            with need(t.extractfile(m), f'Unreadable {m.name}') as f:
                if m.name == 'recovery-update/rootfs.squashfs':
                    with sq.open('wb') as dest:
                        shutil.copyfileobj(f, dest, 1 << 18)
                else:
                    blobs[m.name] = f.read()
        meta = t.getmembers()
    if z is not None:
        z.close()
    check([m.name for m in meta] == ['firmware_v20.info','recovery-update',
          'recovery-update/xImage','recovery-update/rootfs.squashfs'], 'Unexpected package members')
    info = blobs['firmware_v20.info'].decode().splitlines()
    check(info[:2] == ['Shanling Q2', STOCK_VERSION], 'Wrong model/version')
    return meta, blobs

def write_update(out, meta, blobs):
    """Give the archive its installable name only after it closes and reads back on the same filesystem."""
    import tempfile
    from thirdparty import sha256
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        staged = pathlib.Path(tmp)/'update.tar.part'
        with tarfile.open(staged, 'w', format=tarfile.GNU_FORMAT) as t:
            for m in meta:
                data = blobs.get(m.name)
                if data is not None: m.size = len(data)
                t.addfile(m, io.BytesIO(data) if data is not None else None)
        digest = sha256(staged)
        staged.replace(out/'update.tar')
        return digest

def patch_demo(raw_demo, ps, syms, lw):  # pragma: no mutate block
    """demo with every hook and patched word, before its strings are changed and the payload appended, and patch_code's changes."""
    from ipod import ARTIST_ALBUMS, AUDIT, CLOSE_LOAD, DUMMY_LOAD, branch, inc, patch_code, patch_word
    patched = bytearray(raw_demo)
    patch_timezones(patched)
    patch_filter_page(patched)
    def jump(off, name): patched[off:off+8] = struct.pack('<II', j(ps[name]), 0)
    for name, (address, replacement, _) in HOOKS.items():
        check(syms[name] == address, f'{name}: callback address mismatch')
        off = fileoff(patched, address)
        prolog = struct.unpack_from('<III', patched, off)
        check(prolog[0] >> 16 == 0x3c1c and prolog[1] >> 16 == 0x279c and
              prolog[2] == 0x0399e021, f'{name}: unexpected PIC prologue')
        low = prolog[1] & 65535
        gp = ((prolog[0] & 65535) << 16) + (low if low < 32768 else low - 65536) + address
        check(gp == GP, f'{name}: unexpected GOT base')
        jump(off, replacement)
    for name, address, replacement, words in (WM_PAINT_LEAF, GRADIENT_LEAF, QUEUE_LEAF, FONT_GLYPH_LEAF):
        off = fileoff(patched, address)
        check(syms[name] == address and struct.unpack_from('<III', patched, off) == words, f'{name}: unexpected code')
        jump(off, replacement)
    load, stamp = GLYPH_ADDED
    check(word(patched, load) == lw['time_now_ms'], 'glyph_cache_add: unexpected clock')
    patch_word(patched, stamp, 0x0320f809, jal(ps['ringnav_glyph_added']), 'a cached glyph is stamped by a count')
    # The second width in the single-line path is the caret's. The first is the whole line's.
    caret = 0x666ba0
    patch_word(patched, caret, branch(0x04110000, caret, PRIVATE_FUNCTIONS['text_edit_width']),
               jal(ps['edit_caret_width']), 'text_edit_layout: caret in visual order')
    for name, words in PIXEL_LEAVES.items():
        check_words(patched, syms[name], words, f'{name}: a one-pixel blend')
    # stb_load_image: compare the channel count ($v0) with 3 ($v1) instead of the requested format ($a0).
    # Expand RGB straight to the canvas's BGRA. Four channels keep bitmap_init_rgba8888's row copy.
    patch_word(patched, 0x698380, 0x14830008, 0x14430008, 'stb_load_image: RGB to BGRA8888')
    # style_get_color's own bal style_get_gradient, returning to STYLE_COLOR_GRADIENT_RET, stays unmapped.
    ret = inc('STYLE_COLOR_GRADIENT_RET')
    check(word(patched, ret - 8) == branch(0x04110000, ret - 8, GRADIENT_LEAF[1]),
          'style_get_color: unexpected gradient call')
    # tidal_start reads the song id from $s2: set to the thread's own copy at 0x48739c, freed after
    # its only mcl_tidalStartPlayer call (lw t9; jalr; move a0, s7).
    check(word(patched, 0x48739c) == 0x00409025 and
          struct.unpack_from('<III', patched, fileoff(patched, 0x487ca8)) == (lw['mcl_tidalStartPlayer'], 0x0320f809, 0x02e02025),
          'Tidal URL thread: unexpected song id register')
    # tidal_start goes back to TIDAL_ALL_RET with $gp from the thread's frame (0x20($sp), as 0x487cb4 reloads it)
    # and passes the first reply's file from $s4 (0x48747c: addiu $s4, $sp, 0x1ae8).
    check(struct.unpack_from('<5I', patched, fileoff(patched, inc('TIDAL_ALL_RET'))) == TIDAL_ALL_RET_WORDS and
          word(patched, 0x487cb4) == 0x8fbc0020 and
          word(patched, 0x48747c) == 0x27b41ae8,
          'Tidal URL thread: unexpected ending')
    # ringnav_mode leaves advanced play on for player_initconfig's call, which returns to INITCONFIG_MODE_RET.
    ret = inc('INITCONFIG_MODE_RET')
    check(struct.unpack_from('<II', patched, fileoff(patched, ret - 12)) == (lw['mclSetPlayMode'], 0x0320f809),  # 0x521b84
          'player_initconfig: unexpected mclSetPlayMode call')
    patch_word(patched, 0x507c2c, 0x0411e93a, jal(ps['ringnav_bootmode']),
               'config_init preserves the saved queue when applying the boot play mode')
    patch_word(patched, 0x5087d0, 0x0320f809, jal(ps['lockscreen_access']),
               'startup accepts built-in wallpapers')
    patch_word(patched, 0x5091d0, 0x0320f809, jal(ps['lockscreen_access']),
               'wallpaper list accepts built-in wallpapers')
    for address, old, new in ARTIST_ALBUMS:
        patch_word(patched, address, old, new, 'artist detail opens on Albums')
    patch_word(patched, *SHUFFLE_CALL, jal(ps['ringnav_shuffle']),
               'shuffle honours Play next')
    for entry in SHUFFLE_FILL:
        patch_word(patched, *entry, 'read the queue size once when filling the shuffle pool')
    for address, old, name in WIFI_NAME_CALLS:
        patch_word(patched, address, old, jal(ps[name]), 'Wi-Fi names: escapes and quotes')
    patch_word(patched, *WIFI_ROW_CALL[:2], jal(ps[WIFI_ROW_CALL[2]]), 'Wi-Fi scan: a row that fits')
    patch_word(patched, *HOLD_RETURN, jal(ps['compact_now_playing']),
               'long Return destination after stock input gates')
    patch_word(patched, *KEY_ABORTED, 'A press the window changed under stays ended until its release')
    patch_word(patched, *KEY_EMITTED, 'A hold released inside its own dispatch leaves no mark')
    patch_word(patched, *STANDBY_WAKE, 'Standby resume stays dark')
    for old, sites in SYNCLINK_ROWS.items():
        for site in sites: patch_word(patched, site, old, old | 1, "SyncLink reply: the list's own rows")
    text = ps['ringnav_text']  # lui $v0, addiu $v0
    for site, value in zip(SYNCLINK_TEXT, (0x3c020000 | text + 0x8000 >> 16, 0x24420000 | text & 0xffff)): patch_word(patched, *site, value, 'SyncLink reply: a row without a name')
    patch_word(patched, *LOW_BATTERY, jal(ps['ringnav_low_battery']), 'save before the final battery warning')
    patch_word(patched, *SHUTDOWN_KEEP, 0x2c430001 + inc('SHUTDOWN_TIMES'), "a saved Auto-shutdown time past stock's four stays")
    patch_word(patched, *SHUTDOWN_ROWS, 0x24020002 + inc('SHUTDOWN_TIMES'), 'the Standby page lists every Auto-shutdown time')
    for address, old, new in SHUTDOWN_LABEL:
        patch_word(patched, address, old, new, "a Standby row's label comes from ringnav_standby_label")
    patch_word(patched, SHUTDOWN_LABEL_CALL, 0x0320f809, jal(ps['ringnav_standby_label']),
               "a Standby row's label comes from ringnav_standby_label")
    patch_word(patched, *NAV_SHOWN, "stock's navigation bar stays shown")
    patch_word(patched, *WHEEL_MODE, "stock's wheel stays in Volume Mode")
    patch_word(patched, *LANGUAGE_EN, 'every unit boots in English')
    patch_word(patched, *JAPANESE_ORDER, "a Japanese pick keeps the lists' usual order")
    patch_word(patched, *HOME_KEYUP, 'Home binds no key-up of its own')
    patch_word(patched, *NP_CENTRE, "Now Playing leaves Centre to stock's power-key handling")
    patch_word(patched, *SCAN_CENTRE, "Update Library's dialog leaves Centre to stock's power-key handling")
    patch_word(patched, *KEYLOCK_LIT, 'Buttons lock acts only with the screen off')
    for site in MORE_ARTIST_CLOSE:
        patch_word(patched, *site, "Artist info closes the artist and album pages it found")
    check(word(raw_demo, MORE_ARTIST_ROW[0]-12) == lw['deque_at'], 'Artist info: expected deque_at of the playing row')
    patch_word(patched, *MORE_ARTIST_ROW, jal(ps['ringnav_more_artist']), "Artist info's row follows Album Artist")
    patch_word(patched, *MAINSCHEDULING_CALL, jal(ps['ringnav_mainscheduling']), 'player scheduling paced')
    patch_word(patched, *LOCK_DARK_CALL, jal(ps['lockscreen_dark']), 'screen off: black under the next lock screen')
    patch_word(patched, *LOCK_CLOCK_FORMAT, jal(ps['lock_clock_format']), 'lock clock: 12-hour with 24-Hour off')
    patch_word(patched, *START_MUTE_CALL, jal(ps['start_mute']), 'natural start: no mute before the end')
    patch_word(patched, *START_SLEEP_CALL, jal(ps['start_sleep']), 'natural start: no sleep before the end')
    for address, old, new, fn in HOLD_KEYS:
        patch_word(patched, address, old, new or jal(ps[fn]), 'Play/Pause and Return hold time')
    check(word(raw_demo, 0x52177c) == lw['toolsGetExternCover'],
          'player cover: expected toolsGetExternCover import')
    patch_word(patched, *PLAYER_COVER, jal(ps['coverflow_player_cover']), 'Now Playing art through ffmpeg')
    check(word(raw_demo, 0x5ccb30) == lw['sqlite3_open'],
          "stock's database open: unexpected GOT load")
    patch_word(patched, *STOCK_DB_OPEN, jal(ps['stock_db_open']), "stock's database waits out a reader")
    check(word(raw_demo, 0x523088) == lw['strcpy'],
          'id3 path: expected strcpy import')
    patch_word(patched, *ID3_PATH, jal(ps['ringnav_id3_path']), "a CUE track's file tags")
    check(word(raw_demo, 0x5411f4) == lw['scroll_view_scroll_to'],
          'lyric follow: expected scroll_view_scroll_to import')
    patch_word(patched, *LYRIC_FOLLOW, jal(ps['ringnav_lyric_follow']), 'lyric rows whole at the top')
    check(word(raw_demo, 0x5ff904) == lw['widget_add_timer'],
          'hscroll lull: expected widget_add_timer import')
    patch_word(patched, *SLIDE_START, jal(ps['ringnav_slide_start']), "Home's arrows and swipes under Reduce Motion")
    patch_word(patched, *HSCROLL_LULL, jal(ps['ringnav_hscroll_lull']), 'a scrolling label holds at its start')
    for load, call in HSCROLL_DRAW:
        check(word(raw_demo, load) == lw['widget_draw_text_in_rect'], 'unexpected scrolling label text call')
        patch_word(patched, call, 0x0320f809, jal(ps['ringnav_marquee_text']), 'both ends of a long title')
    patch_word(patched, *HSCROLL_ONCE, 'a single pass holds its end')
    check(word(raw_demo, HSCROLL_GAP[0] - 4) == lw['widget_set_prop_int'],
          'hscroll gap: expected widget_set_prop_int')
    patch_word(patched, *HSCROLL_GAP, 'a scrolling label ends its pass at its end')
    for address in ALBUM_LABELS:
        check(word(raw_demo, address - 4) == lw['set_hscroll_label_attribute'],
              'album labels: expected set_hscroll_label_attribute')
        patch_word(patched, address, 0x0320f809, jal(ps['ringnav_album_label']), "Albums' artist line and grid titles stay still")
    for entry in FOCUS_RESTORE:
        patch_word(patched, *entry, "stock's focus stays off a reloaded page's rows")
    patch_word(patched, *LYRIC_ROWS, jal(ps['ringnav_lyric_rows']), 'lyrics keep their place on a refresh')
    check(word(raw_demo, 0x5bfe04) == lw['fopen'],
          'lyric file: expected fopen import')
    patch_word(patched, *LYRIC_OPEN, jal(ps['ringnav_lrc_open']), 'lyric files read as tags are')
    check(word(raw_demo, FOLDER_MEMORY - 4) == lw['toolsGetSysMemFree'],
          'folder scroll: expected toolsGetSysMemFree import')
    patch_word(patched, FOLDER_MEMORY, 0x0320f809, jal(ps['mem_available_kb']), 'folder scroll uses available memory')
    for call, load, fn in GRID_COVER:
        check(word(raw_demo, load) == lw['toolsGetAlbumCover'],
              'grid cover: expected toolsGetAlbumCover import')
        patch_word(patched, call, 0x0320f809, jal(ps[fn]), 'Ogg art in Albums and Folder view')
    for call, before, guard, ending, words in PNG_GUARDS:
        check(struct.unpack_from('<%dI' % len(before), raw_demo, fileoff(raw_demo, call + 4 - 4 * len(before))) == before
              and struct.unpack_from('<%dI' % len(words), raw_demo, fileoff(raw_demo, inc(ending))) == words,
              'PNG routine at %#x: unexpected _setjmp or ending' % call)
        patch_word(patched, call, 0x0320f809, jal(ps[guard]), 'Album art: a PNG libpng refuses ends its read')
    check(all(struct.unpack_from('<%dI' % len(words), raw_demo, fileoff(raw_demo, at)) == words for at, words in PNG_GRAY_WORDS),
          'toolsGrayPngConvRgbPng: unexpected frame or ending')
    patch_word(patched, *BT_CONNECT_START, jal(ps['ringnav_bt_connect_start']),
               'Bluetooth: Resume on connect')
    check(word(raw_demo, BT_INIT[0] - 4) == lw['btctl_create_daemon_thread'],
          'Bluetooth init: expected btctl_create_daemon_thread import')
    patch_word(patched, *BT_INIT, jal(ps['headset_bt_init']), 'Bluetooth callbacks before control thread')
    patch_word(patched, *BT_PARAMS, 0, 'Bluetooth state initialized before control thread')
    check(struct.unpack_from('<III', raw_demo, fileoff(raw_demo, BT_STATUS[0] - 4)) ==
          (lw['btctl_device_status_callback'], 0x0320f809, 0x2484fb80), 'Bluetooth status: expected btctl_device_status_callback(0x4ffb80)')
    patch_word(patched, *BT_STATUS, jal(ps['headset_status_register']), 'Bluetooth: incoming link during a connect')
    patch_word(patched, *BT_AUTOLINK, jal(ps['headset_bt_autolink']), 'Bluetooth: auto-link keeps an incoming link')
    check(word(raw_demo, BT_TRACK[0] - 4) == lw['btctl_notify_track_changed'],
          'Bluetooth track: expected btctl_notify_track_changed')
    patch_word(patched, *BT_TRACK, jal(ps['btmeta_refresh']), 'Bluetooth: publish on the next UI pass')
    for site in BT_SERVICE:
        patch_word(patched, *site, jal(ps['headset_bt_service']), 'Bluetooth: Receive Audio off sends')
    check(word(raw_demo, BT_RECEIVE_OPEN[0] + 4) == 0x248460f0, 'Bluetooth: expected receiver page argument')
    patch_word(patched, *BT_RECEIVE_OPEN, jal(ps['headset_bt_receive']), 'Bluetooth: ask before interrupting local music')
    check_words(raw_demo, BT_PROMPT - 12, (0x24030005, 0x1483001b, 0, 0x27bdffe0, 0x8f82b258), 'Bluetooth prompt 5')
    patch_word(patched, BT_PROMPT, 0x27bdffe0, j(ps['headset_pair_prompt']), 'Bluetooth: publish the complete code')
    # Move the call and its delay slot over the unused load of t9. Manual replies now run
    # on the Bluetooth loop. Always skip the UI reply, resuming at stock's gp reload.
    check_words(raw_demo, BT_PAIR_CODE, (0x8f99a870, 0x04110835, 0x24840494, 0x2403000a, 0x8fbc0018,
                                        0x8e040004, 0x14430004, 0x8f99fb48), 'Bluetooth pair code and reply')
    check_words(raw_demo, BT_PAIR_RESUME - 8, (0x0320f809, 0, 0x8fbc0018), 'Bluetooth: btctl_reply and resume')
    struct.pack_into('<III', patched, fileoff(raw_demo, BT_PAIR_CODE), jal(ps['headset_pair_code']),
                     0x24840494, branch(0x10000000, BT_PAIR_CODE + 8, BT_PAIR_RESUME))
    patch_word(patched, *SCAN_REFRESH, jal(ps['ringnav_scan_refresh']), 'folder scan refreshes existing tags')
    for capacity, sites in QUOTE_SIZES.items():
        for site in sites:
            check(word(raw_demo, site - 4) == lw['strlen'] and
                  struct.unpack_from('<3I', raw_demo, fileoff(raw_demo, site + 16)) ==
                  (lw['toolsReplceQuote'], 0x0320f809, 0x00402825), 'Expected strlen before toolsReplceQuote')
            patch_word(patched, site, 0x0320f809, 0x24020000 | capacity, 'pass room for SQL quoting')
            if capacity < 512: patch_word(patched, site - 16, 0x0320f809, jal(ps[f'ringnav_name_{capacity}']), 'a name that fits its field')
    # t9 is this function's own address, from 0x418($sp), formed 0x1fc before; the deque is in GOT page 0xa50000
    check(struct.unpack_from('<III', raw_demo, fileoff(raw_demo, SCAN_SUBFOLDER[0] - 8)) == (0x8fb90418, 0x02602825, 0x0320f809) and
          word(raw_demo, SCAN_SUBFOLDER[0] + 4) == 0x8fa4041c and
          word(raw_demo, SCAN_SUBFOLDER[0] - 0x1fc) == 0x24420000 | 0x5e02e0 & 0xffff and  # toolsLoadAllFile
          word(raw_demo, SCAN_SUBFOLDER[0] + 8) == 0x8fbc0010 and word(raw_demo, SCAN_RELIST[0] + 4) == 0x02402025 and
          word(raw_demo, SCAN_RELIST[0] + 8) == 0x8fbc0010 and word(raw_demo, GP - 0x7f44) == 0xa50000,
          'toolsLoadAllFile: unexpected subfolder call or listing deque')
    patch_word(patched, *SCAN_SUBFOLDER, jal(ps['ringnav_scan_subfolder']), 'a subfolder is listed into its own deque')
    patch_word(patched, *SCAN_RELIST, 0, 'a folder is listed once by the scan')
    for site, delay in SCAN_SLEEPS:
        check(word(raw_demo, site - 4) == lw['usleep'] and word(raw_demo, site + 4) == 0x24040000 | delay,
              f'toolsLoadAllFile: expected usleep({delay})')
        patch_word(patched, site, 0x0320f809, 0, 'skip the scan delay between entries')
    check(word(raw_demo, GENRE_COPY[0] - 4) == lw['strcpy'],
          'genre copy: expected strcpy import')
    patch_word(patched, *GENRE_COPY, jal(ps['ringnav_genre_copy']),
               'long genre tags stay inside the style field')
    check(word(raw_demo, COVER_NAME_CALL - 4) == lw['strcpy'], 'cover task name: expected strcpy import')
    patch_word(patched, COVER_NAME_CALL, 0x0320f809, jal(ps['ringnav_cover_name']), "a long cover task name stays in the thread's buffer")
    patch_word(patched, *TAG_YEAR, 0x02602825, 'year tag: TagLib file to a1')  # or a1,s3,zero
    patch_word(patched, TAG_YEAR[0] + 4, 0x0320f809, jal(ps['ringnav_tag_year']), 'year tag keeps a full date')
    patch_word(patched, CUE_COLON, 0x0320f809, jal(ps['ringnav_cue_colon']), "a CUE time without a ':'")
    for address in CUE_TEXT:
        patch_word(patched, address, branch(0x04110000, address, syms['toolsIconvConvert']),
                   jal(ps['ringnav_cue_text']), 'CUE text read as UTF-8, GBK or Windows-1252')
    patch_word(patched, DIALOG_CLOSE, branch(0x04110000, DIALOG_CLOSE, syms['idle_add']),
               jal(ps['ringnav_dialog_close']), "a modal dialog's close skips one already gone")
    check(word(raw_demo, SCAN_DIRS[0] + 4) == 0x24a5e620,
          'library scan: expected the "." exclusion')
    patch_word(patched, *SCAN_DIRS, jal(ps['ringnav_scan_dir']), 'the library scan skips hidden folders')
    patch_word(patched, *ARTIST_ALBUM_MATCH, lw['strcasecmp'], "an artist's albums match its name case aside")
    for address, old, new in DROP_CACHES:
        patch_word(patched, address, old, new, 'keep the page cache')
    for address, old, new in BT_INPUT:
        patch_word(patched, address, old, new, "a headset's keys are read once, by the headset worker")
    patch_word(patched, *HOST_UART, 'AT commands on a USB serial adapter are not read')
    for address, name in STREAM_POLL_CALLS:
        patch_word(patched, address, 0x0320f809, jal(ps[name]), 'stream threads park while idle')
    # The monitor can still say connected after wlan0 has lost its address. On networkGetIPAddr
    # failure (v0=0), skip the start and the running flag. Make room for beqz by using the 1
    # dmrStartService itself returns. Only the disconnect's stop goes to netservice.c.
    start, idle, lost = 0x514d48, 0x514dfc, 0x514dec
    check_words(raw_demo, start - 20, (lw['networkGetIPAddr'], 0x0320f809, 0xafa00074, 0x3405d924, 0x8fbc0020,
                lw['dmrStartService'], branch(0x04110000, start + 4, syms['dmrStartService']), 0x02002025,
                0x24020001, 0x8fbc0020, 0xae220000), 'DLNA address and start')
    check(word(raw_demo, syms['dmrStartService'] + 36) == 0x24020001, 'DLNA start must return 1')
    struct.pack_into('<4I', patched, fileoff(raw_demo, start), branch(0x10400000, start, idle),
                     lw['dmrStartService'], 0x0320f809, 0x02002025)
    for site, stock, name in ((QPLAY_INSERT, 'dmrRenderQplayQueueInsert', 'ringnav_qplay_insert'), (QPLAY_REMOVE, 'dmrRenderQplayQueueRemoveRange', 'ringnav_qplay_remove')):
        patch_word(patched, site, branch(0x04110000, site, syms[stock]), jal(ps[name]), "QPlay: a place in the queue as it is")
    patch_word(patched, lost, branch(0x04110000, lost, syms['dmrStopService']), jal(ps['dlna_disconnect']),
               'DLNA disconnect waits for the receiver on a worker')
    for address in CARD_UMOUNTS:
        patch_word(patched, address, 0x0320f809, jal(ps['ringnav_card_umount']), "the card's unmount waits for it")
    check(word(raw_demo, TRANSFER_OPEN-4) == lw['toolsSystemd'], "transfer page: expected the server's start")
    patch_word(patched, TRANSFER_OPEN, 0x0320f809, jal(ps['ringnav_transfer_open']), "the transfer page's server isn't root")
    patch_word(patched, TRANSFER_CLOSE, 0x0320f809, jal(ps['ringnav_transfer_close']), "the transfer page's close ends its uploads")
    patch_word(patched, AIRPLAY_START, branch(0x04110000, AIRPLAY_START, syms['toolsSystemd']), jal(ps['ringnav_airplay_start']), "AirPlay's receiver isn't root")
    check(word(raw_demo, COVERINFO_CALL[0] + 4) == COVERINFO_CALL[1],
          "online id3: expected the REC_COVER load in the cover call's delay slot")
    patch_word(patched, COVERINFO_CALL[0], 0x0320f809, jal(ps[COVERINFO_CALL[2]]), "a card app's cover by URL")
    patch_word(patched, TIDAL_URL_COPY, 0x0320f809, jal(ps['ringnav_tidal_url']), 'a Tidal URL too long for the player is none')
    patch_word(patched, TIDAL_URLS, 0x0320f809, jal(ps['ringnav_tidal_urls']), 'a Tidal manifest that is no JSON has no URL')
    check_words(raw_demo, COVER_GET_CALL - 8, (0x2405000d, lw['curl_easy_setopt']), 'cover download timeout')
    patch_word(patched, COVER_GET_CALL, 0x0320f809, jal(ps['ringnav_http_options']), "a cover's download is bounded")
    for address, name in DARK_POLLS:
        patch_word(patched, address, 0x0320f809, jal(ps[name]), 'stock polls idle while dark')
    check(word(patched, LYRIC_SAVE_FMT[0]) == LYRIC_SAVE_FMT[1],
          'Unexpected Download Cover & Lyrics save')
    patch_word(patched, LYRIC_SAVE_CALL, 0x0320f809, jal(ps['ringnav_lyric_save']), 'lyrics saved beside the song')
    check(word(patched, LYRIC_DROP_FMT[0]) == LYRIC_DROP_FMT[1],
          'Unexpected Download Cover & Lyrics removal')
    patch_word(patched, LYRIC_DROP_CALL, 0x0320f809, jal(ps['ringnav_lyric_drop']), "no lyrics removes .downpic's copy")
    check(word(patched, COVER_PICK_FMT[0]) == COVER_PICK_FMT[1],
          "Unexpected Now Playing's picked cover copy")
    patch_word(patched, COVER_PICK_CALL, 0x0320f809, jal(ps['ringnav_cover_copy']), "Now Playing copies a picked cover")
    check(all(word(raw_demo, a) == w for a, w in AIRPLAY_ART_WORDS),
          "airplay: expected the cover's /tmp/dirairplay/<name> and its type-1 set (ringnav_airplay_art)")
    check(word(patched, FOLDER_RM_FMT[0]) == FOLDER_RM_FMT[1],
          'Unexpected folder delete')
    patch_word(patched, FOLDER_RM_CALL, 0x0320f809, jal(ps['ringnav_folder_rm']), "a folder's delete quotes its path")
    check(word(patched, CARD_MOUNT_REF[0]) == CARD_MOUNT_REF[1],
          "Unexpected USB storage's card mount")
    at = fileoff(patched, CARD_MOUNT_FMT)
    check(patched[at:at+20] == CARD_MOUNT_LINE[0], "Unexpected USB storage's card mount line")
    patched[at:at+20] = CARD_MOUNT_LINE[1]  # the card mounted for card apps (q2mount)
    check(patched[at+12:at+20] == b'mnt/mmc\0', "the TF card update's folder (0x78be04) overwritten")
    check(word(raw_demo, SONG_UNKNOWN_CALL-8) == lw['getFormatString'],
          "song bind: expected getFormatString import")
    patch_word(patched, SONG_UNKNOWN_CALL, 0x0320f809, jal(ps['ringnav_song_unknown']), "a song row's empty artist")
    check(word(raw_demo, TABLE_LOAD_CALL-0x14) == 0x8e9900e4,
          "table load: expected on_load_data's callback")  # lw t9, 0xe4(s4)
    patch_word(patched, TABLE_LOAD_CALL, 0x0320f809, jal(ps['ringnav_table_load']), "a bound table row's faces")
    for entry in FOLDER_NAME:
        patch_word(patched, *entry, 'folder names are literal text')
    # The GOT loads Q2 Pod writes (FOLDER_NAME's, and tools/ipod.py's two): no stock word beside one names its slot.
    # Each loads its function's slot, or the build stops.
    for load, name in ((FOLDER_NAME[1][2], 'tk_strncpy'), (CLOSE_LOAD, 'navigator_close'), (DUMMY_LOAD, 'dummy_destroy')):
        check(load == lw[name], f"{name}: the GOT load written for it names another slot")
    patch_word(patched, NP_INFO_CALL, branch(0x04110000, NP_INFO_CALL, PRIVATE_FUNCTIONS['np_info']),
               jal(ps['ringnav_np_info']), "Now Playing's info lines")
    patch_word(patched, NP_TICK, branch(0x04110000, NP_TICK, 0x540a28), jal(ps['ringnav_np_tick']),
               "Now Playing's update rests while dark")
    for site, callee, name in DISC_ROWS:
        patch_word(patched, site, branch(0x04110000, site, PRIVATE_FUNCTIONS[callee]), jal(ps[name]), "an album row's disc caption")
    for site in AB_X_CALLS:
        patch_word(patched, site, branch(0x04110000, site, PRIVATE_FUNCTIONS['ab_x']),
                   jal(ps['ringnav_ab_x']), "A-B markers on Classic's fitted bar")
    for address, old, new in LDAC_HQ:
        patch_word(patched, address, old, new, 'LDAC HQ sends 990 kbps')
    patch_word(patched, WHEEL_TS_READ[0], WHEEL_TS_READ[1], jal(ps['ringnav_ts_read']), 'wheel ticks')
    check(word(raw_demo, GP - 0x7f44) == 0xa50000 and
          all(word(raw_demo, a) == w for a, w in NET_TYPE_READS),
          'networkStart/networkStop: unexpected network type gate')
    patch_listing_suffixes(patched, lw, ps)
    patch_cue_matches(patched, lw, ps)
    for address in AUDIO_EXTENSION_CALLS:
        check(word(raw_demo, address-8) == lw['strstr'],
              'audio extension: expected strstr import')
        patch_word(patched, address, 0x0320f809, jal(ps['ringnav_audio_extension']),
                   'recognize M4B alongside existing audio extensions')
    check(word(raw_demo, 0x5d8d5c) == 0x2ab50400,  # slti s5, s5, 0x400: a folder record's path only when it fits
          "folders: stock's listing no longer gives a subfolder no path at ringnav_load_directory's limit")
    check(word(raw_demo, M3U_DIR_CALL-4) == lw['toolsGetDirectoryM3u8'],
          'playlist import: expected toolsGetDirectoryM3u8 call')
    patch_word(patched, M3U_DIR_CALL, 0x0320f809, jal(ps['addon_m3u_dir']), "card apps import only their own playlists")
    patch_m3u_import(patched, lw, ps)
    check(word(raw_demo, EXPORT_CALL - 0x24) == lw['exportPlayList'], 'playlist export: expected exportPlayList')
    patch_word(patched, EXPORT_CALL, 0x0320f809, jal(ps['ringnav_export']), 'exported playlists are on the card when it says so')
    check(word(raw_demo, M3U_NAME_CALL-4) == lw['snprintf'], 'playlist export: expected the path snprintf')
    patch_word(patched, M3U_NAME_CALL, 0x0320f809, jal(ps['ringnav_m3u_name']), "an exported playlist's file name is one FAT takes")
    check(all(raw_demo.count(b'\0' + f + b'\0') == 1 for f in ICONV_FORMATS) and
          word(raw_demo, 0x5d9c24) == word(raw_demo, 0x5d9c50) == 0x24060400 and  # addiu a2, zero, 0x400: each copy's memset
          all(word(raw_demo, a) == w for a, w in ICONV_WORDS),
          "iconv: stock no longer has these commands once each, each with its fixed output and cmd's size, or its "
          "playlist parser its path's 0x400-byte copies (ringnav_m3u_parse)")
    for entry, call, *loads in ICONV_CMD_CALLS:
        check(all(word(raw_demo, load) == lw['sprintf'] for load in loads), 'iconv: expected the command sprintf')
        patch_word(patched, call, 0x0320f809, jal(ps[entry]), "a file's iconv command single-quotes its path")
    for call, slot in COPY_CALLS:
        check(word(raw_demo, call - 4) == lw['snprintf'] and word(raw_demo, call + 4) == slot, 'copies: expected the cp snprintf')
        patch_word(patched, call, 0x0320f809, jal(ps['ringnav_cover_copy']), "a file's copy is made in C")
    check(word(raw_demo, PLAYLIST_ADD_THREAD-4) == lw['tk_thread_create'] and word(raw_demo, PLAYLIST_ADD_THREAD+4) == 0x248448c0,
          'playlist add: expected tk_thread_create(localmusic_playlist_add_selected)')  # addiu a0, a0, 0x48c0
    patch_word(patched, PLAYLIST_ADD_THREAD, 0x0320f809, jal(ps['ringnav_playlist_add']), "one song's add runs on the UI thread")
    patch_listing_strings(patched, lw, syms, ps)
    patch_deque_strings(patched, lw)
    patch_sort_digits(patched, lw, syms, ps)
    patch_pinyin(patched, lw, syms)
    patch_library_rows(patched, lw, ps)
    for distance, calls in RECORD_SORTS.items():
        for address in calls:
            check(word(raw_demo, address-distance) == lw['algo_sort_if'], 'record sort: expected the algo_sort_if import')
            patch_word(patched, address, 0x0320f809, jal(ps['ringnav_record_sort']), "sort a list's rows by moving their bytes")
    for address, name in ALBUM_ART:
        patch_word(patched, address, 0x0320f809, jal(ps[name]), 'same-named albums apart in art')
    for row in ALBUM_ART_ROW:
        patch_word(patched, *row, 'same-named albums apart in art')
    patch_cover_rows(patched, lw)
    patch_word(patched, CLASS_ICON, branch(0x04110000, CLASS_ICON, syms['class_icon']),
               jal(ps['ringnav_class_icon']), 'Artists rows without the head picture')
    for entry in GENRE_ALBUMS:
        patch_word(patched, *entry, "a genre opens its albums")
    for entry in COVER_PAUSE:
        patch_word(patched, *entry, 'album grids never pause the cover worker')
    for entry in ALBUM_ROW_BOUND:
        patch_word(patched, *entry, "Albums' list binds no row past the showlist's end")
    for entry in TIDAL_PAGE_DONE:
        patch_word(patched, *entry, 'Tidal lists load every page')
    patch_word(patched, *TIDAL_NO_URL, 'the Tidal URL thread answers without a URL too')
    for address, url in TIDAL_HTTP:
        at = fileoff(patched, address)
        size = len(url) + 6
        check(patched[at:at+size] == b'http' + url + bytes(2), f'Unexpected Tidal address at {address:#x}')
        patched[at:at+size] = b'https' + url + bytes(1)
    for entry in ARTIST_COVER_ROW:
        patch_word(patched, *entry, "an artist's albums request the covers in view")
    # Local art completion: pass the worker's copied key, then validate the row under aclist_mutex.
    patch_word(patched, 0x4f8d5c, 0x8f99b76c, 0x27a61688, 'cover completion key')
    patch_word(patched, 0x4f8d60, 0x0411ff44, jal(ps['ringnav_cover_done']),
               'discard stale cover completion')
    # The folder-cover path branched past the key (b 0x4f8d60); it enters at the key as the others do.
    patch_word(patched, 0x4f9d9c, 0x1000fbf0, 0x1000fbef, 'folder cover completion key')
    # Pin added private entry points as well as every replaced instruction, and the stock bitmap,
    # canvas and slide_menu entries Coverflow's depth renderer calls (docs/internals.md#coverflow-depth).
    for name, original in AUDIT['private_prologues'].items():
        off = fileoff(raw_demo, syms[name])
        check(raw_demo[off:off+12].hex() == original, f'{name}: unexpected stock entry')
    for address, original in AUDIT['event_abi_words'].items():
        off = fileoff(raw_demo, int(address, 16))
        check(raw_demo[off:off+4].hex() == original, f'{address}: unexpected event ABI instruction')
    code_changes = patch_code(patched, ps)
    return patched, code_changes

def build(zip_path, out, logo, dev=False, repo=REPO, stock_flac=False):  # pragma: no mutate block
    check(dev or version_ok(VERSION, BETA), f'VERSION must be three single digits (x.y.z) and BETA 0-9: {VERSION}, {BETA}')
    version = TAG
    check(re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9._-]+', repo), f'{repo}: not a GitHub owner/name')  # a C string
    out.mkdir(parents=True, exist_ok=True)
    check(not (out/'update.tar').exists(), 'Output already exists; use a fresh --out directory')
    if dev:
        dev = dev_build()
        version = dev_tag(dev)
    source = source_sha256()
    sq = out/'stock.squashfs'
    meta, blobs = read_stock(zip_path, sq)
    # Extract once. Editing an inode must not copy the entire filesystem with it, and the
    # original bytes must remain available for the manifest until all replacements are made.
    pseudo = out/'root.pseudo'
    run('unsquashfs', '-processors', '1', '-pf', pseudo, sq)
    with pseudo.open('r+b') as f:
        contents = mmap(f.fileno(), 0)
    p, files = pseudo_files(contents)
    data_start = len(p)
    def cat(path):
        if path in files: return contents[files[path]]
        return subprocess.check_output(['unsquashfs', '-processors', '1', '-cat', str(sq), path])  # links
    def once(data, old, new, message): check(data.count(old) == 1, message); return data.replace(old, new)
    raw_demo = cat('release/bin/demo')
    check(raw_demo.count(b'\0/tmp/.tmp_picture\0') == 1, "covers: stock's embedded picture is no longer /tmp/.tmp_picture, which embedded_big names")
    check(word(raw_demo, 0x5c3cdc) == word(raw_demo, 0x5beb90) == 0x24060600,  # addiu a2, zero, 0x600: the memset of each
          "playback: stock's player no longer copies a song's path into 0x600 bytes, which player_no_room's bound rests on")
    (out/'libc-2.28.so').write_bytes(cat('lib/libc-2.28.so'))
    btctl = cat('usr/lib/libbtctl.so')
    check(sha(btctl) == 'e2f44ff0ef579b4f7096da251daf0a92bdca91b9d37d3adf9d976a261151d81f',
          'Unexpected Bluetooth control library for the pairing reply loop')
    (out/'libbtctl.so').write_bytes(btctl)
    # Every allowlisted context must be a window name. The runtime name is the root "name"
    # property of the UI asset, not the asset path, so check the stock rootfs assets directly:
    # a prefix-trimmed typo cannot silently disable a screen this way.
    from ipod import (AUDIT, SETTINGS_ICONS, UI_ASSETS, patch_asset,
                      QUIET_ICONS, quiet_icon, imagemagick, patch_style, settings_icon,
                      STATUS_ICONS, status_icon, row_icon, pane_icon, ART_PLACEHOLDERS, sized_art, PLAYING_STOCK, PLAYING_BAR,
                      PLAYING_PAGE, playing_stock,
                      set_assets, STOCK_ROWS, time_widths, NP_CENT_TIME_WS, NP_TIMES_PX)
    contexts = re.findall(r'"([^"]+)"', (ROOT/'patch/contexts.inc').read_text())
    check(contexts, 'No navigation contexts audited')
    windows, chinese = set(), set()  # chinese: the UI assets english_ui rewrites
    listing = run('unsquashfs', '-processors', '1', '-l', sq).splitlines()
    for line in listing:
        found = re.search(r'/raw/ui/(.+)\.bin$', line)
        if not found: continue
        rel = found.group(1)
        data = cat('release/assets/default/raw/ui/'+rel+'.bin')
        if CJK.search(data.decode('utf-8', 'replace')) and 'release/assets/default/raw/ui/'+rel+'.bin' not in STOCK_EQ + STOCK_PAGES:
            chinese.add(rel + '.bin')  # the stock EQ pages go, and the pages not offered
        i = data.find(b'name\x00')
        name = data[i+5:data.find(b'\x00', i+5)].decode('utf-8', 'replace') if i >= 0 else ''
        windows.add(name or rel.split('/')[-1])
        # iPod pre-sizes the settings icons, so no UI asset may name one (only native settings code does).
        for icon in SETTINGS_ICONS:
            check(icon.removesuffix('.png').encode() + b'\0' not in data, f'{rel}: names settings icon {icon}')
    check(windows, 'No UI assets in the stock rootfs')
    for name in contexts:
        check(name in windows | PAYLOAD_WINDOWS, f'Context {name} is not a window name in the stock rootfs')
    demo = out/'stock-demo'; demo.write_bytes(raw_demo)
    symbol_table = run('readelf', '-Ws', demo)
    syms = symbols(demo, symbol_table)
    for name, address in APP_URL_CALLS.items():
        check(syms.get(name) == address, f'{name}: not at {address:#x} in the stock demo')
    syms.update(PRIVATE_FUNCTIONS)
    lw = {n: 0x8f990000 | o & 0xffff for n, o in got(demo, syms).items()}  # lw $t9, a slot's offset($gp)
    bold, bold_ranges = bold_font()
    classic_light, classic_light_ranges = classic_light_font()
    strings = set()  # stock's string tables' characters: the cut keeps every one (CJK_KEEP)
    for line in listing:
        found = re.search(r'/raw/strings/(.+\.bin)$', line)
        if found: strings |= string_chars(cat('release/assets/default/raw/strings/' + found.group(1)))
    cjk_default, cjk_pack, cjk_macro = cjk_fonts(font_letters(font_quotes(cat(FONT))), strings)
    check(time_widths(io.BytesIO(cjk_default), NP_TIMES_PX) == NP_CENT_TIME_WS, "NP_CENT_TIME_W1, _W2, _W != the times' measures")
    (out/'cjk.ttf').write_bytes(cjk_pack)
    del cjk_pack
    gc.collect()  # release fontTools' cycles before the compiles and the root.pseudo move
    for name in GLOBALS:
        check(re.search(rf'\b1\s+OBJECT\s+GLOBAL\s+DEFAULT\s+\d+\s+{name}$',
                        symbol_table, re.M), f'{name}: byte global size mismatch')
    for name, size in CONTEXT_DATA.items():
        check(re.search(rf'\b{size}\s+OBJECT\s+GLOBAL\s+DEFAULT\s+\d+\s+{name}$',
                        symbol_table, re.M), f'{name}: context data size mismatch')
    from theme import builtins, emit, geometry_sets
    themes = builtins()
    (out/'stock.h').write_text(stock_header({name: f'0x{syms[name]:x}u' for name in CONTEXT_DATA},
                                            [bold_ranges, classic_light_ranges, GLYPH_FALLBACK_MACRO, cjk_macro], themes, dev, repo))
    set_pages, redirects = {}, {}
    ui = 'release/assets/default/raw/ui/'
    for i, g in enumerate(geometry_sets(themes)[1:], 1):
        for path, data in set_assets(cat, g).items():
            folder, _, base = path.rpartition('/')
            like = f'{folder}/{base.removeprefix(g.name + "_")}'
            rel = like.removeprefix('release/assets/default/raw/ui/')
            set_pages[path] = (like, english_ui(rel, data) if rel in chinese else data)
            redirects[rel.removesuffix('.bin')] = redirects.get(rel.removesuffix('.bin'), 0) | 1 << i
    check('kb_default_t9' not in redirects, "A set's own keyboard: the load hook opens kb_kana over it for Japanese")
    emit(themes, out, redirects)
    ps = compile_payload(out)
    payload = (out/'patch.bin').read_bytes()
    check_layout(payload, ps)
    check_kana(raw_demo, lw, syms)
    patched, code_changes = patch_demo(raw_demo, ps, syms, lw)
    del raw_demo, symbol_table
    from peq import patch_player
    audio = patch_player(cat('usr/bin/hciplayer'), out/'peq', not stock_flac)
    bluealsa = zero_pdr(patch_bluealsa(cat(BLUEALSA)), BLUEALSA)
    (out/'bluealsa').write_bytes(bluealsa)
    (out/'watchdog').write_bytes(once(cat(WATCHDOG), *WATCHDOG_SLEEP, 'Unexpected watchdog script'))
    # Single shared version literal: the updater refuses an equal firmware_v20.info version (update_firmware
    # 0x5065f4, check_otginfo 0x506b1c), so it carries the build tag and stock V1.39 can be flashed back.
    # About's FW. Version row reads it too (0x4c1220); ringnav_about shows STOCK_VERSION there instead.
    patched = once(patched, b'V1.39\0', version.encode()+b'\0', 'Version literal is not unique')
    patched = once(patched, *RTC_WRITE, 'Unexpected RTC write command')
    patched = once(patched, *RTC_READ, 'Unexpected RTC read command')
    patched = once(patched, *WIFI_LPS, 'Unexpected Wi-Fi power save command')
    # toolsCheckItemExist and toolsCheckPlayListExist share 0x5caaec: the callback sets a
    # flag for an 18-column row. Keep select * and fit limit 1 by comparing the fields as a
    # tuple. toolsGetDbTableNumber's callback (0x5cc648) takes just the value: count(*) lets
    # SQLite count pages of entries without stepping through the rows.
    for old, new in (
        (b"select * from %s where filename='%s' and fileurl='%s' and time=%d and time_end=%d",
         b"select * from %s where (filename,fileurl,time,time_end)=('%s','%s',%d,%d) limit 1"),
        (b"select * from %s where filename='%s' and fileurl='%s' and time=%d and time_end=%d and cd_num=%d",
         b"select * from %s where (filename,fileurl,time,time_end,cd_num)=('%s','%s',%d,%d,%d) limit 1"),
        (b'select count(1) from %s', b'select count(*) from %s'),
    ):
        check(len(new) <= len(old), 'Library query grew')
        patched = once(patched, old+b'\0', new.ljust(len(old)+1, b'\0'), 'Unexpected library query')
    check(re.search(r'\.pdr +PROGBITS +0+ +0*%x +0*%x ' % PDR, run('readelf', '-SW', demo)) and
          all(p[1]+p[4] <= PDR[0] for _,p in segments(patched) if p[0] == 1), '.pdr: not the audited section')
    patched[PDR[0]:PDR[0]+PDR[1]] = bytes(PDR[1])
    append_payload(patched, payload, BASE, 'demo', (SCRATCH, (out/'patch.data').read_bytes(), ps['__scratch_end']-SCRATCH))
    (out/'demo').write_bytes(patched)
    original_inodes = pseudo_inodes(io.BytesIO(p))
    # mksquashfs takes "/" from the source dir, not the pseudo file; carry stock values over.
    root = need(re.search(rb'^/ D (\d+) (\d+) (\d+) (\d+)$',p,re.M), 'Missing root pseudo inode')
    t,mode,uid,gid = (x.decode() for x in root.groups())
    rootargs = ['-root-time',t,'-root-mode',mode,'-root-uid',uid,'-root-gid',gid]
    # Paths are passed through a shell by mksquashfs F entries; quote them explicitly.
    def inode(p, path): return re.search(rb'^'+re.escape(path)+rb' R (\d+) (\d+) (\d+) (\d+) .+$',p,re.M)
    def swap_inode(p, path, src):
        line = need(inode(p, path), f'Missing {path.decode()} pseudo inode')
        return p[:line.start()]+path+b' F '+b' '.join(line.groups())+b' cat '+shlex.quote(str(src)).encode()+p[line.end():]
    s90play = cat(S90PLAY)
    check(s90play.count(BOOT_HOOK[0]) == 1 and s90play.count(REMOTE_HOOK[0]) == 1, 'Unexpected S90play')
    s90play = s90play.replace(*BOOT_HOOK)
    check(s90play.count(LOG_HOOK[0]) == 1, 'Unexpected demo loop')
    check(s90play.count(WHEEL_LOG_HOOK[0]) == 1, 'Unexpected card path')
    (out/'S90play').write_bytes(s90play.replace(*REMOTE_HOOK).replace(*LOG_HOOK).replace(*WHEEL_LOG_HOOK) if dev else s90play)
    (out/'config.ini').write_bytes(default_config(cat(DEFAULT_CONFIG)))
    (out/'S11logo').write_bytes(once(cat(S11LOGO), *LOGO_HOOK, 'Unexpected S11logo_display_shell'))
    (out/'bluealsa2').write_bytes(once(cat(BLUEALSA2), *BT_KEEPALIVE, 'Unexpected bluealsa2'))
    (out/'bluetoothd').write_bytes(zero_pdr(once(patch_avrcp(out, cat(BLUETOOTHD)), BT_GRACE[0], BT_GRACE[1], 'Unexpected bluetoothd'), BLUETOOTHD))
    for path, hook in ((SD_MOUNT, SD_MOUNT_HOOK), (WIFI_CONNECT, WPA_HOOK), (THTTPD_CONF, THTTPD_HOOK), (DAC_LOADER, DAC_HOOK),
                       (PASSWD, PASSWD_HOOK), (GROUP, GROUP_HOOK)):
        (out/path.rsplit('/', 1)[-1]).write_bytes(once(cat(path), *hook, f'Unexpected {path}'))
    logo_data = logo.read_bytes()
    check(jpeg_size(logo_data) == (320, 375), 'Logo must be 320x375 like the stock splash')
    # Package exactly the validated bytes, even if the input is edited during compression.
    logo = out/'logo.jpg'
    logo.write_bytes(logo_data)
    # Light Mode's splash: the default logo inverted. A custom --logo has no twin, so it shows either way.
    light = logo_data == (ROOT/'assets/boot-logo.jpg').read_bytes() and (ROOT/'assets/boot-logo-light.jpg').read_bytes()
    check(not light or jpeg_size(light) == (320, 375), 'Light logo must be 320x375 like the stock splash')
    for path, src in ((b'release/bin/demo', out/'demo'), (b'usr/bin/hciplayer', out/'peq/hciplayer'),
                      (BLUEALSA.encode(), out/'bluealsa'), (WATCHDOG.encode(), out/'watchdog'),
                      (S90PLAY.encode(), out/'S90play'), (S11LOGO.encode(), out/'S11logo'),
                      (BLUEALSA2.encode(), out/'bluealsa2'), (BLUETOOTHD.encode(), out/'bluetoothd'), (DEFAULT_CONFIG.encode(), out/'config.ini'),
                      (SD_MOUNT.encode(), out/'add_removesd.sh'), (WIFI_CONNECT.encode(), out/'wifi_connect.sh'),
                      (DAC_LOADER.encode(), out/'codec_cs43131.sh'), (THTTPD_CONF.encode(), out/'thttpd.conf'),
                      (PASSWD.encode(), out/'passwd'), (GROUP.encode(), out/'group'),
                      (LOGO.encode(), logo)):
        p = swap_inode(p, path, src)
    # New inodes, each with its stock image's metadata: Home's Coverflow and Shortcut card icons (menu_music's,
    # in their own colours like stock's cards), the Local Music rows' icons, drawn in assets/icons/ (stock's
    # 52px style) or else a copy of the stock image named (not the copies iPod pre-sizes for Settings), and q2video.
    xx = 'release/assets/default/raw/images/xx/'
    icons = {n: ('menu_musicdown.png' if n.endswith('down.png') else 'menu_music.png',
                 (ROOT/'assets/icons'/n).read_bytes()) for n in ICONS}
    drawn = ('podcasts', 'audiobooks')
    icons.update({f'local_{n}.png': (like, (ROOT/'assets/icons'/f'local_{n}.png').read_bytes() if n in drawn
                                     else cat(xx+like)) for n, like in dict(
        shuffle='playset_playmode.png', scrobble='wifiset_wifi.png', podcasts='netservice_dlna.png',
        audiobooks='playset_foldercover.png',
        longsongs='system_time.png', era='local_genre.png',
        store='system_update.png').items()})
    icons['local_games.png'] = ('system_language.png', (ROOT/'assets/icons/local_games.png').read_bytes())
    icons['local_apps.png'] = ('system_language.png', (ROOT/'assets/icons/stream_app.png').read_bytes())  # 52 px, Library's Apps
    icons['store-NOTICE.txt'] = ('list_tidal.png', (ROOT/'assets/icons/store-NOTICE.txt').read_bytes())
    # Minimal's selected Wi-Fi and Bluetooth rows draw this grey copy over stock's white delete mark
    icons['list_delete.png'] = ('navbar_delete.png', cat(xx+'navbar_delete.png'))
    for n in ('app', 'config'):  # Streaming's card app and Configuration rows
        icons[f'stream_{n}.png'] = ('list_tidal.png', (ROOT/'assets/icons'/f'stream_{n}.png').read_bytes())
    icons['stream_airplay.png'] = ('list_tidal.png', cat(xx+'netservice_airplay.png'))  # iPod resizes stock's
    icons['stream_tidal.png'] = ('list_tidal.png', cat(xx+'list_tidal.png'))
    # a station's art on Now Playing (station.c station_art), at a row icon's size, never scaled up
    icons['stream_radio.png'] = ('list_tidal.png', row_icon((ROOT/'assets/icons/stream_radio.png').read_bytes(), sharp=True))
    art = (ROOT/'assets/icons/default_album_home.png').read_bytes()
    # Streaming's rows draw them at SET_ICON; Home's placeholder at the art panel's 290px
    pane = max(t['pane_svc_px'] for t in themes)  # Home's pane on Streaming's list, 1:1 (coverflow_home.c pane_service)
    for n in ('app', 'airplay', 'config', 'tidal'):
        like, data = icons[f'stream_{n}.png']
        icons[f'classic_light_stream_{n}.png'] = (like, pane_icon(data, pane))
        icons[f'stream_{n}.png'] = (like, row_icon(data, sharp=True))
    icons['default_album_home.png'] = ('default_album_big.png', art)
    icons['default_album_flow.png'] = ('default_album_big.png', sized_art(art, 160))
    stock_playing = cat(ui+PLAYING_PAGE)
    pages = {ui+PLAYING_STOCK: (ui+PLAYING_PAGE, english_ui(PLAYING_PAGE, playing_stock(stock_playing))),
             ui+PLAYING_BAR: (ui+PLAYING_PAGE, english_ui(PLAYING_PAGE, playing_stock(stock_playing, status_bar=True))), **set_pages}
    keyboard = cat(ui+'kb_default_t9.bin')
    for name in KEYBOARDS:
        pages[ui+name] = (ui+'kb_default_t9.bin', english_ui(name, keyboard))
    added = []
    changed_assets = {}
    from art import images as theme_images
    drawn = {}
    for t in themes:  # a theme on another's art draws its names, as that one does
        for n, d in theme_images(t).items():
            check(drawn.setdefault(xx+n+'.png', (xx+'list_tidal.png', d))[1] == d, f'{t["id"]}: {n} is another theme\'s, drawn otherwise')
    dac = patch_dac_filter(cat(DAC_CODEC))
    for path, (like, data) in {**{xx+n: (xx+l, d) for n, (l, d) in icons.items()}, **pages, **drawn,
                               DAC_NO_BOOST: (DAC_CODEC, dac_no_boost(dac)),  # copy the stock inode before swapping it
                               DAC_CODEC: (DAC_CODEC, dac),
                               'etc/init.d/S12usbcharge': ('etc/init.d/S20urandom', (ROOT/'patch/usb_charge.sh').read_bytes()),
                               HELPER: (HELPER_LIKE, compile_helper(out, cat, 'video', 'q2video', HELPER_LIBS)),
                               MPRIS: (HELPER_LIKE, compile_helper(out, cat, 'mpris', 'q2mpris', MPRIS_LIBS)),
                               SCROBBLE_CA: ('etc/hosts', (ROOT/'assets/scrobble-ca.pem').read_bytes()),
                               'etc/q2-pod-license.txt': ('etc/hosts', (ROOT/'LICENSE').read_bytes()),
                               **{'etc/' + n: ('etc/hosts', (ROOT/'assets/surround'/n).read_bytes()) for n in
                                  ('dse-notice.txt', 'spatial-48000.wav', 'spatial-room-48000.wav', 'spatial-notice.txt',
                                   'studio-48000.wav', 'studio-room-48000.wav', 'studio-notice.txt')},
                               Q2MOUNT: ('etc/init.d/S20urandom', Q2MOUNT_SH),  # an executable script's (wifi_connect.sh's is swapped)
                               Q2WLAN: ('etc/init.d/S20urandom', Q2WLAN_SH),
                               BOOT: (HELPER_LIKE, compile_helper(out, cat, 'boot', 'q2boot', HELPER_LIBS[:1])),
                               STARTUP: (HELPER_LIKE, compile_helper(out, cat, 'startup_play', 'q2startup', HELPER_LIBS[:1])),
                               **({LOGO_LIGHT: (xx+'list_tidal.png', light)} if light else {}),  # the swapped logo.jpg has no stock inode left
                               BOLD_TTF: (FONT, bold),
                               CLASSIC_LIGHT_TTF: (FONT, classic_light),
                               **{'release/assets/default/raw/fonts/' + n: ('etc/hosts', (ROOT/'assets/fonts'/n).read_bytes()) for n in FONT_NOTICES},
                               **({REMOTE: (HELPER_LIKE, compile_helper(out, cat, 'remote', 'q2remote', HELPER_LIBS[:1]))} if dev else {})}.items():
        stock = need(inode(p, like.encode()), f'Missing stock inode for {path}')
        name = path.rsplit('/', 1)[-1]
        if path not in (HELPER, BOOT, STARTUP, REMOTE, MPRIS): (out/name).write_bytes(data)  # package the hashed bytes, as the logo
        if inode(p, path.encode()):  # stock has a file of that name (V1.39's own menu_coverflow*.png): ours takes its inode
            changed_assets[path] = dict(original_sha256=sha(cat(path)), sha256=sha(data))
            p = swap_inode(p, path.encode(), out/name)
            continue
        path = path.encode()
        entry = path+b' F '+b' '.join(stock.groups())+b' cat '+shlex.quote(str(out/name)).encode()+b'\n'
        at = p.index(b'# START OF DATA')  # definitions precede the embedded data
        p = p[:at]+entry+p[at:]
        added.append([path, b'R', *stock.groups()])
    removed = []
    for path in STOCK_EQ + STOCK_PAGES + OBSOLETE:
        line = need(re.search(rb'^'+re.escape(path.encode())+rb' R .+\n', p, re.M), f'Missing stock inode {path}')
        removed.append(line.group().split()[:6])
        p = p[:line.start()]+p[line.end():]
    # Stock's one setuid root file. All that starts busybox runs as root but a card app without root (app_user.c), whose
    # shell and applets are then no more than the app is.
    line = need(inode(p, BUSYBOX), 'Missing busybox pseudo inode')
    check(line[2] == b'4755', 'Unexpected busybox mode')
    stock_row = line.group().split()[:6]
    removed.append(stock_row)
    added.append([*stock_row[:3], b'755', *stock_row[4:]])
    p = p[:line.start(2)]+b'755'+p[line.end(2):]
    for path, fix, name in ((TAG_C, lambda d: zero_pdr(patch_m4b_cover(d), TAG_C), 'libtag_c.so.2.0.1'), (TAGLIB, patch_id3_frames, 'libtag.so.2.0.1'), (FONT, lambda d: cjk_default, 'default.ttf'),
                            (BLUEALSA_APLAY, patch_bt_receive, 'bluealsa-aplay'),
                            *((p, lambda d, p=p: patch_synclink(d, p), p.rsplit('/', 1)[-1]) for p in SYNCLINK_LIBRARIES),
                            (AIC, patch_aic_clocks, 'soc_aic.ko'),
                            (MSC, patch_msc_remove, 'soc_msc.ko'),
                            (CSTL, lambda d: zero_pdr(patch_deque(d), CSTL), 'libcstl.so.2.2.0'),
                            (PTHRES, patch_pthres, 'pthres.so'),
                            (DLNA, patch_dlna, 'libdmr.so'),
                            (SHAIRPORT, lambda d: zero_pdr(patch_airplay_items(d), SHAIRPORT), 'shairport'),
                            *((p, lambda d, p=p: patch_web(p, d), p.rsplit('/', 1)[-1]) for p in WEB)):
        original = cat(path)
        data = fix(original)
        (out/name).write_bytes(data)
        p = swap_inode(p, path.encode(), out/name)
        changed_assets[path] = dict(original_sha256=sha(original), sha256=sha(data))
    # Wi-Fi transfer file manager (docs/internals.md#wi-fi-transfer): the stock CGIs are CGIC programs
    # that build shell commands from the request (mkdir "%s", rm -rf "%s", mv "%s" "%s") and pass the
    # path/filename straight to system(), so a name with $(...) or a backtick runs as root, and they
    # read paths outside the card. q2cgi replaces all five, doing each operation with argv (never a
    # shell command built from input) and validating every path stays under /mnt/mmc. One script over
    # every cgi-bin/*.cgi inode, so both /name and /cgi-bin/name.cgi resolve to it with no bypass.
    q2cgi = (ROOT/'assets/web/q2cgi').read_bytes()
    (out/'q2cgi').write_bytes(q2cgi)
    for n in ('create', 'delete', 'list', 'download', 'upload'):
        path = 'usr/share/web/cgi-bin/%s.cgi' % n
        changed_assets[path] = dict(original_sha256=sha(cat(path)), sha256=sha(q2cgi))
        p = swap_inode(p, path.encode(), out/'q2cgi')
    patched_ui = list(UI_ASSETS) + list(STOCK_ROWS)  # stock's pages too: a list reaching the screen's foot
    check(chinese, 'No Chinese UI text found')
    assets = ['ui/'+rel for rel in patched_ui + sorted(chinese - set(patched_ui))] + ['strings/en_US.bin']
    assets += ['styles/'+rel for rel in AUDIT['styles']]
    # images changed in place, so each keeps its inode metadata: settings icons pre-sized to the rows'
    # SET_ICON and the art placeholders
    assets += ['images/'+name for name in SETTINGS_ICONS | QUIET_ICONS | STATUS_ICONS | ART_PLACEHOLDERS]
    for rel in assets:
        kind, name = rel.split('/', 1)
        path = 'release/assets/default/raw/' + ('images/xx/'+name if kind == 'images' else rel)
        original = cat(path)
        data = (relabel(original) if kind == 'strings' else
                patch_style(original, AUDIT['styles'][name]) if kind == 'styles' else
                (sized_art(art, ART_PLACEHOLDERS[name]) if name in ART_PLACEHOLDERS else
                 status_icon(name, original) if name in STATUS_ICONS else quiet_icon(name, original) if name in QUIET_ICONS else settings_icon(name, original)) if kind == 'images' else
                patch_asset(name, original) if name in patched_ui else original)
        if kind == 'ui' and name in chinese:
            data = english_ui(name, data)
        target = out/rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        p = swap_inode(p, path.encode(), target)
        changed_assets[path] = dict(original_sha256=sha(original), sha256=sha(data))
    # Shanling's outdated OpenSSL, curl, zlib and the rest, rebuilt from upstream (docs/third-party.md)
    from thirdparty import install as install_thirdparty
    p, thirdparty = install_thirdparty(p, out, cat, swap_inode, sq)
    with contents:
        rewrite_pseudo(contents, data_start, p, files)
    (out/'empty').mkdir(exist_ok=True)
    newsq = out/'rootfs.squashfs'
    with sq.open('rb') as f:
        epoch = struct.unpack_from('<I', f.read(12), 8)[0]
    # -exit-on-error: else a file whose cat fails is packed empty, and the build goes on
    run('mksquashfs',out/'empty',newsq,'-pf',pseudo,'-noappend','-exit-on-error','-comp','lzo',
        '-b','131072','-Xcompression-level','9','-tailends','-mkfs-time',epoch,*rootargs,'-processors','1','-no-progress')
    # All inodes, including demo and the logo, keep name/type/mtime/mode/uid/gid (sizes/offsets shift).
    with subprocess.Popen(['unsquashfs', '-processors', '1', '-pf', '-', str(newsq)], stdout=subprocess.PIPE) as proc:
        stream = need(proc.stdout, 'No output from unsquashfs')
        repacked = pseudo_inodes(stream)
        while stream.read(1 << 20): pass  # let unsquashfs verify the data without retaining it
        check(proc.wait() == 0, 'Could not read repacked rootfs')
    check(repacked == sorted([i for i in original_inodes if i not in removed]+added),
          'Repacked rootfs metadata differs from stock')
    blobs['recovery-update/rootfs.squashfs'] = newsq.read_bytes()
    # Stock image proves this size fits; do not enlarge beyond its padded size, and keep the floor free under it.
    check_rootfs_size(len(blobs['recovery-update/rootfs.squashfs']), sq.stat().st_size)
    # Each budget's room, printed with the summary, so a change that eats into one shows before a check refuses it.
    room = dict(payload_room=SCRATCH - BASE - len(payload), state_room=SCRATCH + SCRATCH_MAX - ps['__scratch_end'],
                rootfs_room=sq.stat().st_size - len(blobs['recovery-update/rootfs.squashfs']) - ROOTFS_FREE_MIN)
    blobs['firmware_v20.info'] = (f'Shanling Q2\n{version}\n'+''.join(
        hashlib.md5(blobs[n]).hexdigest()+'  '+n+'\n' for n in [
            'recovery-update/xImage','recovery-update/rootfs.squashfs'])).encode()
    update_sha256 = write_update(out, meta, blobs)
    manifest = dict(input_zip_sha256=(ZIP_SHA if zip_path.suffix.lower() == '.zip' else TAR_SHA), stock_demo_sha256=DEMO_SHA, source_sha256=source,
        q2mpris_sha256=sha((out/'q2mpris').read_bytes()),
        demo_sha256=sha(patched), patch_sha256=sha(payload), update_sha256=update_sha256,
        rootfs_sha256=sha(blobs['recovery-update/rootfs.squashfs']), kernel_sha256=sha(blobs['recovery-update/xImage']),
        patch_bytes=len(payload), **room, ring_step_pixels=RING_STEP,
        audio_extension_calls=[dict(address=hex(a), original='0x0320f809', replacement=hex(jal(ps['ringnav_audio_extension']))) for a in AUDIO_EXTENSION_CALLS],
        version=version, dev=dev, lastfm_app=(out/'lastfm_app.h').exists(), update_repo=repo, peq=audio, bluealsa_sha256=sha(bluealsa), q2video_sha256=sha((out/'q2video').read_bytes()), q2boot_sha256=sha((out/'q2boot').read_bytes()), q2startup_sha256=sha((out/'q2startup').read_bytes()), **({'q2remote_sha256': sha((out/'q2remote').read_bytes())} if dev else {}), compact_code=code_changes, changed_assets=changed_assets, thirdparty=thirdparty, logo_sha256=sha(logo_data),
        patch_symbols={n:hex(v) for n,v in ps.items() if n.startswith('stock_')},
        tools={t:run(t,'--version').splitlines()[0] for t in ['clang','ld.lld','llvm-objcopy']} |
              {'imagemagick': imagemagick('-version', data=b'').decode().splitlines()[0]})
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps({k:manifest[k] for k in ['update_sha256','patch_bytes','version']} | room,indent=2))

if __name__ == '__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('zip',type=pathlib.Path)
    ap.add_argument('--out',type=pathlib.Path,default=ROOT/'build')
    ap.add_argument('--logo',type=pathlib.Path,default=ROOT/'assets/boot-logo.jpg',
                    help='320x375 JPEG boot splash (default: assets/boot-logo.jpg)')
    ap.add_argument('--dev', action='store_true',
                    help='development build: tag from the next build number (V001i, V002i...); never a release input')
    ap.add_argument('--stock-flac', action='store_true', help="stock FLAC decoder paths, not the fast paths")
    ap.add_argument('--update-repo', default=REPO, metavar='OWNER/NAME',
                    help="GitHub repo whose latest release Network Update fetches (default: %(default)s), for a fork's test builds")
    a=ap.parse_args()
    try:
        build(a.zip,a.out.resolve(),a.logo,a.dev,a.update_repo,a.stock_flac)
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.CalledProcessError) as exc:
        ap.error(str(exc))
