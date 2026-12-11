# -*- coding: utf-8 -*-
import io

p = r"H:\ai_workspace\projects\流放之路\开荒向导\poe2_guide.py"
s = io.open(p, encoding="utf-8").read()
reps = []

# 1) 版本 → 3.1.0
reps.append(("VERSION = \"3.0.0\"", "VERSION = \"3.1.0\"", 1))

# 2) 常量：框体预设映射
reps.append((
    'TEXT_PRESETS = {  # 全面板统一文字颜色（预设都做过深底对比度筛选，不依赖红绿区分）',
    '''FRAME_SIZES = {"小": 0.85, "中": 1.0, "大": 1.25}  # 框体三档预设（文字大小随档位走）
TEXT_PRESETS = {  # 全面板统一文字颜色（预设都做过深底对比度筛选，不依赖红绿区分）''', 1))

# 3) 状态：字体 → 框体/显示BD提示
reps.append((
    '''        self.state.setdefault("主题", "象牙白")
        if self.state["主题"] not in TEXT_PRESETS:
            self.state["主题"] = "象牙白"''',
    '''        self.state.setdefault("主题", "象牙白")
        if self.state["主题"] not in TEXT_PRESETS:
            self.state["主题"] = "象牙白"
        self.state.setdefault("框体", "中")
        if self.state["框体"] not in FRAME_SIZES:
            self.state["框体"] = "中"
        self.state.setdefault("显示BD提示", True)''', 1))
reps.append((
    '''        self.state.setdefault("字体", 1.0)
''', '', 1))
reps.append((
    '''        apply_theme(self.state["主题"])
        set_font_scale(self.state["字体"])''',
    '''        apply_theme(self.state["主题"])
        set_font_scale(FRAME_SIZES.get(self.state.get("框体", "中"), 1.0))''', 2))

# 4) 缩放柄整体移除（创建+绑定）
reps.append((
    '''
        # 右下角隐式缩放柄：三斜杠。鼠标悬停面板时出现，拖动调整字体缩放，移开隐藏
        self._grip = tk.Canvas(p, width=20, height=20, bg=C_HEADER,
                               highlightthickness=0, cursor="bottom_right_corner")
        for x0 in (4, 9, 14):
            self._grip.create_line(x0, 18, 18, x0, fill=C_DIM, width=2)
        self._grip.place(relx=1.0, rely=1.0, anchor="se", x=-1, y=-1)
        self._grip.place_forget()
        self._grip.bind("<Button-1>", self._grip_down)
        self._grip.bind("<B1-Motion>", self._grip_drag)
        self._grip.bind("<ButtonRelease-1>", self._grip_up)
        p.bind("<Enter>", lambda e: self._grip.place(relx=1.0, rely=1.0, anchor="se", x=-1, y=-1))
        p.bind("<Leave>", lambda e: self._grip.place_forget())
''', '\n', 1))

# 5) 缩放柄方法整体移除
i = s.index("    def _grip_down(self, e):")
j = s.index("    def _update_header(self, name=None):")
s = s[:i] + s[j:]

# 6) BD 行：去掉 ▾/▸ 小按钮与 bd_collapsed 逻辑；显示开关改由设置控制
reps.append((
    '''        lv = int(self.state.get("人物等级", 1) or 1)
        stg = self.bd_data.stage_for(lv)
        bd_collapsed = bool(self.state.get("BD收起"))
        tk.Frame(self.body, bg=C_LINE, height=1).pack(fill="x", pady=4)

        # 标题行 + 正方形收起钮（固定最右侧）
        head = tk.Frame(self.body, bg=C_HEADER)
        head.pack(fill="x")
        tk.Label(head, text=f"⚔ BD技能链接（Lv{lv}）", bg=C_HEADER, fg=C_GOLD,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(side="left", padx=(6, 0))
        self._square_chip(head, ("▾" if not bd_collapsed else "▸"),
                          self._toggle_bd_hint).pack(side="right", padx=(0, 4))
        if bd_collapsed:
            return

        # BD 切换行''',
    '''        lv = int(self.state.get("人物等级", 1) or 1)
        stg = self.bd_data.stage_for(lv)
        tk.Frame(self.body, bg=C_LINE, height=1).pack(fill="x", pady=4)

        # 标题行
        head = tk.Frame(self.body, bg=C_HEADER)
        head.pack(fill="x")
        tk.Label(head, text=f"⚔ BD技能链接（Lv{lv}）", bg=C_HEADER, fg=C_GOLD,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(side="left", padx=(6, 0))

        # BD 切换行''', 1))

