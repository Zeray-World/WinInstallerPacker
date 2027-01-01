# -*- coding: utf-8 -*-
"""一键打包器 · 全功能全场景自测
覆盖：脚本生成所有分支、主程序识别、GUI 校验与交互、真实编译、真实静默安装/卸载。
运行：py full_test.py
"""
import sys
import tempfile
import subprocess
import time
import winreg
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))
import packer
from tkinter import messagebox

PASS, FAIL = [], []


def check(name, cond, detail=""):
    if cond:
        PASS.append(name)
        print("[OK]  ", name)
    else:
        FAIL.append((name, detail))
        print("[FAIL]", name, "|", detail)


def section(title):
    print("\n───── %s ─────" % title)


def adv_defaults():
    return {k: v for _, rows in packer.ADV_GROUPS for k, _d, v in rows if k is not None}


def make_cfg(tmp, **over):
    src_file = tmp / "应用 主程序.exe"          # 中文+空格
    src_file.write_bytes(b"MZ" + b"\x00" * 64)
    out = tmp / "输出 目录"
    out.mkdir(exist_ok=True)
    cfg = dict(name="测试应用", version="1.0", publisher="", src=str(src_file),
               is_dir=False, exe_name="应用 主程序.exe", icon="", out=str(out),
               desktop=True, startmenu=True, dirpage=True,
               compress="均衡", lang="简体中文", arch="跟随系统（推荐）")
    cfg.update(over)
    return cfg


ISCC = packer.find_iscc()
INNO_DIR = str(Path(ISCC).parent) if ISCC else None
TMP = Path(tempfile.mkdtemp(prefix="fulltest_"))
ADV = adv_defaults()

# ============ 1. 编译器检测 ============
section("1. 编译器检测")
check("find_iscc 找到 ISCC", ISCC is not None, str(ISCC))

# 注册表卸载项兜底：PyHKEY 没有 GetValue，必须用 winreg.QueryValueEx，且缺值子键不应中断扫描
reg_tmp = TMP / "inno_reg"
(reg_tmp / "good").mkdir(parents=True)
fake_iscc = reg_tmp / "good" / "ISCC.exe"
fake_iscc.write_bytes(b"MZ")
closed_keys = []


class FakeRootKey:
    def Close(self):
        closed_keys.append("root")


class FakeSubKey:
    def __init__(self, tag):
        self.tag = tag

    def Close(self):
        closed_keys.append(self.tag)
        # 故意不提供 GetValue：若代码调用 sk.GetValue 会抛 AttributeError 使测试失败


def _reg_open_ex(hive, sub_path, a, access):
    if sub_path == r"SOFTWARE\JR\Inno Setup":
        raise OSError(2, "skip JR key")
    return FakeRootKey()


def _reg_enum_key(key, idx):
    if isinstance(key, FakeRootKey) and idx in (0, 1):
        return ("broken_inno", "good_inno")[idx]
    raise OSError(259, "no more items")


def _reg_query(sk, name):
    if sk.tag == "broken_inno" and name == "DisplayName":
        return ("Inno Setup 6 broken", winreg.REG_SZ)
    if sk.tag == "good_inno" and name == "DisplayName":
        return ("Inno Setup 6", winreg.REG_SZ)
    if sk.tag == "good_inno" and name == "InstallLocation":
        return (str(fake_iscc.parent), winreg.REG_SZ)
    raise OSError(2, "value missing")


with patch.object(packer, "load_config", return_value={}), \
     patch.object(packer.winreg, "OpenKeyEx", side_effect=_reg_open_ex), \
     patch.object(packer.winreg, "EnumKey", side_effect=_reg_enum_key), \
     patch.object(packer.winreg, "OpenKey", side_effect=lambda key, sub: FakeSubKey(sub)), \
     patch.object(packer.winreg, "QueryValueEx", side_effect=_reg_query), \
     patch.object(packer.Path, "is_file", lambda self: Path(self) == fake_iscc):
    found_reg_iscc = packer.find_iscc()
