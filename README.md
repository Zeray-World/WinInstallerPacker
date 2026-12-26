# Packer · Windows Installer Builder

> **Turn an exe or an entire folder into a standard Windows installer.**
> Pick a path → fill in a name → hit start. One `Setup.exe` comes out, and anyone can double-click to install.

![Python](https://img.shields.io/badge/Python-3.8%2B-3776ab?logo=python&logoColor=white)
![Inno Setup](https://img.shields.io/badge/Inno%20Setup-6%20%2F%207-4b8bbe)
![Platform](https://img.shields.io/badge/Platform-Windows%207%2B-2563eb?logo=windows&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)
![Beginner friendly](https://img.shields.io/badge/beginner-friendly-brightgreen)
![One click](https://img.shields.io/badge/one--click-4%20steps-success)

[中文使用说明](使用说明.md) · **English**

---

## In a sentence: anyone can build an installer

**No coding. No scripting. Four clicks and you have an installer you can hand to someone else.**

```
① Pick a path  →  ② Name it  →  ③ Tick options  →  ④ Hit start
```

That's all four steps. No command line, no config files, no syntax to learn.

> Want it even easier? **Step ② only needs an app name** — leave everything else empty and it still builds.
> Version, company, icon, compression level, architecture, language — all have defaults.

---

## Why it's "simple"

The proper way to build a Windows installer is to write an Inno Setup `.iss` script. The syntax isn't hard, but there are many parameters: every build means editing paths, version numbers, and filenames, with the docs open in another window.

**This tool turns all of that into filling out a form:**

| What you need to do | By hand (.iss) | With this tool |
|---|---|---|
| Remember the `[Setup]` `[Files]` `[Icons]` syntax | Read the docs | **Generated for you** |
| Edit source dir, app name, version each time | Edit text | **Browse and pick** |
| Set `Compression`, `ArchitecturesInstallIn64BitMode` | Know what they mean | **Dropdowns, explained in plain language** |
| Remember the uninstall entry, or users can't remove it | Learn the hard way | **Generated automatically**, appears in Programs and Features |
| Not knowing how far along the build is | Wait blindly | **Progress bar + percentage + elapsed time** |
| Want to tweak but afraid to break it | Edit the script directly | **Preview the generated script**, then build |

**It still compiles with Inno Setup underneath** — the output is identical to a hand-written script, you just **don't write the script**.

---

## A beginner only touches three things

| Field | Required? | What happens if left empty |
|---|---|---|
| **What to package** (exe or folder) | ✅ Yes | Nothing to build — the tool has to know the source |
| **App name** | ✅ Yes | Used for the installer filename and shortcut name |
| **Output directory** | ✅ Yes | The result has to land somewhere |

**Everything else is optional — leave it all blank and it still builds.**

> Version defaults to `1.0`, the icon falls back to a system icon, compression to "standard",
> architecture to "follow the system", and language to Simplified Chinese. **If you don't know, don't touch any of it.**

---

## Requirements

| Item | Detail |
|---|---|
| Windows 7 or newer | Any Windows machine |
| Entry program `一键打包器.exe` | Double-click to run; `一键启动.bat` prefers it too |
| Python 3.8+ (system install) | Only needed to rebuild the entry exe with `构建入口exe.bat` or run `packer.py` directly |
| Inno Setup 6 / 7 | Auto-detected if installed; otherwise you're prompted to locate it or install it |

> Download Inno Setup: <https://jrsoftware.org/isdl.php>
>
> Compiler lookup order: previously specified path → registry → default install locations (including per-user) → system uninstall registry.
> Once found it's remembered in `config.json`, so you don't pick it again.

---

## Quick start (four steps)

Double-click **`一键打包器.exe`** (build it with `构建入口exe.bat` if missing; `一键启动.bat` launches the exe first and falls back to Python), then:

### 1. What to package

Choose "单个程序" (single program) or "整个目录" (whole folder), then browse to the path.

> With `tkinterdnd2` installed you can also **drag files or folders onto the window**; without it everything still works — just browse instead.

Choosing a whole folder reveals a **"主程序" (main program) field** — this is the **entry exe** of the packaged app. Both the desktop/Start-menu shortcuts and the "run after install" option point to it:

| Folder contents | Behavior |
|---|---|
| Exactly one exe at the top level | Filled in automatically |
| Multiple exes | Prompts you to pick one |
| No exe at all | Shortcut creation is disabled (prevents a broken shortcut) |

### 2. Basic info

**App name is required**; version, company, and icon are optional (a default icon is used if you skip one).

### 3. Build options

Whether to create shortcuts / let users choose the install directory; plus compression level, architecture, and installer language.

### 4. Output directory

Pick a folder → click **"开始打包"** (start building).

> ⚠️ **Don't put the output directory inside the folder being packaged**, or old files in the output directory get included in the installer. The tool warns you about this.

### Output

```
AppName-Version.exe
```

**One file only** — a single-file installer anyone can double-click.

---

## Build progress

After you start, a **progress bar and status line** appear above the log:

- Shows the current stage (parse script → compress files → done), **live percentage**, and **elapsed time**
- The compression percentage is computed from *files compressed / total files in source* (files matched by `_excludes` are deducted, and every chunk is counted — nothing is dropped between UI updates), so **large projects show real progress** instead of appearing frozen
- On completion it reports "done, took X seconds"; builds exceeding 10 minutes abort with a message

### Uninstall entry

After installation, an **uninstall entry appears automatically in Programs and Features** (standard practice, no extra files needed).

The listed icon defaults to the main program's own icon; you can override it with `UninstallDisplayIcon` in the advanced panel.

---

## Advanced settings

Click **"高级 ▾"** (advanced) at the bottom left to expand the full parameter panel, split across 6 tabs:

| Tab | Contents |
|---|---|
| **Setup** | AppId, default install dir, privilege level, uninstallable or not, uninstall icon, wizard style |
| **Files** | Extra files/folders to bundle, file flags, exclude patterns `_excludes` (defaults to `.git\*`, `node_modules\*`, `*.log`; comma/`|`/newline separated, wildcards supported; Inno Setup requires folders as `dir\*`, plain `dir\` or `dir` is normalized to `dir\*`; empty = exclude nothing) |
| **Icons** | Working directory, shortcut comment |
| **Run** | Auto-run the main program after install, plus arguments |
| **Languages** | Controlled by the installer-language selector above |
| **Registry** | Write one registry value on install |

Every parameter has a Chinese description beneath it. Items that only affect the current build (like the registry entry) are written into the generated script; app name and version share input boxes with the simple form and **stay in sync both ways**.

**"查看生成的 .iss 脚本"** previews the full script before compiling; **"导出脚本…"** saves it as an `.iss` you can refine in the official Inno Setup IDE.

---

## Choosing the architecture

| Option | Meaning |
|---|---|
| **跟随系统 (follow the system, recommended)** | 64-bit OS → 64-bit Program Files; 32-bit OS → 32-bit Program Files |
| **64 位** | Installer only runs on 64-bit systems |
| **32 位** | Always installs to the 32-bit directory (broadest compatibility) |

---

## FAQ

**Q: It says Inno Setup can't be found.**
Install it from the official site, or use the dialog to point at `ISCC.exe` manually.

**Q: Compilation fails.**
The log window shows Inno Setup's raw output. Usually the icon isn't a real `.ico`, or the path contains special characters. Fix and rebuild.

**Q: Antivirus / SmartScreen warns about the installer.**
Unsigned exes trigger false positives in some AV engines — that's normal. Code signing fixes it properly, or have the recipient add the file to their trusted list.

**Q: No shortcut after installing.**
The install log shows the shortcut *was* created (Inno's log proves it). Certain security/suite utilities **silently block and delete** desktop shortcuts created by installers.

Options:
1. Watch for the security software's prompt during install and allow it
2. Add the installer to the trusted list, then reinstall
3. Create a desktop shortcut manually pointing at the main program in the install directory

**Q: Does it work on another machine?**
Yes. The tool itself writes no registry entries (apart from the advanced Registry item you explicitly fill in) and depends on no machine-specific paths; `config.json` holds config portably — just copy the folder.

---

## Self-test

Full end-to-end test (build a sample → compile for real → verify output):

```bat
py packer.py --selftest
```

A more complete functional test (real compile plus silent install/uninstall):

```bat
py full_test.py
```

---

## Project layout

```
一键打包器/
├── 一键打包器.exe               Entry program (built by 构建入口exe.bat; not tracked in git)
├── packer.py                   Main program source (single file, includes the advanced parameter table and script generation)
├── full_test.py                Full functional test script
├── 构建入口exe.bat              Builds 一键打包器.exe from packer.py with PyInstaller
├── 一键启动.bat                 Launcher (prefers 一键打包器.exe, falls back to system Python)
├── 使用说明.md                  Detailed Chinese manual
├── README.md                   This file (English)
└── innosetup-7.1.1-x64.exe     Inno Setup official installer (see note below)
```

> **About `innosetup-7.1.1-x64.exe` (14 MB)**: this is the official Inno Setup offline installer, kept locally as a backup by the author.
> **It is not in this repository** (too large). Get it from the official site: <https://jrsoftware.org/isdl.php>

Running the tool creates `config.json` next to the entry program (or `packer.py` when run from source), which remembers the ISCC path and last output directory.

---

## Technical notes

| Item | Detail |
|---|---|
| UI | tkinter (bundled with Python, nothing to install) |
| Drag and drop | `tkinterdnd2` (**optional**; without it the hint switches to "click Browse") |
| Compiler | Inno Setup's `ISCC.exe`, invoked via `subprocess` |
| Config | `config.json` next to the entry program/source, portable |
| Entry exe | `PyInstaller --onefile --windowed`, rebuilt via `构建入口exe.bat` |
| Generated script | UTF-8 with BOM (required by Inno Setup) |

The tool itself **writes no registry entries** (it only reads the registry to locate Inno Setup; the generated installer also creates its own uninstall entry, and any advanced Registry item you explicitly fill in is written as configured); every change lands in the output directory you chose.

---

## License

[MIT License](LICENSE)

Free to use, modify, and distribute.

## 关于「一键更新向导」相关文件（作者自用说明）

如果你在本地的工具目录里看到了 `一键生成更新向导.py`、`实测更新向导.py` 这类「一键更新向导」相关脚本，请不要动它们。它们是专门给作者的另一个项目（Zeray-CardDock）打包用的文件，作者专门放在这里方便自己使用。

如果你在 GitHub 仓库里没有看到它们，说明作者已经成功排除了它们、没有把这几个自用脚本上传到 GitHub。

---

## Note: local-only update-wizard scripts

If you see update-wizard helper scripts (such as `一键生成更新向导.py` / `实测更新向导.py`) in your local copy, please leave them alone — they are only used by the author to package another project locally. If you do **not** see them in this GitHub repository, that means they were successfully excluded from the repository.
