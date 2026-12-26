# -*- coding: utf-8 -*-
"""
一键生成 Zeray-CardDock「更新向导」安装包
==========================================
双击或命令行运行即可，不需要打开图形界面：
  - 老用户（装过同 AppId 的安装向导）：原位更新程序文件与前端，保留卡片/设置/图标/背景/音乐等全部个人数据；
  - 新用户（没用过安装向导）：走正常安装向导流程，等同全新安装。

路径全部自适应脚本所在位置（不硬编码盘符/用户名），换电脑也能用：
  - 源码目录查找顺序：命令行 --src > config.json 里记的 update_src > 自动探测常见相邻目录 > 弹窗手选。
  - Inno Setup 编译器：用 packer.find_iscc() 自动检测，找不到时弹窗手选 ISCC.exe 并记住。

用法示例：
  python 一键生成更新向导.py
  python 一键生成更新向导.py --src "D:\\路径\\Zeray-CardDock" --out "D:\\输出目录"
  python 一键生成更新向导.py --no-pause        # 自动化调用时不暂停等按键
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

try:
    import packer
except Exception as exc:
    print(f"[错误] 无法加载同目录下的 packer.py：{exc}")
    sys.exit(2)


def _load_cfg() -> dict:
    return packer.load_config() or {}


def _save_cfg(extra: dict) -> None:
    cfg = _load_cfg()
    cfg.update(extra)
    try:
        packer.save_config(cfg)
    except Exception as exc:
        print(f"[提示] 保存 config.json 失败（不影响本次打包）：{exc}")


def find_source_dir(explicit: str = "") -> Path | None:
    """查找 Zeray-CardDock 源目录（必须含 main.py 和 dist/index.html）。"""
    def ok(p: Path) -> bool:
        return (p / "main.py").is_file() and (p / "Zeray-CardDock.exe").is_file()

    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    saved = _load_cfg().get("update_src", "")
    if saved:
        candidates.append(Path(saved))
    # 常见相邻布局：一键打包器/../../Zeray-CardDock、一键打包器/../Zeray-CardDock 等
    for depth in (1, 2, 3):
        if len(HERE.parents) >= depth:
            candidates.append(HERE.parents[depth - 1] / "Zeray-CardDock")
            candidates.append(HERE.parents[depth - 1] / "Zeray-CardDock" / "Zeray-CardDock")
    for c in candidates:
        try:
            if ok(c):
                return c.resolve()
        except OSError:
            continue
    # 都找不到：弹窗让用户选一次（记住路径供下次双击使用）
    try:
        from tkinter import filedialog, Tk
        root = Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        chosen = filedialog.askdirectory(title="请选择 Zeray-CardDock 程序目录（含 main.py 和 Zeray-CardDock.exe）")
        root.destroy()
        if chosen and ok(Path(chosen)):
            return Path(chosen).resolve()
    except Exception:
        pass
    return None


def find_iscc_with_prompt() -> str | None:
    found = packer.find_iscc()
    if found and Path(found).is_file():
        return found
    try:
        from tkinter import filedialog, Tk
        root = Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        chosen = filedialog.askopenfilename(
            title="未自动找到 Inno Setup 编译器，请选择 ISCC.exe",
            filetypes=[("Inno Setup 编译器", "ISCC.exe"), ("所有文件", "*.*")],
        )
        root.destroy()
        if chosen and Path(chosen).is_file():
            _save_cfg({"iscc": chosen})
            return chosen
    except Exception:
        pass
    return None


STAGING_IGNORE_DIRS = {
    ".git", "node_modules", "__pycache__", ".webview_data", ".webview_data_fallback",
    "library", "icons", "backgrounds", "wallpapers", "audio", "backups", "thumbnails",
}
STAGING_IGNORE_FILES = {
    "程序列表.json", "设置.json", "窗口设置.json", "启动统计.json", "程序图标.ico",
}


def make_clean_staging(src: Path) -> Path:
    """复制纯程序文件到临时目录并返回父目录（程序根为其下 app/ 子目录）。"""
    import shutil
    root = Path(tempfile.mkdtemp(prefix="zcd_clean_stage_"))
    staging = root / "app"

    # 只在程序根目录排除用户数据；子目录（如 dist/backgrounds）里的同名目录是程序资源，不能忽略
    def ignore(cur_dir, names):
        rel = Path(cur_dir).resolve().relative_to(src.resolve())
        out = []
        for n in names:
            if n in (".git", "__pycache__", "node_modules"):
                out.append(n)
            elif not rel.parts and (n in STAGING_IGNORE_DIRS or n in STAGING_IGNORE_FILES):
                out.append(n)
            elif n.lower().endswith(".log"):
                out.append(n)
        return out

    shutil.copytree(src, staging, ignore=ignore)
    return root


def main() -> int:
    ap = argparse.ArgumentParser(description="一键生成 Zeray-CardDock 更新向导")
    ap.add_argument("--src", default="", help="Zeray-CardDock 源目录路径（含最新 main.py 和 dist）")
    ap.add_argument("--out", default="", help="输出目录（默认：一键打包器\\输出）")
    ap.add_argument("--setup", action="store_true", help="生成普通安装包（Setup）而不是更新向导")
    ap.add_argument("--both", action="store_true", help="同时生成普通安装包（Setup）和更新向导")
    ap.add_argument("--no-pause", action="store_true", help="结束后不暂停（供脚本调用）")
    args = ap.parse_args()

    print("=" * 60)
    print("  Zeray-CardDock 更新向导 · 一键生成")
    print("=" * 60)

    src = find_source_dir(args.src)
    if src is None:
        print("[错误] 找不到 Zeray-CardDock 源目录（需包含 main.py 和 Zeray-CardDock.exe）。")
        print("       请用 --src \"目录路径\" 指定后重试。")
        return 2
    out_dir = Path(args.out).resolve() if args.out else (HERE / "输出")
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"[错误] 无法创建输出目录：{out_dir}\n{exc}")
        return 2

    iscc = find_iscc_with_prompt()
    if not iscc:
        print("[错误] 未找到 Inno Setup（ISCC.exe）。请先安装 Inno Setup 7，或运行 innosetup-7.1.1-x64.exe。")
        return 2

    # 从 package.json 读取真实版本号（读不到回退 2.5.5）
    version = "2.5.5"
    try:
        pkg = json.loads((src / "package.json").read_text(encoding="utf-8-sig"))
        if pkg.get("version"):
            version = str(pkg["version"])
    except Exception:
        pass

    icon_file = src / "Zeray女仆装.ico"
    icon = str(icon_file) if icon_file.is_file() else ""
    main_exe = src / "Zeray-CardDock.exe"
    if not main_exe.is_file():
        print(f"[错误] 主程序不存在：{main_exe}")
        return 2

    modes = [False, True] if args.both else [False] if args.setup else [True]
    _save_cfg({"update_src": str(src)})
    rc_all = 0

    for update_flag in modes:
        stage_root = make_clean_staging(src)
        staging = stage_root / "app"
        tmp = Path(tempfile.mkdtemp(prefix="zcd_update_iss_"))
        try:
            cfg = {
                "name": "Zeray-CardDock",
                "version": version,
                "publisher": "",
                "src": str(staging),
                "is_dir": True,
                "exe_name": "Zeray-CardDock.exe",
                "icon": icon,
                "out": str(out_dir),
                "desktop": True,
                "startmenu": True,
                "dirpage": True,
                "update": update_flag,
                "compress": "均衡",
                "lang": "简体中文",
                "arch": "跟随系统（推荐）",
            }
            adv = {k: v for _, rows in packer.ADV_GROUPS for k, _d, v in rows if k is not None}
            adv["PrivilegesRequired"] = "lowest"

            script, warnings = packer.build_script(cfg, adv, inno_dir=str(Path(iscc).parent))
            for w in warnings:
                print(f"[警告] {w}")

            iss_name = "update.iss" if update_flag else "setup.iss"
            iss_path = tmp / iss_name
            iss_path.write_text(script, encoding="utf-8-sig")
            out_iss = out_dir / ("Zeray-CardDock-更新向导.iss" if update_flag else "Zeray-CardDock-安装包.iss")
            out_iss.write_text(script, encoding="utf-8-sig")

            print(f"[信息] 源目录：{src}（干净暂存编译）")
            print(f"[信息] 版本：{version}  模式：{'更新向导' if update_flag else '普通安装包'}  AppId：Zeray-CardDock  权限：lowest（免管理员）")
            print("[信息] 正在调用 Inno Setup 编译（压缩较大文件时请稍候）…")

            proc = subprocess.run(
                [iscc, str(iss_path)],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=900,
            )
            if proc.returncode != 0:
                print("[错误] Inno Setup 编译失败，末尾输出：")
                lines = ((proc.stdout or "") + (proc.stderr or "")).splitlines()
                for ln in lines[-30:]:
                    print("  " + ln)
                rc_all = 1
                continue

            target = out_dir / f"{packer.output_base(cfg)}.exe"
            if not target.is_file():
                print(f"[错误] 编译返回成功但未找到产物：{target}")
                rc_all = 1
                continue
            size_mb = target.stat().st_size / (1024 * 1024)
            label = "更新向导" if update_flag else "普通安装包"
            print(f"[成功] {label}已生成：{target}（{size_mb:.1f} MB）")
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.rmtree(stage_root, ignore_errors=True)

    if args.both:
        print("[说明] 更新向导：老用户原位保留数据升级，新用户等同全新安装；普通安装包：纯净全新安装。")
    else:
        print("[说明] 老用户双击会沿用原安装目录并保留全部个人数据；新用户双击等同普通安装向导。" if not args.setup else "[说明] 普通安装包：全新纯净安装，不含打包者个人数据。")
    return rc_all


if __name__ == "__main__":
    code = main()
    if "--no-pause" not in sys.argv:
        try:
            input("\n按回车键关闭窗口…")
        except EOFError:
            pass
    sys.exit(code)
