# -*- coding: utf-8 -*-
# 注意：故意不写 shebang。Windows 的 py 启动器会解析 #!/usr/bin/env python3
# 并去 PATH 里找 python3，可能命中不带 tkinter 的精简版 Python。
"""
一键打包器 —— Inno Setup 图形外壳
简单模式：选程序/目录 -> 填信息 -> 选规格 -> 选输出目录 -> 开始打包
高级模式：完整参数面板，每个参数带中文说明
适用于任何 Windows 机器（需要 Python 3.8+ 与 Inno Setup，或直接使用打包好的 exe）
"""

import fnmatch
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import winreg
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

# ---------------------------------------------------------------- 基础路径
if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).parent          # 被打包成 exe 时
else:
    APP_DIR = Path(__file__).parent
CONFIG_PATH = APP_DIR / "config.json"

def _abspath(p):
    """把用户输入的路径转绝对路径；相对路径基于工具所在目录解析（可预测，不依赖启动时的当前目录）"""
    p = Path(p)
    return str(p if p.is_absolute() else (APP_DIR / p))


# ---------------------------------------------------------------- 配置读写
def load_config():
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}

def save_config(cfg):
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                               encoding="utf-8")
    except Exception:
        pass  # 配置写不进去不影响主流程

# ---------------------------------------------------------------- 查找 ISCC
def find_iscc():
    """按顺序查找 ISCC.exe：config -> 注册表 -> 默认安装路径。找不到返回 None"""
    cfg = load_config()
    p = cfg.get("iscc")
    if p and Path(p).is_file():
        return p

    # 注册表：HKLM / HKCU 下 SOFTWARE\JR\Inno Setup 的子键里找
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (0, winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                key = winreg.OpenKeyEx(hive, r"SOFTWARE\JR\Inno Setup", 0,
                                       winreg.KEY_READ | view)
            except OSError:
                continue
            try:
                i = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(key, i); i += 1
                    except OSError:
                        break
                    try:
                        sk = winreg.OpenKey(key, sub_name)
                    except OSError:
                        continue
                    j = 0
                    while True:
                        try:
                            vname, vdata, _ = winreg.EnumValue(sk, j); j += 1
                        except OSError:
                            break
                        if isinstance(vdata, str):
                            if vdata.lower().endswith("iscc.exe") and Path(vdata).is_file():
                                return vdata
                            if "installlocation" in vname.lower():
                                cand = Path(vdata) / "ISCC.exe"
                                if cand.is_file():
                                    return str(cand)
            finally:
                key.Close()

    # 常见默认安装路径（含用户级安装，Inno Setup 7 新版默认装到用户目录）
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        r"C:\Program Files\Inno Setup 7\ISCC.exe",
        r"C:\Program Files (x86)\Inno Setup 7\ISCC.exe",
        r"C:\Program Files\Inno Setup 6\ISCC.exe",
        r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        r"C:\Program Files (x86)\Inno Setup\ISCC.exe",
    ]
    if local_app:
        candidates = [os.path.join(local_app, "Programs", "Inno Setup 7", "ISCC.exe"),
                      os.path.join(local_app, "Programs", "Inno Setup 6", "ISCC.exe")] + candidates
    for c in candidates:
        if Path(c).is_file():
            return c

    # 兜底：从系统的卸载注册表反查安装目录
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (0, winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                key = winreg.OpenKeyEx(hive,
                                       r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                                       0, winreg.KEY_READ | view)
            except OSError:
                continue
            try:
                i = 0
                while True:
                    try:
                        sub_name = winreg.EnumKey(key, i); i += 1
                    except OSError:
                        break
                    try:
                        sk = winreg.OpenKey(key, sub_name)
                    except OSError:
                        continue
                    try:
                        try:
                            disp = str(winreg.QueryValueEx(sk, "DisplayName")[0] or "")
                        except OSError:
                            disp = ""
                        if "inno setup" in disp.lower():
                            try:
                                loc = str(winreg.QueryValueEx(sk, "InstallLocation")[0] or "")
                            except OSError:
                                loc = ""
                            if loc:
                                cand = Path(loc) / "ISCC.exe"
                                if cand.is_file():
                                    return str(cand)
                    finally:
                        sk.Close()
            finally:
                key.Close()
    return None

# ---------------------------------------------------------------- 高级参数表
# 「更新向导」默认不打包/不覆盖的用户数据（覆盖 Zeray-CardDock；其他程序可在高级面板改）
DEFAULT_UPDATE_KEEP = (
    "程序列表.json,设置.json,窗口设置.json,启动统计.json,程序图标.ico,"
    "library\\*,icons\\*,backgrounds\\*,wallpapers\\*,audio\\*,backups\\*,"
    "thumbnails\\*,.webview_data\\*,.webview_data_fallback\\*,*.log"
)

# (参数名, 中文说明, 默认值)；默认值为 None 表示纯说明行
ADV_GROUPS = [
    ("Setup 安装设置", [
        ("AppId", "安装包的唯一标识，同名软件靠它区分。留空=自动使用软件名", ""),
        ("DefaultDirName", "默认安装目录。留空=自动 {autopf}\\软件名；{autopf} 会按权限自动选 Program Files 或用户目录", ""),
        ("PrivilegesRequired", "权限级别：lowest=免管理员（推荐，装到用户目录）；admin=需要管理员权限", "lowest"),
        ("Uninstallable", "是否允许卸载：yes=装完可在控制面板卸载；no=装完只能手动删", "yes"),
        ("UninstallDisplayIcon", "控制面板卸载列表里显示的图标。留空=自动用主程序自带图标（{app}\\主程序）", ""),
        ("WizardStyle", "安装向导风格：modern 现代风 / classic 经典风", "modern"),
        ("CloseApplications", "安装前是否自动关闭正在运行的程序，避免文件占用", "yes"),
    ]),
    ("Files 文件", [
        ("_extra_files", "额外要一起打包的文件或目录，多个用 | 分隔。上面选的程序/目录会自动包含", ""),
        ("_file_flags", "[Files] 附加标记。ignoreversion=安装时总是覆盖旧文件；recursesubdirs=递归子目录（选整个目录时自动加上）", "ignoreversion"),
        ("_excludes", "打包目录时要排除的文件/文件夹，多个用逗号、| 或换行分隔，支持 * ? 通配符；按 Inno Setup 规则，目录需写成 目录\\*（直接写 .git\\ 或 .git 会自动补成 .git\\*）。留空=不排除，默认排除 .git\\*、node_modules\\*、__pycache__\\*、*.log", ".git\\*,node_modules\\*,__pycache__\\*,*.log"),
        ("_update_keep", "「更新向导」模式下额外排除（不打包、不覆盖）的用户数据文件/目录，多个用逗号、| 或换行分隔。默认适用于 Zeray-CardDock；其他程序请改成它自己的数据文件名/目录（目录写成 目录\\*）", DEFAULT_UPDATE_KEEP),
    ]),
    ("Icons 快捷方式", [
        ("WorkingDir", "快捷方式的工作目录，程序从这里启动。留空={app}", "{app}"),
        ("_icon_comment", "快捷方式的备注说明文字（鼠标悬停时显示）", ""),
    ]),
    ("Run 安装后运行", [
        ("_run_after", "安装完成后自动运行主程序：开 / 关", "关"),
        ("_run_params", "启动程序时附加的命令行参数", ""),
    ]),
    ("Languages 语言", [
        (None, "本页由上方「安装包语言」控制：简体中文 / English / 多语言。若勾选中文但 Inno Setup 缺少语言文件，会自动退回英文并在日志里提示", None),
    ]),
    ("Registry 注册表", [
        ("Root", "注册表根键：HKCU=当前用户（免管理员）；HKLM=整台机器（需管理员）", "HKCU"),
        ("Subkey", "要写入的注册表键路径，例如 Software\\我的小工具", ""),
        ("ValueName", "值名称", ""),
        ("ValueType", "值类型：string=字符串；dword=数字", "string"),
        ("ValueData", "要写入的值内容（留空则本页不生效、不写注册表）", ""),
    ]),
]

def resolve_main_exe(src, is_dir, chosen="", need_exe=True):
    """目录模式下确定主程序 exe。
    返回 (exe_rel, problem)：exe_rel 是相对打包目录的路径（如 "app.exe" 或 "bin\\app.exe"），
    没有可用主程序时为 None；problem 是需要弹窗提示的说明文字（仅 GUI 校验用）。
    need_exe=False（快捷方式与安装后运行都关闭）时，无 exe 目录不视为错误。"""
    if not is_dir:
        return Path(src).name, None
    chosen = (chosen or "").strip().strip('"')
    if chosen:
        p = Path(chosen)
        if not p.is_absolute():
            p = Path(src) / p
        p = p.resolve()
        if p.suffix.lower() != ".exe" or not p.is_file():
            return None, "主程序必须是目录里实际存在的 .exe 文件：\n%s" % chosen
        try:
            rel = p.relative_to(Path(src).resolve())
        except ValueError:
            return None, "主程序必须位于打包目录内。"
        return str(rel), None
    if not need_exe:
        return None, None
    exes = sorted(Path(src).glob("*.exe"))
    if len(exes) == 1:
        return str(exes[0].relative_to(src)), None
    if len(exes) == 0:
        return None, "目录里没有找到 .exe 文件，无法创建快捷方式。\n" \
                     "请在打包规格里取消快捷方式勾选，或选择包含 exe 的目录。"
    return None, ("目录里有 %d 个 exe，请在「主程序」一栏选一个作为快捷方式目标：\n\n%s"
                  % (len(exes), "\n".join(p.name for p in exes[:10])))

# ---------------------------------------------------------------- 脚本生成
COMPRESSION_MAP = {"最快（体积大）": "zip", "均衡": "lzma2", "最强（体积最小，慢）": "lzma2/max"}

def _sanitize_filename(s):
    """去掉 Windows 文件名非法字符。软件名/版本号会拼进输出文件名和快捷方式名，
    带上这些字符会让 ISCC 直接编译失败。"""
    return "".join(c for c in s if c not in '\\/:*?"<>|')

def output_base(cfg):
    """统一的安装包文件名（不含 .exe）。build_script 与 _pack_thread 必须共用，
    否则名字含非法字符被净化后，两处算出的文件名会不一致导致误报失败。"""
    name = _sanitize_filename(cfg["name"].strip()) or "我的应用"
    version = _sanitize_filename(cfg["version"].strip()) or "1.0"
    if cfg.get("update"):
        return "%s-%s-更新向导" % (name, version)
    return "%s-%s" % (name, version)

# ---------------------------------------------------------------- 打包排除规则
def parse_excludes(raw):
    """把用户填的排除规则拆成列表（支持逗号/分号/|/换行分隔）。
    统一用反斜杠作目录分隔；Inno Setup 只认 目录\\* 才会排除目录内容，
    所以不含通配符且不像文件的条目（包括以 \\ 结尾的）自动补成 目录\\*。"""
    items = []
    for item in re.split(r"[,，;；|\r\n]+", raw or ""):
        item = item.strip().strip('"')
        if not item:
            continue
        item = item.replace("/", "\\")
        base = item.rstrip("\\").split("\\")[-1]
        # 无通配符、且去掉开头的点后没有扩展名 -> 视为目录，补成 目录\*
        if not any(c in item for c in "*?") and "." not in base[1:]:
            item = item.rstrip("\\") + "\\*"
        items.append(item)
    return items

def _excludes_match(rel, patterns):
    """判断相对路径（相对打包根目录）是否命中排除规则。用于进度统计时与
    Inno Setup 的 Excludes 保持口径一致（目录规则形如 目录\\*，按完整相对路径前缀匹配）。"""
    rel = rel.replace("/", "\\").strip("\\")
    if not rel:
        return False
    rel_lower = rel.lower()
    parts = rel_lower.split("\\")
    for pat in patterns:
        p = pat.lower()
        if p.endswith("\\*") and len(p) > 2:
            # 目录规则：Inno Setup 把 目录\* 视为任意层级同名目录\ 下的所有内容（含子目录）
            # 既匹配文件相对路径，也兼容 count_source_files 剪枝时传入的目录相对路径
            dpat = p[:-2]
            if any(fnmatch.fnmatch("\\".join(parts[start:]), dpat)
                   or fnmatch.fnmatch("\\".join(parts[start:]), p)
                   for start in range(len(parts))):
                return True
        elif p.endswith("\\"):
            # 兜底：未规范化成 目录\* 的旧规则也按目录处理
            dpat = p.rstrip("\\")
            if dpat and (fnmatch.fnmatch(rel_lower, dpat)
                         or rel_lower.startswith(dpat + "\\")):
                return True
        elif "\\" in p:
            # 与 Inno Excludes 一致：带目录分隔符的规则除了从根目录匹配，
            # 也会匹配任意一级子目录下的同名路径
            if fnmatch.fnmatch(rel_lower, p) or any(
                    fnmatch.fnmatch("\\".join(parts[start:]), p)
                    for start in range(1, len(parts))):
                return True
        else:
            if fnmatch.fnmatch(parts[-1], p):
                return True
    return False

def count_source_files(src, excludes_raw):
    """统计目录中实际会被打进安装包的文件数（已扣除排除规则），用于压缩进度。"""
    patterns = parse_excludes(excludes_raw)
    total = 0
    for root, dirs, files in os.walk(src):
        rel_dir = os.path.relpath(root, src)
        rel_dir = "" if rel_dir == "." else rel_dir
        # 剪枝：已排除的目录不再深入
        dirs[:] = [d for d in dirs
                   if not _excludes_match(os.path.join(rel_dir, d) if rel_dir else d, patterns)]
        for f in files:
            rel = os.path.join(rel_dir, f) if rel_dir else f
            if not _excludes_match(rel, patterns):
                total += 1
    return total


def effective_excludes(cfg, adv):
    """实际生效的排除规则：普通模式就是 _excludes；更新向导模式再并入 _update_keep。
    build_script 和打包进度统计必须共用同一份规则，否则进度分母会偏大/偏小。"""
    raw = (adv.get("_excludes") or "").strip()
    if cfg.get("update"):
        keep = (adv.get("_update_keep") or "").strip()
        if keep:
            raw = (raw.rstrip(",;| \r\n") + "," if raw else "") + keep
    return raw


def build_script(cfg, adv, inno_dir=None):
    """根据简单模式 + 高级面板的值生成 .iss 脚本文本。返回 (脚本, 警告列表)"""
    warnings = []
    name = _sanitize_filename(cfg["name"].strip()) or "我的应用"
    version = _sanitize_filename(cfg["version"].strip()) or "1.0"
    publisher = cfg["publisher"].strip()
    compress = COMPRESSION_MAP.get(cfg["compress"], "lzma2")
    update_mode = bool(cfg.get("update"))

    a = {k: v for k, v in adv.items()}

    excludes = parse_excludes(effective_excludes(cfg, a))
    # 主程序若被排除规则排除，就不会出现在 {app} 下；所有指向它的快捷方式/运行项都不应生成
    exe_name = cfg.get("exe_name") or ""
    if exe_name and _excludes_match(exe_name, excludes):
        warnings.append(
            "主程序 %s 被排除规则（%s）排除，不会打进安装包；已跳过指向它的快捷方式、安装后运行和卸载图标。"
            % (exe_name, ",".join(excludes)))
        exe_name = ""

    app_id = a.get("AppId", "").strip() or name
    default_dir = a.get("DefaultDirName", "").strip() or "{autopf}\\%s" % name
    privileges = a.get("PrivilegesRequired", "lowest").strip() or "lowest"
    uninstallable = a.get("Uninstallable", "yes").strip() or "yes"
    wizard_style = a.get("WizardStyle", "modern").strip() or "modern"
    close_apps = a.get("CloseApplications", "yes").strip() or "yes"
    if update_mode:
        close_apps = "yes"   # 更新时正在运行的程序必须能自动关闭，否则文件被占用替换失败

    icon = cfg["icon"].strip()
    icon = a.get("SetupIconFile", "").strip() or icon
    if icon:
        # .iss 生成在临时目录，相对路径的图标必须先转绝对路径，否则 ISCC 找不到文件
        icon = _abspath(icon)

    lines = []
    lines.append("; 由「一键打包器」自动生成，可直接用 Inno Setup 打开修改")
    lines.append("[Setup]")
    lines.append('AppId=%s' % app_id)
    lines.append('AppName=%s' % name)
    lines.append('AppVersion=%s' % version)
    if publisher:
        lines.append('AppPublisher=%s' % publisher)
    lines.append('DefaultDirName=%s' % default_dir)
    if update_mode and cfg["dirpage"]:
        # 更新向导：老用户自动沿用原安装目录并跳过目录选择页；新用户仍显示（等同安装向导）
        lines.append('DisableDirPage=auto')
    else:
        lines.append('DisableDirPage=%s' % ("no" if cfg["dirpage"] else "yes"))
    lines.append('DisableProgramGroupPage=yes')
    lines.append('PrivilegesRequired=%s' % privileges)
    if update_mode:
        # 更新时沿用原安装目录、程序组和快捷方式任务选择，避免装出第二份
        lines.append('UsePreviousAppDir=yes')
        lines.append('UsePreviousGroup=yes')
        lines.append('UsePreviousTasks=yes')
    lines.append('Compression=%s' % compress)
    arch = cfg.get("arch", "跟随系统（推荐）")
    if arch == "64 位":
        lines.append('ArchitecturesInstallIn64BitMode=x64compatible')
        lines.append('ArchitecturesAllowed=x64compatible')
    elif arch == "跟随系统（推荐）":
        lines.append('ArchitecturesInstallIn64BitMode=x64compatible')
    lines.append('SolidCompression=yes')
    lines.append('WizardStyle=%s' % wizard_style)
    lines.append('CloseApplications=%s' % close_apps)
    lines.append('UninstallDisplayName=%s' % name)
    if uninstallable.lower() == "no":
        lines.append('Uninstallable=no')
    elif exe_name:
        disp_icon = a.get("UninstallDisplayIcon", "").strip()
        lines.append('UninstallDisplayIcon=%s' % (disp_icon or '{app}\\%s' % exe_name))
    if icon:
        lines.append('SetupIconFile=%s' % icon)
    lines.append('OutputDir=%s' % cfg["out"])
    lines.append('OutputBaseFilename=%s' % output_base(cfg))
    lines.append("")

    # 语言
    lang = cfg["lang"]
    if lang != "English":
        zh_isl = "ChineseSimplified.isl"
        found = False
        if inno_dir:
            found = (Path(inno_dir) / "Languages" / zh_isl).is_file()
        if lang == "简体中文" and not found and inno_dir:
            warnings.append("Inno Setup 目录下没找到 Languages\\ChineseSimplified.isl，已退回英文安装界面")
            lang = "English"
        elif lang == "多语言" and not found and inno_dir:
            warnings.append("没找到简体中文语言文件，多语言模式将只包含英文")
    lines.append("[Languages]")
    if lang == "English":
        lines.append('Name: "english"; MessagesFile: "compiler:Default.isl"')
    elif lang == "多语言":
        if inno_dir and (Path(inno_dir) / "Languages" / "ChineseSimplified.isl").is_file():
            lines.append('Name: "chinese"; MessagesFile: "compiler:Languages\\ChineseSimplified.isl"')
        lines.append('Name: "english"; MessagesFile: "compiler:Default.isl"')
    else:
        lines.append('Name: "chinese"; MessagesFile: "compiler:Languages\\ChineseSimplified.isl"')
    lines.append("")

    # 更新向导的标题 / 欢迎文案（新老用户统一走这个向导；老用户会在欢迎页看到数据保留说明）
    if update_mode:
        lines.append("[Messages]")
        if lang == "English":
            lines.append('SetupWindowTitle=Update Wizard - %1')
            lines.append('WelcomeLabel1=Welcome to the [name] Update Wizard')
            lines.append('WelcomeLabel2=This wizard will update [name/ver] to the latest version.%n%nExisting users: the previous installation folder is reused and all personal data (cards, settings, icons, backgrounds, audio, backups...) is kept untouched.%nNew users: this works like the normal installer and sets up a fresh copy.%n%nClick Next to continue, or Cancel to exit.')
            lines.append('FinishedHeadingLabel=Completing the [name] Update Wizard')
        else:
            lines.append('SetupWindowTitle=更新向导 - %1')
            lines.append('WelcomeLabel1=欢迎使用 [name] 更新向导')
            lines.append('WelcomeLabel2=本向导将把 [name/ver] 更新到最新版本。%n%n老用户：自动沿用原安装目录，并保留全部个人数据（卡片、设置、图标、背景、音频、备份等），不会覆盖或删除。%n新用户：按安装向导完成全新安装。%n%n点击“下一步”继续，或点击“取消”退出。')
            lines.append('FinishedHeadingLabel=完成 [name] 更新向导')
        lines.append("")

    # 快捷方式任务（无主程序 exe 时不生成，避免出现无效勾选框）
    if exe_name and (cfg["desktop"] or cfg["startmenu"]):
        lines.append("[Tasks]")
        if cfg["desktop"]:
            lines.append('Name: "desktopicon"; Description: "创建桌面快捷方式(&D)"')
        lines.append("")

    # 文件
    lines.append("[Files]")
    flags = ["ignoreversion"]
    extra_flags = a.get("_file_flags", "ignoreversion").strip()
    if extra_flags:
        flags = [f.strip() for f in extra_flags.split() if f.strip()]
        if "ignoreversion" not in flags:
            flags.append("ignoreversion")
    # excludes 已在上方统一计算并用于主程序排除检查
    excludes_part = ('; Excludes: "%s"' % ",".join(excludes)) if excludes else ""
    if cfg["is_dir"]:
        flags += ["recursesubdirs", "createallsubdirs"]
        lines.append('Source: "%s\\*"; DestDir: "{app}"; Flags: %s%s'
                     % (cfg["src"], " ".join(flags), excludes_part))
    else:
        lines.append('Source: "%s"; DestDir: "{app}"; Flags: %s'
                     % (cfg["src"], " ".join(flags)))
    for extra in (a.get("_extra_files", "") or "").split("|"):
        extra = extra.strip()
        if not extra:
            continue
        extra = _abspath(extra)
        if Path(extra).is_dir():
            lines.append('Source: "%s\\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion%s'
                         % (extra, excludes_part))
        else:
            # 额外单文件落到 {app} 根目录，同样受排除/更新保留规则约束，避免把 设置.json 等打进去覆盖老用户数据
            extra_name = os.path.basename(extra)
            if _excludes_match(extra_name, excludes):
                warnings.append(
                    "额外单文件 %s 命中排除/保留规则，已不打包以避免覆盖现有文件。" % extra)
                continue
            lines.append('Source: "%s"; DestDir: "{app}"; Flags: ignoreversion' % extra)
    lines.append("")

    # 快捷方式（没有可用主程序 exe 时不生成，避免坏快捷方式）
    icon_rows = []
    workdir = a.get("WorkingDir", "{app}").strip() or "{app}"
    comment = a.get("_icon_comment", "").strip()
    comment_part = ('; Comment: "%s"' % comment.replace('"', '""')) if comment else ""
    if exe_name and (cfg["desktop"] or cfg["startmenu"]):
        if cfg["desktop"]:
            icon_rows.append('Name: "{autodesktop}\\%s"; Filename: "{app}\\%s"; Tasks: desktopicon; WorkingDir: %s%s'
                             % (name, exe_name, workdir, comment_part))
        if cfg["startmenu"]:
            # 只用 {group}（开始菜单程序组）：同时写 {autoprograms} 会在开始菜单根和子文件夹各建一个同名快捷方式
            icon_rows.append('Name: "{group}\\%s"; Filename: "{app}\\%s"; WorkingDir: %s%s'
                             % (name, exe_name, workdir, comment_part))
    if icon_rows:
        lines.append("[Icons]")
        lines.extend(icon_rows)
        lines.append("")

    # 安装后运行
    if exe_name and a.get("_run_after", "关").strip().lower() in ("开", "on", "yes"):
        params = a.get("_run_params", "").strip()
        lines.append("[Run]")
        lines.append('Filename: "{app}\\%s"; Description: "运行 %s"; Flags: nowait postinstall skipifsilent%s'
                     % (exe_name, name, ('; Parameters: "%s"' % params.replace('"', '""')) if params else ""))
        lines.append("")

    # 注册表
    reg_data = a.get("ValueData", "").strip()
    if reg_data:
        root = a.get("Root", "HKCU").strip() or "HKCU"
        subkey = a.get("Subkey", "").strip()
        vname = a.get("ValueName", "").strip()
        vtype = a.get("ValueType", "string").strip() or "string"
        if subkey:
            lines.append("[Registry]")
            lines.append('Root: %s; Subkey: "%s"; ValueType: %s; ValueName: "%s"; ValueData: "%s"; Flags: uninsdeletevalue'
                         % (root, subkey.replace('"', '""'), vtype, vname.replace('"', '""'), reg_data.replace('"', '""')))
            lines.append("")

    return "\n".join(lines) + "\n", warnings

# ---------------------------------------------------------------- 主界面
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("一键打包器")
        self.geometry("720x760")
        self.minsize(680, 640)

        self.iscc = find_iscc()
        if self.iscc:
            self.inno_dir = Path(self.iscc).parent
        else:
            self.inno_dir = None

        # ---- 共享变量（简单模式与高级面板用同一变量，天然同步）
        self.v_name = tk.StringVar()
        self.v_version = tk.StringVar()
        self.v_publisher = tk.StringVar()
        self.v_icon = tk.StringVar()
        self.v_src = tk.StringVar()
        self.v_main_exe = tk.StringVar()   # 目录模式下的主程序（快捷方式/装完运行指向它）
        self.v_out = tk.StringVar()
        self.v_src_mode = tk.StringVar(value="file")
        self.v_desktop = tk.BooleanVar(value=True)
        self.v_startmenu = tk.BooleanVar(value=True)
        self.v_dirpage = tk.BooleanVar(value=True)
        self.v_update = tk.BooleanVar(value=False)   # 更新向导模式：保留用户数据 + 老用户原位更新
        self.v_compress = tk.StringVar(value="均衡")
        self.v_arch = tk.StringVar(value="跟随系统（推荐）")
        self.v_lang = tk.StringVar(value="简体中文")
        self._packing = False   # 正在打包标志，防止重复点击并发打包
        self._pack_started_at = None
        self._pack_phase = ""
        self._pack_status_base = ""
        # 打包线程与 UI 的通信队列：线程只投递"要做的事"，主线程统一执行，
        # 避免 tkinter 跨线程调用控件导致后台线程无声死亡（成功弹窗不出现）
        self.ui_queue = queue.Queue()
        self.after(100, self._poll_ui_queue)

        # ---- 高级面板变量
        self.adv_vars = {}
        for _, rows in ADV_GROUPS:
            for key, _desc, default in rows:
                if key is not None:
                    self.adv_vars[key] = tk.StringVar(value=default)

        self._build_style()
        self._build_ui()

        cfg = load_config()
        if cfg.get("out"):
            self.v_out.set(cfg["out"])
        if not self.iscc:
            self.after(500, self._ask_iscc)

    # ---------------- 样式
    def _build_style(self):
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except Exception:
            pass
        style.configure("TLabelframe", padding=6)
        style.configure("TLabelframe.Label", font=("Microsoft YaHei UI", 9))
        style.configure("TButton", padding=(10, 3))
        style.configure("Adv.TNotebook.Tab", padding=(14, 4))

    # ---------------- 界面
    def _build_ui(self):
        main = ttk.Frame(self, padding=12)
        main.pack(fill="both", expand=True)

        # 1 · 打包对象
        s1 = ttk.Labelframe(main, text=" 1 · 打包对象 ")
        s1.pack(fill="x", pady=(0, 8))
        row = ttk.Frame(s1); row.pack(fill="x", padx=6, pady=4)
        ttk.Radiobutton(row, text="单个程序", value="file",
                        variable=self.v_src_mode, command=self._on_mode_change).pack(side="left")
        ttk.Radiobutton(row, text="整个目录", value="dir",
                        variable=self.v_src_mode, command=self._on_mode_change).pack(side="left", padx=(12, 0))
        row2 = ttk.Frame(s1); row2.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Entry(row2, textvariable=self.v_src).pack(side="left", fill="x", expand=True)
        ttk.Button(row2, text="浏览…", width=8, command=self._browse_src).pack(side="left", padx=(6, 0))

        # 主程序行：仅「整个目录」模式显示（快捷方式需要一个真实存在的 exe 作目标）
        self.row_main = ttk.Frame(s1)
        ttk.Label(self.row_main, text="主程序：", font=("Microsoft YaHei UI", 9)).pack(side="left")
        ttk.Entry(self.row_main, textvariable=self.v_main_exe).pack(side="left", fill="x", expand=True, padx=4)
        ttk.Button(self.row_main, text="浏览…", width=8, command=self._browse_main).pack(side="left")

        self.hint_label = ttk.Label(s1, text="", foreground="#888",
                                    font=("Microsoft YaHei UI", 8))
        self.hint_label.pack(anchor="w", padx=6, pady=(0, 4))
        self._setup_drop()

        # 2 · 基本信息
        s2 = ttk.Labelframe(main, text=" 2 · 基本信息 ")
        s2.pack(fill="x", pady=(0, 8))
        grid = ttk.Frame(s2); grid.pack(fill="x", padx=6, pady=4)
        for c in range(3):
            grid.columnconfigure(c, weight=1)
        ttk.Label(grid, text="软件名").grid(row=0, column=0, sticky="w")
        ttk.Entry(grid, textvariable=self.v_name).grid(row=1, column=0, sticky="ew", padx=(0, 8))
        ttk.Label(grid, text="版本号").grid(row=0, column=1, sticky="w")
        ttk.Entry(grid, textvariable=self.v_version).grid(row=1, column=1, sticky="ew", padx=(0, 8))
        ttk.Label(grid, text="公司名（可选）").grid(row=0, column=2, sticky="w")
        ttk.Entry(grid, textvariable=self.v_publisher).grid(row=1, column=2, sticky="ew")
        row_icon = ttk.Frame(s2); row_icon.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Label(row_icon, text="安装包图标 .ico（可选，留空用默认图标）").pack(side="left")
        ttk.Entry(row_icon, textvariable=self.v_icon).pack(side="left", fill="x", expand=True, padx=6)
        ttk.Button(row_icon, text="浏览…", width=8, command=self._browse_icon).pack(side="left")

        # 3 · 打包规格
        s3 = ttk.Labelframe(main, text=" 3 · 打包规格 ")
        s3.pack(fill="x", pady=(0, 8))
        checks = ttk.Frame(s3); checks.pack(fill="x", padx=6, pady=(6, 2))
        for txt, var in (("桌面快捷方式", self.v_desktop),
                         ("开始菜单快捷方式", self.v_startmenu),
                         ("允许用户自选安装目录", self.v_dirpage),
                         ("更新向导（老用户原位更新并保留用户数据）", self.v_update)):
            ttk.Checkbutton(checks, text=txt, variable=var).pack(side="left", padx=(0, 14))
        opts = ttk.Frame(s3); opts.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Label(opts, text="压缩级别").pack(side="left")
        ttk.Combobox(opts, textvariable=self.v_compress, state="readonly", width=16,
                     values=["最快（体积大）", "均衡", "最强（体积最小，慢）"]).pack(side="left", padx=(4, 14))
        ttk.Label(opts, text="安装位数").pack(side="left")
        ttk.Combobox(opts, textvariable=self.v_arch, state="readonly", width=13,
                     values=["跟随系统（推荐）", "32 位", "64 位"]).pack(side="left", padx=(4, 14))
        ttk.Label(opts, text="安装包语言").pack(side="left")
        ttk.Combobox(opts, textvariable=self.v_lang, state="readonly", width=12,
                     values=["简体中文", "English", "多语言"]).pack(side="left", padx=4)
        ttk.Label(s3, text="位数说明：跟随系统=64 位系统装进 64 位目录、32 位系统装进 32 位目录；"
                           "64 位=只允许装在 64 位系统；32 位=总是装进 32 位目录。"
                           "更新向导=同 AppId 原位更新、自动排除用户数据（高级 → Files 的 _update_keep），新用户等同安装",
                  foreground="#888", font=("Microsoft YaHei UI", 8), wraplength=670,
                  justify="left").pack(anchor="w", padx=6, pady=(0, 4))

        # 4 · 输出目录
        s4 = ttk.Labelframe(main, text=" 4 · 输出目录 ")
        s4.pack(fill="x", pady=(0, 8))
        row4 = ttk.Frame(s4); row4.pack(fill="x", padx=6, pady=4)
        ttk.Entry(row4, textvariable=self.v_out).pack(side="left", fill="x", expand=True)
        ttk.Button(row4, text="浏览…", width=8, command=self._browse_out).pack(side="left", padx=(6, 0))

        # 高级面板
        self.adv_frame = ttk.Labelframe(main, text=" 高级设置 ")
        self._build_adv_panel()
        self.adv_frame.pack(fill="both", expand=True, pady=(0, 8))
        self.adv_frame.pack_forget()  # 初始隐藏；再次 pack 时用 before=日志框 保证位置正确

        # 状态栏：进度条 + 当前阶段/已用时
        statusf = ttk.Frame(main)
        statusf.pack(fill="x", pady=(0, 8))
        self.progress = ttk.Progressbar(statusf, mode="determinate", maximum=100)
        self.progress.pack(side="left", fill="x", expand=True)
        self.status_label = ttk.Label(statusf, text="空闲", width=34, anchor="e")
        self.status_label.pack(side="left", padx=(8, 0))
        self._pack_started_at = None
        self._pack_phase = ""

        # 日志
        logf = ttk.Labelframe(main, text=" 打包日志 ")
        logf.pack(fill="both", expand=True)
        self.log = scrolledtext.ScrolledText(logf, height=8, font=("Consolas", 9),
                                             state="disabled", wrap="word")
        self.log.pack(fill="both", expand=True, padx=4, pady=4)

        # 底部按钮
        foot = ttk.Frame(main); foot.pack(fill="x", pady=(8, 0))
        self.btn_adv = ttk.Button(foot, text="高级 ▾", command=self._toggle_adv)
        self.btn_adv.pack(side="left")
        ttk.Button(foot, text="打开输出目录", command=self._open_out).pack(side="left", padx=(8, 0))
        btn_pack = tk.Button(foot, text="开始打包", font=("Microsoft YaHei UI", 10, "bold"),
                             bg="#185FA5", fg="white", activebackground="#0C447C",
                             activeforeground="white", relief="flat", padx=24, pady=4,
                             cursor="hand2", command=self._do_pack)
        btn_pack.pack(side="right")
        self.btn_pack = btn_pack

    # ---------------- 高级面板
    def _build_adv_panel(self):
        nb = ttk.Notebook(self.adv_frame, style="Adv.TNotebook")
        nb.pack(fill="both", expand=True, padx=6, pady=6)
        for title, rows in ADV_GROUPS:
            f = ttk.Frame(nb, padding=8)
            nb.add(f, text=title)
            for key, desc, default in rows:
                if key is None:
                    lbl = ttk.Label(f, text="说明：" + desc, foreground="#888",
                                    font=("Microsoft YaHei UI", 8), wraplength=620, justify="left")
                    lbl.pack(fill="x", pady=(4, 8))
                    continue
                row = ttk.Frame(f); row.pack(fill="x", pady=(4, 0))
                lbl_name = ttk.Label(row, text=key, width=20,
                                     font=("Consolas", 9, "bold"), foreground="#185FA5")
                lbl_name.pack(side="left")
                ttk.Entry(row, textvariable=self.adv_vars[key]).pack(
                    side="left", fill="x", expand=True, padx=(8, 0))
                lbl_desc = ttk.Label(f, text=desc, foreground="#777",
                                     font=("Microsoft YaHei UI", 8), wraplength=620, justify="left")
                lbl_desc.pack(fill="x", pady=(0, 4))
            btns = ttk.Frame(f); btns.pack(fill="x", pady=(10, 0))
            ttk.Button(btns, text="查看生成的 .iss 脚本", command=self._show_script).pack(side="left")
            ttk.Button(btns, text="导出脚本…", command=self._export_script).pack(side="left", padx=(8, 0))

    def _toggle_adv(self):
        if self.adv_frame.winfo_ismapped():
            self.adv_frame.pack_forget()
            self.btn_adv.configure(text="高级 ▾")
            return
        # 展开时插到日志框上方
        logf = None
        for w in self.adv_frame.master.winfo_children():
            if isinstance(w, ttk.Labelframe) and str(w.cget("text")).strip() == "打包日志":
                logf = w
        if logf is not None:
            self.adv_frame.pack(fill="both", expand=True, pady=(0, 8), before=logf)
        else:
            self.adv_frame.pack(fill="both", expand=True, pady=(0, 8))
        self.btn_adv.configure(text="高级 ▴")

    # ---------------- 浏览
    def _browse_src(self):
        if self.v_src_mode.get() == "file":
            p = filedialog.askopenfilename(title="选择要打包的程序",
                                           filetypes=[("程序", "*.exe"), ("所有文件", "*.*")])
        else:
            p = filedialog.askdirectory(title="选择要打包的目录")
        if p:
            self.v_src.set(p)
            self._on_mode_change()

    def _on_mode_change(self):
        """切换单个程序/整个目录时：显示或隐藏主程序行，并自动探测主 exe"""
        if self.v_src_mode.get() == "dir":
            if not self.row_main.winfo_ismapped():
                self.row_main.pack(fill="x", padx=6, pady=(0, 2),
                                   after=self.row_main.master.winfo_children()[1])
            self._autodetect_main()
        else:
            self.row_main.pack_forget()
            self.v_main_exe.set("")
            if not self.v_name.get():
                p = self.v_src.get().strip()
                if p:
                    self.v_name.set(Path(p).stem)

    def _autodetect_main(self):
        """目录模式下自动探测主 exe：顶层恰好一个 exe 就自动填上"""
        src = self.v_src.get().strip().strip('"')
        if not src or not Path(src).is_dir():
            self.v_main_exe.set("")
            return
        exes = sorted(Path(src).glob("*.exe"))
        if len(exes) == 1:
            self.v_main_exe.set(str(exes[0]))
        elif len(exes) == 0:
            self.v_main_exe.set("")
        else:
            # 多个 exe 时不猜，留给用户手选
            if not self.v_main_exe.get().strip():
                self.hint_label.configure(
                    text="目录里有 %d 个 exe，请用「主程序」一栏选一个作为快捷方式目标" % len(exes))

    def _browse_main(self):
        src = self.v_src.get().strip().strip('"')
        p = filedialog.askopenfilename(title="选择主程序（快捷方式将指向它）",
                                       initialdir=src if src and Path(src).is_dir() else None,
                                       filetypes=[("程序", "*.exe"), ("所有文件", "*.*")])
        if p:
            self.v_main_exe.set(p)

    def _browse_icon(self):
        p = filedialog.askopenfilename(title="选择 .ico 图标",
                                       filetypes=[("图标", "*.ico"), ("所有文件", "*.*")])
        if p:
            self.v_icon.set(p)

    def _browse_out(self):
        p = filedialog.askdirectory(title="选择输出目录")
        if p:
            self.v_out.set(p)

    def _ask_iscc(self):
        if messagebox.askyesno("未找到 Inno Setup",
                               "没有检测到 Inno Setup（ISCC.exe）。\n\n"
                               "如果你已经安装，请手动指定它的位置；\n"
                               "如果还没安装，请先运行下载好的安装包。"):
            p = filedialog.askopenfilename(title="选择 ISCC.exe",
                                           filetypes=[("ISCC", "ISCC.exe"), ("所有文件", "*.*")])
            if p:
                self.iscc = p
                self.inno_dir = Path(p).parent
                cfg = load_config(); cfg["iscc"] = p; save_config(cfg)
                self.log_write("已设置 Inno Setup：" + p)
        else:
            self.log_write("提示：未设置 Inno Setup，打包前需要先安装。")

    # ---------------- 杂项
    def ui(self, fn):
        """线程安全地往主线程投递一个 UI 操作（由 _poll_ui_queue 在主线程执行）"""
        self.ui_queue.put(fn)

    def _poll_ui_queue(self):
        # 每轮最多执行 200 个任务，防止大批量日志一次性堵死主线程
        for _ in range(200):
            try:
                fn = self.ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:
                try:
                    self.log_write("界面更新出错：%s" % e)
                except Exception:
                    pass
        if self._pack_started_at is not None:
            elapsed = int(time.time() - self._pack_started_at)
            base = self._pack_status_base or "编译中"
            try:
                self.status_label.configure(text="%s · 已用时 %d 秒" % (base, elapsed))
            except Exception:
                pass
        try:
            self.after(100, self._poll_ui_queue)
        except Exception:
            pass  # 窗口已销毁，轮询自然结束

    def progress_start(self, phase="准备"):
        self._pack_started_at = time.time()
        self._pack_phase = phase
        self._pack_status_base = "编译中 · %s" % phase
        self.progress.stop()
        self.progress.config(mode="determinate", value=3)
        self.status_label.configure(text=self._pack_status_base)

    def progress_update(self, phase, pct=None, n_done=None, total=None):
        if phase:
            self._pack_phase = phase
        if pct is None:
            if str(self.progress.cget("mode")) != "indeterminate":
                self.progress.stop()
                self.progress.config(mode="indeterminate")
                self.progress.start(80)
            self._pack_status_base = "编译中 · %s" % phase
            if n_done is not None and total:
                self._pack_status_base = "编译中 · %s · 已压缩 %d/%d 个文件" % (phase, n_done, total)
        else:
            self.progress.stop()
            if str(self.progress.cget("mode")) != "determinate":
                self.progress.config(mode="determinate")
            self.progress.config(value=max(0, min(100, pct)))
            self._pack_status_base = "编译中 · %s · %d%%" % (phase, pct)
            if n_done is not None and total:
                self._pack_status_base = "编译中 · %s · %d%%（已压缩 %d/%d 个文件）" \
                    % (phase, pct, n_done, total)
        try:
            self.status_label.configure(text=self._pack_status_base)
        except Exception:
            pass

    def progress_done(self, ok):
        self.progress.stop()
        self.progress.config(mode="determinate", value=100 if ok else 0)
        elapsed = int(time.time() - self._pack_started_at) if self._pack_started_at else 0
        self.status_label.configure(text=("完成，用时 %d 秒" % elapsed) if ok else "失败")
        self._pack_started_at = None
        self._pack_phase = ""
        self._pack_status_base = ""

    def log_write_block(self, text):
        """批量写入编译输出：超长时只保留末尾 300 行，日志框总量封顶 2000 行，
        避免大目录编译的上万行日志把界面刷到未响应"""
        self.log.configure(state="normal")
        lines = text.rstrip().splitlines()
        if len(lines) > 300:
            text = "…（编译输出太长，已省略前 %d 行，只显示末尾）…\n" % (len(lines) - 300) \
                   + "\n".join(lines[-300:])
        self.log.insert("end", text + "\n")
        try:
            total = int(self.log.index("end-1c").split(".")[0])
            if total > 2000:
                self.log.delete("1.0", "%d.0" % (total - 1000))
        except Exception:
            pass
        self.log.see("end")
        self.log.configure(state="disabled")

    def log_write(self, text):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _open_out(self):
        out = self.v_out.get().strip()
        if out and Path(out).is_dir():
            os.startfile(out)
        else:
            messagebox.showinfo("提示", "输出目录不存在，请先选择一个有效目录。")

    # ---------------- 收集配置
    def _collect(self):
        """收集界面上的全部配置。返回 (cfg, adv) 或 None（弹窗说明原因）"""
        src = self.v_src.get().strip().strip('"')
        name = self.v_name.get().strip()
        out = self.v_out.get().strip().strip('"')
        # ISCC 按脚本所在目录（临时目录）解析相对路径，必须先转绝对路径；
        # 相对路径基于工具所在目录解析，不依赖启动时的当前目录
        if src:
            src = _abspath(src)
        if out:
            out = _abspath(out)
        if not src:
            messagebox.showwarning("缺少信息", "请先选择要打包的程序或目录。")
            return None
        if not Path(src).exists():
            messagebox.showwarning("路径无效", "打包对象不存在：\n" + src)
            return None
        if not name:
            messagebox.showwarning("缺少信息", "请填写软件名。")
            return None
        if not out:
            messagebox.showwarning("缺少信息", "请选择输出目录。")
            return None
        is_dir = Path(src).is_dir()
        if not is_dir and Path(src).suffix.lower() != ".exe":
            if not messagebox.askyesno("确认", "选的不是 .exe 文件，仍要继续吗？"):
                return None
        try:
            Path(out).mkdir(parents=True, exist_ok=True)
        except Exception as e:
            messagebox.showerror("输出目录错误", "无法创建输出目录：\n" + str(e))
            return None
        # 输出目录在打包目录内部（或相同）时，输出目录里的旧文件会被打进安装包
        if is_dir:
            try:
                Path(out).relative_to(Path(src))
                if not messagebox.askyesno(
                        "输出目录建议",
                        "输出目录在打包目录内部（或就是同一个目录）。\n"
                        "输出目录里的旧文件会被打进安装包，装完的软件里会多出这些文件。\n\n建议换一个输出目录。仍要继续吗？"):
                    return None
            except ValueError:
                pass  # 输出目录不在打包目录内，正常
        # 先读取快捷方式与安装后运行开关：全都关闭时纯数据目录无需主程序 exe
        desktop = self.v_desktop.get()
        startmenu = self.v_startmenu.get()
        adv = {k: v.get() for k, v in self.adv_vars.items()}
        run_after = adv.get("_run_after", "关").strip().lower() in ("开", "on", "yes")
        need_exe = bool(desktop or startmenu or run_after)
        exe_name, problem = resolve_main_exe(src, is_dir, self.v_main_exe.get(), need_exe=need_exe)
        if problem:
            messagebox.showwarning("需要选择主程序", problem)
            return None
        cfg = dict(name=name, version=self.v_version.get().strip(),
                   publisher=self.v_publisher.get().strip(), src=src, is_dir=is_dir,
                   exe_name=exe_name, icon=self.v_icon.get().strip(), out=out,
                   desktop=desktop, startmenu=startmenu,
                   dirpage=self.v_dirpage.get(), update=self.v_update.get(),
                   compress=self.v_compress.get(), lang=self.v_lang.get(),
                   arch=self.v_arch.get())
        return cfg, adv

    # ---------------- 打包
    def _do_pack(self):
        if self._packing:      # 正在打包时忽略重复点击
            return
        collected = self._collect()
        if not collected:
            return
        cfg, adv = collected
        if not self.iscc or not Path(self.iscc).is_file():
            self.iscc = find_iscc()
            if self.iscc:
                self.inno_dir = Path(self.iscc).parent
            else:
                self._ask_iscc()
                if not self.iscc or not Path(self.iscc).is_file():
                    return
        self._packing = True
        self.btn_pack.configure(state="disabled")
        self.progress_start("准备")
        self.log_write("=" * 46)
        self.log_write("开始打包：%s" % cfg["name"])
        threading.Thread(target=self._pack_thread, args=(cfg, adv), daemon=True).start()

    def _pack_thread(self, cfg, adv):
        tmp = None  # mkdtemp 若失败，finally 里不能引用未定义变量
        try:
            tmp = Path(tempfile.mkdtemp(prefix="packer_iss_"))
            script, warnings = build_script(cfg, adv, inno_dir=self.inno_dir)
            iss = tmp / "pack.iss"
            iss.write_text(script, encoding="utf-8-sig")
            for w in warnings:
                self.ui(lambda w=w: self.log_write("警告：" + w))
            self.ui(lambda: self.log_write("生成脚本完成，正在调用 Inno Setup 编译…"))
            # 流式读取 ISCC 输出：按"已压缩文件数/总文件数"实时推进度
            #（ISCC 在管道模式下不输出百分比，但每压缩一个文件打一行 Compressing: 文件名）
            self.ui(lambda: self.progress_start("生成脚本"))
            total_files = 1
            if cfg["is_dir"]:
                try:
                    total_files = count_source_files(cfg["src"], effective_excludes(cfg, adv)) or 1
                except Exception:
                    total_files = 1
            proc = subprocess.Popen([self.iscc, str(iss)],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            timed_out = []
            timer = threading.Timer(600.0, lambda: (proc.kill(), timed_out.append(True)))
            timer.start()
            out_tail = []                       # 保留末尾 400 行用于日志
            n_done = 0                          # 已压缩文件数
            last_ui = 0.0
            phase = "解析脚本"
            buf = ""                            # 跨 chunk 的残行缓冲，避免行/计数被截断漏算
            try:
                while True:
                    chunk = proc.stdout.read1(8192)
                    if not chunk:
                        break
                    text = chunk.decode("utf-8", "replace")
                    norm = text.replace("\r\n", "\n").replace("\r", "\n")
                    out_tail.extend(norm.split("\n"))
                    if len(out_tail) > 400:
                        del out_tail[:-400]
                    buf += norm
                    lines = buf.split("\n")
                    buf = lines.pop()
                    # 每个 chunk 都完整统计（不放在节流里），进度条才不会漏计文件
                    for line in lines:
                        if "Compressing:" in line:
                            n_done += 1
                        if "Compressing" in line or "Creating setup files" in line:
                            phase = "压缩文件"
                        elif "Successful compile" in line:
                            phase = "收尾"
                        elif "Parsing" in line or "Reading" in line:
                            phase = "解析脚本"
                    now = time.time()
                    if now - last_ui >= 0.5:    # 进度推送节流，每 0.5 秒最多一次
                        last_ui = now
                        if phase == "压缩文件" and total_files > 0:
                            shown = min(n_done, total_files)
                            pct_val = min(98, 10 + int(88 * shown / total_files))
                        elif phase == "收尾":
                            pct_val = 99
                        else:
                            pct_val = 5
                        shown_n = min(n_done, total_files)
                        self.ui(lambda p=pct_val, ph=phase, n=shown_n, t=total_files:
                                self.progress_update(ph, p, n, t))
            finally:
                timer.cancel()
            rc = proc.wait()
            if timed_out:
                raise RuntimeError(
                    "Inno Setup 编译超过 10 分钟仍未结束，已中止。"
                    "可能是要打包的文件非常大或被杀毒软件反复扫描，请稍后重试。")
            output = "\n".join(out_tail)
            if output.strip():
                # 整块一次性投递（内部自动截断），绝不能一行一个任务——
                # 大目录编译上万行日志会把主线程刷到未响应
                self.ui(lambda t=output.strip(): self.log_write_block(t))
            out_exe = Path(cfg["out"]) / (output_base(cfg) + ".exe")
            if rc == 0 and out_exe.is_file():
                self.ui(lambda: self.progress_done(True))
                self.ui(lambda: self.log_write("✓ 安装包已生成：" + str(out_exe)))
                self.ui(lambda: self.log_write("全部完成。卸载入口在控制面板「程序和功能」。"))
                self.ui(lambda: messagebox.showinfo("打包成功", "安装包已生成：\n" + str(out_exe)))
            elif rc == 0:
                # 编译成功但预期文件名没对上：把输出目录里最新的 exe 报出来，便于定位
                exes = sorted(Path(cfg["out"]).glob("*.exe"),
                              key=lambda p: p.stat().st_mtime, reverse=True)
                actual = exes[0] if exes else "（输出目录里没有任何 exe）"
                self.ui(lambda: self.progress_done(True))
                self.ui(lambda: self.log_write("编译成功，但产物名与预期不一致。输出目录里最新的 exe：%s" % actual))
                self.ui(lambda: messagebox.showinfo("打包成功", "编译成功，安装包在：\n" + str(actual)))
            else:
                err_lines = [l for l in output.splitlines() if "Error" in l or "错误" in l]
                brief = "\n".join(err_lines[:5]) if err_lines else "编译失败，详情见日志"
                self.ui(lambda: self.progress_done(False))
                self.ui(lambda: self.log_write("✗ 编译失败（返回码 %d）" % rc))
                self.ui(lambda: messagebox.showerror("打包失败", brief))
        except Exception as e:
            self.ui(lambda: self.progress_done(False))
            self.ui(lambda msg=str(e): self.log_write("✗ 出错：" + msg))
            self.ui(lambda msg=str(e): messagebox.showerror("出错", msg))
        finally:
            self._packing = False
            try:
                self.ui(lambda: self.btn_pack.configure(state="normal"))
            except Exception:
                pass
            try:
                import shutil
                shutil.rmtree(tmp, ignore_errors=True)
            except Exception:
                pass

    # ---------------- 查看 / 导出脚本
    def _script_text(self):
        collected = self._collect_for_script()
        if not collected:
            return None
        cfg, adv = collected
        script, warnings = build_script(cfg, adv, inno_dir=self.inno_dir)
        return script, warnings

    def _collect_for_script(self):
        """与 _collect 相同，但不做弹窗校验（只填上能拿到的）"""
        src = self.v_src.get().strip().strip('"')
        name = self.v_name.get().strip() or "我的应用"
        out = self.v_out.get().strip() or str(APP_DIR / "输出")
        if src:
            src = _abspath(src)
        out = _abspath(out)
        is_dir = Path(src).is_dir() if src else False
        exe_name = resolve_main_exe(src, is_dir, self.v_main_exe.get())[0] if src else None
        cfg = dict(name=name, version=self.v_version.get().strip(),
                   publisher=self.v_publisher.get().strip(), src=src, is_dir=is_dir,
                   exe_name=exe_name, icon=self.v_icon.get().strip(), out=out,
                   desktop=self.v_desktop.get(), startmenu=self.v_startmenu.get(),
                   dirpage=self.v_dirpage.get(), update=self.v_update.get(),
                   compress=self.v_compress.get(), lang=self.v_lang.get(),
                   arch=self.v_arch.get())
        adv = {k: v.get() for k, v in self.adv_vars.items()}
        return cfg, adv

    def _show_script(self):
        result = self._script_text()
        if not result:
            return
        script, _warnings = result
        win = tk.Toplevel(self)
        win.title("生成的 .iss 脚本（只读预览）")
        win.geometry("760x560")
        txt = scrolledtext.ScrolledText(win, font=("Consolas", 9), wrap="none")
        txt.insert("1.0", script)
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, padx=6, pady=6)

    def _export_script(self):
        result = self._script_text()
        if not result:
            return
        script, _warnings = result
        p = filedialog.asksaveasfilename(title="导出 .iss 脚本", defaultextension=".iss",
                                         filetypes=[("Inno Setup 脚本", "*.iss")])
        if p:
            Path(p).write_text(script, encoding="utf-8-sig")
            self.log_write("脚本已导出：" + p)

    # ---------------- 拖拽支持：装了 tkinterdnd2 就支持拖入，没装自动降级为提示
    def _setup_drop(self):
        try:
            from tkinterdnd2 import TkinterDnD
            TkinterDnD._require(self)
            self.drop_target_register("DND_Files")
            self.bind("<<DropFile>>", self._on_drop)
            self.hint_label.configure(text="提示：也可以直接把文件/文件夹拖到这个窗口上")
        except Exception:
            self.hint_label.configure(text="提示：可手动输入路径，或点击「浏览…」选择")

    def _on_drop(self, event):
        data = (event.data or "").strip()
        if not data:
            return
        # 拖入多个时取第一个；带大括号的是含空格路径
        if data.startswith("{") and "}" in data:
            p = data[1:data.index("}")]
        else:
            p = data.split("}")[0].split(" {")[0].strip()
        if p:
            self.v_src.set(p)
            self.v_src_mode.set("dir" if Path(p).is_dir() else "file")
            self._on_mode_change()


# ---------------------------------------------------------------- 自测
def selftest():
    """命令行自测：构造样例 -> 生成脚本 -> 真实编译，验证全链路"""
    iscc = find_iscc()
    if not iscc:
        print("[FAIL] 未找到 ISCC.exe")
        return 1
    print("[OK] ISCC:", iscc)
    tmp = Path(tempfile.mkdtemp(prefix="packer_selftest_"))
    src = tmp / "样例 软件"          # 故意带空格，测中文空格路径
    (src / "data").mkdir(parents=True)
    (src / "样例 软件.exe").write_bytes(b"MZ" + b"\x00" * 100)
    (src / "data" / "readme.txt").write_text("测试数据", encoding="utf-8")
    out = tmp / "输出 目录"
    out.mkdir(parents=True)
    cfg = dict(name="样例软件", version="1.2.3", publisher="测试公司",
               src=str(src), is_dir=True, exe_name="样例 软件.exe", icon="",
               out=str(out), desktop=True, startmenu=True, dirpage=True,
               compress="均衡", lang="简体中文",
               arch="跟随系统（推荐）")
    adv = {k: v for _, rows in ADV_GROUPS for k, _d, v in rows if k is not None}
    # 更新向导模式自测
    s_up = build_script(dict(cfg, update=True), adv, inno_dir=str(Path(iscc).parent))[0]
    ok_up = (
        "UsePreviousAppDir=yes" in s_up
        and "UsePreviousTasks=yes" in s_up
        and "DisableDirPage=auto" in s_up
        and "更新向导" in s_up
        and output_base(dict(cfg, update=True)).endswith("-更新向导")
        and "程序列表.json" in s_up
    )
    if ok_up:
        print("[OK] 更新向导模式脚本生成")
    else:
        print("[FAIL] 更新向导模式脚本生成")
        return 1
    script, warnings = build_script(cfg, adv, inno_dir=str(Path(iscc).parent))
    for w in warnings:
        print("[WARN]", w)
    iss = tmp / "pack.iss"
    iss.write_text(script, encoding="utf-8-sig")
    print("[..] 编译中…")
    r = subprocess.run([iscc, str(iss)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=600)
    target = out / "样例软件-1.2.3.exe"
    if r.returncode == 0 and target.is_file():
        print("[OK] 安装包生成成功:", target, "(%.1f KB)" % (target.stat().st_size / 1024))
    else:
        print("[FAIL] 编译失败，输出：")
        print((r.stdout or "") + (r.stderr or ""))
        return 1
    cfg64 = dict(cfg); cfg64["arch"] = "64 位"
    s64, _ = build_script(cfg64, adv, inno_dir=str(Path(iscc).parent))
    if "ArchitecturesInstallIn64BitMode=x64compatible" in s64 \
            and "ArchitecturesAllowed=x64compatible" in s64:
        print("[OK] 位数选项（64 位）生效")
    else:
        print("[FAIL] 位数选项未生效")
        return 1
    # 主程序识别回归测试（目录模式的快捷方式目标）
    ok1, _ = resolve_main_exe(str(src), True, "")          # 顶层恰好 1 个 exe -> 自动识别
    if ok1 == "样例 软件.exe":
        print("[OK] 目录模式自动识别主程序")
    else:
        print("[FAIL] 目录模式自动识别主程序失败：%r" % ok1)
        return 1
    (src / "b.exe").write_bytes(b"MZ" + b"\x00" * 10)
    ok2, p2 = resolve_main_exe(str(src), True, "")         # 2 个 exe -> 拦截并提示
    (src / "b.exe").unlink()
    if ok2 is None and p2 and "主程序" in p2:
        print("[OK] 多 exe 目录正确拦截并提示选择主程序")
    else:
        print("[FAIL] 多 exe 目录未拦截")
        return 1
    empty = tmp / "空目录"; empty.mkdir()
    ok3, p3 = resolve_main_exe(str(empty), True, "")       # 无 exe -> 拦截
    if ok3 is None and p3 and "没有找到" in p3:
        print("[OK] 无 exe 目录正确拦截")
    else:
        print("[FAIL] 无 exe 目录未拦截")
        return 1
    s_noicon, _w2 = build_script(dict(cfg, exe_name=None, desktop=True, startmenu=True),
                                 adv, inno_dir=str(Path(iscc).parent))
    if "[Icons]" not in s_noicon and "[Tasks]" not in s_noicon:
        print("[OK] 无主程序时不生成快捷方式段")
    else:
        print("[FAIL] 无主程序时仍生成快捷方式段")
        return 1
    if "UninstallDisplayIcon={app}\\样例 软件.exe" in "\n".join(
            (build_script(dict(cfg, exe_name="样例 软件.exe"), adv)[0]).splitlines()):
        print("[OK] 卸载图标自动指向主程序")
    else:
        print("[FAIL] 卸载图标未生成")
        return 1
    print("[OK] 自测通过")
    return 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    app = App()
    app.mainloop()
