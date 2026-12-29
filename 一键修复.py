# -*- coding: utf-8 -*-
"""一键修复并隔离自检 WinInstallerPacker 的两个问题：

38【中】排除规则把主程序（如 main.exe）排除时，[Files] 不打包它，
        [Icons]（以及 [Tasks]/[Run]/UninstallDisplayIcon）却仍指向 {app}\\main.exe。
42【中】无 EXE 的纯数据目录取消桌面/开始菜单快捷方式并关闭安装后运行后，
        _collect 仍在读取开关之前强制要求主程序 EXE 而弹窗拒绝打包。

用法：python 一键修复.py
幂等：已修复则跳过修改直接自检。自检只用临时目录和内存假变量，不编译安装包、不写真实桌面/注册表。
"""

import importlib.util
import os
import sys
import tempfile
import types
from pathlib import Path
from unittest import mock

BASE = os.path.dirname(os.path.abspath(__file__))
PY_REL = "packer.py"

REPLACEMENTS = [
    (
        '''def resolve_main_exe(src, is_dir, chosen=""):
    """目录模式下确定主程序 exe。
    返回 (exe_rel, problem)：exe_rel 是相对打包目录的路径（如 "app.exe" 或 "bin\\\\app.exe"），
    没有可用主程序时为 None；problem 是需要弹窗提示的说明文字（仅 GUI 校验用）。"""
    if not is_dir:
        return Path(src).name, None
    chosen = (chosen or "").strip().strip('"')
    if chosen:
        p = Path(chosen)
        if not p.is_absolute():
            p = Path(src) / p
        p = p.resolve()
        if p.suffix.lower() != ".exe" or not p.is_file():
            return None, "主程序必须是目录里实际存在的 .exe 文件：\\n%s" % chosen
        try:
            rel = p.relative_to(Path(src).resolve())
        except ValueError:
            return None, "主程序必须位于打包目录内。"
        return str(rel), None
    exes = sorted(Path(src).glob("*.exe"))''',
        '''def resolve_main_exe(src, is_dir, chosen="", need_exe=True):
    """目录模式下确定主程序 exe。
    返回 (exe_rel, problem)：exe_rel 是相对打包目录的路径（如 "app.exe" 或 "bin\\\\app.exe"），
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
            return None, "主程序必须是目录里实际存在的 .exe 文件：\\n%s" % chosen
        try:
            rel = p.relative_to(Path(src).resolve())
        except ValueError:
            return None, "主程序必须位于打包目录内。"
        return str(rel), None
    if not need_exe:
        return None, None
    exes = sorted(Path(src).glob("*.exe"))''',
    ),
    (
        '''    a = {k: v for k, v in adv.items()}

    app_id = a.get("AppId", "").strip() or name''',
        '''    a = {k: v for k, v in adv.items()}

    excludes = parse_excludes(effective_excludes(cfg, a))
    # 主程序若被排除规则排除，就不会出现在 {app} 下；所有指向它的快捷方式/运行项都不应生成
    exe_name = cfg.get("exe_name") or ""
    if exe_name and _excludes_match(exe_name, excludes):
        warnings.append(
            "主程序 %s 被排除规则（%s）排除，不会打进安装包；已跳过指向它的快捷方式、安装后运行和卸载图标。"
            % (exe_name, ",".join(excludes)))
        exe_name = ""

    app_id = a.get("AppId", "").strip() or name''',
    ),
    (
        '''    elif cfg.get("exe_name"):
        disp_icon = a.get("UninstallDisplayIcon", "").strip()
        lines.append('UninstallDisplayIcon=%s' % (disp_icon or '{app}\\\\%s' % cfg["exe_name"]))''',
        '''    elif exe_name:
        disp_icon = a.get("UninstallDisplayIcon", "").strip()
        lines.append('UninstallDisplayIcon=%s' % (disp_icon or '{app}\\\\%s' % exe_name))''',
    ),
    (
        '''    # 快捷方式任务（无主程序 exe 时不生成，避免出现无效勾选框）
    if cfg.get("exe_name") and (cfg["desktop"] or cfg["startmenu"]):''',
        '''    # 快捷方式任务（无主程序 exe 时不生成，避免出现无效勾选框）
    if exe_name and (cfg["desktop"] or cfg["startmenu"]):''',
    ),
    (
        '''    excludes = parse_excludes(effective_excludes(cfg, a))
    excludes_part = ('; Excludes: "%s"' % ",".join(excludes)) if excludes else ""''',
        '''    # excludes 已在上方统一计算并用于主程序排除检查
    excludes_part = ('; Excludes: "%s"' % ",".join(excludes)) if excludes else ""''',
    ),
    (
        '''    if cfg.get("exe_name") and (cfg["desktop"] or cfg["startmenu"]):
        if cfg["desktop"]:
            icon_rows.append('Name: "{autodesktop}\\\\%s"; Filename: "{app}\\\\%s"; Tasks: desktopicon; WorkingDir: %s%s'
                             % (name, cfg["exe_name"], workdir, comment_part))
        if cfg["startmenu"]:
            # 只用 {group}（开始菜单程序组）：同时写 {autoprograms} 会在开始菜单根和子文件夹各建一个同名快捷方式
            icon_rows.append('Name: "{group}\\\\%s"; Filename: "{app}\\\\%s"; WorkingDir: %s%s'
                             % (name, cfg["exe_name"], workdir, comment_part))''',
        '''    if exe_name and (cfg["desktop"] or cfg["startmenu"]):
        if cfg["desktop"]:
            icon_rows.append('Name: "{autodesktop}\\\\%s"; Filename: "{app}\\\\%s"; Tasks: desktopicon; WorkingDir: %s%s'
                             % (name, exe_name, workdir, comment_part))
        if cfg["startmenu"]:
            # 只用 {group}（开始菜单程序组）：同时写 {autoprograms} 会在开始菜单根和子文件夹各建一个同名快捷方式
            icon_rows.append('Name: "{group}\\\\%s"; Filename: "{app}\\\\%s"; WorkingDir: %s%s'
                             % (name, exe_name, workdir, comment_part))''',
    ),
    (
        '''    # 安装后运行
    if cfg.get("exe_name") and a.get("_run_after", "关").strip().lower() in ("开", "on", "yes"):
        params = a.get("_run_params", "").strip()
        lines.append("[Run]")
        lines.append('Filename: "{app}\\\\%s"; Description: "运行 %s"; Flags: nowait postinstall skipifsilent%s'
                     % (cfg["exe_name"], name, ('; Parameters: "%s"' % params.replace('"', '""')) if params else ""))''',
        '''    # 安装后运行
    if exe_name and a.get("_run_after", "关").strip().lower() in ("开", "on", "yes"):
        params = a.get("_run_params", "").strip()
        lines.append("[Run]")
        lines.append('Filename: "{app}\\\\%s"; Description: "运行 %s"; Flags: nowait postinstall skipifsilent%s'
                     % (exe_name, name, ('; Parameters: "%s"' % params.replace('"', '""')) if params else ""))''',
    ),
    (
        '''        exe_name, problem = resolve_main_exe(src, is_dir, self.v_main_exe.get())
        if problem:
            messagebox.showwarning("需要选择主程序", problem)
            return None
        cfg = dict(name=name, version=self.v_version.get().strip(),
                   publisher=self.v_publisher.get().strip(), src=src, is_dir=is_dir,
                   exe_name=exe_name, icon=self.v_icon.get().strip(), out=out,
                   desktop=self.v_desktop.get(), startmenu=self.v_startmenu.get(),
                   dirpage=self.v_dirpage.get(), update=self.v_update.get(),
                   compress=self.v_compress.get(), lang=self.v_lang.get(),
                   arch=self.v_arch.get())
        adv = {k: v.get() for k, v in self.adv_vars.items()}
        return cfg, adv''',
        '''        # 先读取快捷方式与安装后运行开关：全都关闭时纯数据目录无需主程序 exe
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
        return cfg, adv''',
    ),
]


