#!/usr/bin/env python3
"""Check the fixed Simplified Chinese build's font coverage and packaged UI labels."""
import argparse
import io
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from fontTools.ttLib import TTFont
from ipod import HOME_PAGE, decode


def check(directory):
    def asset(rel):
        return subprocess.check_output([
            'unsquashfs', '-cat', str(directory / 'rootfs.squashfs'),
            'release/assets/default/raw/' + rel,
        ])

    with TTFont(io.BytesIO(asset('fonts/default.ttf'))) as font:
        cmap = font.getBestCmap()
    # Include literals and comments conservatively: all Han/fullwidth characters in the
    # payload and UI builder must exist in the actual packaged font, not a host fallback.
    chars = set()
    for path in [*sorted((ROOT / 'patch').glob('*.c')), ROOT / 'tools/ipod.py']:
        chars.update(re.findall(r'[\u3400-\u9fff\uff00-\uffef]', path.read_text()))
    missing = sorted(c for c in chars if ord(c) not in cmap)
    assert not missing, f'Missing font glyphs: {"".join(missing)}'
    # onlinematch.c's fill-row spinner (lf_spinner) turns through four quarter circles: its own
    # characters, outside the Han range the sweep above keeps.
    spinner = '\u25d0\u25d3\u25d1\u25d2'
    missing = [c for c in spinner if ord(c) not in cmap]
    assert not missing, f'Missing spinner glyphs: {"".join(missing)}'

    home = decode(asset('ui/' + HOME_PAGE))

    def walk(node):
        yield node
        for child in node[3]:
            yield from walk(child)

    labels = {node[2].get('name'): node[2].get('text') for node in walk(home)}
    # Cover Flow's card is named apart from stock's (label_cover_flow, HOME_OURS): stock's own
    # Album Wall card (label_coverflow) is deleted, so the old name has no widget any more.
    for name, text in [('label_library', '资料库'), ('label_cover_flow', 'Cover Flow'),
                       ('label_settings', '设置'), ('label_playback', '播放设置'),
                       ('label_system', '系统设置')]:
        assert labels.get(name) == text, (name, labels.get(name))

    # 1.7.2's confirmation dialog is two icons (img_cancel, img_enter), no text of its own.
    dialog = decode(asset('ui/dialog/confirminfo_dialog.bin'))
    assert [n[2].get('name') for n in dialog[3]] == ['img_cancel', 'img_enter']
    payload = (directory / 'patch.bin').read_bytes()
    for label in ('评价', '播放最多', '音量防误触', '接收音频', '记录失败封面', '隐藏重复专辑', '隐藏重复歌曲',
                  '随机播放歌曲', '查看队列', '网络电台', '待机时限：关闭',
                  '单声道音频', '断点续播：关闭', '上一页', '下一页',
                  '左右声道互换', '章节', '前往文件夹', '编辑播放列表',
                  '中文固件更新', '应用商店', '下载管理',
                  '存储管理', '已下载歌曲', '移除下载？', '年代',  # 1.9.7: 四个内置游戏搬去了 Arcade 卡带应用
                  '删除播放列表？', '播放列表已删除', '无法删除播放列表',
                  '智能常亮', '居中正在播放', '更多…', '圆角', '预设', '高级',
                  '已应用', '应用失败，当前均衡器未变',
                  '夜览', '主菜单：轮播', '单按拖动', '戴耳机时按键音', '主菜单：分栏',
                  '主菜单：全屏', '浅色模式：自动', '正在播放', '暂无专辑',
                  '标题栏显示时间', '播放列表', '主菜单显示资料库', '行预览', '行封面',
                  '重启以应用？', '没有存储卡', '蓝牙设备均衡',
                  '请等应用商店完成', '卡上没有它', '无法启动'):
        assert label.encode() + b'\0' in payload, label
    # The localized labels must never replace the names of SD card directories.
    for folder in ('Podcasts', 'Audiobooks', 'Photos'):  # Books and Videos are card apps now
        assert folder.encode() + b'\0' in payload, folder
    print(f'Chinese build checks passed: {len(chars)} glyphs, Home, confirmation, '
          'payload labels and original media directory names.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=pathlib.Path)
    check(parser.parse_args().build)
