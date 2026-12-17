"""Restore another player's display settings without taking its wired or Bluetooth levels."""
from configparser import ConfigParser

from test_e2e_system import now_playing, output
from test_navigation import A_MAC, B_MAC, bt_device
from test_setup import BACKUP, CONFIG, reset, saved  # noqa: F401 (fixtures)


def boot_imported(q):
    """Load the file the firmware wrote into the flash model and set the boot volume globals from it, as stock does on
    boot."""
    ini = ConfigParser(interpolation=None)
    ini.read_string(q.flash.files[CONFIG].decode())
    q.flash.ini = {(section.encode(), key.upper().encode()): value.encode()
                   for section in ini.sections() for key, value in ini.items(section)}
    q.power_on()
    q.var('g_maxvolume').value = ini.getint('PLAYSET', 'MAXVOLUME')
    q.var('g_volume').value = ini.getint('PLAYSET', 'VOLUME')


def test_retrying_a_settings_import_restores_the_layout_but_keeps_this_players_levels(saved):
    q, said = saved
    files = q.flash.files
    # Export a backup from a player that listens at other levels.
    files[CONFIG] = (b'[PLAYSET]\nVOLUME=65\nMAXVOLUME=95\nBT_VOLUME=60\n[SYSSET]\nTIME24H=1\n'
                     b'[Q2POD]\nBTV001122334455=80\nBTVAABBCCDDEEFF=10\n[IPOD]\nNPCENTRED=1\n')
    q.tap('Export Settings')
    assert said == ['Settings saved to SD card'] * 2
    backup = files[BACKUP]

    # The receiving player has its own volume limit and two paired devices. Refuse the first save.
    local = (b'[PLAYSET]\nVOLUME=18\nMAXVOLUME=42\nBT_VOLUME=13\n[SYSSET]\nTIME24H=0\n'
             b'[Q2POD]\nSETUP=0\nBTV001122334455=21\nBTVAABBCCDDEEFF=73\n[IPOD]\nNPCENTRED=0\n')
    files[CONFIG] = local
    q.disk.fail_rename = True
    q.tap('Import Settings')
    assert said[-1] == 'Could not import settings' and not q.fw.calls('stock_reboot_trampoline')
    assert files[CONFIG] == local and files[BACKUP] == backup

    q.disk.fail_rename = False
    q.tap('Import Settings')
    assert len(q.fw.calls('stock_reboot_trampoline')) == 1 and files[BACKUP] == backup
    try:
        boot_imported(q)
        assert now_playing(q) == b'playing_page_stock'  # the imported centred layout
        # from the imported file: the backup's VOLUME and MAXVOLUME were not taken
        assert q.var('g_volume').value == 18 and q.var('g_maxvolume').value == 42
        assert q.flash.get('Q2POD', 'BTVAABBCCDDEEFF') == '73'  # the import left this device's stored level as it was
        # A remembered level, a remembered level above the local limit, then an unknown device.
        for mac, expected in [(A_MAC, 21), (B_MAC, 42), ('11:22:33:44:55:66', 13)]:
            bt_device(q.fw, mac)
            output(q, 1)
            assert q.var('g_volume').value == expected
            output(q, 0)
            assert q.var('g_volume').value == 18
        assert [args[0] for _, args in q.fw.calls('device_set_volume')] == [21, 18, 42, 18, 13, 18]
    finally:
        q.close()