def apply_patches():
    path = os.path.join(BASE, PY_REL)
    raw = open(path, "rb").read()
    crlf = b"\r\n" in raw
    text = raw.decode("utf-8").replace("\r\n", "\n")
    for old, new in REPLACEMENTS:
        if new in text:
            continue
        if text.count(old) != 1:
            raise RuntimeError("packer.py 片段匹配数不是 1（实际 %d）：\n%s" % (text.count(old), old[:90]))
        text = text.replace(old, new)
    assert 'need_exe=False（快捷方式与安装后运行都关闭）' in text
    out = text.replace("\n", "\r\n") if crlf else text
    data = out.encode("utf-8")
    if data != raw:
        with open(path, "wb") as f:
            f.write(data)
        print("[已修补] packer.py")
    else:
        print("[跳过] packer.py 已包含修复")


def selftest():
    spec = importlib.util.spec_from_file_location("packer_selftest_mod", os.path.join(BASE, PY_REL))
    packer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packer)

    ADV = {k: v for _, rows in packer.ADV_GROUPS for k, _d, v in rows if k is not None}

    with tempfile.TemporaryDirectory(prefix="wpack_fix_test_") as td:
        src = Path(td) / "app"
        src.mkdir()
        (src / "main.exe").write_bytes(b"MZ123")
        (src / "res.txt").write_text("data", encoding="utf-8")
        out = Path(td) / "out"
        out.mkdir()

        # --- 38：排除规则命中主程序时，不生成悬空快捷方式/运行项/卸载图标，并给出警告 ---
        cfg = dict(name="T", version="1.0", publisher="", src=str(src), is_dir=True,
                   exe_name="main.exe", icon="", out=str(out), desktop=True, startmenu=True,
                   dirpage=True, compress="均衡", lang="English", arch="跟随系统（推荐）")
        script, warns = packer.build_script(cfg, dict(ADV, _excludes="main.exe", _run_after="开"))
        assert "Excludes:" in script and "main.exe" in script
        assert "[Icons]" not in script and "[Tasks]" not in script and "[Run]" not in script
        assert "UninstallDisplayIcon=" not in script
        assert any("排除" in w and "main.exe" in w for w in warns), warns

        # 通配符排除子目录主程序
        s_sub, w_sub = packer.build_script(dict(cfg, exe_name="bin\\main.exe"),
                                           dict(ADV, _excludes="*.exe", _run_after="开"))
        assert "[Icons]" not in s_sub and "[Run]" not in s_sub and len(w_sub) == 1

        # 更新模式下 _update_keep 排除也生效
        s_up, w_up = packer.build_script(dict(cfg, update=True),
                                         dict(ADV, _update_keep="main.exe"))
        assert "[Icons]" not in s_up and len(w_up) == 1

        # 对照：未排除主程序时快捷方式与安装后运行照常生成
        s_ok, w_ok = packer.build_script(cfg, dict(ADV, _excludes="*.tmp", _run_after="开"))
        assert "[Icons]" in s_ok and "[Run]" in s_ok and 'Filename: "{app}\\main.exe"' in s_ok
        assert not any("被排除规则" in w for w in w_ok)
        print("[自检通过] 38 排除主程序时不生成悬空快捷方式/运行项并给出警告；未排除时照常生成")

        # --- 42：无 EXE 目录在关闭快捷方式与安装后运行后可正常收集配置 ---
        data_dir = Path(td) / "data_only"
        data_dir.mkdir()
        (data_dir / "a.json").write_text("{}", encoding="utf-8")

        class V:
            def __init__(self, val):
                self._v = val

            def get(self):
                return self._v

        def make_fake(src_path, desktop, startmenu, run_after):
            adv_vars = {k: V(v) for k, v in ADV.items()}
            adv_vars["_run_after"] = V(run_after)
            return types.SimpleNamespace(
                v_src=V(str(src_path)), v_name=V("DataPack"), v_out=V(str(out)),
                v_version=V("1.0"), v_publisher=V(""), v_icon=V(""), v_main_exe=V(""),
                v_desktop=V(desktop), v_startmenu=V(startmenu), v_dirpage=V(True),
                v_update=V(False), v_compress=V("均衡"), v_lang=V("English"),
                v_arch=V("跟随系统（推荐）"), adv_vars=adv_vars,
            )

        warns_ui = []
        with mock.patch.object(packer.messagebox, "showwarning",
                               side_effect=lambda *a: warns_ui.append(a)), \
                mock.patch.object(packer.messagebox, "askyesno", return_value=True):
            r1 = packer.App._collect(make_fake(data_dir, False, False, "关"))
            assert r1 is not None and r1[0]["desktop"] is False and not warns_ui

            # 收集出的配置直接生成脚本：无 [Icons]、无 [Tasks]、无 [Run]
            s_data, _ = packer.build_script(r1[0], r1[1])
            assert "[Icons]" not in s_data and "[Tasks]" not in s_data and "[Run]" not in s_data

            one_dir = Path(td) / "one_exe"
            one_dir.mkdir()
            (one_dir / "only.exe").write_bytes(b"MZ")
            assert packer.App._collect(make_fake(one_dir, False, False, "关")) is not None

            # 对照：仍开桌面快捷方式或仍开安装后运行时，无 EXE 目录依然被拦截提示
            warns_ui.clear()
            assert packer.App._collect(make_fake(data_dir, True, False, "关")) is None and warns_ui
            warns_ui.clear()
            assert packer.App._collect(make_fake(data_dir, False, False, "开")) is None and warns_ui
        print("[自检通过] 42 纯数据目录在关闭快捷方式与安装后运行后可正常收集配置；仍需 exe 的场景照常拦截")


def main():
    apply_patches()
    selftest()
    print("\n全部修复与隔离自检已完成（未编译安装包、未改真实桌面或注册表）。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # noqa: BLE001
        print("\n修复或自检失败: %s" % e)
        sys.exit(1)
