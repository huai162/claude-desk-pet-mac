# 更新记录

## Unreleased

- 插件市场改名 `desk-pet-huai`、所有者改为 huai162（避免与原作者的 `desk-pet-mac` 市场重名冲突）；
  插件作者仍署名原作者 wangmeng003
- M4 首次启动引导（macOS，`interact.Onboard`）：第一次启动用气泡轮流讲 7 句用法
  （完成敲门、双击回窗口、右键设置、拖动落脚、摸头），每句 5 秒或单击跳下一句；
  Claude 在忙时暂停、轮到你再接着讲；不出声不弹窗，引导期间不闲聊、连点不算生气。
  讲完写 `settings.onboarded`，右键「再看一遍引导」可重来。测试 `tests/test_onboard.py`
- 站着时跟着脚下走（`interact.perch_adjust`，每 0.5 秒）：输入框删了图变矮、窗口挪走/关掉
  → 落下去；站在输入框上而框变高 → 跟着升（最多 200 点；不在输入框上时不往上跳）。
  输入框元素缓存后只重读位置（~0.1ms），失效才整树重找；测试 `tests/test_perch.py`
- 落脚读 Claude 输入框的真实位置（`platforms/mac/ax_input.py`，辅助功能权限）：
  替换原来「离窗口底边 84 点」的估计——没有输入框的页面不再站在半空，输入框因附件
  变高也不再陷进去。只读控件角色与位置，不读内容；没权限时不站输入框，只站窗口顶边
  和屏幕底边。测试 `tests/test_ax_input.py` 用真实 AX 树的祖先链
- 修复深色背景下立绘四周透出一块灰框：点击命中底色从白 alpha 0.01 改为黑 alpha 3/255
  （1/255 实测会被系统当透明、点击穿透）
  （`platforms/mac/window.py`）
- 会话菜单/气泡计数不再显示「只打过招呼」的会话（`core/aggregate.is_greeting_only`）：
  桌面 App 预先备好的 spare-* 会话、开了还没说话的会话，一启动就写「我来啦～」，
  waiting 要 24 小时才过期，此前会一直挂在菜单里并撑大「N 个会话」。你一说话就照常出现；
  生命周期不受影响。问候文案与 hooks/register.ts 有一致性测试
- M4 减少动态（macOS）：
  - 右键菜单「减少动态（不晃不跳）」→ `settings.reduceMotion`（`pet/motion.py`）：
    关呼吸、小跳、摇摆、歪头、落地压扁，放手直接落到落脚点
  - 试过换立绘交叉淡化，用户不想要，已撤掉
  - 测试：`tests/test_motion.py`；`conftest.make_pet` 补上本地互动字段，
    修复 8 项因互动改动失败的旧测试
- 代码审查修复（6 项）：
  - `hooks/register.ts`：去掉 `tool.call` 的 `.catch(($, e, next) => next(e))` 兜底——
    若 `next(e)` 本身失败，兜底会再跑一次 `next(e)`，等于把工具（比如 Bash 命令）
    执行两遍；桌宠逻辑各自 try/catch，`next` 的错原样上抛
  - `hooks/state.ts`：新增 `toolInput(e)`——工具入参优先取嵌套的 `e.input`，
    兼容参数平铺在事件顶层的旧形态；修复此前把整个事件对象当入参传给
    `describe`，导致气泡永远只显示「在改文件…」而看不到具体文件名
  - `hooks/accounting.ts`/`statusline.ts`：项目累计 key 归一化——Windows
    盘符路径大小写/分隔符不敏感（`C:\Repo` 与 `c:/repo` 不再裂成两份累计），
    mac/Linux 路径保持大小写敏感；升级时老 key 一次性迁移，不丢已有累计
  - `pet/launch.py`：启动失败（两种 creationflags 都失败 / macOS Popen 失败）
    改为 exit 1，hooks 侧按退出码如实报「桌宠没起来」，不再误报已召唤
  - `pet/pet.pyw`：`find_claude_window` 跳过带 owner 的附属小窗、选标题最长的
    主窗口（EnumWindows 顺序不保证主窗口在前，取第一个可能唤起加载框）；
    `__main__` 顶层异常改走 `core_errors.log_exception` 安全路径（目录不存在
    先建，写不进日志也不吞原始堆栈）
  - 删除无引用的孤儿立绘 `pet/sprites/confident.png`（SPRITES 映射未用到）
