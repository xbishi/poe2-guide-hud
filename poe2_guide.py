# -*- coding: utf-8 -*-
"""
流放2 开荒向导 v0.1（国服）
=============================
合规说明：不读内存、不碰游戏进程、不自动按键。
只做两件官方允许的事：
  1) 监听游戏日志 Client.txt（和 Awakened PoE Trade 同款原理）识别当前地图
  2) 置顶悬浮窗展示开荒指引 + 必拿清单

快捷键（全局，游戏内直接按，可在 data/状态.json 改键）：
  *    收起 / 展开悬浮窗
  +    手动选择地图（自动检测偶尔失灵时用）
  -    重置当前地图的勾选
  /    热重载数据文件（改完 json 立即生效）
  .    透明度循环（94→80→65→50→35%）
  Num0 鼠标穿透开关（穿透时面板不挡游戏点击，再按切回）
  Num1 复制当前BD的购物主正则到剪贴板

BD 技能提示：悬浮窗按当前人物等级显示该阶段的技能链接组与购物正则按钮；
人物等级优先取日志升级行（reached level），取不到时按区域等级估算。

启动方式：双击 启动向导.bat（游戏开 窗口化/无边框 模式悬浮窗才可见）
"""

import json
import os
import queue
import re
import sys
import threading
import time
import ctypes
import difflib
from ctypes import wintypes
import tkinter as tk
from tkinter import ttk

BASE = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) \
    else os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")
DATA_FILE = os.path.join(DATA_DIR, "战役数据.json")
STATE_FILE = os.path.join(DATA_DIR, "状态.json")
UNKNOWN_FILE = os.path.join(DATA_DIR, "待补区域.txt")
DBG_FILE = os.path.join(DATA_DIR, "向导日志.txt")

# 国服（WeGame）与国际服日志路径候选，按顺序探测
LOG_CANDIDATES = [
    r"G:\WeGameApps\rail_apps\流放之路：降临(2002052)\logs\Client.txt",
    os.path.expanduser(r"~\Documents\My Games\Path of Exile 2\logs\Client.txt"),
]

RE_GEN = re.compile(r'Generating level (\d+) area "([^"]+)"')
RE_LOAD = re.compile(r"\[LOADING SCREEN\] \((.+?)\)")

# ---------------- 热键配置 ----------------
# 键名 → Windows 虚拟键码。* + - . / 为小键盘符号键（不受 NumLock 影响，推荐）；
# Num0~Num9 依赖 NumLock 开启；也支持 F1~F12、0~9、A~Z。
KEYMAP = {
    "*": 0x6A, "+": 0x6B, "-": 0x6D, ".": 0x6E, "/": 0x6F,
    "Num*": 0x6A, "Num+": 0x6B, "Num-": 0x6D, "Num.": 0x6E, "Num/": 0x6F,  # 别名，填键更直观
    "CapsLock": 0x14,
    **{f"Num{i}": 0x60 + i for i in range(10)},
    **{f"F{i}": 0x70 + (i - 1) for i in range(1, 13)},
    **{str(i): 0x30 + i for i in range(10)},
    **{chr(ord("A") + i): ord("A") + i for i in range(26)},
}
DEFAULT_HOTKEYS = {"显示/隐藏": "*", "手动选图": "+", "重置勾选": "-", "重载数据": "/",
                   "透明度": "Ctrl+Num.", "鼠标穿透": "Num0", "复制正则": "Ctrl+Num1",
                   "详情按住": "Num.",
                   **{f"勾选{i}": f"Num{i}" for i in range(1, 10)}}
ACTION_SHORT = {"显示/隐藏": "收展", "手动选图": "选图", "重置勾选": "重置勾选", "重载数据": "重载",
                "透明度": "透明", "鼠标穿透": "穿透", "复制正则": "复制正则",
                **{f"勾选{i}": f"勾{i}" for i in range(1, 10)}}
ACTION_IDS = [("显示/隐藏", 1), ("手动选图", 2), ("重置勾选", 3), ("重载数据", 4),
              ("透明度", 5), ("鼠标穿透", 6), ("复制正则", 7),
              *[(f"勾选{i}", 9 + i) for i in range(1, 10)]]
ALPHA_STEPS = [0.94, 0.80, 0.65, 0.50, 0.35]

# win32 扩展窗口样式(鼠标穿透 / 永不激活)
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_APPWINDOW = 0x00040000
LWA_COLORKEY = 0x00000001
LWA_ALPHA = 0x00000002
MOD_MAP = {"Ctrl": 0x0002, "Alt": 0x0001, "Shift": 0x0004}


def parse_hotkey(spec):
    """'Ctrl+Num1' -> (MOD_CONTROL|MOD_NOREPEAT, vk)；单键（含 * + - 等）直接查表"""
    spec = str(spec).strip()
    if spec in KEYMAP:
        return (0x4000, KEYMAP[spec])
    parts = [p.strip() for p in spec.split("+") if p.strip()]
    mod = 0x4000  # MOD_NOREPEAT
    vk = None
    for p in parts:
        if p in MOD_MAP:
            mod |= MOD_MAP[p]
        elif p in KEYMAP:
            vk = KEYMAP[p]
    return (mod, vk) if vk is not None else None

RE_LEVEL = re.compile(r"reached level (\d+)")
SKIP_NAMES = {"(null)", "(unknown)"}

# ---------------- 外观 ----------------
# 文字配色预设（三种；考虑色盲：不依赖红绿区分，"蓝黄"为蓝/黄高对比组合）
VERSION = "3.2.0"
KEY_COLOR = "#0a0a0a"    # 上层文字窗的透明色键（深色键：抗锯齿边缘晕在深色背景板上不可见）
FRAME_SIZES = {"小": 0.85, "中": 1.0, "大": 1.25}  # 框体三档预设（文字大小随档位走）
TEXT_PRESETS = {  # 全面板统一文字颜色（预设都做过深底对比度筛选，不依赖红绿区分）
    "象牙白": "#f0ead8",
    "亮金": "#ffd76a",
    "天蓝": "#8ec5ff",
    "薄荷青": "#5eead4",
}
SHEET_COLOR = "#15151f"  # 背景板颜色（透明度只作用于它）
C_BG = KEY_COLOR         # 上层窗自身背景=键色（被抠除）
C_HEADER = "#232332"     # 交互芯片底色
C_LINE = "#3a3a50"
C_SEL = "#34344a"
C_GOLD = "#f0ead8"       # 以下四种文字色=统一文字颜色（随设置变更）
C_TEXT = "#f0ead8"
C_DIM = "#c9c2b4"
C_DONE = "#c9c2b4"
FONT_FAMILY = "Microsoft YaHei UI"
FONT_SCALE = 1.0
F_TITLE = (FONT_FAMILY, 12, "bold")
F_BODY = (FONT_FAMILY, 11)
F_SMALL = (FONT_FAMILY, 9)


