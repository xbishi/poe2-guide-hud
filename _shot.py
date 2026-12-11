# -*- coding: utf-8 -*-
"""截图摆拍 v2：暂停运行实例，纯色背景板 + 面板(展开BD) + 设置窗"""
import sys
import time

sys.path.insert(0, ".")
import tkinter as tk

import poe2_guide as g

app = g.App(selftest=True)
app.state["显示BD提示"] = True
app.state["BD收起"] = False
app.state["人物等级"] = 20
app.state["当前BD"] = "毒弓"

app.panel.geometry("+70+85")
app._sync_sheet()

bd = tk.Toplevel(app.root)
bd.overrideredirect(True)
bd.geometry("1000x700+45+40")
bd.configure(bg="#0f0f16")
bd.attributes("-topmost", True)
bd.lift()

app.show_zone_by_name("瓦斯提里外沿")
app.render()
app._apply_layered()
app._open_settings()
app.sheet.lift()
app.panel.lift()
app.root.update()
time.sleep(5)
app.root.destroy()