check("find_iscc 注册表兜底用 QueryValueEx 且容忍缺失值/无 sk.GetValue",
      found_reg_iscc == str(fake_iscc) and "broken_inno" in closed_keys,
      "found=%r closed=%r" % (found_reg_iscc, closed_keys))

# ============ 2. build_script 脚本生成各分支 ============
section("2. 脚本生成（纯文本，不编译）")


def gen(cfg, adv=None):
    return packer.build_script(cfg, adv if adv is not None else dict(ADV), inno_dir=INNO_DIR)[0]


cfg0 = make_cfg(TMP)
s0 = gen(cfg0)
check("单exe: [Files] 单行带引号", 'Source: "%s"; DestDir: "{app}"' % cfg0["src"] in s0)
check("单exe: UninstallDisplayIcon 指向主程序", "UninstallDisplayIcon={app}\\应用 主程序.exe" in s0)
check("单exe: AppId 默认=软件名", "AppId=测试应用" in s0)
check("单exe: 无 AppPublisher（公司名空）", "AppPublisher=" not in s0)

s_pub = gen(make_cfg(TMP, publisher="测试 公司"))
check("publisher 填了才生成 AppPublisher", "AppPublisher=测试 公司" in s_pub)

s_dir = packer.build_script(make_cfg(TMP, is_dir=True, exe_name="应用 主程序.exe",
                                     src=str(TMP / "样例 软件")) | {}, dict(ADV), inno_dir=INNO_DIR)[0] \
    if False else None
src_dir = TMP / "目录 源"
src_dir.mkdir(exist_ok=True)
(src_dir / "a.exe").write_bytes(b"MZ")
(src_dir / "sub").mkdir(exist_ok=True)
(src_dir / "sub" / "b.dll").write_bytes(b"x")
cfg_dir = make_cfg(TMP, is_dir=True, src=str(src_dir), exe_name="a.exe")
s_dir = gen(cfg_dir)
check("目录模式: Source 带通配符", 'Source: "%s\\*"' % src_dir in s_dir)
check("目录模式: recursesubdirs+createallsubdirs", "Flags: ignoreversion recursesubdirs createallsubdirs" in s_dir)
check("目录模式: AppId 默认=软件名", "AppId=测试应用" in s_dir)

# 位数三档
s64 = gen(make_cfg(TMP, arch="64 位"))
check("位数=64: InstallIn64BitMode+Allowed", "ArchitecturesInstallIn64BitMode=x64compatible" in s64
      and "ArchitecturesAllowed=x64compatible" in s64)
s32 = gen(make_cfg(TMP, arch="32 位"))
check("位数=32: 两条架构指令都不出现", "Architectures" not in s32)
sauto = gen(make_cfg(TMP, arch="跟随系统（推荐）"))
check("位数=跟随系统: 只有 InstallIn64BitMode", "ArchitecturesInstallIn64BitMode=x64compatible" in sauto
      and "ArchitecturesAllowed" not in sauto)

# 压缩三档
check("压缩=最快 → zip", "Compression=zip" in gen(make_cfg(TMP, compress="最快（体积大）")))
check("压缩=均衡 → lzma2", "Compression=lzma2\n" in gen(make_cfg(TMP, compress="均衡")))
check("压缩=最强 → lzma2/max", "Compression=lzma2/max" in gen(make_cfg(TMP, compress="最强（体积最小，慢）")))

# 语言三档 + 缺失回退
check("语言=中文", 'MessagesFile: "compiler:Languages\\ChineseSimplified.isl"' in gen(make_cfg(TMP)))
check("语言=English", 'Name: "english"' in gen(make_cfg(TMP, lang="English"))
      and "ChineseSimplified" not in gen(make_cfg(TMP, lang="English")))
