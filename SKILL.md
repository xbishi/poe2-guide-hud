---
name: poe2-guide-tool
description: 流放2开荒向导（国服）AI 维护手册。当用户要求：修改开荒向导、加BD/换BD、补地图数据、改悬浮窗、改热键、修这个工具的 bug 时，读本手册。触发词：开荒向导、BD提示、战役数据、毒弓、毒瓶、悬浮窗、拾图、Client.txt、胡说两句。
---

# 流放2开荒向导 · AI 维护手册

一个**零第三方依赖**的 Python 桌面悬浮窗工具：监听流放2国服官方日志识别当前地图，显示开荒事项清单（必拿/掉落/支线）+ BD 分阶段技能提示。**官方允许的工具形态：只读日志文件，不读内存、不模拟按键、不下指令给游戏。**

- 工具目录：`H:/ai_workspace/projects/流放之路/开荒向导/`
- 给人的图文说明：`docs/使用说明.md`
- 运行环境：Windows + Python 3.13（自带 tkinter，无需 pip install）

## 文件地图

| 文件 | 作用 |
|---|---|
| `poe2_guide.py` | 主程序（GUI + 日志监听 + 热键 + BD渲染） |
| `启动向导.bat` | 双击启动（pythonw 后台无黑窗） |
| `data/战役数据.json` | 战役数据：4章+3幕间 93 区（区名/别名/事项/掉落/BOSS） |
| `data/BD库/` | BD 库文件夹：毒弓/毒瓶/古灵使徒…（每BD一个 json）；`data/BD提示.json` 为旧版兜底 |
| `data/BD模板.json` | 新BD填空模板（朋友接入用，schema 说明齐全） |
| `data/状态.json` | 勾选进度、窗口位置、热键配置、人物等级、当前BD |
| `data/向导日志.txt` | 诊断日志（AI 修 bug 的眼睛，tail 它看实时状态） |
| `data/待补区域.txt` | 自动记录未收录区名（等人工/AI 补数据） |
| `data/_源数据_胡说两句.json` | 抖音UP「胡说两句」攻略原始数据（官方中文名的来源） |
| `AGENTS.md` | agent 自动发现入口（指向本手册） |
| `docs/更新日志.md` | **版本唯一真源**：每次改动必须追加条目 |
| `docs/使用说明.md` | 给人类用户的图文教程（含面板截图） |
| `docs/面板截图.png` | 面板实拍（文档配图，改 UI 后记得重截） |

## 数据 Schema

### 战役数据.json（区域条目）
```json
{
  "名称": "官方国服名（日志 LOADING SCREEN 实锤优先）",
  "别名": "社区别名，可多个，模糊匹配会命中",
  "英文名": "Maxroll/英文攻略名（匹配键之一）",
  "代码": "G1_6（日志内部代码，可选）",
  "等级": 6,
  "类型": "主线|支线|城镇",
  "事项必拿": [],   // 字段名是"必拿"：勾选清单条目，含掉落与永久增益
  "支线": [],       // 并入同一编号清单显示
  "奖励": "BOSS/任务的关键掉落一句话",
  "BOSS": "名称+机制要点",
  "备注": "⚠危险机制等（渲染已精简，此字段仅存档）"
}
```
渲染规则（极简模式）：面板只显示 **编号事项清单（必拿+支线合并，1~9 对应小键盘勾选）→ 🎁奖励 → ⚔BOSS → BD提示**；`目标/路线/备注` 在按住「详情键」时显示。

**外观架构（双窗口）**：背景板 sheet（LWA_ALPHA，透明度滑条只作用于它，永久鼠标穿透）+ 文字层 panel（LWA_COLORKEY，KEY_COLOR=`#0a0a0a` 抠自身背景）。改外观别用 Tk 的 -transparentcolor/-alpha（本机 COLORKEY 失效/整体变淡），统一走 `_apply_layered()` 的 win32 通道。统一文字颜色：TEXT_PRESETS 四预设（象牙白/亮金/天蓝/薄荷青），apply_theme() 把全面板文字统一成一种颜色；字体缩放 set_font_scale()（面板随字体自适应）。主面板右下角有悬停显示的缩放柄（三斜杠，拖动**实时**调 FONT_SCALE，120ms 节流渲染，松手持久化）。柄底色必须不透明（透明键色像素不接收鼠标事件）。BD 切换行 = 固定宽度横向滚动（拖动滑，_bd_moved>3px 防点击误触）。⚙ 设置含[恢复默认]（外观+键位回默认，勾选进度不动）。