- M4 #24 主题系统第一刀（specs/theme.md，本地导入 + 换装闭环）：
  - `pet/theme/loader.py`：包校验/加载纯函数（只依赖 stdlib）。`pet.json` ≤64KB、
    id/名称/许可证字段校验（`unknown` 警告可导入）、网格帧索引越界拒绝、
    帧尺寸 32–1024、路径穿越/绝对路径/符号链接逐级拒绝、PNG/WebP/WAV/MP3
    魔数校验、单图 ≤4096²、音频 ≤2MB、全包 ≤20MB/≤200 文件、后缀白名单
    （只允许数据文件，.py/.sh/.html 一律拒绝）；缺状态按 §3.2 回退
    （attention/celebrate→waiting→idle），只画 idle 的极简包也能覆盖 8 状态；
    Petdex 行名（running/review/jumping/waving/failed…）自动映射
  - `pet/theme/manager.py` + `pet/theme_cli.py`：install（目录/zip，防 zip bomb
    与路径穿越条目，暂存目录校验后落位，`--force` 覆盖）/ use（写 settings.json
    并持久化）/ remove（使用中的先切走）/ list / info；`use builtin` 切回内置
  - `/pet theme <子命令>`（hooks/commands.ts → theme_cli.py，doctor 同款
    「shell 出去跑、stdout 回显」模式，系统 python 即可，不依赖插件 venv）
  - 双平台渲染接入：主题皮肤优先、坏包/缺图逐张回退内置（mac 网格包按帧矩形
    绘制，Windows 按 PIL crop）；提示音主题音优先（Windows winsound 只吃 WAV，
    mp3 主题音回退内置）；`use` 后开着的桌宠按 settings.json mtime 探测、
    几秒内自动换装（spec §4.1 立即重载）
  - 测试：`tests/test_theme.py` 36 项（校验矩阵/回退链/安装切换删除/持久化/
    zip 安全/sync 重载），PNG/WAV fixture 全部测试内程序生成，不落仓库二进制；
    macOS 实机 e2e：换装 → 删 pet.json 回退内置 → 修复恢复，截图色签验证

## 0.2.1

- 修复 Claude Code 2.1.316 起整个 mod 被静默拒载：经典事件对 hooks module 的暴露名
  改为 `classic.<Event>` 前缀形式，`register.ts` 的 `on('notification')` 相应改为
  `on('classic.Notification')`（其余事件名未变，`claude plugin validate` 复核）。
  此前模块在会话启动时被引擎整体拒绝，桌宠不启动、状态栏/命令全部失效，
  且失败只进 debug log（`claude --debug`），正常会话完全无感——表象是"插件装了没反应"

## 0.2.0

- 发版卫生（本版一并修）：
  - 版本号三方对齐：`plugin.json` 早已写 0.2.0，`pyproject.toml` 还停在 0.1.3 —— 现统一为 **0.2.0**；
    CHANGELOG 的 `Unreleased` 落成 `## 0.2.0` 段，并打 `v0.2.0` tag（此前仓库无任何 tag）
  - `docs/ARCHITECTURE.md` / `docs/ROADMAP.md` 的「适用版本」同步到 v0.2.0 起（架构文档描述的
    SessionAggregator / BridgeServer / PermissionController 都是本版才落地的模块）
  - **CI 依赖钉版本**：新增 `requirements-dev.txt`（pytest/ruff/mypy/pillow/pyobjc 全钉死），
    CI 从 `pip install pytest ruff mypy pillow` 改为 `pip install -r requirements-dev.txt`。
    原写法每次构建都取 PyPI 最新版，mypy 2.x / pytest 9.x 上游任意发版都可能直接打红 CI，
    而本地 `.venv` 是旧版复现不出来；pyobjc 用环境标记只在 macOS 装