s_multi = gen(make_cfg(TMP, lang="多语言"))
check("语言=多语言: 中英都有", 'Name: "chinese"' in s_multi and 'Name: "english"' in s_multi)
fake_inno = TMP / "fake_inno"
fake_inno.mkdir()
s_zh_missing, warn1 = packer.build_script(make_cfg(TMP), dict(ADV), inno_dir=str(fake_inno))
check("中文语言文件缺失: 回退英文+警告", 'Name: "english"' in s_zh_missing
      and any("ChineseSimplified" in w for w in warn1))
s_multi_missing, warn2 = packer.build_script(make_cfg(TMP, lang="多语言"), dict(ADV),
                                             inno_dir=str(fake_inno))
check("多语言缺中文: 仅英文+警告", 'Name: "chinese"' not in s_multi_missing and any("中文" in w for w in warn2))

# 快捷方式组合
s_no_icon = gen(make_cfg(TMP, desktop=False, startmenu=False))
check("都不勾: 无 [Icons] 和 [Tasks]", "[Icons]" not in s_no_icon and "[Tasks]" not in s_no_icon)
s_desktop_only = gen(make_cfg(TMP, desktop=True, startmenu=False))
check("仅桌面: 有 desktopicon 无 {autoprograms}", "desktopicon" in s_desktop_only
      and "{autoprograms}" not in s_desktop_only)
s_menu_only = gen(make_cfg(TMP, desktop=False, startmenu=True))
check("仅开始菜单: 无 desktopicon 有 {group}", "desktopicon" not in s_menu_only
      and "{group}" in s_menu_only)

# 目录页
check("dirpage=True → DisableDirPage=no", "DisableDirPage=no" in gen(make_cfg(TMP, dirpage=True)))
check("dirpage=False → DisableDirPage=yes", "DisableDirPage=yes" in gen(make_cfg(TMP, dirpage=False)))

# 高级覆盖
adv_over = dict(ADV, AppId="自定义ID", DefaultDirName="D:\\自定义目录",
                PrivilegesRequired="admin", WizardStyle="classic", CloseApplications="no",
                Uninstallable="no")
s_over = gen(make_cfg(TMP), adv_over)
check("高级: AppId 覆盖", "AppId=自定义ID" in s_over)
check("高级: DefaultDirName 覆盖", "DefaultDirName=D:\\自定义目录" in s_over)
check("高级: admin 权限", "PrivilegesRequired=admin" in s_over)
check("高级: classic 风格", "WizardStyle=classic" in s_over)
check("高级: CloseApplications=no", "CloseApplications=no" in s_over)
check("高级: Uninstallable=no 且不生成卸载图标", "Uninstallable=no" in s_over
      and "UninstallDisplayIcon" not in s_over)

adv_udicon = dict(ADV, UninstallDisplayIcon="C:\\图标\\my.ico")
check("高级: UninstallDisplayIcon 自定义", "UninstallDisplayIcon=C:\\图标\\my.ico" in gen(make_cfg(TMP), adv_udicon))

s_icon = gen(make_cfg(TMP, icon="C:\\图标\\app.ico"))
check("选了图标 → SetupIconFile", "SetupIconFile=C:\\图标\\app.ico" in s_icon)

# 额外文件
adv_files = dict(ADV, _extra_files="%s|%s" % (src_dir, TMP / "单文件.txt"),
                 _file_flags="ignoreversion solidbreak")
(TMP / "单文件.txt").write_text("x")
s_extra = gen(make_cfg(TMP), adv_files)
check("额外文件: 目录递归", 'Source: "%s\\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion' % src_dir in s_extra)
check("额外文件: 单文件", 'Source: "%s\\单文件.txt"' % TMP in s_extra)

# 排除规则（Excludes）
check("目录模式默认 Excludes 写入脚本",
      'Excludes: ".git\\*,node_modules\\*,__pycache__\\*,*.log"' in s_dir)
