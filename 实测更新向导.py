# -*- coding: utf-8 -*-
"""
Zeray-CardDock「更新向导」全链路真实安装实测
==============================================
验证用户提出的两条硬要求：
  场景一：已经使用过安装向导的老用户 -> 跑更新向导不丢任何个人数据，程序文件更新为新版本，不装出第二份；
  场景二：从未用过安装向导的新用户   -> 跑同一个更新向导直接等于全新安装效果（文件齐全、不带打包者隐私数据、可初始化运行）。

安全措施：
  - 开始前若检测到注册表已有正式版 Zeray-CardDock 安装记录，自动改用独立测试 AppId 现场编译测试包，绝不覆盖真实安装；
  - 未检测到正式安装记录时，直接测试交付目录里真实的「Zeray-CardDock-版本-更新向导.exe」本体（含默认安装路径实测）；
  - 所有测试文件放系统临时目录独立子目录；所有安装一律加 /NOICONS 不建桌面/开始菜单图标；
  - 测试结束执行真实卸载并清理测试目录与测试进程；自检清单逐项打印 PASS/FAIL。

用法：
  python 实测更新向导.py                # 跑完全部实测（若直接双击跑完会暂停等按键）
  python 实测更新向导.py --no-pause     # 自动化运行不暂停
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import winreg
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import packer  # noqa: E402

PASS_LIST = []
FAIL_LIST = []
PROCS_TO_KILL = []


def check(name: str, cond: bool, detail: str = "") -> None:
    if cond:
        PASS_LIST.append(name)
        print(f"  [PASS] {name}")
    else:
        FAIL_LIST.append((name, detail))
        print(f"  [FAIL] {name} | {detail}")


def sha256_of(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def find_installed_keys(name_sub: str = "Zeray-CardDock"):
    hits = []
    for hive, sub in (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ):
        for view in (0, winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                key = winreg.OpenKeyEx(hive, sub, 0, winreg.KEY_READ | view)
            except OSError:
                continue
            with key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        sub_name = winreg.EnumKey(key, i)
                        sk = winreg.OpenKeyEx(hive, sub + "\\" + sub_name, 0, winreg.KEY_READ | view)
                        with sk:
                            try:
                                dn = winreg.QueryValueEx(sk, "DisplayName")[0]
                            except OSError:
                                continue
                            if name_sub.lower() in str(dn).lower():
                                vals = {}
                                for v in ("InstallLocation", "UninstallString", "Inno Setup: App Path", "DisplayVersion"):
                                    try:
                                        vals[v] = winreg.QueryValueEx(sk, v)[0]
                                    except OSError:
                                        pass
                                hits.append((sub_name, vals))
                    except OSError:
                        continue
    # 去重（同一子键可能被 32/64 view 重复枚举）
    dedup = {}
    for k, v in hits:
        dedup[k] = v
    return dedup


def del_test_uninstall_key(sub_key_name: str) -> None:
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER,
                         r"Software\Microsoft\Windows\CurrentVersion\Uninstall\\" + sub_key_name)
    except OSError:
        pass


def compile_package(src_dir: Path, out_dir: Path, update: bool, name: str, version: str,
                    icon: str = "", app_id: str = "") -> Path:
    iscc = packer.find_iscc()
    if not iscc:
        raise RuntimeError("找不到 ISCC.exe")
    cfg = dict(
        name=name, version=version, publisher="Zeray Test", src=str(src_dir), is_dir=True,
        exe_name="Zeray-CardDock.exe", icon=icon, out=str(out_dir), desktop=True, startmenu=True,
        dirpage=True, update=update, compress="最快（体积大）", lang="English", arch="跟随系统（推荐）",
    )
    adv = {k: v for _, rows in packer.ADV_GROUPS for k, _d, v in rows if k is not None}
    adv["PrivilegesRequired"] = "lowest"
    if app_id:
        adv["AppId"] = app_id
    script, warns = packer.build_script(cfg, adv, inno_dir=str(Path(iscc).parent))
    iss = Path(tempfile.mkdtemp(prefix="upd_test_iss_")) / "p.iss"
    iss.write_text(script, encoding="utf-8-sig")
    r = subprocess.run([iscc, str(iss)], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    shutil.rmtree(iss.parent, ignore_errors=True)
    if r.returncode != 0:
        raise RuntimeError("ISCC 编译失败：\n" + (r.stdout or "")[-2000:])
    target = out_dir / f"{packer.output_base(cfg)}.exe"
    if not target.is_file():
        raise RuntimeError(f"编译未产出预期文件：{target}")
    return target


def run_inno_silent(exe_path: Path, log_path: Path, install_dir: Path | None = None) -> int:
    cmd = [str(exe_path), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS", f"/LOG={log_path}"]
    if install_dir is not None:
        cmd.append("/DIR=" + str(install_dir))
    r = subprocess.run(cmd, capture_output=True, timeout=600)
    time.sleep(1.0)  # Inno 异步收尾（卸载器自替换/写注册表）缓冲
    return r.returncode


def run_post_install_check(install_dir: Path, expect_cards_token: str | None) -> tuple[bool, str]:
    """在指定安装目录外用 Python 3.12 真实 import 安装后的 main.py 做非 GUI 自检（含真实静态 HTTP 服务请求）。"""
    code = r'''
import importlib.util, json, sys, threading, urllib.request
from pathlib import Path

inst = Path(r"%s")
sys.path.insert(0, str(inst))
spec = importlib.util.spec_from_file_location("zcd_installed_main", str(inst / "main.py"))
m = importlib.util.module_from_spec(spec)
sys.modules["zcd_installed_main"] = m
spec.loader.exec_module(m)
m.log = lambda *a, **k: None

assert m.APP_DIR.resolve() == inst.resolve(), f"APP_DIR 不正确: {m.APP_DIR}"
has_api = hasattr(m.Api, "read_main_log") and hasattr(m.Api, "set_hotkey_suspended")
assert has_api, "安装的 main.py 不含本轮新接口（不是最新后端）"

expect = %s
if expect is not None:
    txt = m.Api.load_app_data(m.Api.__new__(m.Api), "launchers")
    data = json.loads(txt) if txt else {}
    assert expect in json.dumps(data, ensure_ascii=False), "老用户卡片数据未能被后端正确读取"

# 验证自动创建用户数据目录（全新安装下首次调用也能自建）
bg_dir = m._user_backgrounds_dir()
assert bg_dir.is_dir(), "backgrounds 目录未能就绪"

# 起真实静态服务验证 dist 可访问且为新构建（非 OLD_DIST 标记）
httpd = m.start_static_server(inst / "dist", 0)
port = httpd.server_address[1]
t = threading.Thread(target=httpd.serve_forever, daemon=True)
t.start()
try:
    html = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode("utf-8", errors="replace")
    assert "OLD_DIST_MARKER" not in html, "服务返回的还是旧标记页面"
    assert 'src="/assets/' in html or "/assets/index-" in html, "返回的不是真实前端 index.html: " + html[:200]
finally:
    httpd.shutdown()
    httpd.server_close()
print("RUNTIME_CHECK_OK")
''' % (str(install_dir), repr(expect_cards_token),)

    # 优先使用有 pywebview 的 Python 3.12
    py_candidates = [
        r"C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe",
        sys.executable,
    ]
    for py in py_candidates:
        if not Path(py).is_file():
            continue
        r = subprocess.run([py, "-B", "-c", code], capture_output=True, text=True, timeout=90,
                           cwd=str(install_dir.parent))
        if r.returncode == 0 and "RUNTIME_CHECK_OK" in r.stdout:
            return True, "运行自检通过（APP_DIR / 新后端接口 / 数据读取 / 静态服务返回新前端）"
        # 缺 webview 之类仅 import 失败的继续尝试下一个解释器；其它断言失败记录原因
        last_err = (r.stderr or r.stdout)[-500:]
    return False, last_err


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-pause", action="store_true")
    args = ap.parse_args()

    print("=" * 68)
    print("  Zeray-CardDock 更新向导 · 真实安装全链路实测")
    print("=" * 68)

    work = Path(tempfile.mkdtemp(prefix="zcd_upd_e2e_"))
    procs_started = []
    reg_appid_key = "Zeray-CardDock_is1"
    used_formal_pkg = False
    formal_update_exe = None

    # 找出交付的正式更新包
    out_dir = HERE / "输出"
    candidates = sorted(out_dir.glob("Zeray-CardDock-*-更新向导.exe"), key=lambda p: p.stat().st_mtime, reverse=True)
    if candidates:
        formal_update_exe = candidates[0]

    # 检查本机是否已有正式安装（决定用正式 AppId 还是测试专用 AppId）
    existing_keys = find_installed_keys("Zeray-CardDock")
    existing_official = any(k == "Zeray-CardDock_is1" or "CardDock" in k for k in existing_keys)

    if formal_update_exe and not existing_official:
        used_formal_pkg = True
        app_id = "Zeray-CardDock"
        update_exe = formal_update_exe
        print(f"[模式] 本机无正式安装记录，直接实测交付包本体：{update_exe.name}")
        print(f"       文件大小 {update_exe.stat().st_size / (1024*1024):.1f} MB，正式 AppId={app_id}")
    else:
        app_id = "Zeray-CardDock-UpdSelfTest"
        reg_appid_key = app_id + "_is1"
        print(f"[模式] 检测到已有正式安装或缺交付包，自动改用隔离测试 AppId={app_id} 编译测试包（不碰真实安装）")

    default_autopf_dir = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Zeray-CardDock"
    autopf_existed_before = default_autopf_dir.exists()
    if autopf_existed_before and used_formal_pkg:
        print("[警告] 默认目录已存在但注册表无安装记录，默认目录场景将改用临时 /DIR 避免触碰已有目录")

    unins_reg_base = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"

    try:
        # ---------- 准备「老版本安装源」（干净的旧代码目录，不含私人数据）----------
        proj_src = None
        for cand in (HERE.parents[1] / "Zeray-CardDock", formal_update_exe and Path(packer.load_config().get("update_src", ""))):
            if cand and Path(cand).is_dir() and (Path(cand) / "main.py").is_file():
                proj_src = Path(cand).resolve()
                break
        assert proj_src is not None, "找不到 Zeray-CardDock 源目录构造老版本样例"

        old_src = work / "old_version_src"
        ignore = shutil.ignore_patterns(
            ".git", "node_modules", "__pycache__", ".webview_data", "backups", "thumbnails",
            "*.log", "程序列表.json", "设置.json", "窗口设置.json", "启动统计.json", "程序图标.ico",
            "library", "icons", "backgrounds", "wallpapers", "audio",
        )
        shutil.copytree(proj_src, old_src, ignore=ignore)

        # 用 git HEAD 的旧 main.py 作为老版本后端（未含本轮修复），并写入明确版本标记
        git_show = subprocess.run(["git", "-C", str(proj_src), "show", "HEAD:main.py"],
                                  capture_output=True, timeout=30)
        assert git_show.returncode == 0, "git show HEAD:main.py 失败"
        (old_src / "main.py").write_bytes(git_show.stdout + b"\n# OLD_MAIN_MARKER_V254\n")
        (old_src / "reflect.py").write_bytes(
            subprocess.run(["git", "-C", str(proj_src), "show", "HEAD:reflect.py"], capture_output=True, check=True).stdout
        )
        (old_src / "dist" / "index.html").write_text(
            '<!doctype html><html><body>OLD_DIST_MARKER</body></html>', encoding="utf-8"
        )
        old_src.mkdir(exist_ok=True)

        if used_formal_pkg:
            # 用与交付包一致的正式 AppId、正式参数（普通模式非更新向导）编译老版本安装包
            old_pkg = compile_package(old_src, work / "pkg_old", update=False, name="Zeray-CardDock",
                                      version="2.5.0", icon=str(proj_src / "Zeray女仆装.ico"))
            print(f"[准备] 老版本普通安装向导已编译：{old_pkg.name}（AppId=Zeray-CardDock）")
        else:
            old_pkg = compile_package(old_src, work / "pkg_old", update=False, name="Zeray-CardDock",
                                      version="2.5.0", icon=str(proj_src / "Zeray女仆装.ico"), app_id=app_id)
            update_exe = compile_package(proj_src, work / "pkg_new", update=True, name="Zeray-CardDock",
                                         version="2.5.5", icon=str(proj_src / "Zeray女仆装.ico"), app_id=app_id)

        # =====================================================================
        # 场景一：老安装用户用更新向导升级，不丢任何数据、不装出第二份
        # =====================================================================
        print("\n──── 场景一：已用安装向导的老用户 → 更新向导原位升级 ────")
        old_install_dir = work / "老用户的安装目录"
        rc = run_inno_silent(old_pkg, work / "old_install.log", install_dir=old_install_dir)
        check("1.1 老版本普通安装向导成功安装到指定目录", rc == 0 and (old_install_dir / "main.py").is_file(),
              f"rc={rc}, log={(work / 'old_install.log').read_text(encoding='utf-8', errors='replace')[-400:] if (work / 'old_install.log').is_file() else ''}")
        check("1.2 确认初始安装的是旧版后端标记", "OLD_MAIN_MARKER_V254" in (old_install_dir / "main.py").read_text(encoding="utf-8", errors="replace"))

        # 写入全套真实形态的用户数据（内容随机生成，记 SHA256）
        token = "USER_CARD_TOKEN_" + uuid.uuid4().hex[:8]
        user_files: dict[str, Path] = {}

        def write_user(rel: str, content: bytes) -> None:
            p = old_install_dir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(content)
            user_files[rel] = p

        write_user("程序列表.json", json.dumps({"marker": token, "pages": [{"name": "用户游戏库", "tabs": []}]}, ensure_ascii=False).encode("utf-8"))
        write_user("设置.json", json.dumps({"theme": "user-custom-theme-" + token, "volume": 0.37}, ensure_ascii=False).encode("utf-8"))
        write_user("窗口设置.json", json.dumps({"closeBehavior": "minimize"}, ensure_ascii=False).encode("utf-8"))
        write_user("启动统计.json", json.dumps({"count": 98765, "tag": token}, ensure_ascii=False).encode("utf-8"))
        write_user("程序图标.ico", os.urandom(2048))
        write_user("main.log", ("user log line\n" * 100).encode("utf-8"))

        for d, names in [
            ("audio", ["我喜欢的歌1.mp3", "custom_audio_hash.mp3"]),
            ("backgrounds", ["my_bg_video.mp4", "my_bg_pic.png"]),
            ("wallpapers", ["downloaded_wallpaper.mp4"]),
            ("icons", ["custom_exe_icon.png", "user_picked.ico"]),
            ("library", ["用户工具A/app.exe", "用户工具A/config.cfg", "整目录副本/bin/run.bat"]),
            ("backups", ["backup_sub/程序列表.prev_20260101_120000.json"]),
            ("thumbnails", ["thumb_cache_01.png"]),
            (".webview_data", ["EBWebView/Default/Cookies", "EBWebView/Local State"]),
            (".webview_data_fallback", ["session_state.json"]),
        ]:
            for fn in names:
                write_user(f"{d}/{fn}", (token + "|" + fn).encode("utf-8") + os.urandom(512))

        hashes_before = {rel: sha256_of(p) for rel, p in user_files.items()}

        # 模拟用户后台有驻留 python 进程（验证有后台进程时更新也能完成，测完精准关闭）
        sleeper = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(120)"],
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        procs_started.append(sleeper)

        print("  [..] 运行交付的更新向导（不指定 /DIR，验证自动找回老安装目录）…")
        rc_upd = run_inno_silent(update_exe, work / "update_install.log", install_dir=None)
        check("1.3 更新向导执行返回成功（退出码 0）", rc_upd == 0,
              f"rc={rc_upd}\n{(work / 'update_install.log').read_text(encoding='utf-8', errors='replace')[-1500:]}")

        # 验证沿用了老目录（没有装到默认 {autopf} 去，也没有装出第二份）
        reg_hits = find_installed_keys("Zeray-CardDock" if used_formal_pkg else "Zeray-CardDock-UpdSelfTest")
        reg_info = reg_hits.get(reg_appid_key, {})
        check("1.4 卸载/安装注册表项唯一（未装出第二份）", len(reg_hits) == 1 and reg_appid_key in reg_hits,
              f"当前注册命中 {len(reg_hits)} 项: {list(reg_hits.keys())}")
        check("1.5 更新后未往默认 {autopf} 目录多装一份",
              autopf_existed_before or not default_autopf_dir.exists(),
              f"默认目录被新建了：{default_autopf_dir}")

        # 若更新包装到了别处而非老目录，这里检查新代码位置
        where_updated = old_install_dir
        main_after = (old_install_dir / "main.py").read_text(encoding="utf-8", errors="replace")
        check("1.6 老目录后端 main.py 已更新为最新版本（旧标记已消失、含新接口）",
              "OLD_MAIN_MARKER_V254" not in main_after and "def read_main_log" in main_after)
        dist_idx_after = (old_install_dir / "dist" / "index.html").read_text(encoding="utf-8", errors="replace")
        check("1.7 老目录前端 dist 已更新为新构建", "OLD_DIST_MARKER" not in dist_idx_after and "/assets/" in dist_idx_after)

        # 用户数据哈希逐一比对
        mismatches = []
        for rel, h in hashes_before.items():
            p = old_install_dir / rel
            if not p.is_file():
                mismatches.append(f"丢失: {rel}")
            elif sha256_of(p) != h:
                mismatches.append(f"内容被改动: {rel}")
        check(f"1.8 全部 {len(hashes_before)} 个个人数据文件哈希逐一比对 100% 未变", not mismatches, "; ".join(mismatches))

        # 运行真实安装后的 main.py 验证 APP_DIR 与数据读取、静态服务
        ok_rt, msg_rt = run_post_install_check(old_install_dir, token)
        check("1.9 更新后真实加载安装目录 main.py 自检（APP_DIR/卡片读取/新前端服务）", ok_rt, msg_rt)

        # ---------- 先卸载场景一，还原为「从未安装」环境 ----------
        unins1 = old_install_dir / "unins000.exe"
        if unins1.is_file():
            subprocess.run([str(unins1), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                           capture_output=True, timeout=300)
            time.sleep(2)
        still_keys = find_installed_keys("Zeray-CardDock" if used_formal_pkg else "Zeray-CardDock-UpdSelfTest")
        # 卸载后目录可能因保留用户数据而残留，手动清掉我们的测试安装目录
        shutil.rmtree(old_install_dir, ignore_errors=True)
        check("1.10 场景一卸载后注册表无残留，可模拟完全未安装新用户", len(still_keys) == 0, f"卸载后注册表残留: {list(still_keys.keys())}")

        # =====================================================================
        # 场景二：没用过安装向导的人直接用更新向导 → 等同全新安装
        # =====================================================================
        print("\n──── 场景二：未装过的全新用户 → 更新向导直接全新安装 ────")
        use_default_dir = (used_formal_pkg and not autopf_existed_before)
        fresh_install_dir = default_autopf_dir if use_default_dir else (work / "全新用户默认目录")
        fresh_install_dir.mkdir(parents=True, exist_ok=False) if False else None
        if fresh_install_dir.exists():
            shutil.rmtree(fresh_install_dir)
        rc_fresh = run_inno_silent(update_exe, work / "fresh_install.log",
                                  install_dir=(None if use_default_dir else fresh_install_dir))
        check("2.1 同一个更新向导在未安装环境下执行成功", rc_fresh == 0 and (fresh_install_dir / "Zeray-CardDock.exe").is_file(),
              f"rc={rc_fresh}, 安装目录存在exe={(fresh_install_dir / 'Zeray-CardDock.exe').is_file()}\n{(work / 'fresh_install.log').read_text(encoding='utf-8', errors='replace')[-1200:]}")

        required_files = [
            "Zeray-CardDock.exe", "main.py", "reflect.py", "organizer.py", "shortcuts.py",
            "thumbnails.py", "启动.py", "安装依赖.py", "Zeray女仆装.ico", "dist/index.html",
        ]
        missing_files = [f for f in required_files if not (fresh_install_dir / f).is_file()]
        check("2.2 核心程序文件、入口 exe、脚本与 dist 全部安装到位", not missing_files, f"缺失: {missing_files}")

        privacy_files = ["程序列表.json", "设置.json", "窗口设置.json", "启动统计.json", "程序图标.ico"]
        leaked = [f for f in privacy_files if (fresh_install_dir / f).is_file()]
        # 检查是否夹带了源目录里的私人媒体/库文件
        private_media = []
        for d in ("audio", "backgrounds", "library"):
            sub = fresh_install_dir / d
            if sub.is_dir():
                private_media += [p.name for p in sub.rglob("*") if p.is_file() and p.name != ".gitkeep" and p.name != "desktop.ini"]
        check("2.3 全新安装不夹带打包者私人配置/卡片/媒体数据", not leaked and not private_media,
              f"泄露文件: {leaked + private_media}")

        reg_hits2 = find_installed_keys("Zeray-CardDock" if used_formal_pkg else "Zeray-CardDock-UpdSelfTest")
        check("2.4 全新安装后正常写入卸载注册表入口（控制面板可卸载）",
              reg_appid_key in reg_hits2 and (fresh_install_dir / "unins000.exe").is_file(),
              f"注册表项: {list(reg_hits2.keys())}")

        ok_rt2, msg_rt2 = run_post_install_check(fresh_install_dir, None)
        check("2.5 全新安装目录真实运行初始化/静态服务自检通过", ok_rt2, msg_rt2)

        unins2 = fresh_install_dir / "unins000.exe"
        if unins2.is_file():
            subprocess.run([str(unins2), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                           capture_output=True, timeout=300)
            time.sleep(2)
        shutil.rmtree(fresh_install_dir, ignore_errors=True)
        # 若新装测试目录落在 %LOCALAPPDATA%\Programs 下，确认已彻底删除
        if default_autopf_dir.exists() and not autopf_existed_before:
            shutil.rmtree(default_autopf_dir, ignore_errors=True)
        final_keys = find_installed_keys("Zeray-CardDock")
        final_test_keys = find_installed_keys("Zeray-CardDock-UpdSelfTest")
        check("2.6 测试完成后注册表无测试残留、默认 Programs 目录已清理",
              (not final_keys if used_formal_pkg else not final_test_keys) and not (not autopf_existed_before and default_autopf_dir.exists()),
              f"final_keys={list(final_keys.keys())}, default_exists={default_autopf_dir.exists()}")

    finally:
        for pr in procs_started:
            try:
                if pr.poll() is None:
                    pr.terminate()
                    pr.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(work, ignore_errors=True)
        print(f"\n[清理] 测试临时目录已删除：{work}（exists={work.exists()}）")

    print("\n════════ 实测汇总 ════════")
    print(f"通过 {len(PASS_LIST)} 项，失败 {len(FAIL_LIST)} 项")
    for n, d in FAIL_LIST:
        print(f"  FAIL: {n} | {d}")
    return 1 if FAIL_LIST else 0


if __name__ == "__main__":
    rc = main()
    if "--no-pause" not in sys.argv:
        try:
            input("\n按回车键关闭窗口…")
        except EOFError:
            pass
    sys.exit(rc)