- M3 #20–#23 多会话（specs/state.md §5，双平台）：
  - 聚合器纯函数 `core/aggregate.py`：`collect`（TTL 过滤/未来 ts 跳过/坏 JSON 跳过/
    session 缺失用文件名补/顺手清两天前旧文件）+ `pick`（排序键 `(attention, priority,
    ts, session)`，确定性 tie-break）+ 计数；取代旧 `read_latest` 的「按 mtime 挑最新」
    ——任一会话出错/需要你都能当上主会话，不再被最新写入的文件淹没
  - `SessionState` 补 `ts`/`attention`（normalize 读取；attention 缺省按状态推导，
    显式字段覆盖）；`PRIORITY` 表进 models（specs §3）
  - 帧逻辑收进 `core/tracker.py`（双平台共用，不复制判断）：事件=ts 变化（石化连击/
    提示音按事件），状态迁移=state 变化（通知按迁移，首见算迁移）；首见不播声音
    （对齐旧版不重播历史提示音）；同帧多会话带声音只播优先级最高一条
  - 通知/提示音/石化彩蛋按会话跟踪：后台会话的 error/attention 照常通知不丢，
    但不抢主会话的屏；石化只上主会话的份（后台连击只记账）
  - 气泡多会话计数：`text · N 个会话 · M 个等你`（单会话与旧版逐字节一致）；
    显示只在变化时赋值——菜单写入气泡的「没找到终端窗口，项目在 x」不会被下一帧冲掉
  - 菜单会话区（mac NSMenu / Windows tkinter）：popup 前按最近一帧重建，文案/排序/
    勾选位来自 `session_entries` 纯函数（`项目 · 状态短词 · N 分钟前`，隐私模式回退
    短 id）；点击 = pin 该会话（存活期间一直当主会话，过期自动解除，#19 口径）+
    通用聚焦（不做逐会话窗口映射），失败给项目路径
  - 菜单时长口径偏离 spec 原文：显示「距上次动静」（now − ts）而非「已运行时长」——
    协议无 started_at，且「卡了多久」更可操作；已在 specs/state.md §5.3 落档
  - 清理：`read_latest` 双平台删除（被聚合器取代），相关 golden 测试由
    test_aggregate.py 接棒；测试夹具 write_session 自动补协议必填的 ts
- M2 #12 收尾：权限 hook 随插件自动注册（此前 README 要求手动编辑 `~/.claude/settings.json`，
  实际装了插件也没有审批链路）：
  - `hooks/hooks.json` 增加 `hooks` 键声明 `PermissionRequest` hook——实测（claude 2.1.316，
    `--plugin-dir` 探针插件）该键与 mods 的 `modules` 键在同一文件共存互不干扰；manifest
    `hooks` 字段指向单独文件的方案不生效，已排除
  - exec form（`command:"node"` + `args:["${CLAUDE_PLUGIN_ROOT}/hooks/permission_client.mjs"]`）：
    不走 shell，Windows 上绕开默认 PowerShell 的引号/转义面（ADR-0001 标记的重点回归风险）；
    省略 matcher → 所有工具触发；`timeout: 620` > 客户端 HTTP 610s > 桥决策 600s
  - 客户端补 Write/Edit 族映射：`tool_input.file_path` 兜底摘要（`编辑 main.py`，basename
    兼容双平台分隔符）、完整路径进 detail；此前 Write/Edit 权限请求凑不齐 summary 会静默
    回退终端，卡片「时灵时不灵」
  - 新增 `hooks/native_hooks.test.mjs` 锁声明契约（exec form/无 matcher/超时链/脚本存在）；
    客户端测试补 3 例（Write 映射、Windows 路径 basename、WebFetch 无映射回退）
  - README 手动配置段改为自动注册说明；版本 0.1.3 → 0.2.0


- M2 #15：审批卡片 UI（specs/permission.md §5.5，macOS + Windows）+ 宠物 ↔ 桥接线：
  - `pet/platforms/mac/card.py` / `pet.pyw` 内 `PermissionCard`：项目·工具/摘要/风险徽标/
    展开命令/允许·拒绝·回退终端三键/倒计时；detail 只在卡片内存（可复制不可编辑），
    关窗即丢，全程零落盘（测试锁定）；定高窗口（360×300），展开只是切 hidden
  - 风险分级交互（#14 规则的消费端）：high=红色徽标「高危 · 破坏性操作」+ 默认焦点
    「回退终端」+ 允许需点两次（首点变「确认放行？再点一次」）；Esc 永远=回退终端；
    用户关卡片 = ask（不是 deny）；倒计时 600s，到点桥侧转 ask 并自动关卡片
  - 接线：HTTP 线程只入队（`queue.SimpleQueue`），poll 定时器在主线程 drain——
    弹卡/关卡/倒计时全部主线程，不做跨线程 AppKit 调用；桥侧结束（超时/退出）经
    `on_settled` 通知宠物关掉匹配卡片；卡片窗口随桌宠常驻所有空间
  - 退出修复：macOS 上 `stop:` 无后续事件时打不穿 `app.run()`（实测 macOS 27），
    统一 `quit_app()`（stop + 空事件唤醒）；菜单退出/无会话自动退出原走 `terminate_`
    = `exit(0)`，finally 不执行、bridge.json 泄漏、pending 无人回——全部改走 run() 返回
    路径；SIGTERM 实测：pending → `{"decision":"ask","reason":"error"}`、bridge.json/
    pet.lock 双清
  - 测试：`tests/test_permission_flow.py` 8 项（入队→弹卡、忙时不双卡、决策回桥、
    settled 只关匹配卡、无桥静默、detail 零落盘、倒计时文案、默认焦点）；E2E：
    卡片窗口真弹出（CGWindowList 两窗）+ SIGTERM 优雅退出