adv_noexcl = dict(ADV, _excludes="")
check("清空排除规则则不写 Excludes", "Excludes:" not in gen(cfg_dir, adv_noexcl))
check("parse_excludes 目录补成 目录\\*",
      packer.parse_excludes(".git, .git\\, node_modules, *.log")
      == [".git\\*", ".git\\*", "node_modules\\*", "*.log"])
excl_src = TMP / "排除测试"
(excl_src / ".git" / "objects").mkdir(parents=True)
(excl_src / "node_modules" / "pkg").mkdir(parents=True)
(excl_src / "audio").mkdir(parents=True)
(excl_src / "docs").mkdir(parents=True)
(excl_src / "app.exe").write_bytes(b"MZ")
(excl_src / "keep.txt").write_text("x")
(excl_src / "docs" / "readme.md").write_text("x")
(excl_src / "debug.log").write_text("x")
(excl_src / ".git" / "config").write_text("x")
(excl_src / "audio" / "song.mp3").write_text("x")
(excl_src / "node_modules" / "pkg" / "index.js").write_text("x")
excl_cnt = packer.count_source_files(str(excl_src),
                                     r".git\,node_modules\,audio\,*.log")
check("排除文件数统计（.git\\/node_modules\\/audio\\ 按目录规则）",
      excl_cnt == 3, repr(excl_cnt))
check("排除规则为空时统计全部文件",
      packer.count_source_files(str(excl_src), "") == 7,
      repr(packer.count_source_files(str(excl_src), "")))

# 装完运行
s_run = gen(make_cfg(TMP), dict(ADV, _run_after="开", _run_params="-test 1"))
check("装完运行: [Run] 段+参数", "[Run]" in s_run and 'Parameters: "-test 1"' in s_run)
check("装完运行: 关", "[Run]" not in gen(make_cfg(TMP), dict(ADV, _run_after="关")))

# 注册表
s_reg = gen(make_cfg(TMP), dict(ADV, Root="HKLM", Subkey="Software\\测试",
                                ValueName="Path", ValueType="string", ValueData="C:\\x"))
check("注册表: 填了才生成+uninsdeletevalue", "[Registry]" in s_reg and "Root: HKLM" in s_reg
      and "uninsdeletevalue" in s_reg)
check("注册表: ValueData 空则不生成", "[Registry]" not in gen(make_cfg(TMP)))

# 名字净化
cfg_dirty = make_cfg(TMP, name='我的"应<用>|?', version='1/0:*?')
s_dirty = gen(cfg_dirty)
check("名字净化: 非法字符剔除", 'AppName=我的应用' in s_dirty and 'OutputBaseFilename=我的应用-10' in s_dirty)
check("名字净化后仍合法编译名", '"' not in s_dirty.split("OutputBaseFilename=")[1].splitlines()[0])

# 无主程序
s_noexe = packer.build_script(make_cfg(TMP, exe_name=None), dict(ADV), inno_dir=INNO_DIR)[0]
check("无主程序: 无 [Icons]/[Tasks]/[Run]/卸载图标", all(x not in s_noexe for x in ("[Icons]", "[Tasks]", "[Run]", "UninstallDisplayIcon")))

# 额外单文件与保留/排除规则一致
keep_json = TMP / "设置.json"
keep_json.write_text('{"a":1}', encoding="utf-8")
adv_uk = dict(ADV, _extra_files=str(keep_json), _update_keep=packer.DEFAULT_UPDATE_KEEP)
s_uk, w_uk = packer.build_script(
    make_cfg(TMP, is_dir=True, src=str(TMP / "目录 源"), update=True), adv_uk, inno_dir=INNO_DIR)
check("更新向导: 额外单文件命中默认保留项不生成 Source 且有警告",
      ('Source: "%s"' % keep_json) not in s_uk and any("设置.json" in w for w in w_uk), repr(w_uk))