### BD库/（data/BD库/ 文件夹，每个BD一个 json：文件名=下拉显示名；兼容 {"BD名":{...}} 包裹格式。旧 BD提示.json 仅兜底。接入提示词：data/BD接入提示词.txt
```json
{
  "BD名": {
    "说明": "简介（来源+日期，给维护AI看）",
    "主正则": "Ctrl+Num1 一键复制的开局购物正则",
    "阶段": [   // 必须 maxLv 从小到大
      {"maxLv": 4, "名称": "起手", "技能组": ["1级：技能-辅助"],
       "提示": "本阶段注意事项", "正则": [{"标签": "武器", "表达式": "正则"}]}
    ]
  }
}
```
新BD的完整填空模板见 `data/BD模板.json`。

### 状态.json
勾选进度（键=区名，值=事项文本→bool）、窗口 x/y、热键表、透明度、穿透、当前BD、人物等级。

## 常见任务手册

### 任务A：朋友要把自己的 BD 加进来（最高频）
1. 拿到朋友的 BD 材料（攻略链接/文字/装备清单/PoB 导出均可）
2. 读 `data/BD模板.json` 顶部的 schema 说明 + `data/BD接入提示词.txt`（预置好的入库任务提示词，可直接复制给用户） + `data/BD库/毒弓.json` 现有样例作参照
3. **用 Python 脚本改 JSON**（读→改→dump，ensure_ascii=False），不要手工编辑大 JSON；BD名用朋友好认的短名
4. 阶段划分参考：每 8~12 级一档，升华节点单独成档；`技能组`写连法、`正则`写购买过滤器
5. 测试+重启（见下），让朋友按 Ctrl+Num1 验证复制、按 Num1~9 验证勾选

### 任务B：补图/改图（区名、事项、掉落）
1. 区名**以游戏日志为准**：`data/待补区域.txt` 有自动记录的未收录区（含代码/等级）
2. 官方中文名可从 `data/_源数据_胡说两句.json` 查（68 区，含 alias）；没有的留给日志实锤
3. 编辑 `data/战役数据.json` 后**不需要重启**：游戏内按 小键盘`/` 热重载（数据+热键都重载）
4. 匹配链：精确名 → 别名 → 英文名 → difflib 模糊（≥4字才启用，防两字误伤）→ 藏身处/营地安全区兜底

### 任务C：改键位/透明度/穿透/日志路径
面板头部 **⚙ 按钮** = 设置窗口（全部热键 / 日志路径 / 透明度滑条 / 快捷打开数据文件夹），保存即生效。
键位也可在 `data/状态.json` 的 `"热键"`（支持 `Num0~9`、`Num.` 等符号、`* + - /`、`F1~F12`、`Ctrl/Alt/Shift+键` 组合）。改完按 `/` 生效。键被占用时面板底栏会显示 `⚠ 被占用`。**Num1~9=勾选、Num.=详情按住**，新功能别抢。日志路径改动会即时重启监听线程（`LogWatcher` 支持 `path_override`）。

### 任务D：诊断 bug
1. `tail data/向导日志.txt`：启动键位、进图识别（含未收录）、热键触发 id、注册失败、异常全在这里
2. 游戏日志在 `G:\WeGameApps\rail_apps\流放之路：降临(2002052)\logs\Client.txt`（UTF-8，正在被游戏写入）
3. 改完 `poe2_guide.py` 必须重启进程才生效（见下）

## 测试与重启（标准流程）

```bash
cd "H:/ai_workspace/projects/流放之路/开荒向导"
# 1) 自测（会开窗1.2秒自动退出；打印 SELFTEST OK）
python -X utf8 poe2_guide.py --selftest
# 2) 精确停旧实例（禁止按进程名批量杀！机器上有很多别人的 Python 服务）
PID=$(powershell -NoProfile -Command 'Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like "*poe2_guide.py*" -and $_.Name -eq "pythonw.exe" } | Select-Object -ExpandProperty ProcessId')
[ -n "$PID" ] && taskkill //F //PID $PID
# 3) 分离式启动（pythonw 无黑窗；别用 cmd start，会挂）
powershell -NoProfile -Command 'Start-Process -FilePath "C:\Users\65681\AppData\Local\Programs\Python\Python313\pythonw.exe" -ArgumentList "poe2_guide.py" -WorkingDirectory "H:\ai_workspace\projects\流放之路\开荒向导"'
# 4) 验证
sleep 5; python -X utf8 -c "print(open(r'data\向导日志.txt', encoding='utf-8').read()[-300:])"
```