- M2 #12：权限客户端 `hooks/permission_client.mjs`（原生 PermissionRequest hook → bridge，
  specs §5.1/§7，ADR-0001）：零依赖 .mjs（Claude Code 自带 node，双平台同一条命令）；
  入参映射（prompt_id→id、description/command→summary、完整命令→detail、cwd basename→project、
  隐私模式不带项目名）；bridge.json 缺失/坏 JSON/pid 死/HTTP 失败/非 2xx/超时 → 一律输出
  无决策空 `{}`（回退终端原生提示，不占其他 hook 的决策位）；只有 bridge 的 allow/deny
  才产生真决策；绝不自动 allow、不缓存 allow、被超时杀掉=进程死即 fail-open；debug 日志只记
  错误类别不落命令内容。CI hooks 单测收编 `*.test.mjs`。真实 claude 矩阵 5/5：allow 执行 /
  deny 拦截且消息传给模型 / 桥被杀（死 pid 识破）/ 无 bridge.json / hook 超时 15s 杀掉——
  全部零误放行
- M2 #13：权限审批桥（specs/permission.md §5.2-5.4）：
  - `pet/bridge/permission.py` 状态机 idle → pending → allowed/denied/ask：
    同一时刻一个请求（忙时 409 不排队）、重复 id 409、超时 600s 转 ask、
    `fail_all` 宠物退出时把 pending 立即转 ask；线程安全（HTTP 线程 wait / UI 线程 decide）
  - `pet/bridge/server.py`：只绑 127.0.0.1 随机端口、per-run token（`Authorization: Bearer` +
    `hmac.compare_digest`）、非空 `Origin` 一律 403（CSRF）、body ≤ 64KB、字段校验（超长/缺字段 400）；
    `bridge.json` 0600（port/token/pid/started_at）启动写退出删；任何内部异常 → 500 + ask（fail-open）
  - `PermissionRequestViewModel` 落在 `core/models.py`：renderer 只收 VM，不 import bridge 不做网络
  - risk 由 bridge 取 `max(客户端上报, 本地规则计算)`（客户端报 low 但命令含 rm -rf 时兜成 high）
  - 24 项契约测试：鉴权/校验/忙时/重复 id/超时/退出清理/回调异常 fail-open/会话不串