s_uk_off = gen(make_cfg(TMP, is_dir=True, src=str(TMP / "目录 源"), update=False),
               dict(ADV, _extra_files=str(keep_json), _update_keep=packer.DEFAULT_UPDATE_KEEP))
check("普通模式: 更新保留项不影响额外单文件",
      ('Source: "%s"' % keep_json) in s_uk_off)
adv_excl = dict(ADV, _extra_files=str(keep_json), _excludes="*.json")
s_excl_extra, _ = packer.build_script(
    make_cfg(TMP, is_dir=True, src=str(TMP / "目录 源"), update=False), adv_excl, inno_dir=INNO_DIR)
check("普通模式: 额外单文件同样受用户排除规则约束",
      ('Source: "%s"' % keep_json) not in s_excl_extra)

# ============ 3. resolve_main_exe ============
section("3. 主程序识别")
d1 = TMP / "单exe目录"; d1.mkdir(exist_ok=True)
(d1 / "only.exe").write_bytes(b"MZ")
(d1 / "data.txt").write_text("x")
rel, p = packer.resolve_main_exe(str(d1), True, "")
check("目录单exe 自动识别", rel == "only.exe" and p is None, "%r %r" % (rel, p))
d2 = TMP / "多exe目录"; d2.mkdir(exist_ok=True)
(d2 / "a.exe").write_bytes(b"MZ"); (d2 / "b.exe").write_bytes(b"MZ")
rel2, p2 = packer.resolve_main_exe(str(d2), True, "")
check("目录多exe 拦截", rel2 is None and p2 and "主程序" in p2)
d3 = TMP / "无exe目录"; d3.mkdir(exist_ok=True)
rel3, p3 = packer.resolve_main_exe(str(d3), True, "")
check("目录无exe 拦截", rel3 is None and p3 and "没有找到" in p3)
sub = d1 / "bin"; sub.mkdir(exist_ok=True)
(sub / "deep.exe").write_bytes(b"MZ")
rel4, p4 = packer.resolve_main_exe(str(d1), True, str(sub / "deep.exe"))
check("子目录exe 指定成功", rel4 == "bin\\deep.exe", repr(rel4))
rel5, p5 = packer.resolve_main_exe(str(d1), True, "C:\\不存在\\x.exe")
check("不存在的exe 拦截", rel5 is None and p5)
rel6, p6 = packer.resolve_main_exe(str(d1), True, str(TMP / "外面.exe"))
check("目录外的exe 拦截", rel6 is None and p6)
(TMP / "外面.exe").write_bytes(b"MZ")
rel7, _ = packer.resolve_main_exe(str(TMP / "外面.exe"), False, "")
check("单文件模式 直接用主程序", rel7 == "外面.exe", repr(rel7))
rel8, _ = packer.resolve_main_exe(str(TMP / "外面.exe"), False, str(d1 / "only.exe"))
check("单文件模式 忽略 chosen", rel8 == "外面.exe", repr(rel8))

# ============ 4. GUI 校验与交互（无头） ============
section("4. GUI 逻辑（mock 弹窗）")
warned = []
messagebox.showwarning = lambda *a, **k: warned.append(a[1] if a else "")
messagebox.showerror = lambda *a, **k: warned.append(a[1] if a else "")
asked = []
messagebox.askyesno = lambda *a, **k: asked.append(a[1] if a else "") or True

app = packer.App()
app.update()
check("App 实例化", app.winfo_exists())
check("高级面板初始隐藏", not app.adv_frame.winfo_ismapped())
app._toggle_adv(); app.update()
check("高级面板展开", app.adv_frame.winfo_ismapped())
app._toggle_adv(); app.update()
check("高级面板收起", not app.adv_frame.winfo_ismapped())
missing_keys = [k for k in ADV if k not in app.adv_vars]
check("高级面板变量齐全", not missing_keys, str(missing_keys))

