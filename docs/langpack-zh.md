# 中文版：外挂语言包（上游 2.0.5 线起）

中文版从 2.0.5 线起换做法：**固件是上游英文原样加几个自己的功能补丁，中文放在语言包里**。
语言包就是 q2-langs 格式的卡带应用（`q2app` 写 `lang=1`，`lang/<code>.tsv` 三列），和固件发在
**同一个仓库的同一个 Release** 里，应用商店可直接安装（`[Languages]` 段 / 初始设置的「更多语言…」）。
这样合上游不再有几百条硬编码中文和测试期望要跟着改。

## 部件

| 文件 | 作用 |
|---|---|
| `lang/zh_CN.tsv` | 我们自己的中文表（`key<TAB>English<TAB>译文`，首行 `# 简体中文`）。改译法只改这里。 |
| `tools/langpack_zh.py` | 打包：拿上游 q2-langs 的 `langs.zip` 换壳（`.langs/` → `.pod-zh/`，空标记二进制 `q2-langs` → `q2-pod-zh`），只保留 `lang/zh_CN.tsv`（不带上游其余语言表），加 `.q2/apps/pod-zh.tag`（= `LANGPACK_VERSION`）。 |
| `sources.list` | 上游清单原样，只把末尾 `[Languages]` 下的条目换成 `Zoezo01/q2-pod-zh 中文语言包`。 |
| `tools/build.py` | `REPO = Zoezo01/q2-pod-zh`；版本标记见下；也可直接吃山灵官方 V1.39 的 `update.tar`（`TAR_SHA`）。 |

打包与校验（需要一个上游 `langs.zip`，`https://github.com/DiamondBond/q2-langs/releases/latest`）：

```bash
python3 tools/langpack_zh.py build --upstream langs.zip --out dist-zh   # -> dist-zh/langs-zh-<N>.zip
python3 tools/langpack_zh.py check --upstream langs.zip
python3 tools/langpack.py check en.tsv lang/zh_CN.tsv                   # 译表格式/占位符检查（en.tsv 来自 langpack.py template BUILD）
```

## 固件里的三处补丁（都标了「中文版」）

- `patch/netupdate.c`
  - `SH_LIST_URL` 指向本仓库 `main` 的 `sources.list`（上游那份是 `DiamondBond/q2-pod` 的，读不到我们的条目）。
  - **语言包版本校对**：仓库 id 是 `pod-zh` 的条目（就是语言包）不比 Release tag，而是从最新 Release 的
    zip 资产名 `langs-zh-<版本>.zip` 里取版本（`langpack_ver()`）：检查更新走 API 取资产名（`latest()` →
    `release()`），安装时 `.tag` 记这个版本号。所以固件 tag 每发一版怎么变都不影响：资产名不变就一直
    「已安装」，只有 `LANGPACK_VERSION` +1 才提示更新。
- `patch/language.c`：扫卡上语言包时 `.pod-zh` 固定先扫，同一种语言代码有两个包（比如卡上还留着原版
  `Languages` 的 `.langs`）时用我们的表（`picks_add` 按 code 先到先得）。
- `tools/build.py`：见下。

## 版本规则

- **固件**：同一条上游版本线（2.0.5）内每重新出一包 `LETTER` 顺次 +1（A→B→C…，到 Z 之前要换比较方式）。
  - 刷机标记 `TAG = V<三位版本><LETTER>`（如 `V205A`，与上游的 `V2050` 不同，两边才能互刷）。
  - 发布 tag = `Q2POD_TAG` = `RELEASE_TAG`：A 是裸 `2.0.5`，之后追加点位（B→`2.0.5.2`、C→`2.0.5.3`…），
    网络更新按字符串 `strcmp` 比大小。
- **语言包**：`tools/langpack_zh.py` 的 `LANGPACK_VERSION`（整数），决定资产名 `langs-zh-<N>.zip`。
  **内容变了（译文/字体/表）就 +1**，否则已装用户商店里不会提示更新（只能重装）。和固件 LETTER 互不相关。

## 发布（每个 Release 的资产）

- `update.tar`：固件（Network Update 按名字取它；应用商店只取第一个 `.zip`，互不干扰）。
- `langs-zh-<N>.zip`：中文语言包。**每个固件 Release 都必须带一个**（上次的那个版本也行），否则商店里
  这个条目会显示可更新而安装报错（`No update for this build`）。
- `INSTALL-zh.md`、`SHA256.txt`：说明与校验。

下载：`https://github.com/Zoezo01/q2-pod-zh/releases/latest/download/langs-zh-<N>.zip`；
手动安装就解压到卡根目录（得到 `.pod-zh/`，zip 自带 `.q2/apps/pod-zh.tag`，商店认得出已安装的版本）。