- M2 #14：风险规则纯函数（specs §5.6）：`pet/bridge/risk.py` `assess(tool, summary, detail) →
  high/medium/low`，不用 LLM；high=`rm -rf`/`sudo`/`curl|sh`/`chmod 777`/凭据面/force push，
  medium=`git reset --hard`/全局安装/网络下载/项目外写，默认 low；规则表可整体替换，
  Unicode/长命令/空输入不崩；「可关闭」开关在卡片层（#15）
- M2 #11：attention 事件升级（权限请求/通知事件 → 气泡 + 原生通知 + 声音）：
  - 通知策略从 `wants_notify` 换成 `NotifyGate`（纯函数对象，测试锁定）：
    celebrate/error/attention 三类状态切换时弹一次；**同一件事（session+状态+文案）
    2 秒内只弹一次**；attention 的 key 含 state，不会被前面的完成通知窗口吃掉
    （权限事件优先于完成通知）
  - attention 通知带铃声（macOS 通知 `sound name "Glass"`；Windows Toast 自带系统音），
    celebrate/error 仍然静音横幅（完成提示音另有 wav 叮咚，避免双响）
  - 状态文件协议 v1 的 `session` 字段接入 `SessionState`（去重键的一部分；
    normalize 对其余 v1 字段仍忽略）
  - 菜单新增「勿扰模式（不弹横幅不响铃）」：`settings.json` 的 `dnd`，开启后横幅与
    wav 提示音都不出，气泡/表情照常；通知开关 `notify` 关掉时横幅也不出
  - 菜单新增「去处理（切到终端）」：聚焦跑着 claude 的 App（macOS NSWorkspace 激活 /
    Windows SetForegroundWindow + 最小化恢复）；找不到窗口时气泡给出项目路径
  - 修复 M1 遗留回归：PetView 漏转发 `togglePrivacy:`/`toggleNotify:`，macOS 菜单里
    「隐私模式/原生通知」两项自 #8/#6 起一直点了没反应（AppKit 对没有 selector 实现
    的菜单项静默禁用）；现把全部菜单动作补齐转发
- M1 #6：原生通知（celebrate/error/attention 三类状态，状态切换时弹一次）：
  - macOS：`osascript display notification`（脚本进程稳定免权限；UNUserNotificationCenter 需要真实
    bundle 身份，点按回调拿不到，留 M2 #11 评估）；accessory 应用无 Dock 图标，「Dock 弹跳」以
    换状态小跳 + 提示音替代
  - Windows：PowerShell 借 WinRT 模板发 Toast + `FlashWindowEx` 闪 Claude 窗口任务栏
  - 「点击通知聚焦终端」偏离说明：两条通知通路都拿不到点按回调，通知正文常备项目名 +
    「双击桌宠回到终端」（双击聚焦终端两平台已有）；隐私模式下正文不带项目名
  - 桌宠菜单新增「原生通知」开关（`settings.json` 的 `notify`，默认开）
  - 通知策略收口在 `core.view_model.wants_notify/notify_body`（纯函数，测试锁定）：
    同状态重复刷新不弹，「不反复弹窗」
- M1 #8：隐私模式 + 状态文件健壮性收口：
  - 桌宠菜单新增「隐私模式」开关（写 `settings.json` 的 `privacy`）；hooks 写状态时
    60s 缓存重读该开关，开启后 `project` 置空、tool/reading 的动态文案（带文件名）换成
    「在干活…/在看资料…」——收口在写入方，状态文件、气泡、将来的通知自然都干净
  - 文案底线（无论开关）：只写文件 basename，命令内容/prompt 一概不进状态文件（测试锁定）
  - 坏状态文件：读取侧跳过不崩（已有测试），`/pet doctor` 标记 `state=坏文件`（记录）
  - 旧格式兼容：`aborted`→error、缺字段容忍（#10 已落地）
  - 原子写偏离说明：引擎 `fs` 只有 `write` 没有 rename，状态文件写不了 tmp+rename；
    由读取侧损坏容忍兜底（半截 JSON 跳过），设置文件已是 tmp+`os.replace` 原子写
- M1 #7：`/pet doctor` 自诊断——`pet/doctor.py` 一趟收集：平台/Python、插件版本、
  运行目录可写性（不可写即短路）、状态目录（最新 3 个会话文件的 state 与年龄、坏文件标记）、
  依赖（macOS venv 的 Pillow+pyobjc / Windows 的 Pillow+tkinter）、单实例（锁文件 PID 判活 +
  端口探活）、日志（mtime + 错误日志末尾 2 行）；路径脱敏（HOME → ~），输出可直接粘贴到 issue；
  有 `[err]` 时退出码 1。hooks 侧 `doctor.ts` 只负责跑脚本回显（引擎没有文件读取 API）
- M1 #5：单实例锁 = 端口互斥 + 锁文件（pid/port/ts）+ 明确提示：
  - 端口 bind 是唯一互斥量；`<运行目录>/pet.lock` 只记录 pid/port 供提示与诊断，
    崩溃残留（PID 已死）下次启动自动识别清理
  - 双开不再静默退出：已有桌宠在跑时提示「PID xxx，不再开第二只」；端口被其他程序占用时
    说清端口号与改法（`PET_PORT` 环境变量换端口，hooks 探活同步读取同一值）
  - 修复 #4 遗留：单实例端口此前只 bind 不 listen，探活 connect 恒被拒 → 活着的桌宠
    被当死的、每 10s 拉起循环；现在 listen + 后台 accept，探活真实可用（含回归测试）
  - 修复 TIME_WAIT 重绑：探活连接由服务端先关，端口留 ~30s TIME_WAIT，桌宠退出后
    立刻重启恒失败；`bind` 前设 `SO_REUSEADDR`（Windows 默认允许重绑，不动）
  - 修复 Windows 判活误报：`OpenProcess` 对「已退出但句柄被持有」的进程照样给句柄
    （CI 的 job 对象就会这样），死桌宠被当活的、新实例起不来；补 `GetExitCodeProcess`
    判 STILL_ACTIVE（259）
  - hooks 自动拉起传 `--quiet`：单实例冲突只写 `pet-error.log` 不弹对话框
    （否则端口被占时每 10s 弹一次）；`--shot` 不再参与抢锁
- M1 #4：生命周期 = 活跃会话 + 状态 TTL（协议 §1.2），替代 pgrep/tasklist：core 新增 `STATE_TTL`/`is_live_data`/`has_live_session`；双端 `watch_lifecycle` 无活跃会话超 120s 才退出，Windows 终端找不到 claude.exe 误退根治；hooks 新增 `petAlive` 端口探活 + 10s 节流，桌宠被杀后下一个 Claude 事件自动拉起
- M1 #10：状态协议 v1 落地（specs/state.md）——8 事件映射 + schema 对齐 + 契约测试：
  - hooks 写入方按协议 §4.1 全量映射：`session.start`→waiting(false)、`turn.start`→thinking、
    `tool.call`→tool/reading、工具失败→error(true)、`turn.complete`→waiting(true)/celebrate(false)/error，
    **新增 `notification`→attention(true)「需要你看一下」与 `session.end`→idle(false)「晚安～」**（引擎事件
    清单见 ADR 0001）；aborted 不再是协议状态，写入时直接映射 error
  - 状态文件升级 schema v1：补 `v`/`session`/`agent`/`attention` 字段（可选键给了才写），
    `sound`/`attention` 由写入方显式设置
  - pet 读取方：normalize 新增 attention/idle 识别；未知/缺失 state 回退从 waiting 改为 **idle**（协议 §1.3）；
    旧格式 `aborted` 读取时映射 error；v1 新字段容忍忽略
  - 石化彩蛋迁移：hooks 不再写 `stone`，连续 3 次 error 由渲染层（mac/Windows 双端 poll）自己触发
  - `contracts/state.schema.json` 建立，TS `STATES` 与 Python `PROTOCOL_STATES` 各有契约测试对齐同一份 schema
  - `attention` 立绘复用 knock（端到端验证：状态文件→--shot 截图显示敲门立绘+「需要你看一下」）
- 全面代码审查，修掉 14 个真 bug（每个都补了回归测试）：
  - **坏数据不再搞崩桌宠**：状态文件里的 `text`/`project` 不是字符串、`state` 是 list（不可哈希）时，
    以前会一路流到渲染层抛异常（Windows 上 `draw_bubble` 抛错还会让 poll 轮询彻底停摆，桌宠永远冻住）。
    现在在 core 边界就回退成默认值
  - **设置不再丢**：`save_settings` 改成同目录临时文件 + `os.replace` 原子写（以前写一半被 kill 就留下半截 JSON，
    下次启动设置全丢）；`load_settings` 校验 JSON 是不是对象（是数组时以前写设置直接 TypeError，桌宠起不来）
  - **`--shot` 不再把截图路径当运行目录**：以前 `pet_mac.py --shot /tmp/x.png` 会把 `/tmp/x.png` 当成运行目录，
    桌宠去 `/tmp/x.png/sessions` 找状态文件、还用不上真实设置。新增 `pet/core/cli_args.py` 统一解析
  - **`--shot` 截到的是桌宠自己**：透明窗口没有后备存储，`CGWindowListCreateImage` 抓回来的是背后的屏幕
    （实测抓到终端），截图等于测了个寂寞。改成 `cacheDisplay` 渲染 view 自己
  - **Windows poll 循环不再一错就死**：`root.after` 在函数末尾，中途抛错就永远不再调度
  - **工具不会被执行两遍**：`tool.call` 处理器在 `next(e)` 之后抛错时，兜底的 catch 会再跑一次 `next(e)`
  - **venv 路径跟着运行目录走**：launcher 里写死 `~/.claude/desk-pet/venv`，换运行目录就拿错解释器
  - **项目会话数不再少算**：`ensureSessionRecord` 现在一定会建出项目记录
  - 状态文件 `ts` 改成 Unix 秒（状态协议 §2 写的是秒，之前写的是毫秒；将来按 ts 算 TTL 会把文件当未来时间戳丢掉）
  - 立绘缺失/损坏不再让桌宠起不来；settings 里的坐标是 None/字符串时回退默认位置
  - 记异常本身不再抛异常（AppKit 会为 drawRect 里的异常杀进程）
  - **气泡不再被长文案撑破**：气泡宽度被窗口卡死，文件名一长文字就溢出到气泡外面。
    mac/Windows 都改成逐字截到放得下为止（加省略号）；文案本身按状态协议 §4.3 截到 60 字符
- hooks 单测从 12 个增加到 24 个（新增 launcher 运行时解析、state_writer 状态文件 schema）
- CI：hooks 单测改成 `node --test --experimental-strip-types hooks/*.test.ts`。
  node 22 的 `--test` 不接受目录参数，会把目录当模块加载报 `MODULE_NOT_FOUND` 直接失败
  （本机 node 26 上两种写法都能过，只有 node 22 会炸，所以要在 CI 的 22 上验）
- M1 Step 3：`hooks/register.ts` 按职责拆为 `context`（每会话一个 SessionContext，收拢模块级可变变量）、`state`（工具名→状态/文案纯映射）、`state_writer`（状态文件写入）、`accounting`（token/花费记账）、`statusline`（状态栏与统计文本格式化）、`launcher`（venv/启动）、`commands`（/pet、/token-stats 用例）；register 只注册事件与命令。行为不变，tsc 零配置差异通过
- hooks 引入 node:test 单测（12 个）：state 映射、accounting 累计/花费增量钳制、statusline 缩写与命中率；CI ts job 增加单测步，node.d.ts 提供 node:test/assert 最小类型 shim
- M1 Step 2：抽出 `pet/platforms/mac/`（window=PetView 绘制/拖拽/窗口几何、menu=右键菜单、focus=进程/前台检测、notify=提示音），pet_mac.py 变为 composition root（settings/core/platforms 组装 + poll/tick/watch_* 编排）；golden 测试零改动全绿，--shot 冒烟新旧渲染逐像素等价
- 包名用复数 `platforms`：原名 `platform` 会遮蔽标准库 platform（pytest 启动即缓存标准库模块，`import platform.mac` 必失败），ARCHITECTURE/ROADMAP 引用已同步
- M1 Step 1：抽出 `pet/core/`（models/state_reader/sessions/view_model，纯 stdlib），pet_mac.py / pet.pyw 改为薄壳调用 core；行为不变，27 个 golden 测试原样全绿，新增 16 个 core 纯函数单测
- CI 增加 core 边界检查：pet/core 出现 AppKit/tkinter/PIL/urllib 等直接失败
- M1 Step 0：characterization tests + CI（pytest 全平台 golden 测试锁定 sessions 读取/poll 映射/视图规则；ruff、mypy、tsc --noEmit；macOS/Windows 双平台 CI）
- pet_mac.py / pet.pyw 零行为变更接缝：import 时绑定端口锁改为 `acquire_lock()`，main 启动时获取

## 0.1.3

- macOS 首次运行自动创建 `~/.claude/desk-pet/venv` 并安装 Pillow + pyobjc，不再需要手动准备环境
- 新增 `/pet setup`：安装失败或环境损坏时可强制重试
- 环境安装失败时在状态栏/通知栏提示，并写入 `~/.claude/desk-pet/setup.log`
- README 补充 macOS 安装说明和「桌宠没出现？」排错步骤

## 0.1.2

- 市场改名 `desk-pet-mac`，避免与上游市场名冲突
- 版本号升到 0.1.2，补 `author` 字段
- README 安装命令改为 `wangmeng003/claude-desk-pet-mac`

## 0.1.1

- 去掉 `plugin.json` 的 `types` 字段，避免旧版 Claude Code 同步市场时跳过整个插件

## 0.1.0

- 首次发布：桌宠悬浮窗、Token 状态栏、完成/出错提示音
- `/token-stats`、`/pet` 命令