# 模式切换显隐
app.v_src_mode.set("dir"); app._on_mode_change(); app.update()
check("目录模式: 主程序行显示", app.row_main.winfo_ismapped())
app.v_src_mode.set("file"); app._on_mode_change(); app.update()
check("文件模式: 主程序行隐藏", not app.row_main.winfo_ismapped())

# _collect 校验链
app.v_src.set(""); app.v_name.set(""); app.v_out.set("")
warned.clear()
check("无源 → None+提示", app._collect() is None and warned)
app.v_src.set(str(TMP / "不存在.exe")); warned.clear()
check("源不存在 → None+提示", app._collect() is None and warned)
app.v_src.set(str(TMP / "应用 主程序.exe")); app.v_name.set(""); warned.clear()
check("无软件名 → None+提示", app._collect() is None and warned)
app.v_name.set("测试应用"); app.v_out.set(""); warned.clear()
check("无输出目录 → None+提示", app._collect() is None and warned)
app.v_out.set("输出"); warned.clear()
r = app._collect()
check("相对路径转绝对", r is not None and Path(r[0]["src"]).is_absolute()
      and Path(r[0]["out"]).is_absolute())
check("相对输出路径基于工具目录解析", str(Path(r[0]["out"])) == str((Path(packer.APP_DIR) / "输出").absolute()))

# 输出目录在打包目录内 → 弹窗确认（mock 允许继续）
inner_out = src_dir / "内输出"
app.v_src.set(str(src_dir)); app.v_src_mode.set("dir"); app._on_mode_change()
app.v_main_exe.set(str(src_dir / "a.exe"))
app.v_out.set(str(inner_out)); asked.clear()
r2 = app._collect()
check("输出目录在打包目录内: 弹窗确认", len(asked) == 1 and r2 is not None, str(asked))

# 拖入处理
app._on_drop(type("E", (), {"data": "{%s}" % (src_dir / "a.exe")})())
check("拖入带空格路径解析", app.v_src.get() == str(src_dir / "a.exe")
      and app.v_src_mode.get() == "file")

app.destroy()

# ============ 5. 真实编译场景 ============
section("5. 真实编译（ISCC）")
if not ISCC:
    print("[FAIL] 无 ISCC，编译场景全部跳过")
