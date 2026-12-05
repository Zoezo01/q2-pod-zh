# Q2 Pod 简体中文固件：项目交接

> 给接手的人/AI：先读这一份，再看 `README.md`（项目说明与版本标记规则）、`docs/chinese-local.md`（中文版專有改动）、`docs/changelog-zh.md`（中文发布日志，每次合并后写一节）。
> 本文的路径与命令都是**实测可用**的，跟项目里其他文档冲突时以本文为准。

## 1. 本地项目

| 项 | 值 |
|---|---|
| 路径 | `D:\Code\Q2`（git 仓库，正分支 `merge/upstream-1.8.3`） |
| 远端 | `origin` = `https://github.com/Zoezo01/q2-pod-zh`（个人发布仓），`upstream` = `https://github.com/DiamondBond/q2-pod`（上游） |
| 当前状态 | `V199Q` / 上游 1.9.9，`VERSION = '1.9.9'`，`LETTER = 'Q'` |
| 已发布 | `LAST_RELEASED = '1.9.7'`（见下节发布流程） |
| 产物目录 | `构建产物-V199A/` … `构建产物-V199Q/`（只放 `update.tar` + `manifest.json`，已在 `.git/info/exclude` 排除） |

**关键文件**

- `tools/build.py`：构建脚本。顶部 `VERSION`（上游版本号）、`LETTER`（同线第几包）；`TAG`（刷机标记，如 `V199Q`）、`RELEASE_TAG`（网络更新标记，如 `1.9.9`、`1.9.9.2`…）由此算。
- `tools/release_zh.py`：发布脚本。`LAST_RELEASED` 控制发布说明收哪几节；`INSTALL_ZH` 是安装说明模板。
- `docs/changelog-zh.md`：中文发布日志（**每次合并上游后必须写一节**，`## X.Y.Z（VxxxX）` 格式，发布脚本按这个切）。
- `test/i18n_zh.py`：`ZH_OVERRIDES` 中文翻译表（`tr("...")` / `N_("...")` 的映射）。
- `test/chinese.py`：构建后校验：字形覆盖、主菜单/确认框文案、载荷关键中文串。
- `test/fw/`：q2emu 上的固件测试（pytest），**不是**单元测试。

## 2. 构建服务器

| 项 | 值 |
|---|---|
| 主机 | `192.168.1.19`，用户 `hzt`（Debian，主机名 `debian-x86`） |
| 源码 | `/home/hzt/q2`（与本地同一 git 仓库，用 bundle 同步，见 3） |
| 官方固件包 | `/home/hzt/q2-stock-update.tar`（56,115,200 B，构建的输入，**不要动**） |
| 构建 venv | `/home/hzt/q2-venv`（Python 3.12.16） |
| 测试 venv | `/home/hzt/q2-fw-venv`（同上） |
| clang | `/usr/bin/clang`，Debian clang 19.1.7 |
| 构建目录 | `/home/hzt/q2-build-v199a` … `v199q`（每次构建新建，旧的可以删） |
| 测试基线 | `/tmp/fw_v19xx_fails.txt`（每次全量测试的失败清单，用于对比新增失败） |

## 3. 把本地代码同步到服务器（重要）

**不要逐文件 sftp 上传**——曾漏传头文件导致构建出的其实是旧代码。用 git bundle：

```bash
# 本地：从服务器已有的提交（base）到 HEAD 打一个包
git bundle create .workbuddy/q2-vXXX.bundle <base-sha>..HEAD

# 上传（paramiko，脚本在 .workbuddy/ssh.py）
python - <<'PY'
import sys; sys.path.insert(0,'.workbuddy')
from ssh import client
c = client(); s = c.open_sftp()
s.put('.workbuddy/q2-vXXX.bundle', '/home/hzt/q2-vXXX.bundle')
s.close(); c.close()
PY

# 服务器：fetch + reset
python .workbuddy/ssh.py "cd ~/q2 && git checkout -- . && \
  git fetch /home/hzt/q2-vXXX.bundle +HEAD:refs/heads/q2-vXXX && \
  git reset --hard q2-vXXX && git log --oneline -1"
```

`<base-sha>` 取服务器 `git rev-parse --short HEAD` 的值。`.workbuddy/ssh.py` 依赖 `paramiko`（`pip install paramiko`，环境重建后要重装）。

## 4. 构建与校验

```bash
# 在服务器上（一条命令）
cd ~/q2 && rm -rf /home/hzt/q2-build-vXXX && \
  ~/q2-venv/bin/python tools/build.py /home/hzt/q2-stock-update.tar \
      --out /home/hzt/q2-build-vXXX > /home/hzt/vXXX-build.log 2>&1
# 看结果
grep -E 'error:' /home/hzt/vXXX-build.log | head
tail -6 /home/hzt/vXXX-build.log       # 里面有 patch_bytes / payload_room / version
# 中文字形与文案校验
~/q2-fw-venv/bin/python test/chinese.py /home/hzt/q2-build-vXXX
```

构建成功会打印 `manifest.json` 的 `patch_bytes`（载荷字节数）。**载荷上限 960 KB（0xb00000–0xbf0000）**；
`payload_room` 就是余量。**V199Q 时余量约 62.6 KB**——下一个上游版本合并前**必须先上移 SCRATCH 窗口**（0xbf0000 → 0xc00000），否则装不下。

## 5. 测试