def apply_theme(name):
    """统一文字颜色：传预设名或 #十六进制；面板所有文字同色"""
    if name in TEXT_PRESETS:
        hexv = TEXT_PRESETS[name]
    elif isinstance(name, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", name):
        hexv = name
    else:
        hexv = TEXT_PRESETS["象牙白"]
    for k in ("C_GOLD", "C_TEXT", "C_DIM", "C_DONE"):
        globals()[k] = hexv


def set_font_scale(scale):
    """字体大小随缩放调整，面板尺寸随之自适应（wraplength 同步缩放）"""
    global FONT_SCALE, F_TITLE, F_BODY, F_SMALL
    FONT_SCALE = max(0.8, min(1.5, float(scale)))
    F_TITLE = (FONT_FAMILY, max(10, round(12 * FONT_SCALE)), "bold")
    F_BODY = (FONT_FAMILY, max(9, round(11 * FONT_SCALE)))
    F_SMALL = (FONT_FAMILY, max(8, round(9 * FONT_SCALE)))


def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


class GuideData:
    """战役数据：按区名 + 区代码双索引"""

    def __init__(self):
        self.raw = {}
        self.by_name = {}
        self.by_code = {}
        self.reload()

    def reload(self):
        self.raw = load_json(DATA_FILE, {"章节": []})
        self.by_name, self.by_code, self.by_en = {}, {}, {}
        self.all_zones = []
        for act in self.raw.get("章节", []):
            for z in act.get("区域", []):
                z["_act"] = act.get("act")
                self.by_name[z["名称"]] = z
                self.all_zones.append(z)
                if z.get("代码"):
                    self.by_code[z["代码"]] = z
                en = z.get("英文名")
                if en:
                    self.by_en[en.lower()] = z
                alias = z.get("别名")
                if alias:
                    for al in ([alias] if isinstance(alias, str) else alias):
                        self.by_name.setdefault(al.strip(), z)  # 别名也可命中，进模糊候选池

    def find(self, name=None, code=None):
        if name and name in self.by_name:
            return self.by_name[name]
        if code and code in self.by_code:
            return self.by_code[code]
        if name:
            en = self.by_en.get(name.lower())
            if en:
                return en
            if len(name) >= 4:  # 官方译名与预译名可能有 1-2 字差异
                cand = difflib.get_close_matches(name, list(self.by_name.keys()), n=1, cutoff=0.7)
                if cand:
                    return self.by_name[cand[0]]
        return None


class GuideBD:
    """BD 技能提示数据: 从 BD库 文件夹加载（每个BD一个 json，文件名=BD名）；
    文件夹为空/不存在时回退旧版单文件 BD提示.json"""

    def __init__(self, folder, legacy_file=None):
        self.folder = folder
        self.legacy_file = legacy_file
        self.data = {}
        self.reload()

    def reload(self):
        self.data = {}
        try:
            if os.path.isdir(self.folder):
                for fn in sorted(os.listdir(self.folder)):
                    if fn.endswith(".json") and not fn.startswith("_"):
                        stem = fn[:-5]
                        d = load_json(os.path.join(self.folder, fn), {})
                        if isinstance(d, dict) and "阶段" in d:
                            self.data[stem] = d  # 文件=单个BD体（文件名=BD名）
                        else:
                            for k, v in d.items():  # 兼容包裹格式 {"BD名": {...}}
                                if not str(k).startswith("_"):
                                    self.data[k] = v
                if self.data:
                    return
            if self.legacy_file and os.path.exists(self.legacy_file):
                self.data = load_json(self.legacy_file, {})
        except Exception:
            self.data = {}

    def names(self):
        return list(self.data.keys())

    def get(self, name):
        return self.data.get(name)

    def stage_for(self, level):
        for name in self.names():
            for stg in self.data[name].get("阶段", []):
                if level <= stg.get("maxLv", 999):
                    return stg
        return None



def _discover_logs():
    """全人群自动探测游戏日志：遍历盘符找 WeGame 国服 + 国际服 Documents + Steam"""
    cands = []
    import string
    for d in string.ascii_uppercase:
        root = d + ":" + os.sep
        if not os.path.exists(root):
            continue
        for base in (os.path.join(root, "WeGameApps", "rail_apps"),
                     os.path.join(root, "Program Files", "WeGame", "rail_apps"),
                     os.path.join(root, "WeGame", "rail_apps")):
            if not os.path.isdir(base):
                continue
            try:
                for app in os.listdir(base):
                    lg = os.path.join(base, app, "logs", "Client.txt")
                    if os.path.exists(lg):
                        cands.append(lg)
            except OSError:
                pass
    cands.append(os.path.expanduser(r"~\Documents\My Games\Path of Exile 2\logs\Client.txt"))
    for d in "CDEFGH":
        cands.append(os.path.join(f"{d}:", "SteamLibrary", "steamapps", "common",
                                  "Path of Exile 2", "logs", "Client.txt"))
        cands.append(os.path.join(f"{d}:", "Program Files (x86)", "Steam", "steamapps",
                                  "common", "Path of Exile 2", "logs", "Client.txt"))
    seen, out = set(), []
    for c in cands:
        if c in seen:
            continue
        seen.add(c)
        if os.path.exists(c):
            out.append(c)
    # 优先级：流放2降临 > 含 poe2/Path of Exile 2 > 最近修改
    def score(c):
        sc = 0
        low = c.lower()
        if "降临" in c or "2002052" in c:
            sc += 100
        if "poe2" in low or "path of exile 2" in low:
            sc += 50
        try:
            sc += int(os.path.getmtime(c) // 100000)  # 越新越靠前
        except OSError:
            pass
        return sc
    return sorted(out, key=score, reverse=True)


class LogWatcher:
    """监听 Client.txt，配对 Generating + LOADING SCREEN 识别切图
    注意：本机 Python 3.13.15 上 Thread【子类】方式引导异常（run 不被执行），
    因此改用 Thread(target=...) 函数式线程——同进程内实测稳定。"""

    def __init__(self, events, path_override=None):
        self.events = events
        self.path = path_override
        if not self.path:
            found = _discover_logs()
            if found:
                self.path = found[0]
            else:
                for p in LOG_CANDIDATES:
                    if os.path.exists(p):
                        self.path = p
                        break
        self.pending = None  # (code, level, ts)
        self.last_zone = self.last_code = self.last_level = None
        self.last_char_level = None
        self.bootstrapping = False
        self._stop_flag = threading.Event()
        self._t = None

    def start(self):
        self._t = threading.Thread(target=self._worker, daemon=True)
        self._t.start()

    def _emit(self, name, code="", level=""):
        name = name.strip()
        if not name or name in SKIP_NAMES:
            return
        self.events.put({"kind": "zone", "name": name, "code": code, "level": level})

    def _bootstrap(self):
        """启动时回放整个日志，找出最后一次进图并回发（不逐条发）"""
        self.bootstrapping = True
        try:
            with open(self.path, "r", encoding="utf-8", errors="replace") as f:
                for ln in f:
                    self._parse(ln)
        except Exception:
            pass
        self.bootstrapping = False
        if self.last_zone and self.last_zone.strip() not in SKIP_NAMES:
            self._emit(self.last_zone, self.last_code or "", self.last_level or "")

    def _parse(self, ln):
        m = RE_LEVEL.search(ln)
        if m:
            self.last_char_level = int(m.group(1))
            if not self.bootstrapping:
                self.events.put({"kind": "levelup", "level": self.last_char_level})
            return
        m = RE_GEN.search(ln)
        if m:
            self.pending = (m.group(2), m.group(1), time.time())
            return
        m = RE_LOAD.search(ln)
        if m:
            code, level = "", ""
            if self.pending and time.time() - self.pending[2] < 20:
                code, level = self.pending[0], self.pending[1]
            self.last_zone, self.last_code, self.last_level = m.group(1), code, level
            if not self.bootstrapping:
                self._emit(m.group(1), code, level)

    def _worker(self):
        if not self.path:
            self.events.put({"kind": "nolog"})
            return
        self._bootstrap()
        try:
            f = open(self.path, "r", encoding="utf-8", errors="replace")
            f.seek(0, os.SEEK_END)
            pos = f.tell()
            self.events.put({"kind": "watching", "path": self.path})
        except Exception as e:
            self.events.put({"kind": "error", "msg": str(e)})
            return
        while not self._stop_flag.is_set():
            try:
                size = os.path.getsize(self.path)
                if size < pos:  # 日志被轮转/重开
                    f.seek(0)
                    pos = 0
                chunk = f.read()
                if chunk:
                    pos = f.tell()
                    for ln in chunk.splitlines():
                        if ln.strip():
                            self._parse(ln)
            except Exception:
                pass
            self._stop_flag.wait(0.5)

    def stop(self):
        self._stop_flag.set()


class Hotkeys:
    """Windows 原生 RegisterHotKey，无第三方依赖（函数式线程，理由同 LogWatcher）
    键位从 状态.json 的"热键"读取，改完按重载键即时生效。"""

    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012

    def __init__(self, events, mapping):
        self.events = events
        self.mapping = mapping  # {"显示/隐藏": "*", ...}
        self.tid = None
        self._t = None

    def start(self):
        self._t = threading.Thread(target=self._worker, daemon=True)
        self._t.start()

    def _worker(self):
        u32 = ctypes.windll.user32
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        registered = {}
        failed = []
        for action, kid in ACTION_IDS:
            spec = self.mapping.get(action, "")
            parsed = parse_hotkey(spec)
            if parsed is None:
                failed.append(f"{ACTION_SHORT[action]}={spec}(键名不识别)")
                continue
            mod, vk = parsed
            if u32.RegisterHotKey(None, kid, mod, vk):
                registered[kid] = action
            else:
                failed.append(f"{ACTION_SHORT[action]}={spec}(被占用)")
        if failed:
            self.events.put({"kind": "hotkey_fail", "msg": ";".join(failed)})
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == self.WM_HOTKEY and msg.wParam in registered:
                self.events.put({"kind": "hotkey", "id": msg.wParam})

    def stop(self):
        if self.tid:
            ctypes.windll.user32.PostThreadMessageW(self.tid, self.WM_QUIT, 0, 0)


class Picker(tk.Toplevel):
    """F9 手动选图窗口"""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("选择地图")
        self.configure(bg="#1c1c28")
        self.attributes("-topmost", True)
        self.geometry("420x480+200+120")
        self.protocol("WM_DELETE_WINDOW", self.hide)

        top = tk.Frame(self, bg=C_BG)
        top.pack(fill="x", padx=8, pady=(8, 4))
        tk.Label(top, text="搜索：", bg=C_BG, fg=C_TEXT, font=F_BODY).pack(side="left")
        self.var_q = tk.StringVar()
        self.var_q.trace_add("write", lambda *_: self.fill())
        tk.Entry(top, textvariable=self.var_q, bg="#26263a", fg=C_TEXT,
                 insertbackground=C_TEXT, font=F_BODY).pack(side="left", fill="x", expand=True)

        self.lb = tk.Listbox(self, bg="#202030", fg=C_TEXT, font=F_BODY,
                             selectbackground=C_GOLD, selectforeground="#1a1a26",
                             activestyle="none")
        self.lb.pack(fill="both", expand=True, padx=8, pady=8)
        self.lb.bind("<Double-Button-1>", self.pick)
        self.lb.bind("<Return>", self.pick)
        self.fill()

    def hide(self):
        self.withdraw()

    def toggle(self):
        self.deiconify() if not self.winfo_viewable() else self.hide()
        self.lift()

    def fill(self):
        q = self.var_q.get().strip().lower()
        self.rows = []
        self.lb.delete(0, "end")
        for act in self.app.data.raw.get("章节", []):
            for z in act.get("区域", []):
                a = act.get("act")
                a_txt = f"第{a}章" if isinstance(a, int) else str(a)
                lv = z.get("等级")
                lv_txt = f" Lv{lv}" if lv else ""
                label = f"{a_txt} · {z['名称']}  ({z.get('类型','?')}{lv_txt} {z.get('代码','')})"
                row = (act.get("act"), z["名称"])
                if q and q not in label.lower():
                    continue
                self.rows.append(row)
                self.lb.insert("end", label)

    def pick(self, _=None):
        sel = self.lb.curselection()
        if not sel and self.rows:
            sel = (0,)
        if sel:
            _, name = self.rows[sel[0]]
            self.app.show_zone_by_name(name)
        self.hide()


class App:
    def __init__(self, selftest=False):
        self.root = tk.Tk()
        self.root.withdraw()
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        self.data = GuideData()
        self.bd_data = GuideBD(os.path.join(DATA_DIR, "BD库"),
                               legacy_file=os.path.join(DATA_DIR, "BD提示.json"))
        self.state = load_json(STATE_FILE, {"勾选": {}, "窗口": {"x": 60, "y": 180}})
        self.state.setdefault("透明度", 0.94)
        self.state.setdefault("穿透", False)
        self.state.setdefault("主题", "象牙白")
        if self.state["主题"] not in TEXT_PRESETS:
            self.state["主题"] = "象牙白"
        self.state.setdefault("框体", "中")
        if self.state["框体"] not in FRAME_SIZES:
            self.state["框体"] = "中"
        self.state.setdefault("显示BD提示", True)
        self.state.setdefault("日志路径", "")
        self.state.setdefault("腾讯文档URL", "")
        self.state.setdefault("当前BD", "毒弓")
        self.state.setdefault("人物等级", 1)
        apply_theme(self.state["主题"])
        set_font_scale(FRAME_SIZES.get(self.state.get("框体", "中"), 1.0))
        self._clickthrough = bool(self.state.get("穿透"))
        self._flash_job = None
        self._detail = False   # 按住「详情按住」键时进入详情模式
        self._preview_showbd = None  # 设置窗里 BD 开关的实时预览（None=未在预览）
        self._collapsed = False  # 收起模式：只保留标题栏
        saved_keys = self.state.get("热键", {})
        if "勾选1" not in saved_keys or "详情按住" not in saved_keys:
            # 旧版配置升级：透明度/复制正则的旧键位会让位给新功能，回退默认组合键
            saved_keys = {k: v for k, v in saved_keys.items()
                          if k not in ("透明度", "复制正则")}
        self.hotkey_map = {**DEFAULT_HOTKEYS, **saved_keys}
        self.state["热键"] = self.hotkey_map  # 持久化键位，负责人可直接改 状态.json
        self.hotkeys = None
        self.current = None      # 当前区数据 dict 或 None
        self.current_name = ""
        self.events = queue.Queue()

        self.panel = self._build_panel()
        self.picker = None
        self._apply_window_pos()
        self._apply_clickthrough()
        self._apply_noactivate()
        self._apply_alpha()
        self._apply_layered()
        self._sync_sheet()
        self.root.after(400, self._apply_layered)  # 窗口完全映射后再涂一次

        if not selftest:  # 自测模式不注册全局热键、不监听日志
            self.hotkeys = Hotkeys(self.events, self.hotkey_map)
            self.hotkeys.start()
            self.watcher = LogWatcher(self.events, path_override=self.state.get("日志路径") or None)
            self.watcher.start()
        self._dbg(f"—— 启动 selftest={selftest} 键位={self.hotkey_map}")
        self.root.after(120, self._poll)
        self.root.after(2500, self._keep_top)

    # ---------- 透明度 / 鼠标穿透 / 剪贴板 ----------
    def _overlay_hwnds(self):
        """两个窗口的句柄：背景板 + 文字层"""
        out = []
        for w in (getattr(self, "sheet", None), self.panel):
            if w is not None and w.winfo_exists():
                out.append(ctypes.windll.user32.GetParent(w.winfo_id()))
        return out

    def _apply_noactivate(self):
        """WS_EX_NOACTIVATE: 点击悬浮窗不抢游戏焦点 → 输入法不会被触发。
        鼠标事件(勾选/按钮/拖动)照常送达面板。随 _keep_top 周期重涂。
        文字层额外加 WS_EX_APPWINDOW：在任务栏出现入口，出问题可右键关闭。"""
        try:
            u32 = ctypes.windll.user32
            for i, hwnd in enumerate(self._overlay_hwnds()):
                style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                style |= WS_EX_NOACTIVATE
                if i == 1:  # 文字层（panel）
                    style |= WS_EX_APPWINDOW
                u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        except Exception:
            pass

    def _apply_clickthrough(self):
        """WS_EX_TRANSPARENT + WS_EX_LAYERED: 鼠标事件穿透悬浮窗(不挡游戏点击)。
        穿透时无法点面板, 再按热键切回; 隐藏/显示后 HWND 可能重建, _keep_top 会重涂。
        背景板(sheet)永远穿透——它没有任何交互元素。"""
        try:
            for i, hwnd in enumerate(self._overlay_hwnds()):
                style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if self._clickthrough or i == 0:  # 第一个=背景板：永远穿透
                    style |= WS_EX_TRANSPARENT | WS_EX_LAYERED
                else:
                    style &= ~WS_EX_TRANSPARENT
                ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
        except Exception:
            pass

    def _apply_alpha(self):
        """透明度只作用于背景板（sheet）——统一走 win32 分层通道"""
        self._apply_layered()

    def _apply_layered(self):
        """win32 全接管分层：
        - 文字层 = COLORKEY：KEY_COLOR 像素抠掉（透出背景板），文字/芯片不透明
        - 背景板 = ALPHA：滑条实时调透明度
        （Tk 的 -transparentcolor 在本机渲染管线不生效，故直接调 API）"""
        try:
            self.panel.update_idletasks()
            u32 = ctypes.windll.user32
            hwnd_fg = u32.GetParent(self.panel.winfo_id())
            hwnd_bg = u32.GetParent(self.sheet.winfo_id())
            for hwnd in (hwnd_fg, hwnd_bg):
                style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                if not style & WS_EX_LAYERED:
                    u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
            # COLORREF = 0x00BBGGRR
            kc = KEY_COLOR.lstrip("#")
            colorref = (int(kc[4:6], 16) << 16) | (int(kc[2:4], 16) << 8) | int(kc[0:2], 16)
            u32.SetLayeredWindowAttributes(hwnd_fg, colorref, 0, LWA_COLORKEY)
            alpha = max(1, int(float(self.state.get("透明度", 0.94)) * 255))
            u32.SetLayeredWindowAttributes(hwnd_bg, 0, alpha, LWA_ALPHA)
        except Exception:
            pass

    def _sync_sheet(self):
        """背景板与文字层位置/尺寸同步"""
        try:
            self.panel.update_idletasks()
            self.sheet.geometry(self.panel.geometry())
        except Exception:
            pass

    def _flash(self, msg):
        """底栏提示 2.5 秒后还原"""
        try:
            self.lbl_footer.config(text=msg)
        except Exception:
            return
        if self._flash_job:
            try:
                self.root.after_cancel(self._flash_job)
            except Exception:
                pass
        self._flash_job = self.root.after(2500, lambda: self.lbl_footer.config(text=self._footer_text()))

    def _copy_text(self, text):
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
        except Exception:
            pass

    # ---------- 悬浮窗 ----------
    def _build_panel(self):
        # 背景板：半透明暗板（透明度滑条只作用于它），永久鼠标穿透
        self.sheet = tk.Toplevel(self.root)
        self.sheet.overrideredirect(True)
        self.sheet.attributes("-topmost", True)
        theme_sheet = SHEET_COLOR
        self.sheet.configure(bg=theme_sheet)

        # 文字层：自身背景用键色抠除（win32 COLORKEY，见 _apply_layered），只显示文字/芯片
        p = tk.Toplevel(self.root)
        p.overrideredirect(True)
        p.attributes("-topmost", True)
        p.title("流放2开荒向导 v" + VERSION)
        p.configure(bg=KEY_COLOR)

        self.header = tk.Frame(p, bg=C_HEADER)
        self.header.pack(fill="x")
        self.lbl_title = tk.Label(self.header, text="流放2开荒向导", bg=C_HEADER,
                                  fg=C_GOLD, font=F_TITLE)
        self.lbl_title.pack(side="left", padx=(10, 4), pady=6)
        self.lbl_sub = tk.Label(self.header, text="", bg=C_HEADER, fg=C_DIM, font=F_SMALL)
        self.lbl_sub.pack(side="left")
        btn_quit = tk.Label(self.header, text="✕", bg=C_HEADER, fg=C_DIM,
                            font=F_BODY, padx=10, cursor="hand2")
        btn_quit.pack(side="right")
        btn_quit.bind("<Button-1>", lambda e: self.quit())
        self._btn_min = tk.Label(self.header, text="▲", bg=C_HEADER, fg=C_DIM,
                                 font=F_BODY, padx=10, cursor="hand2")
        self._btn_min.pack(side="right")
        self._btn_min.bind("<Button-1>", lambda e: self._toggle_collapse())
        btn_set = tk.Label(self.header, text="⚙", bg=C_HEADER, fg=C_DIM,
                           font=F_BODY, padx=10, cursor="hand2")
        btn_set.pack(side="right")
        btn_set.bind("<Button-1>", lambda e: self._open_settings())

        self.body = tk.Frame(p, bg=KEY_COLOR)
        self.body.pack(fill="both", expand=True, padx=10, pady=8)
        self._wrap = int(390 * FONT_SCALE)
        self.lbl_footer = tk.Label(p, text=self._footer_text(),
                                   bg=C_BG, fg=C_DIM, font=F_SMALL,
                                   wraplength=self._wrap, justify="left")
        self.lbl_footer.pack(fill="x", padx=10, pady=(0, 6))


        # 拖动（标题条）
        for w in (self.header, self.lbl_title, self.lbl_sub):
            w.bind("<Button-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
        return p

    def _drag_start(self, e):
        self._dx, self._dy = e.x, e.y

    def _drag_move(self, e):
        x = self.panel.winfo_x() + e.x - self._dx
        y = self.panel.winfo_y() + e.y - self._dy
        self.panel.geometry(f"+{x}+{y}")
        self.sheet.geometry(f"+{x}+{y}")
        sw = getattr(self, "_settings_win", None)
        if sw is not None and sw.winfo_exists():
            pw = max(self.panel.winfo_width(), 200)
            sw.geometry(f"+{x + pw + 12}+{y}")
        self.state.setdefault("窗口", {})["x"], self.state["窗口"]["y"] = x, y

    def _apply_window_pos(self):
        w = self.state.get("窗口", {})
        pos = f"+{w.get('x', 60)}+{w.get('y', 180)}"
        self.panel.geometry(pos)
        self.sheet.geometry(pos)

    def _pretty_key(self, key):
        if key in ("*", "+", "-", "/", "."):
            return f"小键盘{key}"
        if key.startswith("Num"):
            return f"小键盘{key[3:]}"
        return key

    def _footer_text(self):
        # 精简底栏：只留核心键位（完整键位表按住「详情」键查看）
        parts = [f"{self._pretty_key(self.hotkey_map.get('显示/隐藏', '?'))} 收展",
                 f"{self._pretty_key(self.hotkey_map.get('勾选1', '?'))}~{self._pretty_key(self.hotkey_map.get('勾选9', '?'))} 勾选/取消事项",
                 f"按住{self._pretty_key(self.hotkey_map.get('详情按住', 'CapsLock'))} 详情"]
        return " · ".join(parts)

    def _update_header(self, name=None):
        name = name or (self.current.get("名称") if self.current else self.current_name) or "流放2开荒向导"
        self.lbl_title.config(text=f"📍 {name}")
        if self._collapsed:
            key = self._pretty_key(self.hotkey_map.get("显示/隐藏", "Num*"))
            extra = f" · 按{key}展开"
        else:
            act, typ, lv_txt = getattr(self, "_zone_txt", ("", "", ""))
            extra = f" · {act}" + (f" · {typ}" if typ else "") + lv_txt
        self.lbl_sub.config(text=extra.lstrip(" ·"))

    VK_MOD = {"Ctrl": 0x11, "Alt": 0x12, "Shift": 0x10}

    def _check_detail_hold(self):
        """轮询「详情按住」键的物理状态：按住→详情模式，松开→极简"""
        spec = parse_hotkey(self.hotkey_map.get("详情按住", "CapsLock"))
        if not spec:
            return
        mod, vk = spec
        u32 = ctypes.windll.user32
        held = bool(u32.GetAsyncKeyState(vk) & 0x8000)
        if held:
            for name, bit in (("Ctrl", 0x0002), ("Alt", 0x0001), ("Shift", 0x0004)):
                if mod & bit and not (u32.GetAsyncKeyState(self.VK_MOD[name]) & 0x8000):
                    held = False
                    break
        if held != self._detail:
            self._detail = held
            self.render()

    def _keep_top(self):
        try:
            if self.panel.winfo_viewable():
                self.panel.attributes("-topmost", True)
                self.sheet.attributes("-topmost", True)
                self.sheet.lift()
                self.panel.lift()
                self._apply_clickthrough()
                self._apply_noactivate()
                self._apply_layered()
                self._sync_sheet()
        except Exception:
            pass
        self.root.after(2500, self._keep_top)

    # ---------- 内容渲染 ----------
    def render(self):
        self._wrap = int(390 * FONT_SCALE)  # 面板宽度随字体缩放自适应
        for w in self.body.winfo_children():
            w.destroy()
        z = self.current
        if z is None:
            self._update_header(self.current_name or "未收录区域")
            tk.Label(self.body, text="该图数据待补（已自动记录到 data/待补区域.txt）",
                     bg=C_BG, fg=C_DIM, font=F_BODY, wraplength=380, justify="left").pack(anchor="w")
            items = self._current_items()
            done = self.state["勾选"].setdefault(self.current_name, {})
            n_done = sum(1 for it in items if done.get(it))
            tk.Label(self.body, text=f"✅ 事项（{n_done}/{len(items)}）· 小键盘数字勾选",
                     bg=C_BG, fg=C_TEXT, font=F_BODY).pack(anchor="w")
            for i, it in enumerate(items, 1):
                var = tk.BooleanVar(value=bool(done.get(it)))
                cb = tk.Checkbutton(self.body, text=f"{i}·{it}", variable=var, bg=C_HEADER, fg=C_TEXT,
                                    font=F_BODY, anchor="w", activebackground=C_HEADER,
                                    selectcolor=C_SEL, highlightthickness=0, bd=0)
                cb.pack(anchor="w")
                cb.config(command=lambda v=var, item=it: self._toggle_generic(v, item))
                if var.get():
                    cb.config(fg=C_DONE)
            self._render_bd_hint()
            if self._detail:
                self._render_detail(None)
            return
        act = z.get("_act", "?")
        act_txt = f"第{act}章" if isinstance(act, int) else str(act)
        typ = z.get("类型", "")
        lv = z.get("等级")
        lv_txt = f" · Lv{lv}" if lv else ""
        self._zone_txt = (act_txt, typ, lv_txt)
        self._update_header(z["名称"])

        def line(text, fg=C_TEXT, bold=False, pre=""):
            fnt = ("Microsoft YaHei UI", 11, "bold") if bold else F_BODY
            tk.Label(self.body, text=pre + text, bg=C_BG, fg=fg, font=fnt,
                     wraplength=self._wrap, justify="left").pack(anchor="w", pady=1)

        # 极简模式：必拿+支线 合并成统一编号事项清单（小键盘数字勾选）
        items = self._current_items()
        done = self.state["勾选"].setdefault(z["名称"], {})
        n_done = sum(1 for it in items if done.get(it))
        tk.Label(self.body, text=f"✅ 事项（{n_done}/{len(items)}）· 小键盘数字勾选",
                 bg=C_BG, fg=C_TEXT, font=F_BODY).pack(anchor="w")
        for i, it in enumerate(items, 1):
            var = tk.BooleanVar(value=bool(done.get(it)))
            cb = tk.Checkbutton(self.body, text=f"{i}·{it}", variable=var,
                                bg=C_HEADER, fg=C_TEXT, font=F_BODY, anchor="w",
                                activebackground=C_HEADER, activeforeground=C_TEXT,
                                selectcolor=C_SEL, highlightthickness=0, bd=0)
            cb.pack(anchor="w")
            cb.config(command=lambda v=var, item=it, zone=z["名称"], lab=cb:
                      self._toggle_item(v, item, zone, lab))
            if var.get():
                cb.config(fg=C_DONE)
        if z.get("奖励"):
            line(z["奖励"], fg=C_GOLD, pre="🎁 ")
        if z.get("BOSS"):
            line(z["BOSS"], fg=C_TEXT, pre="⚔ ")
        self._render_bd_hint()
        if self._detail:
            self._render_detail(z)

    def _render_detail(self, z):
        """按住「详情按住」键：显示目标/路线/备注 + 完整键位表"""
        tk.Frame(self.body, bg=C_LINE, height=1).pack(fill="x", pady=4)

        def dline(text, fg=C_DIM, pre=""):
            tk.Label(self.body, text=pre + text, bg=C_BG, fg=fg, font=F_SMALL,
                     wraplength=self._wrap, justify="left").pack(anchor="w", pady=1)

        if z is not None:
            if z.get("目标"):
                dline(z["目标"], fg=C_GOLD, pre="🎯 ")
            for r in z.get("路线", []):
                dline(r, pre="➜ ")
            if z.get("备注"):
                dline(z["备注"], pre="📝 ")
        else:
            dline("未收录区域暂无详细指引（区名已记录，待补数据）")
        dline("⌨ 完整快捷键", fg=C_GOLD)
        for a, _ in ACTION_IDS:
            if a.startswith("勾选"):
                continue
            dline(f"{self._pretty_key(self.hotkey_map.get(a, '?'))} = {ACTION_SHORT[a]}")
        k1 = self._pretty_key(self.hotkey_map.get("勾选1", "Num1"))
        k9 = self._pretty_key(self.hotkey_map.get("勾选9", "Num9"))
        dline(f"{k1}~{k9} = 勾选对应编号事项")
        dline(f"按住 {self._pretty_key(self.hotkey_map.get('详情按住', 'CapsLock'))} = 显示/收起本详情")

    def _current_items(self):
        """当前区统一事项清单 = 必拿 + 支线（未知区给通用两项）"""
        z = self.current
        if z is None:
            return ["传送点（若有）", "任务物品（见游戏内任务栏）"]
        out = list(z.get("必拿", []))
        out += [it for it in z.get("支线", []) if it not in out]
        return out

    def _toggle_nth(self, n):
        """小键盘数字：勾选/取消第 n 项"""
        items = self._current_items()
        if n < 1 or n > len(items):
            self._flash(f"第{n}项不存在（共{len(items)}项）")
            return
        it = items[n - 1]
        done = self.state["勾选"].setdefault(self.current_name, {})
        done[it] = not done.get(it)
        save_json(STATE_FILE, self.state)
        self.render()
        mark = "✓" if done[it] else "✗"
        self._flash(f"{n}·{it[:16]} {mark}")

    def _render_bd_hint(self):
        showbd = self._preview_showbd if self._preview_showbd is not None \
            else self.state.get("显示BD提示", True)
        if not showbd:
            return
        bd = self.bd_data.get(self.state.get("当前BD", "毒弓"))
        if not bd:
            return
        lv = int(self.state.get("人物等级", 1) or 1)
        stg = self.bd_data.stage_for(lv)

        # 标题行 + 收放控件（大号正方形钮固定最右，左侧配文字提示）
        bd_collapsed = bool(self.state.get("BD收起"))
        head = tk.Frame(self.body, bg=C_HEADER)
        head.pack(fill="x")
        tk.Label(head, text=f"⚔ BD技能链接（Lv{lv}）", bg=C_HEADER, fg=C_GOLD,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(side="left", padx=(6, 0))
        self._square_chip(head, ("▾" if not bd_collapsed else "▸"),
                          self._toggle_bd_hint, big=True).pack(side="right", padx=(0, 6))
        _bd_lbl = tk.Label(head, text=("收起" if not bd_collapsed else "打开"), bg=C_HEADER,
                           fg=C_TEXT, font=F_BODY, cursor="hand2")
        _bd_lbl.pack(side="right")
        _bd_lbl.bind("<Button-1>", lambda e: self._toggle_bd_hint())
        # BD 切换行：固定宽度横向滚动（按住拖动左右滑，点按选择）
        strip = tk.Frame(self.body, bg=C_HEADER)
        strip.pack(fill="x")
        cv = tk.Canvas(strip, height=28, bg=C_HEADER, highlightthickness=0)
        cv.pack(fill="x")
        inner = tk.Frame(cv, bg=C_HEADER)
        cv.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        self._bd_cv = cv
        self._bd_moved = False
        self._bd_last_x = None
        for name in self.bd_data.names():
            cur = self.state.get("当前BD") == name
            b = tk.Label(inner, text=f"[{name}]", bg=C_HEADER,
                         fg=(C_GOLD if cur else C_DIM), font=F_SMALL, cursor="hand2")
            b.pack(side="left", padx=(8, 2), pady=4)
            b.bind("<Button-1>", lambda e: setattr(self, "_bd_moved", False))
            b.bind("<ButtonRelease-1>", lambda e, n=name: self._bd_click(n))
        doc = tk.Label(inner, text="[📄详情]", bg=C_HEADER, fg="#7fb0ff", font=F_SMALL, cursor="hand2")
        doc.pack(side="left", padx=(12, 8), pady=4)
        doc.bind("<Button-1>", lambda e: setattr(self, "_bd_moved", False))
        doc.bind("<ButtonRelease-1>", lambda e: self._bd_click_doc())
        cv.bind("<Button-1>", lambda e: setattr(self, "_bd_moved", False))
        cv.bind("<B1-Motion>", self._bd_hscroll)
        inner.bind("<Button-1>", lambda e: setattr(self, "_bd_moved", False))
        inner.bind("<B1-Motion>", self._bd_hscroll)

        if bd_collapsed or stg is None:
            return
        # 阶段时间线：让更换节点一目了然
        stages = bd.get("阶段", [])
        cur_i = next((i for i, st in enumerate(stages) if lv <= st.get("maxLv", 999)), None)
        if stages:
            tl = " → ".join(("★" if cur_i == i else str(i + 1)) + st.get("名称", f"阶段{i + 1}") + f"(≤{st.get('maxLv', '?')})"
                            for i, st in enumerate(stages))
            tk.Label(self.body, text="⏳ " + tl, bg=C_BG, fg=C_DIM, font=F_SMALL,
                     wraplength=self._wrap, justify="left").pack(anchor="w", pady=(2, 0))
            if cur_i is not None and cur_i + 1 < len(stages):
                nxt = stages[cur_i + 1]
                tk.Label(self.body, text=f"⏭ 下一档 Lv{nxt.get('maxLv', '?')}：{nxt.get('名称', '')}",
                         bg=C_BG, fg=C_DIM, font=F_SMALL).pack(anchor="w")
        for s2 in stg.get("技能组", []):
            tk.Label(self.body, text="◆ " + s2, bg=C_BG, fg=C_TEXT, font=F_SMALL,
                     wraplength=self._wrap, justify="left", anchor="w").pack(anchor="w")
        tip = stg.get("提示", "")
        if tip:
            tk.Label(self.body, text="💡 " + tip, bg=C_BG, fg=C_DIM, font=F_SMALL,
                     wraplength=self._wrap, justify="left", anchor="w").pack(anchor="w")
        row2 = tk.Frame(self.body, bg=C_HEADER)
        row2.pack(fill="x", pady=(3, 0))
        for rx in stg.get("正则", [])[:6]:
            b = tk.Label(row2, text=f"[{rx['标签']}]", bg=C_HEADER, fg="#7fb0ff",
                         font=F_SMALL, cursor="hand2")
            b.pack(side="left", padx=(0, 6))
            b.bind("<Button-1>", lambda e, t=rx["表达式"], lab=rx["标签"]:
                   (self._copy_text(t), self._flash(f"已复制正则[{lab}]")))

    def _square_chip(self, parent, glyph, cmd, big=False):
        """正方形图标按钮（24/28px，文字居中）"""
        size = 28 if big else 24
        fnt = ("Microsoft YaHei UI", 12, "bold") if big else F_SMALL
        sq = tk.Frame(parent, width=size, height=size, bg=C_HEADER)
        sq.pack_propagate(False)
        lb = tk.Label(sq, text=glyph, bg=C_HEADER, fg=C_TEXT, font=fnt, cursor="hand2")
        lb.place(relx=0.5, rely=0.5, anchor="center")
        lb.bind("<Button-1>", lambda e: cmd())
        sq.bind("<Button-1>", lambda e: cmd())
        return sq

    def _bd_hscroll(self, e):
        """BD 切换行按住拖动左右滑动"""
        last = getattr(self, "_bd_last_x", None)
        if last is not None:
            delta = last - e.x
            if abs(delta) >= 3:
                self._bd_moved = True
                self._bd_cv.xview_scroll(int(delta), "units")
        self._bd_last_x = e.x

    def _bd_click(self, n):
        if getattr(self, "_bd_moved", False):
            return
        self._switch_bd(n)

    def _bd_click_doc(self):
        if getattr(self, "_bd_moved", False):
            return
        self._open_bd_detail(self.state.get("当前BD", ""))

    def _open_bd_detail(self, name):
        """把 BD json 渲染成 HTML 详情页（全阶段细节）并打开"""
        import html as _h
        bd = self.bd_data.get(name)
        if not bd:
            self._flash(f"未找到BD：{name}")
            return
        css = """
        body{background:#14141e;color:#e8e4d8;font-family:'Microsoft YaHei UI',sans-serif;
             max-width:760px;margin:0 auto;padding:24px;line-height:1.7}
        h1{color:#d4b06a;border-bottom:2px solid #d4b06a;padding-bottom:8px}
        h2{color:#d4b06a;margin-top:28px}
        h3{color:#9fb8d0;margin-bottom:4px}
        .lv{background:#2a2a3a;color:#d4b06a;border-radius:4px;padding:2px 8px;font-size:0.85em}
        ul{margin:4px 0;padding-left:1.4em}
        li{margin:2px 0}
        .tip{background:#1e2430;border-left:3px solid #d4b06a;padding:8px 12px;border-radius:4px}
        table{border-collapse:collapse;width:100%;margin:6px 0}
        td{border:1px solid #3a3a50;padding:4px 8px}
        code{background:#232332;padding:1px 6px;border-radius:3px;color:#7fb0ff;word-break:break-all}
        .meta{color:#9a94a6;font-size:0.9em}
        """
        stages = bd.get("阶段", [])
        blocks = []
        for i, st in enumerate(stages, 1):
            skills = "".join(f"<li>{_h.escape(x)}</li>" for x in st.get("技能组", []))
            regs = "".join(
                "<tr><td>" + _h.escape(r.get("标签", "")) + "</td><td><code>"
                + _h.escape(r.get("表达式", "")) + "</code></td></tr>"
                for r in st.get("正则", []))
            tip = ("<h3>提示</h3><p class='tip'>" + _h.escape(st.get("提示", "")) + "</p>") if st.get("提示") else ""
            reg_html = ("<h3>购物正则</h3><table><tr><th>标签</th><th>表达式</th></tr>" + regs + "</table>") if regs else ""
            blocks.append(
                "<div class='stage'><h2>阶段" + str(i) + " · " + _h.escape(st.get("名称", ""))
                + " <span class='lv'>Lv≤" + _h.escape(str(st.get("maxLv", "?"))) + "</span></h2>"
                + "<h3>技能组</h3><ul>" + skills + "</ul>" + tip + reg_html + "</div>")
        doc = ("<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
               "<title>" + _h.escape(name) + " · 开荒向导BD详情</title><style>" + css + "</style></head><body>"
               "<h1>" + _h.escape(name) + "</h1>"
               "<p class='meta'>" + _h.escape(str(bd.get("说明", ""))) + "</p>"
               + "".join(blocks)
               + "<p class='meta'>由开荒向导 v" + VERSION + " 从 data/BD库/" + _h.escape(name)
               + ".json 生成 · 改 JSON 后重新打开即刷新</p></body></html>")
        out_dir = os.path.join(DATA_DIR, "BD库", "html")
        os.makedirs(out_dir, exist_ok=True)
        fp = os.path.join(out_dir, name + ".html")
        with open(fp, "w", encoding="utf-8") as f:
            f.write(doc)
        os.startfile(fp)
        self._flash(f"已生成并打开详情页：{name}")

    def _toggle_bd_hint(self):
        self.state["BD收起"] = not bool(self.state.get("BD收起"))
        save_json(STATE_FILE, self.state)
        self.render()
        self._flash("BD提示已收起（只想看地图攻略时用）" if self.state["BD收起"] else "BD提示已展开")

    def _switch_bd(self, name):
        self.state["当前BD"] = name
        save_json(STATE_FILE, self.state)
        self.render()
        self._flash(f"当前BD: {name}")

    # ---------- 设置窗口 ----------
    def _open_settings(self):
        """⚙ 开关式设置窗：再点一次关闭；位置固定在主窗口右边"""
        win = getattr(self, "_settings_win", None)
        if win is not None and win.winfo_exists():
            self._close_settings()
            return
        self._preview_showbd = None
        win = tk.Toplevel(self.root)
        self._settings_win = win
        win.title(f"设置 · 开荒向导 v{VERSION}")
        win.configure(bg="#1c1c28")
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", self._close_settings)

        # 固定窗口大小 + 滚动容器（内容再多也能全部看到）
        container = tk.Frame(win, bg="#1c1c28")
        container.pack(fill="both", expand=True)
        cv = tk.Canvas(container, bg="#1c1c28", highlightthickness=0)
        sb = ttk.Scrollbar(container, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg="#1c1c28")
        _cid = cv.create_window(0, 0, window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        win.bind("<MouseWheel>", lambda e: cv.yview_scroll(-int(e.delta / 120), "units"))
        win = inner  # 之后所有内容都放进滚动容器

        tk.Label(win, text="⌨ 快捷键（支持 Ctrl/Alt/Shift+键，如 Ctrl+Num3）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(anchor="w", padx=12, pady=(10, 2))
        entries = {}
        actions = [a for a, _ in ACTION_IDS] + ["详情按住"]
        grid = tk.Frame(win, bg="#1c1c28")
        grid.pack(fill="x", padx=8, pady=(4, 0))
        half = (len(actions) + 1) // 2
        for idx, a in enumerate(actions):
            r = idx if idx < half else idx - half
            c = 0 if idx < half else 1
            cell = tk.Frame(grid, bg="#1c1c28")
            cell.grid(row=r, column=c * 2, sticky="w", padx=(10, 2), pady=1)
            tk.Label(cell, text=ACTION_SHORT.get(a, a), width=9, anchor="w",
                     bg="#1c1c28", fg=C_TEXT, font=F_SMALL).pack(side="left")
            var = tk.StringVar(value=self.hotkey_map.get(a, ""))
            tk.Entry(cell, textvariable=var, width=13, bg="#26263a", fg=C_TEXT,
                     insertbackground=C_TEXT, font=F_SMALL).pack(side="left")
            entries[a] = var

        lprow = tk.Frame(win, bg="#1c1c28")
        lprow.pack(anchor="w", padx=12, pady=(8, 2))
        tk.Label(lprow, text="📜 日志路径（留空 = 全盘自动探测）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(side="left")
        bauto = tk.Label(lprow, text="[自动探测]", bg="#26263a", fg="#7fb0ff",
                         font=F_SMALL, cursor="hand2")
        bauto.pack(side="left", padx=(10, 0))
        bauto.bind("<Button-1>", lambda e: self._autodetect_log(var_log))
        watcher_path = getattr(self, "watcher", None) and self.watcher.path or ""
        var_log = tk.StringVar(value=self.state.get("日志路径", "") or watcher_path)
        tk.Entry(win, textvariable=var_log, bg="#26263a", fg=C_TEXT,
                 insertbackground=C_TEXT, font=F_SMALL).pack(fill="x", padx=12)

        tk.Label(win, text="🌓 背景透明度（实时，只作用背景板，文字保持清晰）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(anchor="w", padx=12, pady=(8, 0))
        var_alpha = tk.IntVar(value=int(float(self.state.get("透明度", 0.94)) * 100))
        _sa = tk.Scale(win, from_=30, to=100, orient="horizontal", variable=var_alpha,
                       bg="#1c1c28", fg=C_TEXT, highlightthickness=0, troughcolor="#26263a",
                       showvalue=False)
        _sa.pack(fill="x", padx=12)
        _sa.bind("<ButtonRelease-1>", lambda e: self._live_alpha())

        tk.Label(win, text="📐 框体大小（小/中/大三档，文字与面板宽高随档位自适应）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(anchor="w", padx=12, pady=(8, 0))
        var_frame = tk.StringVar(value=self.state.get("框体", "中"))
        frow = tk.Frame(win, bg="#1c1c28")
        frow.pack(anchor="w", padx=12)
        for _f in ("小", "中", "大"):
            tk.Radiobutton(frow, text=_f, variable=var_frame, value=_f,
                           command=lambda: self._live_frame(var_frame.get()),
                           bg="#1c1c28", fg=C_TEXT, activebackground="#26263a",
                           selectcolor="#34344a", font=F_SMALL).pack(side="left", padx=(0, 10))

        tk.Label(win, text="⚔ 显示BD提示（关 = 只保留地图开荒清单；切换BD用下方下拉）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(anchor="w", padx=12, pady=(8, 0))
        var_showbd = tk.BooleanVar(value=bool(self.state.get("显示BD提示", True)))
        tk.Checkbutton(win, text="在面板中显示 BD 技能链接区块", variable=var_showbd,
                       command=lambda: self._live_showbd(var_showbd.get()),
                       bg="#1c1c28", fg=C_TEXT, activebackground="#26263a",
                       selectcolor="#34344a", font=F_SMALL).pack(anchor="w", padx=12)

        tk.Label(win, text="🎨 文字颜色（全面板统一；预设均过深底对比度筛选）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(anchor="w", padx=12, pady=(8, 0))
        var_theme = tk.StringVar(value=self.state.get("主题", "默认金"))
        trow = tk.Frame(win, bg="#1c1c28")
        trow.pack(anchor="w", padx=12)
        for _t, _c in TEXT_PRESETS.items():
            cell = tk.Frame(trow, bg="#1c1c28")
            cell.pack(side="left", padx=(0, 10))
            tk.Label(cell, text=" ", bg=_c, width=2, height=1,
                     relief="solid", bd=1).pack(side="left")
            tk.Radiobutton(cell, text=_t, variable=var_theme, value=_t,
                           command=lambda: self._live_theme(var_theme.get()),
                           bg="#1c1c28", fg=C_TEXT, activebackground="#26263a",
                           selectcolor="#34344a", font=F_SMALL).pack(side="left")

        # 原始快照（脏检测 + 不保存时回退）
        self._set_entries = entries
        self._set_var_log = var_log
        self._set_var_alpha = var_alpha
        self._set_var_frame = var_frame
        self._set_var_showbd = var_showbd
        self._set_var_theme = var_theme
        self._set_orig = self._settings_snapshot()
        self._set_orig_applied = {
            "alpha": self.state.get("透明度", 0.94),
            "frame": self.state.get("框体", "中"),
            "showbd": self.state.get("显示BD提示", True),
            "theme": self.state.get("主题", "默认金"),
            "hotkey_map": dict(self.hotkey_map),
            "log": self.state.get("日志路径", ""),
        }

        tk.Label(win, text="⚔ 开荒BD预设（下拉切换，面板即时生效）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(anchor="w", padx=12, pady=(8, 2))
        bdrow = tk.Frame(win, bg="#1c1c28")
        bdrow.pack(fill="x", padx=12)
        bd_names = list(self.bd_data.names())
        self._bd_combo_var = tk.StringVar(value=self.state.get("当前BD", "") or (bd_names[0] if bd_names else ""))
        _combo = ttk.Combobox(bdrow, textvariable=self._bd_combo_var, values=bd_names,
                              state="readonly", width=14, font=F_SMALL)
        _combo.pack(side="left")
        _combo.bind("<<ComboboxSelected>>", lambda e: self._switch_bd(self._bd_combo_var.get()))
        _prompt_file = os.path.join(DATA_DIR, "BD接入提示词.txt")
        _b1 = tk.Label(bdrow, text="[复制BD接入提示词]", bg="#26263a", fg="#7fb0ff",
                       font=F_SMALL, cursor="hand2")
        _b1.pack(side="left", padx=(10, 0))
        _b1.bind("<Button-1>", lambda e: (self._copy_text(open(_prompt_file, encoding="utf-8").read()),
                                          self._flash("已复制BD接入提示词，粘给任何AI即可")))
        _b2 = tk.Label(bdrow, text="[打开BD库]", bg="#26263a", fg="#7fb0ff",
                       font=F_SMALL, cursor="hand2")
        _b2.pack(side="left", padx=(6, 0))
        _b2.bind("<Button-1>", lambda e: os.startfile(os.path.join(DATA_DIR, "BD库")))
        _b3 = tk.Label(bdrow, text="[BD详情页]", bg="#26263a", fg="#7fb0ff",
                       font=F_SMALL, cursor="hand2")
        _b3.pack(side="left", padx=(6, 0))
        _b3.bind("<Button-1>", lambda e: self._open_bd_detail(self._bd_combo_var.get()))
        _orig = (self.bd_data.get(self._bd_combo_var.get()) or {}).get("原文文件", "")
        if _orig and os.path.exists(_orig):
            _b4 = tk.Label(bdrow, text="[原攻略]", bg="#26263a", fg="#7fb0ff",
                           font=F_SMALL, cursor="hand2")
            _b4.pack(side="left", padx=(6, 0))
            _b4.bind("<Button-1>", lambda e: os.startfile(_orig))
        tk.Label(win, text="想用自己的BD？复制上面的提示词发给任何 AI（附你的攻略材料），它按 SKILL.md 入库到 BD库 文件夹；"
                           "字段说明见 data/BD模板.json，详细教程见腾讯文档。",
                 bg="#1c1c28", fg=C_DIM, font=F_SMALL, wraplength=self._wrap,
                 justify="left").pack(anchor="w", padx=12, pady=(2, 0))
        _bdoc = tk.Label(win, text="[BD说明文档 · 腾讯文档]", bg="#26263a", fg="#7fb0ff",
                         font=F_SMALL, cursor="hand2")
        _bdoc.pack(anchor="w", padx=12, pady=(2, 0))
        _bdoc.bind("<Button-1>", lambda e: self._open_bd_doc())

        btns = tk.Frame(win, bg="#1c1c28")
        btns.pack(side="bottom", fill="x", padx=12, pady=10)
        btn_def = tk.Button(btns, text="恢复默认", command=self._restore_defaults,
                            bg="#2d2d44", fg=C_DIM, font=F_BODY, relief="flat", padx=12)
        btn_def.pack(side="left")
        self._set_save_btn = tk.Button(btns, text="保存", command=self._save_settings,
                                       bg="#2d2d44", fg="#666", font=F_BODY, relief="flat",
                                       padx=16, state="disabled")
        self._set_save_btn.pack(side="right")
        btn_close = tk.Button(btns, text="关闭", command=self._close_settings,
                              bg="#2d2d44", fg=C_DIM, font=F_BODY, relief="flat", padx=16)
        btn_close.pack(side="right", padx=(0, 8))

        for v in list(entries.values()) + [var_log, var_alpha, var_frame, var_showbd, var_theme]:
            v.trace_add("write", lambda *_: self._settings_dirty_check())

        tools = tk.Frame(win, bg="#1c1c28")
        tools.pack(side="bottom", fill="x", padx=12, pady=(0, 2))
        tk.Label(tools, text="快捷打开：", bg="#1c1c28", fg=C_DIM, font=F_SMALL).pack(side="left")
        for label, path in (("数据文件夹", DATA_DIR), ("诊断日志", DBG_FILE),
                            ("BD模板", os.path.join(DATA_DIR, "BD模板.json")),
                            ("待补区域", UNKNOWN_FILE)):
            b = tk.Label(tools, text=f"[{label}]", bg="#26263a", fg="#7fb0ff", font=F_SMALL, cursor="hand2")
            b.pack(side="left", padx=(4, 0))
            b.bind("<Button-1>", lambda e, p=path: os.startfile(p))

        self._place_settings()
        self._settings_dirty_check()

    def _place_settings(self):
        """设置窗固定在主窗口右边；屏幕放不下换到左边"""
        win = getattr(self, "_settings_win", None)
        if win is None or not win.winfo_exists():
            return
        try:
            px, py = self.panel.winfo_x(), self.panel.winfo_y()
            pw = max(self.panel.winfo_width(), 200)
            sw, sh = 470, 640
            swx = px + pw + 12
            if swx + sw > win.winfo_screenwidth():
                swx = max(0, px - sw - 12)
            swy = max(0, min(py - 20, win.winfo_screenheight() - sh - 40))
            win.geometry(f"{sw}x{sh}+{swx}+{swy}")
        except Exception:
            win.geometry("470x640+120+8")

    def _settings_snapshot(self):
        return {
            "keys": {a: v.get() for a, v in self._set_entries.items()},
            "log": self._set_var_log.get(),
            "alpha": self._set_var_alpha.get(),
            "frame": self._set_var_frame.get(),
            "showbd": self._set_var_showbd.get(),
            "theme": self._set_var_theme.get(),
        }

    def _settings_dirty_check(self):
        if not getattr(self, "_settings_win", None) or not self._settings_win.winfo_exists():
            return
        dirty = self._settings_snapshot() != self._set_orig
        btn = getattr(self, "_set_save_btn", None)
        if btn and btn.winfo_exists():
            btn.config(state=("normal" if dirty else "disabled"),
                       fg=(C_GOLD if dirty else "#666"))
        try:
            self._settings_win.title(f"设置 · 开荒向导 v{VERSION}" + (" *" if dirty else ""))
        except Exception:
            pass

    def _autodetect_log(self, var):
        found = _discover_logs()
        if found:
            var.set(found[0])
            self._settings_dirty_check()
            self._flash(f"探测到 {len(found)} 个日志，已填入最佳")
        else:
            self._flash("未找到游戏日志，请手动填路径")

    def _open_bd_doc(self):
        import webbrowser
        url = (self.state.get("腾讯文档URL", "") or "").strip()
        if url:
            webbrowser.open(url)
            self._flash("已打开腾讯文档")
        else:
            os.startfile(os.path.join(DATA_DIR, "BD模板.json"))
            self._flash("未配置腾讯文档URL：已打开本地BD模板（建好文档后把可编辑链接发AI存入状态.json）")

    def _live_alpha(self):
        """松手预览：只改背景板实际透明度，不写 state（保存才落盘）"""
        try:
            pct = max(30, min(100, int(self._set_var_alpha.get())))
            self._set_sheet_alpha(pct / 100)
        except Exception:
            pass

    def _set_sheet_alpha(self, pct):
        """只调背景板的 win32 ALPHA（文字层不受影响）"""
        try:
            u32 = ctypes.windll.user32
            hwnd = u32.GetParent(self.sheet.winfo_id())
            style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if not style & WS_EX_LAYERED:
                u32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
            u32.SetLayeredWindowAttributes(hwnd, 0, max(1, int(pct * 255)), LWA_ALPHA)
        except Exception:
            pass

    def _restore_defaults(self):
        """恢复外观与键位默认值（勾选进度不受影响）"""
        from tkinter import messagebox
        if not messagebox.askyesno("恢复默认", "恢复外观与键位默认值？\n（勾选进度不受影响）",
                                   parent=self._settings_win):
            return
        self.state["热键"] = dict(DEFAULT_HOTKEYS)
        self.hotkey_map = dict(DEFAULT_HOTKEYS)
        self.state["透明度"] = 0.94
        self.state["框体"] = "中"
        self.state["显示BD提示"] = True
        self.state["主题"] = "象牙白"
        self.state["BD收起"] = False
        save_json(STATE_FILE, self.state)
        apply_theme(self.state["主题"])
        set_font_scale(1.0)
        try:
            self.sheet.configure(bg=SHEET_COLOR)
        except Exception:
            pass
        self.render()
        self._sync_sheet()
        self._apply_alpha()
        self._apply_layered()
        if self.hotkeys is not None:
            self.hotkeys.stop()
            time.sleep(0.3)
            self.hotkeys = Hotkeys(self.events, self.hotkey_map)
            self.hotkeys.start()
        for a, var in self._set_entries.items():
            var.set(self.hotkey_map.get(a, ""))
        self._set_var_alpha.set(int(0.94 * 100))
        self._set_var_frame.set("中")
        self._set_var_showbd.set(True)
        self._set_var_theme.set("象牙白")
        self._set_orig = self._settings_snapshot()
        self._settings_dirty_check()
        self._flash("已恢复默认")

    def _live_frame(self, name):
        """框体三档：即时预览（渲染），保存才落盘"""
        set_font_scale(FRAME_SIZES.get(name, 1.0))
        self.render()
        self._sync_sheet()

    def _live_showbd(self, show):
        """显示/隐藏 BD 区块：即时预览（保存才落盘）"""
        self._preview_showbd = bool(show)
        self.render()

    def _close_settings(self):
        """关闭设置窗；有改动弹三选：保存 / 不保存直接关闭 / 留下"""
        if not getattr(self, "_settings_win", None) or not self._settings_win.winfo_exists():
            return
        if self._settings_snapshot() != self._set_orig:
            from tkinter import messagebox
            ans = messagebox.askyesnocancel(
                "未保存的改动",
                "设置有改动，要保存吗？\n【是】保存并关闭  【否】不保存直接关闭  【取消】留在设置",
                parent=self._settings_win)
            if ans is None:
                return
            if ans:
                self._save_settings()
            else:
                self._revert_settings()
        self._preview_showbd = None
        self._settings_win.destroy()
        self._settings_win = None

    def _revert_settings(self):
        """不保存：把实时预览过的项回退到打开设置时的状态"""
        self._preview_showbd = None
        o = self._set_orig_applied
        self.state["透明度"] = o["alpha"]
        self.state["框体"] = o["frame"]
        self.state["显示BD提示"] = o["showbd"]
        self.state["主题"] = o["theme"]
        self.state["日志路径"] = o["log"]
        self.hotkey_map = dict(o["hotkey_map"])
        apply_theme(o["theme"])
        set_font_scale(FRAME_SIZES.get(o["frame"], 1.0))
        try:
            self.sheet.configure(bg=SHEET_COLOR)
        except Exception:
            pass
        self.render()
        self._sync_sheet()
        self._apply_alpha()
        if self.hotkeys is not None:
            self.hotkeys.stop()
            time.sleep(0.3)
            self.hotkeys = Hotkeys(self.events, self.hotkey_map)
            self.hotkeys.start()
        watcher = getattr(self, "watcher", None)
        if watcher is not None and (o["log"] or "") != (getattr(watcher, "path", "") or ""):
            watcher.stop()
            self.watcher = LogWatcher(self.events, path_override=o["log"] or None)
            self.watcher.start()
        self.lbl_footer.config(text=self._footer_text())

    def _save_settings(self):
        from tkinter import messagebox
        seen, new_keys, bad = {}, {}, []
        for a, var in self._set_entries.items():
            spec = var.get().strip()
            if not spec:
                continue
            pr = parse_hotkey(spec)
            if pr is None:
                bad.append(f"{ACTION_SHORT.get(a, a)}={spec}(键名不识别)")
            elif pr in seen:
                bad.append(f"{ACTION_SHORT.get(a, a)}={spec}(与{seen[pr]}重复)")
            else:
                seen[pr] = ACTION_SHORT.get(a, a)
                new_keys[a] = spec
        if bad:
            messagebox.showwarning("键位有误", "\n".join(bad), parent=self._settings_win)
            return
        self.state["热键"] = new_keys
        self.hotkey_map = {**DEFAULT_HOTKEYS, **new_keys}
        new_path = self._set_var_log.get().strip()
        old_path = self.state.get("日志路径", "")
        self.state["日志路径"] = new_path
        self.state["透明度"] = max(0.3, min(1.0, self._set_var_alpha.get() / 100))
        self.state["框体"] = self._set_var_frame.get()
        self.state["显示BD提示"] = bool(self._set_var_showbd.get())
        self.state["主题"] = self._set_var_theme.get()
        save_json(STATE_FILE, self.state)
        apply_theme(self.state["主题"])
        set_font_scale(FRAME_SIZES.get(self.state.get("框体", "中"), 1.0))
        try:
            self.sheet.configure(bg=SHEET_COLOR)
        except Exception:
            pass
        self.render()
        self._sync_sheet()
        self._apply_alpha()
        if self.hotkeys is not None:
            self.hotkeys.stop()
            time.sleep(0.3)
            self.hotkeys = Hotkeys(self.events, self.hotkey_map)
            self.hotkeys.start()
        watcher = getattr(self, "watcher", None)
        if watcher is not None and new_path != old_path:
            watcher.stop()
            self.watcher = LogWatcher(self.events, path_override=new_path or None)
            self.watcher.start()
        self.lbl_footer.config(text=self._footer_text())
        self._set_orig = self._settings_snapshot()
        self._set_orig_applied = {
            "alpha": self.state.get("透明度", 0.94),
            "frame": self.state.get("框体", "中"),
            "showbd": self.state.get("显示BD提示", True),
            "theme": self.state.get("主题", "默认金"),
            "hotkey_map": dict(self.hotkey_map),
            "log": self.state.get("日志路径", ""),
        }
        self._preview_showbd = None
        self._set_orig = self._settings_snapshot()
        self._set_orig_applied = {
            "alpha": self.state.get("透明度", 0.94),
            "frame": self.state.get("框体", "中"),
            "showbd": self.state.get("显示BD提示", True),
            "theme": self.state.get("主题", "象牙白"),
            "hotkey_map": dict(self.hotkey_map),
            "log": self.state.get("日志路径", ""),
        }
        self._settings_dirty_check()
        self._flash("设置已保存")

    def _toggle_generic(self, var, item):
        self.state["勾选"].setdefault(self.current_name, {})[item] = bool(var.get())
        save_json(STATE_FILE, self.state)

    def _toggle_item(self, var, item, zone, lab):
        self.state["勾选"].setdefault(zone, {})[item] = bool(var.get())
        save_json(STATE_FILE, self.state)
        lab.config(fg=C_DONE if var.get() else C_TEXT)
        self._refresh_count()

    def _refresh_count(self):
        z = self.current
        if not z:
            return
        done = self.state["勾选"].get(z["名称"], {})
        items = self._current_items()
        n = sum(1 for it in items if done.get(it))
        for w in self.body.winfo_children():
            if isinstance(w, tk.Label) and str(w.cget("text")).startswith("✅ 事项"):
                w.config(text=f"✅ 事项（{n}/{len(items)}）· 小键盘数字勾选")

    def _dbg(self, msg):
        """诊断日志：AI 通过 data/向导日志.txt 实时观察运行状态、定位 bug"""
        try:
            with open(DBG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%m-%d %H:%M:%S')} {msg}\n")
        except Exception:
            pass

    # ---------- 事件 ----------
    def show_zone_by_name(self, name):
        z = self.data.find(name=name)
        if z is None:
            z = self.data.find(code=name)
        if z is None and (name.startswith("藏身处") or "营地" in name or name in ("瓦尔德温","河港")):
            z = {"名称": name, "类型": "安全区", "目标": "整理背包 / 交接任务 / 补给药水",
                 "路线": [], "必拿": [], "BOSS": "无", "备注": ""}
        self._apply_zone(name, z)

    def _apply_zone(self, name, z, code="", level=""):
        self.current_name = name
        self.current = z
        if z is not None:
            if code:
                z.setdefault("代码", code)
            self.render()
            if not self.panel.winfo_viewable():
                self.panel.deiconify()
            self.panel.lift()
        else:
            self._record_unknown(name, code, level)
            self.render()
            if not self.panel.winfo_viewable():
                self.panel.deiconify()
            self.panel.lift()

    def _record_unknown(self, name, code, level):
        os.makedirs(DATA_DIR, exist_ok=True)
        if not os.path.exists(UNKNOWN_FILE):
            with open(UNKNOWN_FILE, "w", encoding="utf-8") as f:
                pass
        try:
            with open(UNKNOWN_FILE, "r", encoding="utf-8") as f:
                known = f.read()
            if f"{name}" not in known:
                with open(UNKNOWN_FILE, "a", encoding="utf-8") as f:
                    f.write(f"{time.strftime('%Y-%m-%d %H:%M')}\t{name}\t{code}\t{level}\n")
        except Exception:
            pass

    def _poll(self):
        self._check_detail_hold()
        try:
            while True:
                ev = self.events.get_nowait()
                k = ev.get("kind")
                if k == "zone":
                    z = self.data.find(name=ev["name"], code=ev.get("code"))
                    if z is None and (ev["name"].startswith("藏身处") or "营地" in ev["name"]):
                        z = {"名称": ev["name"], "类型": "安全区", "目标": "整理背包 / 交接任务 / 补给药水",
                             "路线": [], "必拿": [], "BOSS": "无", "备注": ""}
                    self._dbg(f"进图: {ev['name']} ({ev.get('code')},{ev.get('level')}) -> "
                              + (f"已收录:{z['名称']}" if z else "未收录,已记录"))
                    # 人物等级兜底: 日志没抓到升级行时按区域等级估算(剧情期人物≈区域等级-1)
                    zlv = z.get("等级") if z else None
                    if zlv and "营地" not in ev["name"] and "藏身处" not in ev["name"]:
                        try:
                            est = int(zlv) - 1
                        except (TypeError, ValueError):
                            est = 0
                        if est > int(self.state.get("人物等级", 1) or 1):
                            self.state["人物等级"] = est
                            if self.panel.winfo_viewable():
                                self.render()
                    self._apply_zone(ev["name"], z, ev.get("code", ""), ev.get("level", ""))
                elif k == "levelup":
                    lv = int(ev.get("level", 0) or 0)
                    if lv > int(self.state.get("人物等级", 1) or 1):
                        self.state["人物等级"] = lv
                        save_json(STATE_FILE, self.state)
                        self._dbg(f"人物等级 -> {lv}")
                        if self.panel.winfo_viewable():
                            self.render()
                elif k == "hotkey":
                    self._dbg(f"热键触发 id={ev['id']}")
                    self._on_hotkey(ev["id"])
                elif k == "nolog":
                    self._dbg("未找到游戏日志")
                    self.lbl_title.config(text="⚠ 未找到游戏日志")
                    self.lbl_sub.config(text="请先启动游戏")
                elif k == "hotkey_fail":
                    self._dbg(f"热键注册失败: {ev.get('msg')}")
                    self.lbl_footer.config(text=self._footer_text() + "  ⚠ " + ev.get("msg", ""))
                elif k == "watching":
                    self._dbg(f"开始监听日志: {ev.get('path')}")
                elif k == "error":
                    self._dbg(f"日志读取异常: {ev.get('msg')}")
                    self.lbl_sub.config(text="日志读取异常：" + ev.get("msg", "")[:40])
        except queue.Empty:
            pass
        self.root.after(120, self._poll)

    def _on_hotkey(self, kid):
        if kid == 1:  # 收展
            self._toggle_collapse()
        elif kid == 2:  # F9
            if self.picker is None or not self.picker.winfo_exists():
                self.picker = Picker(self)
            else:
                self.picker.toggle()
        elif kid == 3:  # F10
            self.state["勾选"].pop(self.current_name, None)
            save_json(STATE_FILE, self.state)
            self.render()
        elif kid == 5:  # 透明度循环
            cur = float(self.state.get("透明度", 0.94))
            idx = min(range(len(ALPHA_STEPS)), key=lambda i: abs(ALPHA_STEPS[i] - cur))
            nxt = ALPHA_STEPS[(idx + 1) % len(ALPHA_STEPS)]
            self.state["透明度"] = nxt
            self.panel.attributes("-alpha", nxt)
            save_json(STATE_FILE, self.state)
            self._flash(f"透明度 {int(nxt * 100)}%")
        elif kid == 6:  # 鼠标穿透开关
            self._clickthrough = not self._clickthrough
            self.state["穿透"] = self._clickthrough
            self._apply_clickthrough()
            save_json(STATE_FILE, self.state)
            self._flash("鼠标穿透: 开（再按切回）" if self._clickthrough else "鼠标穿透: 关")
        elif kid == 7:  # 复制当前BD主正则
            bd = self.bd_data.get(self.state.get("当前BD", "毒弓")) or {}
            rx = bd.get("主正则", "")
            if rx:
                self._copy_text(rx)
                self._flash(f"已复制 [{self.state.get('当前BD')}] 主正则")
            else:
                self._flash("该BD没有主正则")
        elif 10 <= kid <= 18:  # 小键盘数字：勾选第 N 项
            self._toggle_nth(kid - 9)
        elif kid == 4:  # 重载数据 + 热键
            self.data.reload()
            self.bd_data.reload()
            new_state = load_json(STATE_FILE, {})
            if "热键" in new_state:
                saved = dict(new_state["热键"])
                if "勾选1" not in saved or "详情按住" not in saved:
                    saved = {k: v for k, v in saved.items()
                             if k not in ("透明度", "复制正则")}
                self.state["热键"] = saved
                self.hotkey_map = {**DEFAULT_HOTKEYS, **saved}
            if self.hotkeys is not None:
                self.hotkeys.stop()
                time.sleep(0.3)  # 等旧线程退出释放键位
                self.hotkeys = Hotkeys(self.events, self.hotkey_map)
                self.hotkeys.start()
            self.lbl_footer.config(text=self._footer_text())
            z = self.data.find(name=self.current_name, code="")
            if z:
                self.current = z
            self.render()

    def collapse(self):
        """收起：只保留标题栏（地图名 + 展开提示 + 展开按钮），不完全隐藏"""
        self._collapsed = True
        self.body.pack_forget()
        self.lbl_footer.pack_forget()
        try:
            self._btn_min.config(text="▼")
        except Exception:
            pass
        self._update_header()
        self._sync_sheet()
        save_json(STATE_FILE, self.state)

    def expand(self):
        self._collapsed = False
        self.body.pack(fill="both", expand=True, padx=10, pady=8)
        self.lbl_footer.pack(fill="x", padx=10, pady=(0, 6))
        try:
            self._btn_min.config(text="▲")
        except Exception:
            pass
        self._update_header()
        self.render()
        self._sync_sheet()
        save_json(STATE_FILE, self.state)

    def _toggle_collapse(self):
        if self._collapsed:
            self.expand()
            self._flash("已展开")
        else:
            self.collapse()
            self._flash("已收起（按 " + self._pretty_key(self.hotkey_map.get("显示/隐藏", "Num*")) + " 展开）")

    def quit(self):
        if self.hotkeys:
            self.hotkeys.stop()
        save_json(STATE_FILE, self.state)
        self.root.destroy()

    def run(self):
        self.render()
        self.panel.deiconify()
        self.panel.lift()
        self.root.mainloop()


def main():
    if "--selftest" in sys.argv:
        import time as _time
        app = App(selftest=True)   # 不启动热键/日志线程
        app.show_zone_by_name("阴森网道")
        app.render()
        ok1 = app.current_name == "阴森网道" and app.current is not None
        # 独立验证：真实日志回放能产出事件（当前真实位置=伴侣寝宫）
        lw = LogWatcher(app.events)
        lw.start()
        _time.sleep(2.5)
        ok2 = app.events.qsize() >= 1
        lw.stop()
        ok3 = all(parse_hotkey(app.hotkey_map.get(a, "")) for a, _ in ACTION_IDS)
        ok4 = bool(app.bd_data.names()) and app.bd_data.stage_for(20) is not None and app.bd_data.stage_for(60) is not None
        app.root.destroy()
        print("SELFTEST", "OK" if (ok1 and ok2 and ok3 and ok4) else f"FAIL(zone={ok1},log={ok2},keys={ok3},bd={ok4})", flush=True)
        os._exit(0 if (ok1 and ok2 and ok3 and ok4) else 1)
    App().run()


if __name__ == "__main__":
    main()