# 7) 设置窗：字体滑条 → 框体三档预设 + 显示BD提示 开关
reps.append((
    '''        tk.Label(win, text="🔠 字体大小（实时，面板随字体自适应）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(anchor="w", padx=12, pady=(8, 0))
        var_font = tk.IntVar(value=int(float(self.state.get("字体", 1.0)) * 100))
        _sf = tk.Scale(win, from_=80, to=140, orient="horizontal", variable=var_font,
                       bg="#1c1c28", fg=C_TEXT, highlightthickness=0, troughcolor="#26263a",
                       showvalue=False)
        _sf.pack(fill="x", padx=12)
        _sf.bind("<ButtonRelease-1>", lambda e: self._live_font())''',
    '''        tk.Label(win, text="📐 框体大小（小/中/大三档，文字大小与面板宽度随之自适应）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(anchor="w", padx=12, pady=(8, 0))
        var_frame = tk.StringVar(value=self.state.get("框体", "中"))
        frow = tk.Frame(win, bg="#1c1c28")
        frow.pack(anchor="w", padx=12)
        for _f in ("小", "中", "大"):
            tk.Radiobutton(frow, text=_f, variable=var_frame, value=_f,
                           command=lambda: self._live_frame(var_frame.get()),
                           bg="#1c1c28", fg=C_TEXT, activebackground="#26263a",
                           selectcolor="#34344a", font=F_SMALL).pack(side="left", padx=(0, 10))

        tk.Label(win, text="⚔ 显示BD提示（关 = 只保留地图开荒清单，切换BD请用下方下拉）",
                 bg="#1c1c28", fg=C_GOLD, font=F_BODY).pack(anchor="w", padx=12, pady=(8, 0))
        var_showbd = tk.BooleanVar(value=bool(self.state.get("显示BD提示", True)))
        tk.Checkbutton(win, text="在面板中显示 BD 技能链接区块", variable=var_showbd,
                       command=lambda: self._live_showbd(var_showbd.get()),
                       bg="#1c1c28", fg=C_TEXT, activebackground="#26263a",
                       selectcolor="#34344a", font=F_SMALL).pack(anchor="w", padx=12)''', 1))

# 8) 快照与脏检测字段替换
reps.append((
    '''        self._set_entries = entries
        self._set_var_log = var_log
        self._set_var_alpha = var_alpha
        self._set_var_font = var_font
        self._set_var_theme = var_theme''',
    '''        self._set_entries = entries
        self._set_var_log = var_log
        self._set_var_alpha = var_alpha
        self._set_var_frame = var_frame
        self._set_var_showbd = var_showbd
        self._set_var_theme = var_theme''', 1))
reps.append((
    '''        for v in list(entries.values()) + [var_log, var_alpha, var_font, var_theme]:
            v.trace_add("write", lambda *_: self._settings_dirty_check())''',
    '''        for v in list(entries.values()) + [var_log, var_alpha, var_frame, var_showbd, var_theme]:
            v.trace_add("write", lambda *_: self._settings_dirty_check())''', 1))
reps.append((
    '''    def _settings_snapshot(self):
        return {
            "keys": {a: v.get() for a, v in self._set_entries.items()},
            "log": self._set_var_log.get(),
            "alpha": self._set_var_alpha.get(),
            "font": self._set_var_font.get(),
            "theme": self._set_var_theme.get(),
        }''',
    '''    def _settings_snapshot(self):
        return {
            "keys": {a: v.get() for a, v in self._set_entries.items()},
            "log": self._set_var_log.get(),
            "alpha": self._set_var_alpha.get(),
            "frame": self._set_var_frame.get(),
            "showbd": self._set_var_showbd.get(),
            "theme": self._set_var_theme.get(),
        }''', 1))

# 9) _live_font → _live_frame/_live_showbd；移除 _live_font
reps.append((
    '''    def _live_font(self):
        """松手预览：改字体渲染，不写 state（保存才落盘）"""
        try:
            set_font_scale(max(0.8, min(1.5, self._set_var_font.get() / 100)))
            self.render()
            self._sync_sheet()
        except Exception:
            pass''',
    '''    def _live_frame(self, name):
        """框体三档：即时预览（渲染），保存才落盘"""
        set_font_scale(FRAME_SIZES.get(name, 1.0))
        self.render()
        self._sync_sheet()

    def _live_showbd(self, show):
        """显示/隐藏 BD 区块：即时预览"""
        self.render()''', 1))

# 10) 保存：落盘框体/显示BD提示
reps.append((
    '''        self.state["透明度"] = max(0.3, min(1.0, self._set_var_alpha.get() / 100))
        self.state["字体"] = max(0.8, min(1.5, self._set_var_font.get() / 100))
        self.state["主题"] = self._set_var_theme.get()
        save_json(STATE_FILE, self.state)
        apply_theme(self.state["主题"])
        set_font_scale(self.state["字体"])''',
    '''        self.state["透明度"] = max(0.3, min(1.0, self._set_var_alpha.get() / 100))
        self.state["框体"] = self._set_var_frame.get()
        self.state["显示BD提示"] = bool(self._set_var_showbd.get())
        self.state["主题"] = self._set_var_theme.get()
        save_json(STATE_FILE, self.state)
        apply_theme(self.state["主题"])
        set_font_scale(FRAME_SIZES.get(self.state["框体"], 1.0))''', 1))