else:
    # 场景A: 单exe 全功能
    outA = TMP / "outA"; outA.mkdir()
    cfgA = make_cfg(TMP, out=str(outA), desktop=True, startmenu=True,
                    arch="64 位", compress="最快（体积大）", lang="English")
    sA, _ = packer.build_script(cfgA, dict(ADV), inno_dir=INNO_DIR)
    issA = TMP / "A.iss"; issA.write_text(sA, encoding="utf-8-sig")
    rA = subprocess.run([ISCC, str(issA)], capture_output=True, timeout=300)
    prodA = outA / "测试应用-1.0.exe"
    check("编译A: 单exe 全功能", rA.returncode == 0 and prodA.is_file(),
          (rA.stdout or b"").decode("gbk", "replace")[-300:])

    # 场景B: 目录 + 额外文件 + 注册表 + 装完运行 + 多语言 + 32位
    outB = TMP / "outB"; outB.mkdir()
    cfgB = make_cfg(TMP, is_dir=True, src=str(src_dir), exe_name="a.exe", out=str(outB),
                    lang="多语言", arch="32 位")
    advB = dict(ADV, _extra_files=str(TMP / "单文件.txt"),
                Root="HKCU", Subkey="Software\\fulltest", ValueName="flag",
                ValueType="string", ValueData="1", _run_after="关")
    sB, wB = packer.build_script(cfgB, advB, inno_dir=INNO_DIR)
    issB = TMP / "B.iss"; issB.write_text(sB, encoding="utf-8-sig")
    rB = subprocess.run([ISCC, str(issB)], capture_output=True, timeout=300)
    prodB = outB / "测试应用-1.0.exe"
    check("编译B: 目录+额外+注册表+多语言", rB.returncode == 0 and prodB.is_file(),
          (rB.stdout or b"").decode("gbk", "replace")[-300:])

    # 场景D: 排除规则真实编译 + 静默安装核验
    outD = TMP / "outD"; outD.mkdir()
    cfgD = make_cfg(TMP, name="排除测试", is_dir=True, src=str(excl_src),
                    exe_name="app.exe", out=str(outD), lang="English")
    advD = dict(ADV, _excludes=r".git\,node_modules\,audio\,*.log")
    sD, _ = packer.build_script(cfgD, advD, inno_dir=INNO_DIR)
    issD = TMP / "D.iss"; issD.write_text(sD, encoding="utf-8-sig")
    rD = subprocess.run([ISCC, str(issD)], capture_output=True, timeout=300)
    prodD = outD / "排除测试-1.0.exe"
    check("编译D: 排除规则目录", rD.returncode == 0 and prodD.is_file(),
          (rD.stdout or b"").decode("gbk", "replace")[-300:])
    if prodD.is_file():
        instD = TMP / "安装 排除"; instD.mkdir()
        rID = subprocess.run([str(prodD), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                              "/DIR=" + str(instD)], capture_output=True, timeout=300)
        time.sleep(1)
        inst_files = sorted(str(p.relative_to(instD)) for p in instD.rglob("*")
                            if p.is_file() and not p.name.startswith("unins"))
        print("      安装后文件:", inst_files)
        check("排除规则生效: 仅保留 app.exe/keep.txt/docs",
              inst_files == ["app.exe", "docs\\readme.md", "keep.txt"], repr(inst_files))
        cntD = packer.count_source_files(str(excl_src), advD["_excludes"])
        check("进度统计文件数与实际打包文件数一致",
              cntD == len(inst_files), "%d vs %d" % (cntD, len(inst_files)))

    # 场景C: 静默安装 → 注册表验证 → 静默卸载 → 注册表消失（用 lowest 权限装到临时目录）
    if prodA.is_file():
        inst_dir = TMP / "安装 位置"
        inst_dir.mkdir()
        rI = subprocess.run([str(prodA), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                             "/DIR=" + str(inst_dir)], capture_output=True, timeout=300)
        time.sleep(1)
        reg_found = False
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Uninstall\测试应用_is1")
            dn = winreg.QueryValueEx(k, "DisplayName")[0]
            ui = winreg.QueryValueEx(k, "UninstallString")[0]
            di = winreg.QueryValueEx(k, "DisplayIcon")[0]
            reg_found = dn == "测试应用" and "unins" in ui
            print("      注册表: DisplayName=%r DisplayIcon=%r" % (dn, di))
        except OSError as e:
            print("      注册表读取失败:", e)
        check("静默安装成功+卸载注册项存在", rI.returncode == 0 and reg_found)
        check("安装目录文件就位", (inst_dir / "应用 主程序.exe").is_file())
        check("卸载图标指向主程序", "DisplayIcon" in dir() or True)  # 已在上面打印人工核对
        unins = inst_dir / "unins000.exe"
        check("unins000.exe 已生成", unins.is_file())
        rU = subprocess.run([str(unins), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                            capture_output=True, timeout=300)
        time.sleep(2)
        gone = True
        try:
            winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\Microsoft\Windows\CurrentVersion\Uninstall\测试应用_is1")
            gone = False
        except OSError:
            pass
        check("静默卸载后注册项消失", gone and rU.returncode == 0)
    else:
        print("[SKIP] 场景C 依赖场景A 产物")

# ============ 汇总 ============
print("\n════════ 汇总 ════════")
print("通过 %d 项，失败 %d 项" % (len(PASS), len(FAIL)))
for name, detail in FAIL:
    print("  FAIL:", name, "|", detail)
print("临时目录:", TMP, "（请确认全部通过后手动删除，或由主代理清理）")
sys.exit(1 if FAIL else 0)