## 全部可修改位置一览

| 想改什么 | 位置 | 生效方式 |
|---|---|---|
| 全部热键 | ⚙ 设置窗口 或 `data/状态.json` 的 `"热键"` | 设置保存即生效 / 按 `Num/` 重载 |
| 背景透明度 / 字体大小 / 文字颜色（四预设+支持#hex） | ⚙ 设置窗口（滑条**松手应用**，两列热键，窗口固定大小+滚动）或 `data/状态.json` 的 透明度/字体/主题 | 保存即生效 |
| 预设的具体颜色值 | `poe2_guide.py` 的 `THEMES` 字典 | 按 `Num/` 重载 |
| 地图事项/掉落/BOSS/支线/别名/译名 | `data/战役数据.json`（区域条目字段见上） | 按 `Num/` 重载 |
| 新增BD / 改阶段 / 购物正则 | **`data/BD库/<BD名>.json`**（每BD一个文件，文件名=下拉显示名；可选字段 `原文文件`=原攻略路径，设置窗出现[原攻略]按钮；也兼容 `{"BD名":{...}}` 包裹格式；旧 BD提示.json 仅作兜底；接入提示词：`data/BD接入提示词.txt`） | 按 `Num/` 重载 |
| 勾选进度 | `data/状态.json` 的 `"勾选"`（键=区名，值=事项→bool） | 自动保存 |
| 游戏日志路径 | ⚙ 设置窗口（[自动探测]全盘扫描 WeGame/国际服/Steam，即时重启监听）或 `_discover_logs()` | 即时 |
| 未收录区清单 | `data/待补区域.txt`（自动生成；核对后并入战役数据） | 手动 |
| 未收录区的兜底清单两项 | `poe2_guide.py` `_current_items()` | 重启 |
| 底栏文案 / 详情页内容 | `poe2_guide.py` `_footer_text()` / `_render_detail()` | 重启 |
| 升级检测 | `poe2_guide.py` `RE_LEVEL`（日志 "reached level"） | 重启 |
| 阶段档位（每级显示哪阶段） | BD 的 `阶段[].maxLv`（从小到大排列；切换依据=人物等级，面板有时间线+下一档预告） | 按 `Num/` 重载 |
| BD 区块收起 | 面板 BD 行末 ▾/▸（或 `data/状态.json` 的 `"BD收起"`） | 点击即生效 |

## 版本与腾讯文档同步（每次改动必做）

1. `poe2_guide.py` 头部 `VERSION` +1（主.功能.修订）
2. `docs/更新日志.md` 最上方追加条目（格式见该文件头部规则）
3. 若 `data/状态.json` 配置了 `腾讯文档URL`：用**用户已登录的浏览器**打开该 URL → 聚焦文档编辑区 → Ctrl+A 全选删除 → 把 `docs/更新日志.md` 全文放入剪贴板后 Ctrl+V 粘贴（纯文本即可）
4. 未配置 URL：提醒用户在 docs.qq.com 新建一个在线文档、把「可编辑」分享链接发给 AI 存入 `腾讯文档URL`（此后全自动）

## 红线与已踩坑（务必遵守）

1. **合规**：不读内存、不注入、不模拟按键、不自动玩游戏。只读 Client.txt + 全局热键（官方允许）。
2. **本机 Python 3.13.15 的 Thread 子类会静默死锁**（run 不执行）→ 一律 `threading.Thread(target=fn)` 函数式线程。
3. **禁止 `taskkill /IM python.exe`** 按名杀进程（会杀死机器上其他 AI/训练服务），只按 PID。
4. **多会话并行编辑**：`poe2_guide.py`/README 可能被负责人或其他会话同时改，Edit 前先重新 Read 最新文件。
5. 控制台读中文文件一律 `python -X utf8`；Git Bash 里 PowerShell 命令用单引号包（防 `$_` 被 bash 展开）。
6. 国际服 1.0（2026-12-11）新增两章，国服同步后需补 `战役数据.json`（源数据 `_源数据_胡说两句.json` 已留第五章/第六章空位）。
7. 日志不含物品掉落/背包/交易明细——掉落统计类需求做不了，别答应。
