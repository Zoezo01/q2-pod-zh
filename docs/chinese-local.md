# 本地简体中文版

这是基于本仓库 Q2 Pod 1.6.2、用于 Shanling Q2 的个人自用固定简体中文版，不是山灵官方固件，也不是上游发布的正式中文版本。

## 翻译范围

新增菜单、设置选项和本地提示固定为简体中文：主菜单的音乐/Cover Flow/设置入口、评价、播放队列、随机/重复播放、均衡器、交叉淡化、转轮灵敏度、流媒体设置、Spotify、Tidal、网络电台、书籍/视频与照片、年代浏览、游戏，以及 1.4.x 新增的应用商店、下载管理、存储管理、在线歌词与封面下载等页面。

本轮以 Apple 的 [iPod classic 2009 简体中文使用手册](https://cdsassets.apple.com/live/6GJYWVAV/user/locale/zh-cn/ma1195_ipod_classic_160gb_user_guide.pdf) 为术语参考：主菜单入口使用“音乐”，保留“Cover Flow”，使用“表演者”“有声读物”“评价”“重复播放”。Q2 独有功能采用相近风格，不伪称为原版 iPod 功能；评价仍使用本项目的爱心图标，不改成星星。

设置选项统一为“主菜单：分栏/全屏”“低功耗模式：打开/关闭”“主题：简约/经典”“电池显示：图标与百分比”“外观：直角/圆角”“强调色：石墨/绯红/潮汐/香槟/钴蓝/橘橙/梅紫/象牙白/青绿”等。未重写原厂全部中文语言资源，因此原厂页面里可能仍有与新增菜单不同的历史用词。

开关型设置行沿用 1.4.x 的写法：`list_toggle` 只给行标题（如“单声道音频”“左右声道互换”“音量防误触”“联动设备音量”），开/关由行尾的原厂开关图标表示，不再写成“单声道音频：打开”。

原厂页面继续使用原厂语言机制。建议在设备的系统设置中选择简体中文；切换到英文或其他语言时，本次新增文案仍然显示中文。品牌、音频单位、歌曲/艺术家/专辑/文件名、外部服务回复及部分底层错误保持原文；没有修改存储卡目录名、配置键或协议字段。卡内应用（Soulseek、Deezer、File Browser 等由 `q2app` 自行提供的界面）的文字由应用本身给出，不在此固件内翻译。

界面文字有两个来源：载荷 C 代码自绘的（`patch/*.c`），以及原厂 UI 资产里的（`home_page.bin`、确认框、键盘、原厂页面）。原厂资产本身是中文，上游为了让界面变成英文，在构建时用 `english_ui` 把每个资产里的中文逐条换成英文。本版要的是中文界面，所以 `tools/build.py` 增加了 `CHINESE_UI = True`：资产按 `patch_asset` 的结果原样打包，不再做英文化改写，只保留它的解码/编码往返校验；`ENGLISH`/`ENGLISH_IN` 两张表仍在，Home 的中文标签也已补上对应英文项，改成 `False` 就得到上游的英文界面。这样资产里的原厂中文、本版新增的中文标签和载荷中文是同一套，不会出现半中文半英文。

自绘 caption 原先仅按 ASCII 字节绘制，现已支持 UTF-8 解码为 Unicode 码点再交给 `draw_centred`，缓冲随上游扩到 32 码点，并保留非法编码替换。自绘音量文字使用中文码点。

## 本分支新增的三个功能

除了汉化，本分支在上游 1.6.2 之上加了三个自用功能，都在 `patch/` 里，与汉化改动互不影响：

- **无耳机不播放**（`patch/headset.c`，设置行在 播放设置 → 无耳机不播放，默认开）：没有 3.5 mm / 4.4 mm 耳机、没连蓝牙耳机、也没接 USB DAC 时，按播放键或切歌键不开始播放，只提示「未连接耳机」。拦截点在 `ringnav_play_pause()`、`media_key()` 与 `playback.c` 的 `ringnav_change()`，配置键 `HEADSETGUARD`。
- **状态栏「正在播放 / 播放暂停」**（`patch/navigation.c`，`bar_word_sync()` + `label_playword`）：图标只有两种位图，暂停又可能来自屏幕外（拔耳机时 `config_po_output` 自己 `mclSetPause`），所以旁边加文字说明；与图标共用上游 `bar_repaint` 的 0 ms 定时器，EQ 标记出现时让位。简约主题里四个汉字占 60 px，从图标右边缘的 73 到 133，落在时钟格（129 起、按最宽「12:59 PM」留的 117 px）的空边里，时刻本身居中墨水，不会相碰。经典主题的图标改到状态栏最左边，页面名跟在它后面（`status_metrics` 把标题右移 22 px、宽度相应减 22）；有页面名时只显示名字，没有页面名的地方（主菜单、正在播放页）才显示这四个字，位置 78 到 140，同样不碰时钟。正在播放页原本的英文标题 `Now Playing` 也一并去掉，交给这四个字来说。
- **一键补全封面与歌词**（`patch/onlinematch.c` 的 `library_fill_*`，设置行在 播放设置 → 补全封面与歌词）：三段推进——专辑歌词、专辑封面、没有专辑标签的单曲歌词，进度直接写在这一行（`专辑歌词 12/174 张`、`单曲歌词 8/56 首`），行尾 `◐ ◓ ◑ ◒` 每 0.3 秒转一格表示后台还在跑；`library_fill_tick` 挂在 `ringnav_sleep` 上，退出页面、听歌、熄屏都照旧推进。

改动清单与刷机说明见仓库首页 [README.md](../README.md)。

## 上游基线

汉化最早重放到 upstream 正式 `1.5.0`（tag `1.5.0`，提交 `d774d76`），随后并入 `1.5.1` 与 `1.5.2`（merge 提交 `9adbb9b`）、`1.5.3`–`1.5.5`（merge 提交 `909c9f4`）、`1.5.6`–`1.5.7`（merge 提交 `3fa48d5`）、`1.5.8`（merge 提交 `a80fde2`）、`1.5.9`–`1.6.1`（merge 提交 `06762cd`）、`1.6.2`（merge 提交 `270addd`）。汉化沿用 Ericwyn/q2-pod 的译法（`bb68635` 与 `d0b3f81` 两个提交），因 1.4.8 → 1.5.0 之间界面结构变化较大，按上游的新写法逐文件重做，并译出 1.4.9 / 1.5.0 新增文案，含卡内应用页与游戏横幅（浅色模式、滚轮快捷、视频文件夹视图、断点续播、关于页新位置、时区偏移等）。保留上游全部逻辑改动：应用商店、Spotify 下载管理、年代浏览、Tidal 2000 首上限与标签、网络更新的“上游英文固件更新”标记、2038 年问题修复、强调色 Green、熄屏省电与蓝牙音量开关等；1.5.1 的浅色模式 `自动`、外观页的 `圆角` 开关、Games 点触打开、行与胶囊底几何修正、超长有声书的拒绝提示，以及 1.5.2 的 MP3 编码器延迟裁剪（`patch/mp3_gapless.c`），1.5.3 的 EQ/MP3 无缝连播杂音修复、状态栏时钟的线程安全、播放列表删除与重名、1.5.4 的起播与切歌响应、EQ 滤波记忆按无缝播放边界重置，1.5.5 的蓝牙切歌不爆音、搜索框浅色模式可读、全屏封面按原比例、交叉淡化到 15 秒、`应用商店` 改名，1.5.6 的主页封面缓慢漂移、放大封面 10 秒默认关闭、蓝牙无缝切换不爆音，1.5.7 的长按返回时忽略中心键、主页分栏平移、简单页的 `预设` 按钮与 `R` 小方块重置、Coverflow 滑动、滑块触摸修复，1.5.8 的 `居中正在播放`（原版正在播放布局）、`智能常亮`、Classic 粗体字（中文回退常规字重）、主题预设一次带好配色与圆角、主页封面换歌即换并保持清晰、查看队列按播放顺序、长按菜单的 `更多…`、歌词一格轻推、滚轮快捷跟手、`database.ignore` 与听歌记录自动上传，1.5.9 的封面跟随换歌、播放列表长按菜单、清除 Spotify 数据移位、居中正在播放点歌词全屏、主页轮播、`.lrc` UTF-8 修复、卡应用长列表与进度条、戴耳机时按键音，1.6.0 的 `夜览`、完整队列恢复、`PERCENT=`、`单按拖动`、智能常亮覆盖封面页、跨采样率交叉淡化、Coverflow 封面取第一首、卡应用的 Podcasts，1.6.1 的 MQA 关闭持久、最近添加日期、大封面不再重启、`q2-crash.log`、USB DAC 无缝，1.6.2 的移除三个内核驱动改动、启动看门狗（卡死一分钟内自动重启）、崩溃现场记录、卡应用 Live Music Archive，都已并入并译好。上游在 1.3.8 之后新增的界面文案本轮一并补译；同时新增的 `list_toggle` 开关行、`row_dim` 标志位、`rate_saved` 只报失败、`auto_text` 双语格式等结构差异按上游写法处理，不沿用旧版实现。

## 构建

需要通过项目校验的原厂 V1.32 固件，两种输入都可用：

- 官方 `Q2 Firmware V1.32.zip`，SHA-256 为 `154c17822d09be001be35c03d2d3488424dee195221790bd70864480d55b0f00`
- 或该 ZIP 内的 `update.tar`（山灵 V1.32 的 TF 卡升级包），SHA-256 为 `0a910790ef7902b0fe7de7d0f9f26cdac3f2c0909368c6c90778a67ee3b5dab1`

`update.tar` 入口同样是审计过的基线：校验包内 `firmware_v20.info` 必须是 `Shanling Q2` / `V1.32`，成员必须仍是那四个。用它构建的成品 `manifest.json` 记 `input_kind: "tar"`，`tools/release.py` 会拒绝把这类构建当作发布包，正式发布仍只认原厂 ZIP。

工具链为 LLVM 14、SquashFS 4.6.1（含 LZO 支持）与 ImageMagick；版本低于项目的 squashfs-tools 4.5 不能代替，Debian 12 仓库里的 4.5.1 必须换成 4.6.1。使用 Python 3.12（既有 MIPS 测试有 3.12 的 f-string 语法；Debian 12 自带的 3.11 会报 `f-string: expecting '}'`）。

以下是实际用来构建出成品的环境（Debian 12 / arm64 均可，clang 跨到 MIPS 目标即可）：

```bash
apt-get install -y clang-14 lld-14 llvm-14 imagemagick build-essential \
                   zlib1g-dev liblzo2-dev liblzma-dev liblz4-dev libzstd-dev
for p in clang clang++ llvm-objcopy llvm-objdump ld.lld llvm-strip; do ln -sf /usr/bin/$p-14 /usr/local/bin/$p; done

# squashfs-tools 4.6.1（Debian 12 只有 4.5.1）
curl -L https://github.com/plougher/squashfs-tools/archive/refs/tags/4.6.1.tar.gz | tar xz
make -C squashfs-tools-4.6.1/squashfs-tools -j4 \
     GZIP_SUPPORT=1 LZO_SUPPORT=1 XZ_SUPPORT=1 LZ4_SUPPORT=1 ZSTD_SUPPORT=1 && \
make -C squashfs-tools-4.6.1/squashfs-tools install

uv python install 3.12 && uv venv --python 3.12 .venv && \
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python tools/build.py /path/update.tar --out build-cn --ipod
# 或
.venv/bin/python tools/build.py '/path/Q2 Firmware V1.32.zip' --out build-cn --ipod
```

输出目录必须不存在；重复构建请换一个新目录。不带 `--dev` 的固件没有新增 q2remote 远程调试服务，适合日常使用。

## 验证与限制

可运行的中文专项检查与主要测试：

```bash
.venv/bin/python test/chinese.py build-cn
.venv/bin/python test/peq.py
.venv/bin/python test/coverflow.py
.venv/bin/python test/playback.py build-cn
.venv/bin/python test/patch.py build-cn
.venv/bin/python test/build.py --build build-cn
```

`test/chinese.py` 会扫描 `patch/*.c` 与 `tools/ipod.py` 里的全部汉字，要求它们在固件实际打包的 `fonts/default.ttf` 中都有字形，并抽查主菜单、确认框和载荷里的中文标签；卡内目录名（Podcasts、Audiobooks、Photos、Books、Videos）必须仍是英文。

整包构建在 Debian 12 / arm64 上完成：LLVM 14 的 MIPS 目标、自编的 squashfs-tools 4.6.1、ImageMagick，以及 Python 3.12。产出 `update.tar` 约 51.1 MiB、标记 `V164R`，载荷 528,056 B（上限 1 MiB，余约 520 KB）。`test/chinese.py`（481 个字形）与 `test/patch.py` 的全量行为测试都跑在构建产物上，测试脚本的断言已随汉化逐条改中文。

本次构建前在 Windows 上做的先行验证仍然有效：用 MinGW-w64（gcc 16.2）配合 host shim 跑过能独立运行的那部分 C 测试——`books.c`、`games.c`、`visualizer.c` 与 3EQ（`peq.c` + `peq_ui.c` 的 shim）全部通过，其中 books 与 visualizer 覆盖 UTF-8 文本与自绘 caption。`patch/peq_ui.c` 在相同编译选项下与上游 HEAD 的诊断完全一致，即汉化没有引入新的编译问题。

C 侧还做了括号/字面量配平检查，`tools/*.py`、`test/*.py` 均通过 `py_compile`。

## 上游测试的中文适配

上游测试把界面文案写死成英文，本分支是固定简体中文。历史上是逐条改测试断言（`test/patch.py` 等），每次合并上游都要重做，还容易冲突。现在改成一张集中的映射表，测试文件本身不再动：

- `test/i18n_zh.py` — 唯一需要维护的地方：`ZH_GENERATED`（生成器写出）、手工的 `ZH_OVERRIDES` / `ZH_SKIP` / `ZH_SKIP_MODULES` / `ZH_SKIP_TESTS`。
- `test/zh_expect.py` — 测试模块导入时做 AST 常量替换，把英文期望值换成中文（`str` 与 `bytes` 都支持）；`Q2_ZH_EXPECT=0` 可临时关闭，看上游原始断言。
- `test/conftest.py` — `test/unit`、`test/fw` 自动生效，运行命令不变；断言重写照常保留，失败仍有完整 diff。
- 独立脚本用 `python3 test/zh_expect.py playback.py BUILD`（参数与原命令相同）。`test/patch.py` 的断言历史上已逐条改成中文，列入 `ZH_SKIP_MODULES`：它剩下的英文串是页面名、时钟等输入，译掉会改变 CJK 字体分支而不是修正期望。

合并上游后重刷表的自动部分（手工段原样保留），`--check` 可用于 CI 校验是否过期：

```bash
python3 test/gen_zh_expect.py --upstream 1.9.9     # 或省略参数，自动取最新的上游 1.x tag
python3 test/gen_zh_expect.py --check
```

省略 `--upstream` 时只在上游 `1.x` 版本线里挑最新的 tag：仓库里还留着 `9.2`–`9.8` 这批更早、与上游发行无关的编号，按纯数字大小排序会误选 `9.8`，把 595 组配对刷成 72 组。将来上游换到 2.x，显式传 `--upstream` 即可。

验证效果（同一台 Debian 13 服务器、同一套环境，`192.168.31.20`）：`test/unit` 由 **24 failed / 1412 passed** 变为 **19 failed / 1417 passed**，`test/fw` 由 **741 failed / 6776 passed** 变为 **335 failed / 7182 passed**。fw 的 error 数（1183）不变，那是 clang 19 的 DWARF 与 `offsets()` 的兼容问题，与文案无关。

剩余失败不属于文案，映射表刻意不覆盖：

- 中文版自有功能造成的布局/数值差异：状态栏 `STATUS_MARGIN` 54↔58、EQ 标记移到电池一侧、modern 主题电池 `batt_w=20 / batt_h=13`；
- 同一英文词在不同界面译成不同中文（`On`/`Off`/`Resume`/`Theme`），或英文只是长断言里的一段（时钟 `'6:14 PM'`、生成的 C 代码 `.label = "Classic Blue"`）——精确整串匹配处理不了，这类放在 `ZH_SKIP` 或单独维护；
- 工具链与第三方行为：ImageMagick 7 的 Lanczos 透明角、ffmpeg 7 的 elst、缺 `flac` 等。

## 安装和回滚

先备份卡内资料，设备充足电。将安装包中的 `update.tar` 放入存储卡根目录，安全弹出后通过系统设置的 TF 卡升级安装。不要在刷机期间断电或拔卡。

本版的版本标记是 `V199A`，与上游英文 1.9.9 的 `V1990` 不同（`tools/build.py` 里 `TAG` 末位字母每换一条上游版本线就从 `A` 重新起，1.8.0 起上游自己的标记改用四位数字）：`199` 是所基于的上游版本，`A` 是中文版在 1.9.9 这条线上的首个包（前十三条线分别收在 `V180F`、`V182C`、`V183F`、`V184B`、`V187B`、`V188A`、`V189D`、`V190A`、`V191A`、`V192A`、`V192B`、`V194A` 与 `V196A`）。设备只有在**已安装标记与包内标记完全相同**时才会提示“已是最新版本”（`update_firmware`，见 [Building](building.md)），所以本包可以直接刷在官方 V1.36、上游英文 `V1990`、已刷的中文 `V197A`（以及 `V196A`、`V194A`、`V192B`、`V192A`、`V191A`、`V190A`、`V189D`、`V189C`、`V189B`、`V189A`、`V188A`、`V187B`、`V184B`、`V183F`、`V182C`、`V180F`）之上。

同一个标记只能刷一次：**改过代码就顺次把字母往后移一位**（这次是 A，下次 B→C），否则已在本版上的设备同样会拒绝新包。临时重刷用 `--dev` 构建（每次生成递增的标记，如 `V001c`、`V002c`）。开发包会额外安装需要密钥的远程调试服务，不建议长期停留。不要手工修改升级包或校验值。

刷机前务必确认拿的是**本次构建的包**（`build-162a/update.tar`，约 51 MiB），而不是山灵官方 V1.32 原包（约 54 MB，`firmware_v20.info` 第二行是 `V1.32`）——把原包刷回原厂固件，固件升级会因标记相同而拒绝。

需要回滚时，按山灵官方说明使用 Q2 官方 V1.32 固件从 TF 卡升级。本地中文修改不影响这一恢复途径。卡内文件通常不因正常升级而格式化，但设置、评分、续播记录等内部数据不保证被原厂固件保留或识别。

## 网络更新（本 Fork 自己发）

从 1.8.3 起，网络更新不再指向上游：`tools/build.py` 的 `REPO` 是 `Zoezo01/q2-pod-zh`，编译成 `Q2POD_REPO` 后，设备只读本仓库的 `releases/latest`；固件更新行的标题也由「上游英文固件更新」改成「中文固件更新」，发现新版时显示「升级到 x.y.z」。应用商店的卡应用列表仍读上游 `DiamondBond/q2-pod` 的 `sources.list`，卡应用本体仍是各自作者的 Release。TLS 校验、按 GitHub 记录的 size/SHA-256 核对下载、版本比较、低电量与存储卡空间检查全部保留，没有为切仓库而放宽。

要让设备真的能更新，本仓库必须有一版**正式（latest、非草稿）Release**：tag 正好是 `tools/build.py` 的 `RELEASE_TAG`，asset 文件名正好是 `update.tar`。同一条上游版本线的多个小版本靠点位区分：首发（A）tag 是裸 `1.9.9`，之后每个字母加一位（B→`1.9.9.2`、C→`1.9.9.3`…，字母用到 I；本版 `1.9.9`），strcmp 序下后一个总比前一个大，设备才会在同一条线内提示升级。`tail` 与 `asset` 任一不对，设备都会说「此版本暂无更新」；在发过 Release 之前，网络更新不会凭空出现新固件。发布用 `tools/release_zh.py`（`GITHUB_TOKEN` 环境变量），它会先核对标记、`update_repo`、`firmware_v20.info` 第二行与 SHA-256，再建草稿、上传 asset、核对 GitHub 记录的 size/digest，最后才公开。完整发布清单见 README 的「网络更新」一节。

注意两套版本机制不要混：`Q2POD_TAG` 用 `RELEASE_TAG`（由 `VERSION` 加点位组成，本版 `1.9.9`；决定网络更新要不要提示新版本），`TAG`（`V199A`）只写在 `firmware_v20.info` 里（决定设备肯不肯重刷这个包）。换上游版本线时前者随 `VERSION` 走、后者字母退回 `A`；同一条线上再改代码，只递进后者的字母。