# 11) 回退：字段替换
reps.append((
    '''        o = self._set_orig_applied
        self.state["透明度"] = o["alpha"]
        self.state["字体"] = o["font"]
        self.state["主题"] = o["theme"]
        self.state["日志路径"] = o["log"]
        self.hotkey_map = dict(o["hotkey_map"])
        apply_theme(o["theme"])
        set_font_scale(o["font"])''',
    '''        o = self._set_orig_applied
        self.state["透明度"] = o["alpha"]
        self.state["框体"] = o["frame"]
        self.state["显示BD提示"] = o["showbd"]
        self.state["主题"] = o["theme"]
        self.state["日志路径"] = o["log"]
        self.hotkey_map = dict(o["hotkey_map"])
        apply_theme(o["theme"])
        set_font_scale(FRAME_SIZES.get(o["frame"], 1.0))''', 1))

# 12) 打开时的 applied 快照
reps.append((
    '''        self._set_orig_applied = {
            "alpha": self.state.get("透明度", 0.94),
            "font": self.state.get("字体", 1.0),
            "theme": self.state.get("主题", "默认金"),
            "hotkey_map": dict(self.hotkey_map),
            "log": self.state.get("日志路径", ""),
        }''',
    '''        self._set_orig_applied = {
            "alpha": self.state.get("透明度", 0.94),
            "frame": self.state.get("框体", "中"),
            "showbd": self.state.get("显示BD提示", True),
            "theme": self.state.get("主题", "象牙白"),
            "hotkey_map": dict(self.hotkey_map),
            "log": self.state.get("日志路径", ""),
        }''', 1))
reps.append((
    '''        self._set_orig_applied = {
            "alpha": self.state.get("透明度", 0.94),
            "font": self.state.get("字体", 1.0),
            "theme": self.state.get("主题", "默认金"),
            "hotkey_map": dict(self.hotkey_map),
            "log": self.state.get("日志路径", ""),
        }''',
    '''        self._set_orig_applied = {
            "alpha": self.state.get("透明度", 0.94),
            "frame": self.state.get("框体", "中"),
            "showbd": self.state.get("显示BD提示", True),
            "theme": self.state.get("主题", "象牙白"),
            "hotkey_map": dict(self.hotkey_map),
            "log": self.state.get("日志路径", ""),
        }''', 1))

# 13) 恢复默认：框体/显示BD提示
reps.append((
    '''        self.state["透明度"] = 0.94
        self.state["字体"] = 1.0
        self.state["主题"] = "象牙白"
        self.state["BD收起"] = False
        save_json(STATE_FILE, self.state)
        apply_theme(self.state["主题"])
        set_font_scale(1.0)''',
    '''        self.state["透明度"] = 0.94
        self.state["框体"] = "中"
        self.state["显示BD提示"] = True
        self.state["主题"] = "象牙白"
        save_json(STATE_FILE, self.state)
        apply_theme(self.state["主题"])
        set_font_scale(FRAME_SIZES["中"])''', 1))
reps.append((
    '''        self._set_var_alpha.set(int(0.94 * 100))
        self._set_var_font.set(100)
        self._set_var_theme.set("象牙白")''',
    '''        self._set_var_alpha.set(int(0.94 * 100))
        self._set_var_frame.set("中")
        self._set_var_showbd.set(True)
        self._set_var_theme.set("象牙白")''', 1))

# 14) 渲染门控：显示BD提示
reps.append((
    '''        bd = self.bd_data.get(self.state.get("当前BD", "毒弓"))
        if not bd:
            return''',
    '''        if not self.state.get("显示BD提示", True):
            return
        bd = self.bd_data.get(self.state.get("当前BD", "毒弓"))
        if not bd:
            return''', 1))

for old, new, expect in reps:
    n = s.count(old)
    assert n == expect, (n, expect, old[:46].replace(chr(10), "|"))
    s = s.replace(old, new)

io.open(p, "w", encoding="utf-8").write(s)

# 版本记账
log_p = r"H:\ai_workspace\projects\流放之路\开荒向导\docs\更新日志.md"
entry = """## v3.1.0（2026-12-12）
- **框体大小三档预设**（小/中/大）：⚙ 设置单选即时切换，文字大小与面板宽度高度随档位自适应；独立字体滑条移除
- **BD 提示显示开关**：⚙ 设置勾选控制（关 = 只保留地图开荒清单）；替代原 BD 行上的小三角收起按钮（过小看不清，已移除）
- 缩放柄（三斜杠拖拽缩放）随连续字体缩放一并移除——框体大小走预设档位这一标准做法
- ⚙ 设置新增 [恢复默认]

"""
io.open(log_p, "w", encoding="utf-8").write(entry + io.open(log_p, encoding="utf-8").read())
print("v3.1.0 补丁完成")