```bash
cd ~/q2 && LC_ALL=C ~/q2-fw-venv/bin/pytest test/fw -q --tb=no > /tmp/fw_vXXX.txt 2>&1
tail -2 /tmp/fw_vXXX.txt
grep '^FAILED' /tmp/fw_vXXX.txt | sed 's/ - .*//' | sort > /tmp/fw_vXXX_fails.txt
# 与上一版基线比新增失败
comm -13 /tmp/fw_v上版_fails.txt /tmp/fw_vXXX_fails.txt | sed 's/::.*//' | sort | uniq -c | sort -rn | head
```

**基线参考**：V197A 543 失败 / V199A 613 失败（新功能的中文断言居多），V199Q 尚未全量跑。
`test/patch.py`、`test/tracecmp.py` 需要 stock ZIP，CI 不跑（`tools/check.sh --full` 才跑）。

## 6. 每次出包的规矩（用户明确要求）

1. **同一条上游版本线内，每重新出一次包，`LETTER` 顺次 +1**（A→B→C…），`TAG` 随之变化（`V199A`、`V199B`…），`RELEASE_TAG` 加点位（`1.9.9`、`1.9.9.2`、`1.9.9.3`…）。字母决定设备肯不肯刷，点位决定网络更新提示。
2. 提交信息里写清楚改了什么。
3. 产物拉到本地 `构建产物-VXXX/`，用 `present_files` 给用户（`update.tar` + `manifest.json`）。
4. 刷新上游版本线时 `LETTER` 回到 `A`。

## 7. 发布（用户说「推 github」时）

```bash
# 1) 核对：工作区干净、HEAD 含全部改动、原厂标记正确
git status --short; git log --oneline -1
grep -n "^VERSION\|^LETTER" tools/build.py; grep -n "^LAST_RELEASED" tools/release_zh.py

# 2) 推 main（快进）
git branch -f main HEAD && git push origin main

# 3) 发布（GITHUB_TOKEN 从环境取；token 在会话历史里有，注意别外传）
GITHUB_TOKEN=xxx python tools/release_zh.py 构建产物-VXXX

# 4) 核验：latest=本版、非草稿、资产 digest 与本地一致、网页 /releases/latest 302 到 tag
# 5) LAST_RELEASED 推到本版 → 提交 → 推送
```

发布说明只收 `LAST_RELEASED` **之后**的 `docs/changelog-zh.md` 段落（不重复旧版）。资产三件：`update.tar`、`INSTALL-zh.md`、`SHA256.txt`。

## 8. 合并上游（常规流程）

1. 查上游 latest：`https://api.github.com/repos/DiamondBond/q2-pod/releases/latest`
2. `git fetch upstream refs/tags/X.Y.Z:refs/tags/X.Y.Z`（网络差时重试 3–4 次）
3. 先 `git worktree add --detach` 预演冲突，看规模与 `docs/changelog.md` 新功能
4. 正式 `git merge --no-ff --no-commit X.Y.Z`，逐文件解决（本项目惯例：**能取上游就取上游**，之后全局中文化）
5. 全库中文化：`test/i18n_zh.py` 的 ZH 表 + 脚本把 `tr("...")`/`N_("...")` 换成中文；**路径常量（如 `MEDIA[]`）必须保持英文**
6. 版本标记回 `A`，构建、字形、测试、写 changelog、出包

**踩过的坑（务必避开）**

- 上游大重构（如 1.9.9 把 `navigation.c` 拆成 20+ 文件）会**带走我们的中文文案和自定义功能**；合并后要全库扫一遍 `tr("`/`N_("` 的英文残留，并检查自定义功能是否还在（补全封面与歌词、播放状态词、主题名汉化都丢过）。
- `library_order[]` 这类数组的索引是**行位置**（0..n），不是 POD 枚举值——填枚举值会越界崩溃。
- patch 的 `.bss` 段加载时**不清零**，所有 `static` 结构不能假设零初始化；「是否在跑」的判断要带一个真实指针或合法范围。
- 同一个 `staged_music`（stock 的共享歌曲列表）被多页共用：补全类后台任务不能与任何列表页同时用它，必须让出（V199Q 起补全改为独占一屏）。
- `sqlite3_changes` 不在 stock 的导出符号里，别用。
- 主题 `theme.xml` 的同一 option key 在三个主题里 label/值必须一致（中英混用会让 `tools/theme.py` 报错）。

## 9. 当前已知问题与待办

- **载荷余量 62.6 KB**：下次合并上游前先上移 SCRATCH 窗口。
- **测试未跑全量**：V199J–V199Q 只做了编译与字形校验；下次合并前建议先跑一次 `test/fw` 全量并与 `/tmp/fw_v199a_fails.txt` 对比。
- **1.9.9 上游移除四个内置游戏**（数独/砖块/纸牌/贪吃蛇），改由 Arcade 卡带应用提供，已在 1.9.7 日志中说明。
- 中文版自定义功能清单见 `docs/chinese-local.md`；其中「补全封面与歌词」「忽略专辑格式后缀」是 1.9.9 合并后新增/恢复的。

## 10. 不要做的事

- 不要 `git push --force`、不要删 `.workbuddy/`（项目数据）、不要动 `/home/hzt/q2-stock-update.tar`。
- 不要把 `构建产物-*/update.tar`（50 MB+）提交进 git（已在 exclude，别绕过）。
- 不要在没有构建验证的情况下直接发布。
- 不要在 `patch/navigation.c` 里加新功能（AGENTS.md 规定：每个功能一个新文件）。
