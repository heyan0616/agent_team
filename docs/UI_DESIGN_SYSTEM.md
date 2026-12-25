# Crewvane 设计系统 — Blueprint Console · Mission Control

> 版本：2026-12-24（v5.5 · Quick launch More options 样式修复；v5.4 · Tools 实现方式编辑器 / Library 稳定布局；Hive 保持 v5.1 的等大蜂巢 + 多圈 honeycomb + hover / focus spotlight 与 agent dossier）
> 事实来源：`frontend/src/styles/tokens.css`（全部 token）与 `frontend/src/styles/field-console.css`（最后的视觉覆盖层）。
> 旧文件 [`design-system/nexus-virtual-team/MASTER.md`](../design-system/nexus-virtual-team/MASTER.md) 是自动生成的早期方案，**已废弃**，不代表当前界面。
> 当前范围（v5.4）：**Mission Control dashboard（含 In flight）、Hives 成员视图、HiveEditor snapshot、HiveEditor equal-size honeycomb canvas（含 7+ 节点的多圈蜂巢）、hover / focus spotlight 与 agent dossier、Library → Skills 的 Skill Studio（含多类型文件预览）、Library → Tools 的 implementation-aware editor（Builtin / HTTP / Python / MCP）**。其余页面沿用 v2 的 Blueprint Console 基础；旧字号/间距仍可在那些页面看到，属于后续迁移项。

## 1. 一句话气质

**Blueprint Console** 是一间安静、冷静的工程制图室：深墨蓝或纯白纸面、钢蓝细线、单一钴蓝信号色，靠结构、排版和留白建立层级。

它**不是**：紫色 AI SaaS、霓虹渐变、暖米色纸张、玻璃拟态、发光按钮、五颜六色的装饰卡片。

| 关键词 | 做法 |
| --- | --- |
| Cool | 蓝灰中性色，不用黄色、荧光绿、紫色 |
| Precise | 1px 细线、等宽元数据；组件内部对齐 4px 节奏，页面区块只用 8 / 12 / 24 三档间距 |
| Quiet | 无投影、无光晕、无渐变、无悬浮跳动；例外仅限用户批准的 Quick Launch 3D 悬停（§3.5）与 v5.1 HiveEditor 的 focus spotlight / hover dossier / coordinator aura（§3.6），不得推广 |
| Dense, not cramped | 控制台密度，但有清晰的分区；说明文字最低 11px、正文 13px、行高不压缩 |

## 2. 设计原则

1. **信息层级由排版承担。** 用字号、字重、颜色层级和留白区分主次，不用彩色大底、发光或立体阴影。
2. **一个界面只有一个信号色。** 钴蓝 `--primary` 只给主操作、当前导航、链接、焦点。青绿 `--accent` 只作辅助数据强调，面积要小。语义色只表达状态，不做装饰。
3. **平面层级。** 默认只用 `背景层级 + 1px border` 表达嵌套：`--bg` → `--panel` → `--panel-2` → `--panel-3`。`--shadow*` 全部是 `none`，不要新增阴影。**例外**是 Quick Launch hover/focus-within 的受控 3D 抬升和两层阴影（§3.5），以及仅限 HiveEditor 画布节点的 focus spotlight / hover dossier / coordinator 光环（§3.6）；两者都不是通用 elevation 系统。
4. **Light 是纯白。** `--bg`、`--panel`、`--panel-solid`、`--field` 都是 `#ffffff`；靠边框和浅灰蓝副面分层。不要暖米色底。
5. **Dark 是墨蓝，不是纯黑。** 底色 `#0a0f16`，面板 `#0f1620`，层级间只有很小的明度差；亮色才是文本和信号。
6. **1px 细线是结构。** 表格、卡片、分区、输入框都先用 border 定义边界。不要用厚重的彩色顶边来“强调”一个区域。
7. **动效只解释状态。** 默认只允许 color/background/border 的短过渡和 spinner 的旋转；不要弹跳、发光脉冲、背景呼吸。Quick Launch 的 `perspective + rotateX/rotateY + translateY` 是唯一 3D 悬停例外；v5.1 的节点 focus spotlight、hover dossier 与 coordinator aura 呼吸是 §3.6 限定的局部例外；触屏（`pointer: coarse`）不应用 hover 虚化，reduced-motion 下关闭 transition 与 aura 呼吸但保留静态 spotlight 终态。
8. **Token 是唯一事实源。** 组件里只消费 `var(--…)`；需要透明度时用 `rgba(var(--primary-rgb), 0.14)` 这类组合，不要新增散落的十六进制颜色。**唯一局部例外**是 §3.6 的 HiveEditor 节点玻璃层（用 token 的 `color-mix` 表达）与 hover dossier（使用 §3.6 记录的深蓝固定色板）；不得复制到普通面板。
9. **关键信息永远不靠颜色单独表达。** 状态必须同时有文案或图标；颜色仅是冗余编码。
10. **先可用，再克制。** 焦点环、44px 触控区、对比度、reduced-motion 是底线，不是装饰。

## 3. Color tokens

完整定义在 [`frontend/src/styles/tokens.css`](../frontend/src/styles/tokens.css)。`:root` 是 dark（默认），`html[data-theme='light']` 是 light。

### 3.1 表面与边框

| Token | Dark | Light | 用途 |
| --- | --- | --- | --- |
| `--bg` | `#0a0f16` | `#ffffff` | 应用底色 |
| `--bg-2` | `#0d141e` | `#f5f7fa` | 次级页面底 |
| `--bg-deep` | `#0b111a` | `#ffffff` | 深色嵌入区 |
| `--panel` | `#0f1620` | `#ffffff` | 面板/卡片 |
| `--panel-solid` | `#101824` | `#ffffff` | 不透明面板 |
| `--panel-2` | `#151e2c` | `#f5f8fc` | 面板内嵌套 |
| `--panel-3` | `#1b2738` | `#eaeff6` | 最内层/选中底 |
| `--field` | `#0b121c` | `#ffffff` | 输入框 |
| `--border` | `#243244` | `#ccd6e2` | 默认 1px 边框 |
| `--border-strong` | `#3a4f69` | `#8fa1b8` | 悬停/强调边框 |
| `--border-soft` | `#172130` | `#e3e9f0` | 分隔线 |
| `--topbar-bg` | `#0b121c` | `#ffffff` | 顶栏 |
| `--sidebar-bg` | `#0b121c` | `#ffffff` | 侧栏 |
| `--modal-bg` | `#101a27` | `#ffffff` | 弹窗/抽屉 |
| `--backdrop` | `rgba(2, 6, 12, .72)` | `rgba(15, 23, 42, .32)` | 弹窗遮罩 |
| `--code-bg` | `#0a111a` | `#f5f7fa` | 代码块 |
| `--topology-grid` | `rgba(109, 169, 255, .07)` | `rgba(29, 78, 216, .06)` | 画布/网格点线 |

### 3.2 文本

| Token | Dark | Light | 说明 |
| --- | --- | --- | --- |
| `--text` | `#e8eef7` | `#0f1b2d` | 正文、标题 |
| `--text-soft` | `#b9c7da` | `#33465d` | 次级正文 |
| `--muted` | `#8193aa` | `#5c6f87` | 说明、元数据 |
| `--faint` | `#5f7189` | `#7f8fa4` | 仅装饰/非关键三级信息；不要承载必要内容 |

### 3.3 信号色

| Token | Dark | Light |
| --- | --- | --- |
| `--primary` | `#6da9ff` | `#1d4ed8` |
| `--primary-strong` | `#a5c7ff` | `#1e40af` |
| `--primary-hover` | `#8ab9ff` | `#1e40af` |
| `--primary-soft` | `rgba(109, 169, 255, .14)` | `rgba(29, 78, 216, .08)` |
| `--primary-softer` | `rgba(109, 169, 255, .07)` | `rgba(29, 78, 216, .04)` |
| `--primary-ink` | `#06101c` | `#ffffff` |
| `--primary-rgb` | `109, 169, 255` | `29, 78, 216` |
| `--accent` | `#5ad3c7` | `#0f766e` |
| `--accent-strong` | `#8be8de` | `#115e59` |
| `--accent-soft` | `rgba(90, 211, 199, .12)` | `rgba(15, 118, 110, .08)` |
| `--accent-rgb` | `90, 211, 199` | `15, 118, 110` |

> `--primary-ink` 是 primary 实底上的文字色。按钮、选中项不要用 `--text` 代替它。

### 3.4 状态色

| Token | Dark | Light | 语义 |
| --- | --- | --- | --- |
| `--info` / `--info-soft` | `#6cb6ff` / rgba(108,182,255,.12) | `#0369a1` / rgba(3,105,161,.08) | 运行中、信息 |
| `--success` / `--success-soft` | `#5fcf9a` / rgba(95,207,154,.12) | `#15803d` / rgba(21,128,61,.08) | 完成、通过 |
| `--warning` / `--warning-soft` | `#d9ab62` / rgba(217,171,98,.12) | `#92400e` / rgba(146,64,14,.09) | 待审批、需注意 |
| `--danger` / `--danger-soft` | `#ff8585` / rgba(255,133,133,.12) | `#b91c1c` / rgba(185,28,28,.08) | 失败、破坏性操作 |
| `--cyan` / `--cyan-soft` | `#62d5de` / rgba(98,213,222,.1) | `#0e7490` / rgba(14,116,144,.08) | 数据/拓扑辅助 |
| `--line-rgb` | `185, 205, 235` | `61, 77, 99` | 用于低透明光栅/分隔（如 `rgba(var(--line-rgb), .08)`） |

规则：状态徽章 = 语义 `-soft` 背景 + 语义前景 + 短标签/图标；不确定状态用中性 `--panel-2`。
不要用 `--warning` 做普通高亮，也不要让状态色成为页面主色。

### 3.5 深度、圆角与节奏

```css
--radius-xs: 5px;  --radius-sm: 7px;  --radius: 9px;  --radius-lg: 12px;  --radius-pill: 999px;
--ease: cubic-bezier(0.22, 0.68, 0.32, 1);  --dur: 160ms;
--shadow-sm: none; --shadow: none; --shadow-glow: none; --ring: none;
--hero-grad: none; --card-sheen: none;
--sidebar-w: 240px; --sidebar-w-collapsed: 76px; --topbar-h: 56px;
--type-display: 40px; --type-metric: 28px; --type-title: 14px;
--type-body: 13px; --type-meta: 11.5px; --type-eyebrow: 11px;
--space-tight: 8px; --space-base: 12px; --space-loose: 24px;
```

- 组件内部仍用 4px 网格（4 / 6 / 8 / 10 / 12 / 16 …）；**页面/区块/网格/面板之间**改用三档 `--space-tight/base/loose`（8 / 12 / 24）。Mission Control 的 `.dashboard-page` 区块间距为 24，hero 内部 grid gap 24，KPI gap 12，Quick Launch 内部 gap 7。
- 圆角通常 `7–9px`；面板 `12px`；只有 badge/chip/pill 用 `999px`。
- 没有通用 elevation 系统：不写 `box-shadow`；弹出的层用 `--modal-bg` + border + `--backdrop`。
- 默认悬停只改变 `background-color`、`border-color`、`color`；不要 `translateY`、scale、投影或滤镜。

**唯一 3D 例外 — Quick Launch hover / focus-within**

- `.dashboard-page .quick-launch` 使用 `--tilt-x` / `--tilt-y` 和 `--quick-launch-lift`，transform 为 `perspective(1100px) rotateX(…) rotateY(…) translateY(…)`，`transform-style: preserve-3d`，transition 120ms。
- JS `tiltCard()` 从指针位置算角度，最大 ±5° / ±6°（`-y*10deg`, `x*12deg`）；实测鼠标在 80% / 25% 时 `--tilt-x: 2.50deg`、`--tilt-y: 3.60deg`。
- `::after` 是 12px / -7px / -9px / 7px 的底部假层，`translateZ(-28px)`，hover/focus-within 时 opacity 0.6，形成两层阴影的层次；hover 抬升 `translateY(-4px)`，边框变为 `rgba(var(--primary-rgb), 0.46)`。这些数值由 `.dashboard-page` 作用域限定，不推广到普通卡片。
- `pointerType === 'touch'` 不倾斜；`prefers-reduced-motion: reduce` 或 `document.documentElement.dataset.reduceMotion === 'true'` 时 JS 直接 return，CSS 同步 `transform: none`、`::after { display: none }`。`focus-within` 仍提供静态抬升（reduced-motion 下同样关闭）。

### 3.6 HiveEditor 局部光学例外（v5.1）

这一节是 §3.5 之外的**唯一新增例外**。作用域只覆盖 `.hive-canvas-panel` 内的 `.hive-canvas` 与其中 `.hive-node-frame` / `.hive-agent-node`，以及通过 `document.body` portal 挂出的 `.hive-dossier`；不要带到普通卡片、页面或其它页面。

- **Focus spotlight（hover / focus）**：桌面 `@media (hover: hover) and (pointer: fine)` 下 hover，或任何设备的 `:focus-visible`，当前节点成为聚光点：`translateY(-2px) scale(1.035)`、`color-mix(primary 56%, border-strong)` 边、`panel-2` 66% 透明底、`backdrop-filter: blur(18px) saturate(1.35)`、两层 `filter: drop-shadow(0 18px 22px …) / drop-shadow(0 0 18px primary 36%)` 与 `::before` 的 155° primary 26% + 180° text 7% 柔和玻璃层。只有当前 hover / focus-visible 的节点有这层光学效果。**玻璃滤镜必须挂在 `::before` 的六边形裁切层上，不能挂在 button 自身**：Chromium 会为被 `clip-path` 裁切的 button 绘制一个矩形 backdrop 光圈（v5.1 已修复）。
- **镜头虚化**：只要一个节点 hover（fine pointer）或 focus-visible，其余节点的 `.hive-node-frame` 就 `opacity: .4`、`filter: blur(1.4px) saturate(.72)`、`scale(.985)`。`.hive-node-frame` 的 `opacity / transform / filter` 过渡 220ms `--ease`；节点自己的 `background-color / transform` 过渡 160ms。离开或失焦后恢复为 opacity 1、filter none、transform none。
- **焦点环与状态**：`:focus-visible` 用 2px inset primary 焦点环完成六边形裁切内的可见焦点，并与 hover 共享玻璃和投影。coordinator 仍只通过 `COORDINATOR` kicker、crown、主色边、中心位置与 aura 保持视觉中心；reviewer 用 shield + accent 边，selected 用 `aria-pressed` + primary 边 + 16% primary / panel-2 混合底。状态不只靠颜色。
- **Coordinator aura**：仅中心 coordinator 节点背后有 `radial-gradient` 光环（inset −26px、opacity .72、5.4s 呼吸，opacity .58↔.95 / scale .96↔1.04）。它仍保留，但 **coordinator 与所有 node 的几何尺寸完全相同（基准 204×176）**；视觉中心来自位置与 aura / crown，而不是放大。reduced-motion 下 aura 呼吸停止。
- **Agent dossier（v5.1 恢复）**：桌面细指针 hover 或键盘 focus-visible 时，由 portal 在 `document.body` 渲染 `role="tooltip"` 的 `.hive-dossier`（`position: fixed; z-index: 1400; pointer-events: none`，宽度 `min(364px, 100vw − 24px)`；右侧优先、不够位置换左侧，纵向 clamp 到视口，`max-height: calc(100vh − 24px)`，不参与布局、不抢焦点）。深蓝玻璃：`border-radius: 18px`、渐变深蓝底 + `backdrop-filter: blur(18px) saturate(1.25)`、三层阴影 + 顶部 1px 高光线 + 六边形 mesh 装饰。内容：42px Avatar 与 live 状态点、`Agent dossier / LEAD|NN` kicker、姓名、角色、Coordinator / Reviewer / Ready|Disabled 标志、水印编号、agent description、本 hive duty、2×2 `Model profile` / `Harness` / `Category` / `Version`、Skills（最多 4 个 + `+N`）、Tool access（最多 3 个）、Operating style + 最多 2 条原则、slug / “Click node to edit” footer；未知 / 未分配节点有各自的空态。选择节点、滚动、窗口 resize、Escape 或离开 / 失焦时关闭；`pointer: coarse` 不显示。它只在 HiveEditor 出现，不推广到普通 tooltip。
- **触屏与 reduced-motion**：`pointer: coarse` 不应用 hover 虚化、不显示 dossier；点击仍然选中并进入右侧 inspector。`prefers-reduced-motion: reduce` 或 `data-reduce-motion=true` 时 transition 为 0、aura 呼吸停止、dossier 的 rise 入场动画关闭，但 hover / focus 的静态 spotlight 终态仍可存在。

## 4. Typography

- 字体：`--font-sans` → `Fira Sans`，回退 `Avenir Next`, `Segoe UI`, system UI；基础 **14px / 1.5**（旧页面）。Mission Control 的正文统一走 `--type-body: 13px`、行高 1.6；旧页面仍保留 14px 的 legacy 基础。
- 代码、标签、时间戳、数字：`--font-mono` → `Fira Code`；数字使用 `font-variant-numeric: tabular-nums`。
- **Mission Control 六级字号表**（新增 token，位于 `tokens.css:26-36`）：`--type-display 40px`（hero 标题）、`--type-metric 28px`（KPI 数字）、`--type-title 14px`（面板/小节标题）、`--type-body 13px`（正文/lede）、`--type-meta 11.5px`（说明、标签、状态）、`--type-eyebrow 11px`（mono uppercase eyebrow）。功能文字 **最低 11px**；不得再散写 9.5px 或任意 px。
- 主标题不要超过 3 行。Dashboard hero 使用 `--type-display`，line-height 1.06，letter-spacing -0.034em，`max-width: 16ch`；在 <=760px 降到 28px，仍为两行。批准文案必须在两行断开：`Brief the work.<br aria-hidden />Watch it move.`（1440 与 390 实测均为 2 行）。
- 旧页面 `.page-title` 仍是 `clamp(24px, 2.6vw, 30px)` / -0.032em；`.eyebrow` 的 legacy 样式仍是 9.5px。这些不是本轮范围，**新页面必须使用上表的六个 token**，不要复制旧值。
- 正文段落限制 `max-width`（`.page-desc` 76ch、hero lede 58ch）；不要出现铺满 1440px 的长句。
- Mission Control 标题层级：hero display（40）→ KPI metric（28）→ section title（14）→ body（13）→ meta（11.5）→ eyebrow（11）。旧页面才有 page title → 13.5 section → 12 辅助 → 9.5 eyebrow 的 legacy 序列。
- 全站禁止 `text-shadow`。渐变文字一律被覆盖为 `--primary-strong` 的纯色。

## 5. Layout

- `.app-shell` 左侧导航（240px，可折叠 76px）+ `.app-column`（顶栏 56px + `.app-main`）。
- 主内容 `.app-main` 最宽 **1500px**，大屏居中；页面头部使用 `.page-head`（标题 + 描述 + 右侧操作）。
- `<=1080px`：sidebar 成为覆盖式抽屉，`.app-column` 的左边距必须回到 0（`field-console.css` 末尾有覆盖规则）。不要只改 `.sidebar` 而忘掉 `.app-column`。
- `<=760px`：页面头部纵向排布，操作按钮换行；`.app-main` 内边距降到 12px 左右；表格用横向滚动容器，不得让整页横溢。
- 卡片内部间距通常 16px；面板之间 12–16px；大区块之间 24–32px。
- 蓝图网格是 body 的固定背景图，透明度在 6–7%，只在大屏顶部淡出显示；不要放大成明显的格子壁纸。
- 响应式检查以 **390px 真 viewport** 为准；仅把 Chrome `--window-size` 设成 390 仍会有最小 500px 的假溢出，不能作为依据。

### 5.1 Mission Control 版式（已实现）

- `.dashboard-page` 纵向 gap = `--space-loose`（24）；hero 为 `padding: 20px 24px`、`overflow: visible`（给 Quick Launch 的 3D 阴影留空间），`.hero-grid` 为 `minmax(0, 1fr) minmax(320px, 400px)`、gap 24、`align-items: start`。
- hero copy 内部 gap 10；hero actions gap 8、margin-top 6；标题 max-width 16ch。Hero 只保留 `View all runs` 次操作，原来的 `Start a new run`、`X agents` / `X tools` 等统计，以及顶部亮色 border 已移除：**Dashboard 的启动面只剩 Quick Launch 和顶栏的 `New run` 入口**。
- KPI 区 `gap: var(--space-base)`（12）；KPI card `padding: 12px 16px`、gap 0。1440 下 4 列，每张 277×98；≤760 变 2 列（390 下每张 173 宽），≤520 内边距改为 `12px 13px`。
- `<=1080px` 时 `.hero-grid` 和 `.dash-cols` 都改为单列；`<=760px` `.dashboard-page` gap 12、hero padding 16、title 28px；`<=520px` 的 KPI 内边距如上。
- **In flight 实测（v4 加入，v5 未改 Dashboard）**：1440×1000 dark / light 下 hero 1144×290、Quick Launch 400×248、KPI 277×98 保持不变；**In flight 区块在 `.dash-main` 内始终渲染于 Recent runs 之上**（747×168，y=514.1；空态 `.in-flight-empty` 713×91，y=576.9；0 条活跃 run 时显示 “Airspace is clear.” 与 “Launch a mission”）。第一条 Recent run 的 y=757，整页高 1616。390×844 真视口：hero 358×548、title 28 两行、KPI 173、QL 324；In flight 区块 358×246（y=858.1），空态 324×168，第一条 run y=1207.9，整页 3522。768 / 1024 / 390 均 `scrollWidth === innerWidth`，无横向滚动。v3 没有 In flight 时的旧数值是 1440 第一条 run y=577 / 页高 1520、390 y=950 / 页高 3264，仅作历史对照。
- 用 `.dashboard-page` 限定所有覆盖，避免影响其他页；新增 CSS 位于 `field-console.css` 的 “Mission Control — approved reduction (2026-12-24)” 段，token 新增在 `tokens.css:26-36`。

## 6. Components — 配方

所有控件优先复用 `frontend/src/components/ui.tsx` 中的 `Button`、`Panel`、`PageHeader`、`StatCard`、`EmptyState`、`Icon` 等；页面 CSS 只补布局。

| 组件 | 配方 |
| --- | --- |
| Panel / Card | `background: var(--panel)`；`1px solid var(--border)`；`border-radius: var(--radius-lg)`；无阴影 |
| Section header | 16px 线性图标（`--primary-strong`）；旧页 13.5px 标题，Mission Control 用 `--type-title` 14px + `--type-meta` 11.5px hint；不加大底色，不放在彩色 banner 里 |
| 主按钮 | `background: var(--primary); color: var(--primary-ink)`；hover `--primary-hover`；disabled 保留可读性并降透明度 |
| 次按钮 | 透明/`--panel` 底 + `1px solid var(--border)` + `--text`；hover `--border-strong` |
| Ghost / icon button | 只有图标或文字；hover 用 `--primary-softer`；focus 必须显形 |
| Input / Select / Textarea | `--field` 底、`1px solid var(--border)`、`--radius-sm`；focus `border-color: var(--primary)` + 2px focus ring；错误态 `--danger` |
| Badge / chip | `border-radius: 999px`；语义 `-soft` 底 + 语义前景；高度紧凑，不放大图标 |
| KPI card | Mission Control：label = `--type-eyebrow` mono/uppercase；value = `--type-metric` 28px tabular-nums；第三行 = 真实数据状态（`--type-meta` 11.5px + 6px 状态点），**已移除装饰图标、箭头和空泛 hint**。整卡可点击；不要渐变数字/光泽/巨大投影 |
| Hero | 平面 panel，**不要顶部亮色 border**、不要 glow。Mission Control 版：display 40px 两行、lede 13px、只有 `View all runs`；不再放启动按钮或统计 meta。若加 CTA，不能在 Dashboard 造成多个主操作 |
| Quick launch | Mission Control：唯一的运行启动面板；类型切换、Select、Textarea（`min-height: 46px`，2 行起）、Start run。hover/focus-within 有批准的唯一 3D 倾斜 + lift + 双层阴影（§3.5）；`pointerType=touch` 和 reduced-motion 关闭。顶部 `New run` 保持普通按钮，不参与 3D。Modal 的 “More options — title and input JSON” 用 `.more-toggle` 全宽虚线 disclosure 行（chevron + 12px 文案，展开旋转 180°，hover / expanded 转实线并提亮），不是未接管的原生按钮（v5.5） |
| Hive honeycomb | `HiveComb` 用尖顶六边形显示成员：3 成员 2+1、4 成员 2+2 的行排布；桌面 30×34、`pointer: coarse` 44×50，clip-path 六边形；成员保持蓝色单色系（`--primary-strong` on `--panel-3`，active `--primary` + `--primary-ink`）。hover/focus/click 逐格高亮并把底部 reading 改成 `agent · responsibility`；空成员有文字 fallback；最多显示 7 个，其余显示 `+N more`。用在 Hives 卡片与 HiveEditor snapshot |
| Hive canvas node | 大画布用的平顶六边形（clip-path `25% 0 / 75% 0 / 100% 50% / 75% 100% / 25% 100% / 0 50%`），所有 cell 同尺寸（基准 204×176）。Coordinator 只在中心用 aura / crown / 主色 kicker 强调，不再放大。内容：`COORDINATOR` / `NODE 01` kicker（11px）+ crown / shield 图标居中于 meta 行，下接 28px 成员色 Avatar + 15px 姓名，再下 11px 角色、11.5px / 1.38 职责（`line-clamp: 3`，居中）。没有 edges / Handle / 连线，不可拖动或连接。selected 用 `aria-pressed` + primary 边 + 16% 混合底；hover / focus 走 §3.6 spotlight，默认节点只过渡背景与 transform。 |
| Hive spotlight | HiveEditor 的 hover / focus-visible 局部光学状态（§3.6）：当前六边形玻璃抬升，其余节点 `opacity .4 / blur 1.4px / saturate .72 / scale .985`；是节点自身的瞬时状态，不是布局。桌面 fine pointer hover 生效；键盘 focus-visible 始终可达；触屏点击走 inspector。 |
| Agent dossier | v5.1 恢复的深蓝玻璃 hover / focus 详情卡（§3.6）：portal 到 body，不占布局、`pointer-events: none`、`role="tooltip"`；展示 Avatar/live 状态、姓名与角色、Coordinator/Reviewer/Ready 标志、description、本 hive duty、2×2 Model profile/Harness/Category/Version、Skills（≤4 +N）、Tool access（≤3）、Operating style（≤2 条）、slug 与 “Click node to edit”。定位在节点右侧 / 左侧并 clamp 到视口；Escape / scroll / resize / 选择节点时关闭；coarse pointer 不显示。 |
| Tool implementation editor | Library → Tools 的新建 / 编辑 modal（`ToolEditorModal`，固定高度 `min(780px, calc(100vh − 48px))`，`max-width: min(1040px, 100vw − 32px)`）。实现方式用四张 radio card 表达，切换只替换对应配置区：Builtin 使用可搜索的 HandlerPicker；HTTP 显示 URL / Method / Headers / Query / Body；Python 显示受限 inline 代码 + 安全说明；MCP 显示 Server / Remote tool / Discover + 空态。助记：**选实现方式，而不是手写 JSON config**。详见 §6.3。 |
| Tabs / filter | 当前项用 `--primary-soft` + `--primary-strong`，底部/左侧用一条细的 `--primary` 线；不要整块渐变 |
| Table / list row | 行间 1px `--border-soft`；hover `--panel-2`；选中 `--primary-softer`；数字右对齐、tabular-nums |
| Timeline / event | 左边 1px 竖线 + 8px 圆点；成功/失败/警告点用状态色，其余 `--border-strong`；正文 `--text-soft` |
| Empty state | 线性图标 32–40px、`--muted`；一句说明 + 一个操作；不要插画、大色块 |
| Modal / drawer | `--modal-bg`、1px border、12px 圆角、`--backdrop`；聚焦 trap；关闭按钮可用 icon |
| Toast | `--panel-solid` 底、border，状态色只在左侧 2px 细线和图标出现；存在感要低于内容 |
| Code / pre | `--code-bg`、1px `--border-soft`、mono 12px；长行横向滚动，不强行换行 |
| Avatar | 旧列表/编辑器的成员色仍由 `colorForString` 从低饱和色组选，不做紫色渐变，首字母按对比度用 `--primary-ink`/白色。Hives 卡片与 HiveEditor snapshot 的成员用 `HiveComb` 的首字母六边形；**HiveEditor 大画布节点** 保留 28px 小 Avatar，置于居中姓名行，作为 agent 身份识别，不再贴住六边形边缘。 |

### 6.1 页面骨架

```text
AppShell
├─ Sidebar (品牌 + 分组导航 + 底部状态)
└─ main column
   ├─ Topbar (当前区域 / 搜索 / 主题 / 连接状态)
   └─ app-main
      ├─ PageHeader (eyebrow / title / desc / actions)
      ├─ Summary / KPI row (2–4 个，不要超过 4)
      ├─ Primary workspace (Panel / split columns / canvas)
      └─ Secondary evidence (History / activity / helpful notes)
```

- **Dashboard（Mission Control）**: hero（左标题/lede/`View all runs`，右 Quick Launch）→ KPI row（4 张）→ 双栏（左 **In flight（始终显示）→ Recent runs**，右 Start from a template → Your AI team → System status）。In flight 的空 / loading / error / 活跃列表四态齐全，永不因当前没有活跃 run 而隐藏。桌面双栏，<=1080 单栏；顶栏是普通 `New run` 入口。
- **List page**: header → filter/search → list (cards or rows) → empty/loading/error 三态齐全。
- **Detail page**: header/status → 关键结果 → 指标 → 步骤/时间线 → artifacts/logs。不要一上来是四个同等重量的卡片。
- **Editor/Canvas page**: toolbar 固定一行，主画布占 65–75% 宽；inspector 右栏；视觉层级用 border 和 `--panel-2`，不要加发光边。HiveEditor 的 v5.1 双视图（Canvas / Form editor）见 §6.2。

### 6.2 HiveEditor 双视图与 honeycomb canvas（v5.1）

- **入口与切换**：HiveEditor 的操作栏下方有 `role="tablist"` 的 Canvas / Form editor 两个 tab（`aria-selected`）。已有 hive 默认 Canvas；新建 hive 默认 Form editor。Hydration 后也回到 Canvas。切换 tab 会清空选中节点；未保存的成员编辑仍在表单中，切回 Canvas 会沿用当前编辑值。旧的 Form 编辑能力与字段全部保留。
- **画布结构**：`.hive-canvas-panel` 包含 SectionHead（“Hive canvas” + “The coordinator anchors the centre of the honeycomb…” hint + “Add member” 次按钮）、meta 行（topology 名称 / 成员数 / “Hover or focus for an agent dossier”）与 2 列 workspace：左 ReactFlow 画布（500px，`<=680px` 430px），右 284px inspector。`<=1080px` 收成单列，inspector 在画布下方。
- **蜂巢几何**：coordinator（按 coordinator slug 从成员匹配）固定居中，`NODE_W = 204`、`NODE_H = 176`，与所有成员节点完全同尺寸；其余 members 围绕。`ringSlots` 由成员数决定：1→[N]、2→[N,S]、3→[NW,NE,S]、4→[NW,NE,SW,SE]、5→[N,NW,NE,SW,SE]、6→全部六格。其余 members 超过 6 个（总节点 >7）时继续在同一套尖顶六边形点阵上排 ring2（12 格）、ring3（18 格）……；步长 `dx = 204×.75+3 = 156`、`dy = 176×.5+3 = 91`、纵向格距 `180.5`，因此所有相邻中心距始终一致。不足一整圈时镜像、对称地取顶部 / 底部和成对外侧格。v5 的 `×2.05` 椭圆轨道已删除（它导致 8+ 节点间隙 / 重叠）。没有连线，没有 `Handle`；这是“蜂巢结构”，不是 workflow 的 DAG 画布。若 coordinator slug 没有对应 member，仍渲染一个虚拟 hub（用 registry 中同 slug 的 agent 名称/角色；不存在时标 `not in the agent registry`）保持结构。所有 cell 的等大是 v5 起的要求：视觉中心来自居中 + aura / crown，不来自几何放大。
- **适配与缩放**：ReactFlow 背景为 blueprint dots（gap 22 / size 1），`fitView` padding 5%（第一次 view 和每次布局变化），`minZoom .35` / `maxZoom 1.65`；wheel 缩放 + Controls（Zoom In / Zoom Out / Fit View）。`nodesDraggable=false`、`nodesConnectable=false`、`deleteKeyCode=null`、`zoomOnDoubleClick=false`。1440 下 3 成员方案 scale 1.0056、node 205.1×177；4 成员方案 5 个 node，scale 1.2570、node 256.4×221.2（同一画布里所有 node 等大）。390 为让全部节点入镜会自动缩到约 .5775（node 117.8×101.6，文字视觉变小是画布缩放结果，源字号仍 >=11px；提示可用放大 zoom 读），scrollH 1538（v5 时为 1505）。768 / 1024 时 4 成员方案 scale 1.217 / 1.257，无横向溢出。
- **节点内容**：每格为顶部 meta 行（kicker `COORDINATOR` / `NODE 01`，11px mono，加 crown / shield）+ 居中 28px Avatar + 15px name + 11px role + 11.5px / 1.38 duty（`line-clamp: 3`）。内容列约 134px 宽，长角色（Content Lead & Copywriter）在 11px 下仍单行可读；长职责 3 行后省略。Reviewer 有 accent 边与 shield；coordinator 是主色边、crown、aura（§3.6）。未分配节点显示 “Choose an agent / Unassigned node / Select to assign an agent”，可被选中后在右栏分配。
- **选择与 inspector**：点击节点（或键盘 Enter / Space）将其设为 selected；右侧显示 Member Node 表单（Agent Select、Responsibility Textarea、Remove node 危险操作、Open form 链接）。未选中时 inspector 是空态指导（“Select a node to edit the team.” + 四种节点/聚焦说明）。`Add member` 直接新增一个未分配成员，自动切到该节点；4 成员 hive 加一个后变 6 节点（NODE 05）、全部等大并自动 fit，新节点 selected。移除仍在原 Form 的移除逻辑内。
- **Hover / focus spotlight + Agent dossier**：桌面 `pointer: fine` 的 hover 或任意设备的 keyboard `:focus-visible` 高亮当前 node，并向其他 node 施加轻量景深虚化；节点 `aria-label` 含姓名、角色、职责，`aria-pressed` 表示选中。CSS 以节点自身 `:hover` / `:focus-visible` 和 `.hive-canvas:has(...)` 联动，同时由 React state + `document.body` portal 渲染 `.hive-dossier`（`role="tooltip"`）的完整 Agent dossier：右侧优先，空间不足换左侧；纵向 clamp 到视口。`pointer-events: none`、不进入布局，不抢焦点。mouseleave / blur 后恢复 spotlight 并卸载 dossier；Escape、scroll、resize 或选择节点也会关闭。在 window 捕获阶段监听滚动，因此内部滚动也会关闭。触屏没有 hover 虚化 / dossier（`hover: none`），`tap` 可能让 `:hover` 伪类短暂匹配，但 fine-pointer media 隔离了虚化，不会出现卡住的高亮遮罩；点击仍走 inspector / Form editor 获取完整字段。
- **空态 / 键盘 / 移动端**：无 members 时 `.hive-canvas-empty` 给出 “No member nodes yet” 与 Add member，不渲染空 ReactFlow。`pointer: coarse` 下三个 Controls 按钮为 44×44，并移到画布顶部居中横排，避免挡住左下节点；390×844 实测按钮 44×44、无横向溢出（scrollW=390）。画布 `role`/aria label 关联节点数。
- 默认节点只过渡背景 / border / transform；v5.1 的 spotlight（active 1.035 / 其他 .985，blur 1.4px，opacity .4）和 aura 呼吸是 §3.6 的局部例外，dossier 用 150ms rise 入场。reduced-motion 下 transition 关闭、`fitView` duration 0、aura 与 dossier 动画静止，spotlight 的静态终态保留。

### 6.3 Tools implementation editor（v5.4）

- **触发与结构**：Library 的 Tools tab → New tool / 编辑 tool → `ToolEditorModal`。现在先用四张 radio card 选择实现方式：**Builtin handler / HTTP request / Python / MCP**；选中的卡片有边框、图标、勾与 `aria-checked`，下方只渲染这一方式的配置区。通用 `config` JSON textarea 不再作为主要配置入口；`input_schema` 继续是高级 JSON 字段，`output_schema` 保留 pass-through。
- **Builtin 必须可搜索**：`HandlerPicker` 从 `GET /api/v1/tools/handlers` 取系统注册的 handler 课程表（当前 12 个：`workspace.list` / `workspace.read` / `workspace.write` / `research.lookup` / `data.analyze` / `text.summarize` / `text.outline` / `datetime.now` / `json.transform` / `artifact.write` / `http.fetch` / `web.fetch`）。选择器按 name / id / group / description / arguments 过滤，展示 id、描述、分组与参数名；ArrowUp/Down/Enter/Escape、点击外部关闭。没有「手动输入 handler id」的正常路径；加载 / 错误 / 无匹配要显示状态。
- **HTTP request**：显式字段 URL / Method / Headers / Query params / Body；Headers、Query 和 Body 作为 JSON 对象解析并带就地错误提示。保存的 `config` 只有本实现会读取的 keys（`url/method/headers/params/body`），handler 由实现自动落为 `http.fetch` 或 `web.fetch`。
- **Python**：等宽源码 textarea + 带边框的 callout（“guarded inline sandbox / run(args) → JSON / allow-listed imports / no network or workspace access / 30s cap”）；保存为 `config.code`，交给后端同一条受限子进程检查与运行路径（不是浏览器执行）。缺少源码时就地报错，不发请求。
- **MCP**：Server select 来自 `/api/v1/mcp/servers`（按名称/描述显示），Remote tool 可手输或点 `Discover`（`POST /mcp/servers/{id}/discover`）；无 server 时 select 是唯一选项、Discover 禁用，并有 “No MCP servers are registered…” 说明。保存 `config.server_id / tool_name / server_name`；注册与信任边界仍在后端。
- **尺寸稳定性**：modal 采用固定高度（与 Skill Studio 相同的 `780px` 上限），不是跟着内容长短伸缩；body 内部滚动，header 与 footer sticky。实测 builtin / HTTP / Python / MCP 四个方式下 modal 均 780px；1440 light 与 390 移动端也不变。实现方式卡片桌面 4 列、`<=760px` 2 列、`<=560px` 1 列，无水平溢出。

## 7. Motion & accessibility

- 时长 `--dur: 160ms`，缓动 `--ease`；默认只过渡 color / background-color / border-color / opacity。Quick Launch 的 `transform`（120ms）与 `::after` opacity 是 §3.5 的例外；Hive 六边形只做 `--dur` 160ms 背景/文字过渡；v5.1 Hive canvas 的 node spotlight（`.hive-node-frame` opacity / transform / filter 220ms，节点 transform 160ms）、dossier 的 150ms rise 与 coordinator aura 5.4s 呼吸是 §3.6 的局部例外。其它页面不得复制这些效果。
- 所有 `:focus-visible` 有 **2px solid var(--primary-hover)** + 2px offset 的可见焦点环；全局覆盖层恢复了被 legacy 清掉的焦点样式，不要移除。
- `pointer: coarse` 下可点目标至少 44px（`field-console.css` 的 coarse media 规则）；`.hive-comb` 在该媒体下把 `--hex-w: 44px; --hex-h: 50px`（390 下 3 成员 comb 实测 90 宽）。`.hive-canvas` 的 Zoom In / Zoom Out / Fit View 在 coarse 下也是 44×44，并改为顶部居中横排，避免压住左下节点（原来竖排在左下会挡节点）。
- `html[data-reduce-motion='true']` 与 `prefers-reduced-motion: reduce` 都把动画压到近 0；JS 切换动画也应尊重此标记。`Dashboard.tiltCard()` 同时读取两者，命中时直接 return；CSS 也同时关闭 Quick Launch transform / 3D bottom plane、六边形 transition，以及 v5.1 的 `.hive-node-frame` / node transition / aura 呼吸 / dossier rise。HiveCanvas 的 `fitView` 在 reduced-motion 时用 `duration: 0`。实测 `.hive-node-frame` 与 `.hive-agent-node` 的 computed `transitionDuration` 为 `1e-06s`；其余节点的静态虚化仍生效，aura 与 dossier 的 `animationName: none`。
- 文本对比度：`--text` / `--text-soft` / `--muted` 均通过 AA；`--faint` 只给装饰性内容。不要把 `--faint` 用在按钮、输入提示或错误信息。
- 状态不要只靠红绿；必须使用文字或图标。
- 行高：正文 1.5（Mission Control 13px lede 1.6）；hero 标题 1.06；按钮单行。
- 页面语言为中文时同样适用 Fira Sans 的西文排版；中文自动回退 system UI，不要引入另一套中文字体包。

## 8. 实现地图（本仓库）

| 文件 | 作用 |
| --- | --- |
| `frontend/src/styles/tokens.css` | 所有颜色/字体/圆角/时长 token；dark 默认，light 在 `html[data-theme='light']` |
| `frontend/src/styles/base.css` | reset、基础排版、背景网格、焦点、滚动条（历史上含紫色渐变，现被覆盖层压平） |
| `frontend/src/styles/shell.css` | 顶栏、侧栏、移动端抽屉结构 |
| `frontend/src/styles/components.css` + 其余 `pages-*.css` | 页面级布局与组件（旧配色/阴影仍可能留在源文件） |
| `frontend/src/styles/field-console.css` | **最后导入**的视觉覆盖层：全局去渐变/去阴影/去 blur、焦点恢复、blueprint 组件配方、移动端 margin 修复、coarse/reduced-motion；Mission Control、In flight、Hive honeycomb、Hive canvas / spotlight / dossier / aura 的覆盖段也在此 |
| `frontend/src/pages/Dashboard.tsx` | Mission Control hero / KPI / Quick Launch / **In flight** 结构；In flight 调 `/runs?limit=50&status=…` 与四态；Quick Launch 的 pointer tilt 与 reduced-motion 守卫；六档 type tokens 的消费者 |
| `frontend/src/components/HiveComb.tsx` | Hive 成员蜂巢：尖顶六边形、2+1 … 4+3 排布、hover/focus/click readout、空态 |
| `frontend/src/components/HiveCanvas.tsx` | v5.1 HiveEditor honeycomb canvas：`buildFlow` / `ringSlots` 中心 coordinator 与任意 member 数（1–6 对称环，7+ 同点阵多圈）环绕、`HiveAgentNode`、`HiveInspector`、`AgentDossier` / `dossierStyle` / dossier state、ReactFlow `fitView`、CSS hover / focus spotlight、add member / empty state |
| `frontend/src/components/SkillStudio.tsx` | v5.2 Skill Studio：Library 的新建 / 编辑 modal，Basics / Instructions / Files / Execution / Try it 五 tab；draft 校验、示例参数与试运行；skill bundle 文件编辑、execution 模式选择、handler 选择；v5.3 接入类型化预览 / Edit 切换与二进制上传 |
| `frontend/src/components/SkillFilePreview.tsx` | v5.3 Skill 文件预览：Code（Prism + 行号）、JSON 校验格式化、CSV/TSV 数据表、XLSX 工作表、Markdown（GFM）、图片、二进制 hex 与空 / 错误说明；纯浏览器渲染 draft，不上传、不执行 |
| `frontend/src/pages/Library.tsx` | Skills / Tools 列表、搜索 / 过滤与卡片；SkillStudio / ToolEditorModal 容器；v5.4 的 `HandlerPicker`、实现方式 radio cards、HTTP/Python/MCP 条件字段与 tool payload；skill 卡片的稳定标题 / 描述 / tags 预留区 |
| `frontend/src/styles/pages-editors.css` | Skill Studio 样式（自第 1477 行起）与 Library 卡片；v5.4 的 780px Tools editor、implementation cards、handler picker（popover 搜索 / 键盘 / 40vh 列表）、contextual config / callout，以及 `.skill-card` 对齐与固定高度；沿用现有 token，不新增全局 elevation |
| `frontend/src/pages/Hives.tsx` / `frontend/src/pages/HiveEditor.tsx` | Hives 卡片成员区与编辑器 Form snapshot 使用 `HiveComb`；HiveEditor 顶层 Canvas / Form editor 双视图、selected 与 `HiveCanvas` 接线、保存 / 校验 / 测试沿用原逻辑 |
| `frontend/src/lib/format.ts` | `ACTIVE_RUN_STATUSES`（created, validating, queued, running, waiting_input, waiting_approval, paused, retrying）；Dashboard In flight 的状态清单 |
| `docs/mockups/dashboard-proposed.html` | 用户批准的静态参照（与实现共享 6 档字号 / 3 档留白）；可用 Chrome 截图，不参与生产打包 |
| `frontend/src/state/AppState.tsx` | theme 状态 + localStorage；支持 `?theme=light|dark` 直接预览（不依赖本地保存） |
| `frontend/index.html` | 首次绘制前的 theme 预设，避免闪屏；`theme-color` 与 fallback 颜色 |

### 8.1 改配色的正确做法

不要改散落的 hex；只改 token：

1. 同时改 `--primary`、`--primary-strong`、`--primary-hover`、`--primary-ink`、`--primary-soft` / `--primary-softer`、`--primary-rgb`。
2. 检查新主色在 `--panel` 和 `--bg` 上的对比度；深色模式需 `>=4.5:1`（大字/图标可 3:1）。
3. 需要第二强调时再改 `--accent*`；它永远不应比主操作更抢眼。
4. 状态色只换明度，不改成装饰色；soft 版保持约 8–14% 透明度。
5. 在 390px 真视口、亮/暗主题都重跑截图与 overflow 检查。
6. 如果要换气质（而不只是换色），先换 `--bg` / `--panel` 层级和 1px 线的冷暖，再谈强调色；不要从渐变或阴影开始。

### 8.2 新增页面检查单

- [ ] 页面头部用 `.page-head` + `.eyebrow` + `.page-title` + `.page-desc`，主操作只留一个。
- [ ] 颜色只用 `var(--…)` 或 `rgba(var(--*-rgb),…)`；没有 hex、没有紫色/霓虹。
- [ ] 无 `box-shadow`、无 `text-shadow`、无 `linear-gradient`（除 token 的非视觉占位如 `--hero-grad: none`）；允许的只有 `.dashboard-page .quick-launch` 的 3D hover/focus 双层阴影（§3.5）与 HiveEditor 画布节点的 hover / focus spotlight / hover dossier / coordinator aura 的局部光学（§3.6）；不得在其它位置新增。
- [ ] 新内容字号只消费 `--type-*`（display/metric/title/body/meta/eyebrow 六档）；不散写 9.5px、10px；功能文字不低过 11px。HiveEditor 画布节点是唯一局部 typography 比例（kicker 11 / name 15 / role 11 / duty 11.5；coordinator 与 peer 相同，不再放大，见 §6.2），因为它被 ReactFlow 的 zoom transform 整体缩放；不属于普通页面字号 token 的替代。
- [ ] 页面区块只用 `--space-tight/base/loose`（8/12/24）；组件内部才用 4px 网格。
- [ ] 加载 / 空 / 错误 / 禁用四态齐全。
- [ ] 小屏下不产生横向滚动；宽表格进入可滚动容器。
- [ ] 数字 tabular-nums；动作按钮有 `aria-label` / 可见文本。
- [ ] 键盘可以走完主要流程，focus ring 可见；需要 hover 的信息在 focus 也可获得。
- [ ] 使用 `?theme=dark` 与 `?theme=light` 各看一眼，再确认 `prefers-reduced-motion`。
- [ ] 关闭 `prefers-reduced-motion` 或 `data-reduce-motion=true` 时再检查 3D、transition、spotlight / dossier / aura 动画与 `fitView` 动画真的停止。

### 8.3 把这套系统复用到别的项目

1. 先复制 `tokens.css` 的字体、圆角、时长与 **三种背景层级**（bg / panel / nested panel）；不要先复制大量页面 CSS。
2. 把颜色映射为 **8 个语义类别**：bg、panel、text、muted、border、primary、accent、status。每个类别提供 dark + light 两套。
3. 用组件最小集打样：PageHeader、Panel、Button（primary/secondary/ghost）、Input、Badge、EmptyState、KPI。先让它们稳定，再铺页面。
4. 用 1 个真实列表页 + 1 个详情页 + 1 个移动端视口检验，而不是只看 login/landing。
5. 迁移旧项目时，保留旧布局骨架，先替换 token，再追加“最后的 flat 覆盖层”（如本仓库的 `field-console.css`）；不要一次重写所有业务组件。等页面稳定后再按组件逐步清理历史渐变/阴影。
6. 将 token 表、组件配方、页面骨架和检查单一起带走（本文件就是模板）；不要只带走颜色列表，否则下一人会把系统重新加上阴影和渐变。

## 9. 反模式（Do / Don't）

| Don't | Do |
| --- | --- |
| 大面积紫/粉渐变、彩色卡片、霓虹绿黄 | 钴蓝信号，整体蓝灰中性 |
| 亮黄/亮绿 2px 顶部 border 或“荧光条” | 1px 边框 + 一个蓝色图标/标签表达强调 |
| 暖米色 light 主题 | 纯白 `--bg` + 灰蓝面板层级 |
| 普通卡片投影、hover 上浮、发光脉冲 | 仅颜色/边框过渡；只有 Quick Launch 可获得批准的 3D hover（§3.5），以及 §3.6 限定的 HiveEditor focus spotlight / hover dossier / coordinator aura，并尊重 reduced-motion |
| 用 9.5px/10px 小字和 5 种 gap 硬塞信息 | 用六档 `--type-*`（最低 11px）和三档 `--space-*`；真正的密度来自删减与分组 |
| 一块 `radial-gradient` 铺在 hero 上 | 细线面板 + 少量 blueprint 网格作背景；只有 §3.6 的 spotlight 玻璃 / dossier / aura 局部例外可用 radial |
| 所有文字都 `--muted` | text / text-soft / muted 三级，必要的用 text |
| 红绿点表达状态而不写文字 | 语义色 + 图标 + 中文/英文短标签 |
| 在页面里写 `#7c3aed` 之类的字面量 | `var(--primary)` / `rgba(var(--primary-rgb), .14)` |
| 直接改旧 CSS 里的几百处 gradient | 改 token + 最后导入的 flat 覆盖层；新代码不写 gradient（§3.6 的 spotlight 玻璃 / dossier / aura 局部例外除外） |

## 10. 验收记录

### 10.1 v3 · Mission Control + Hive Honeycomb（2026-12-24）

- `npm run build`（TypeScript + Vite）通过；最后加入 coarse-pointer 六边形尺寸后重建通过（1647 modules）。完整 QA：`.venv/bin/python .tmp/final_qa.py` → `.tmp/final_qa.json`。
- **1440×1000，dark + light**：`document.documentElement.scrollWidth === 1440`；0 console / page error；hero title 40px **2 行**；Dashboard 内 `< 11px` 的文本节点为 0；hero 1144×290、Quick Launch 400×248、KPI 277×98、第一条 run y=577；hover 3D 实测 tiltX 2.50deg / tiltY 3.60deg、底部假层 opacity 0.6；整页 h1520。三张 Hives 卡 372×320.9，成员数 3 / 3 / 4，行布局 2+1 / 2+1 / 2+2；hover 与键盘 focus 都会更新 reading，编辑器 snapshot 显示 3 格蜂巢；无 error。
- **响应式**：390×844 真视口（`is_mobile=true, has_touch=true`）scrollWidth=390，0 error；Dashboard hero 358×548、title 28px 2 行、KPI 173、QL 324、first run y950、整页 h3264；Hives 390 下卡 358 宽，coarse 蜂巢变量改为 44×50 后 combW=90、整页 h1510。768 与 1024 同样 `scrollWidth === innerWidth`、0 error。
- **Reduced motion**：`prefers-reduced-motion: reduce` 与运行时设 `html[data-reduce-motion=true]` 两种路径，hover 后 `--tilt-x` 为空、transform=`none`、`::after` display=`none`；`.hive-hex-inner` transition 同被关闭。
- **对比度**（WCAG 计算）：深色 / 浅色下六边形 `--primary-strong` on `--panel-3` = 8.76 / 7.55:1；active `--primary-ink` on `--primary` = 7.98 / 6.70:1；reading muted on panel-2 = 5.33 / 4.83:1。通过 AA。
- 截图（v3 最终实现，未被 v4 / v5 覆盖）：
  - [`docs/screenshots/mission-control-hives-honeycomb-dark.png`](screenshots/mission-control-hives-honeycomb-dark.png)
  - [`docs/screenshots/mission-control-hives-honeycomb-light.png`](screenshots/mission-control-hives-honeycomb-light.png)
  - [`docs/screenshots/mission-control-hives-390-dark.png`](screenshots/mission-control-hives-390-dark.png)
  - [`docs/screenshots/mission-control-hive-snapshot-dark.png`](screenshots/mission-control-hive-snapshot-dark.png)
  - [`docs/screenshots/mission-control-hive-snapshot-light.png`](screenshots/mission-control-hive-snapshot-light.png)

- 注：v3 的 Dashboard 五张截图（dark / light / hover dark / hover light / 390）已被 v4 / v5 同名覆盖，当前 Dashboard 版本见 §10.3 的 v5 记录（v5.1 未改 Dashboard）；上面 v3 的 1520 / 3264 等数字只作为当时记录。

### 10.2 v4 · In flight + HiveEditor honeycomb canvas（2026-12-24，历史）

- Dashboard 增加 `In flight` 区：位于 Recent runs 之上，查询 `ACTIVE_RUN_STATUSES` 的 run，有 loading / error / empty / active 四态；空态带 `Launch a mission`。它的 1440 / 390 验收数字与当前一致，见 §10.3 的 Dashboard 记录。
- HiveEditor 新增 Canvas / Form editor 双视图，默认 Canvas；coordinator 在中心、没有连线和 Handle，Add member 会新增六边形节点；当时由 dossier 承担 hover 详情。
- **v4 的 coordinator 放大已被 v5 取消；v4 的 hover dossier 在 v5 被 spotlight 取代，v5.1 又重新恢复并修正为独立 portal 浮层**。v4 的旧验收数字仅作历史；其余同名截图由 §10.3 的 v5 与 §10.4 的 v5.1 版本覆盖。

### 10.3 v5 · 等大蜂巢节点 + hover/focus spotlight（2026-12-24）

> v5 历史记录：其 `.24 / blur 2.6px / scale .97` 虚化、无 dossier 的 spotlight 以及旧的多圈椭圆轨道描述已被 §10.4 的 v5.1 替代；Dashboard / 等大节点 / 7 节点以内几何仍然有效。

- `npm run build`（TypeScript + Vite）通过（1649 modules）；完整 QA：`.venv/bin/python .tmp/v5_qa.py` → `.tmp/v5_qa.json`，退出 0。覆盖 1440×1000 dark+light、390×844 真视口、768 / 1024 中间宽度、hover / focus / leave、Add member、Form 往返、reduced-motion。
- **Dashboard 回归（未改）**：1440 dark+light 0 error、scrollWidth=1440、页高 1616，In flight 在页内；390 移动视口 scrollW=390、页高 3522；768 / 1024 无横向溢出。截图沿用 §10.3 列表里的五张 Dashboard。
- **等大蜂巢（1440 dark+light）**：3 成员（`hive_eafbeb2c81`）4 node 全部 205.1×177，scale 1.0056；4 成员（`hive_6358cb67aa`）5 node 全部 256.4×221.2，scale 1.2570；均 allInside、0 edges / 0 handles / 无 minimap。coordinator 不再放大，只保留中心 aura、crown 与 `COORDINATOR` 标识；每个 cell 同尺寸。Add member → 6 node（新 `NODE 05` 未分配并自动 selected），全部等大且在框内；回 Form editor → Canvas 仍 6 node。
- **节点内容 / 字号**：`.hive-node-frame` 204×176，按钮 padding 32px 35px 18px；kicker 11 / name 15 / role 11 / duty 11.5（line-height 1.38，clamp 3 行）；28px avatar 与名字同一行居中，不再贴边。标签依次为 `NODE 0x`（coordinator 显示 `COORDINATOR`）、crown/shield who 标识、avatar + name、role、duty。不一致的 hack 与旧 `.hive-agent-node` 内容规则已移除。
- **Hover / focus spotlight**：桌面 fine pointer hover 任一 node → 自身网格层 `opacity:1`、玻璃 `backdrop-filter: blur(18px) saturate(1.35)`、`translateY(-2px) scale(1.035)`；其它 node 网格层 `opacity:.24; filter:blur(2.6px) saturate(.55)`、scale .97；220ms 收束。五个 node 都逐一 hover，每次都得到 active 1 + dim 其余，leave 后恢复（dimmed 0）。键盘 `:focus-visible` 走同一路径，实测 1 active + 3 dim。无 dossier、无 JS hover 状态；点击仍走右侧 inspector。`@media (prefers-reduced-motion: reduce)` 下 spotlight 仍可静态出现，但 frame 过渡 `1e-06s`、aura `animationName:none`、`fitView` duration 0。
- **触屏 / 响应式**：390 `is_mobile=true, has_touch=true, pointer:coarse`，5 node 117.8×101.6，scale .5775，全部入镜，scrollW=390，scrollH=1505；三个 zoom 控件 44×44 顶部居中横排；tap 不会粘住 spotlight（hovered 状态下 dimmed 0）。768 scale 1.217 / scrollH 1358；1024 scale 1.257 / scrollH 1269；均 0 error。节点内容文字被 ReactFlow zoom 缩小，源字号见上，可放大读。
- **截图（当前实现，1440×1000；移动截图 390×844）**：
  - [`docs/screenshots/mission-control-dashboard-dark.png`](screenshots/mission-control-dashboard-dark.png)
  - [`docs/screenshots/mission-control-dashboard-light.png`](screenshots/mission-control-dashboard-light.png)
  - [`docs/screenshots/mission-control-dashboard-hover-dark.png`](screenshots/mission-control-dashboard-hover-dark.png)
  - [`docs/screenshots/mission-control-dashboard-hover-light.png`](screenshots/mission-control-dashboard-hover-light.png)
  - [`docs/screenshots/mission-control-dashboard-390-dark.png`](screenshots/mission-control-dashboard-390-dark.png)
  - [`docs/screenshots/mission-control-hive-canvas-dark.png`](screenshots/mission-control-hive-canvas-dark.png)
  - [`docs/screenshots/mission-control-hive-canvas-light.png`](screenshots/mission-control-hive-canvas-light.png)
  - [`docs/screenshots/mission-control-hive-hover-dark.png`](screenshots/mission-control-hive-hover-dark.png)
  - [`docs/screenshots/mission-control-hive-hover-light.png`](screenshots/mission-control-hive-hover-light.png)
  - [`docs/screenshots/mission-control-hive-canvas-4-dark.png`](screenshots/mission-control-hive-canvas-4-dark.png)
  - [`docs/screenshots/mission-control-hive-canvas-4-light.png`](screenshots/mission-control-hive-canvas-4-light.png)
  - [`docs/screenshots/mission-control-hive-canvas-add-dark.png`](screenshots/mission-control-hive-canvas-add-dark.png)
  - [`docs/screenshots/mission-control-hive-canvas-add-light.png`](screenshots/mission-control-hive-canvas-add-light.png)
  - [`docs/screenshots/mission-control-hive-canvas-390-dark.png`](screenshots/mission-control-hive-canvas-390-dark.png)

### 10.4 v5.1 · Agent dossier 恢复 + 轻量虚化 + 多圈蜂巢（2026-12-24）

- `npm run build`（TypeScript + Vite）在 v5.1 样式与 `ringSlots` 修复后通过（1649 modules；`HiveEditor--xT62xIc.js` 44.60 kB / gzip 13.23）。QA：`.venv/bin/python .tmp/v5_1_final_check.py` → `.tmp/v5_1_final_check.json`；多圈：`.venv/bin/python .tmp/verify_ring.py` → `.tmp/ring_after.json`。两组均 0 console / page error。
- **Agent dossier 恢复 / 矩形光圈修复（1440×1000 dark+light）**：依次 hover 4 个 node，均得到 `active 1`、除 active 外 3 个 frame `opacity:.4 / blur(1.4px) saturate(.72) / scale(.985)`；每个 node 都 `dossierCount=1`、`dossierInView=true`、离开后 `afterLeaveDossier=0`。键盘 focus Jordan Lee 得到 dossier 1，blur 后 0。`btnBackdrop=none`；玻璃滤镜在 `.hive-agent-node:hover::before` 上是 `blur(18px) saturate(1.35)`。dossier 在深 / 浅主题下都按同一深蓝玻璃显示，右侧优先 / 空间不足换左，portal 到 body。Escape、scroll（capture）、resize、选择节点关闭；`pointer: coarse` 不显示，均有实现。
- **7+ 节点蜂巢几何（1440×1000 dark）**：从 3 成员 hive（4 node）逐次 Add member 到 26 node。4–7 个 node 保持既定对称 slot；8–26 个 node 全部走同一尖顶六边形点阵（second ring 12 格、third ring 18 格…），**每一组的最小中心距 / 节点宽 = .885–.877（4–26 nodes）**，`badPairs` 全为 0。10 node：全部 127.7×110.4、最小中心距 112.2px（.878w）；19 node：102.2×88.2、最小 89.7px（.878w）；25 node：72.9×63.9、最小 63.9px（.877w）。修复前同一检查 10 node 最小中心距约 0.74×宽，有重叠。没有连线、Handle 或第二套轨道。
- **Screenshots（v5.1 新增 / 变更）**：新增多圈截图
  - [`docs/screenshots/mission-control-hive-canvas-10-dark.png`](screenshots/mission-control-hive-canvas-10-dark.png)
  - [`docs/screenshots/mission-control-hive-canvas-19-dark.png`](screenshots/mission-control-hive-canvas-19-dark.png)
  其余截图见 §10.3 列表；hover dark / light 已由 v5.1 同名覆盖（同一路径，不重复列表）。

### 10.5 v2 基线（历史记录）

- 早先的 Blueprint Console 配色阶段：`npm run build` 通过；Playwright 真 390×844 覆盖 9 个路由 × dark/light，均无水平溢出、0 console / page error；1440px desktop 同样 0 overflow。对应的旧截图已清理，不再纳入当前截图集。v3 只重验了 Dashboard / Hives / HiveEditor snapshot，不把旧的全站结果冒充为 v3 重跑。

### 10.6 v5.2 · Skill Studio（2026-12-24）

- `npm run build`（TypeScript + Vite）通过（1650 modules）；后端 `92 passed, 3 skipped`。一轮 Playwright 在 1440×1000 dark 下覆盖：新建 skill → Basics → Files 加入 `scripts/run.py` → Execution 选 Inline Python → Try it 填 JSON 参数 → 试运行成功 → 保存 → 重开 → 修改 → 保存 → 删除，0 console / page error。
- **内置示例**：seed 新增 5 个 `category: examples` skill（1 个 Prompt-only 周报检查单、1 个 Inline Python 文本统计、3 个 Handler 示例）；名称以 `Example ·` 开头，Description 都含明确的 `Includes:` 内容清单，详见 [SKILLS.md](SKILLS.md#built-in-skills-20-examples)。截图为 [Examples Library](screenshots/skill-examples-library-1440-dark.png)。
- **Skill Studio** 是 Library 页的 modal，`max-width: min(1120px, 100vw − 32px)`，标题 “Skill Studio” / “CAPABILITY STUDIO · NEW|EDIT”。顶部五 tab：**Basics / Instructions / Files / Execution / Try it**。默认新建只需 Basics + Instructions；文件、执行、试运行不干扰简单 skill。顶部 lead 文案说明 “一个 skill = discovery + playbook + optional files + optional runtime”。底部 sticky footer 显示状态（如 “Prompt only · 0 files · prompt only”），Cancel / Create skill / Save change。
- **Basics** 分 “DISCOVERY SURFACE / What the agent sees first” 与 “METADATA / License / Compatibility / optional metadata rows”；字段：Name*、Slug、Category、Version、Description*（1024 字计数）、Tags、Allowed tools、License、Compatibility、Enabled；描述带 `what and when to use it` 的建议。字段均为既有 `Field`/`Input`/`Textarea` 配方，必填用原生的 `*`。
- **Files** 是文件 rail + 编辑器：按 `scripts/`、`references/`、`assets/` 前缀显示 Script / Reference / Asset 徽标；可添加 / 删除路径、选文件、在等宽编辑区编辑；创建默认示例并提供 monospace 12px；文件内容属于 draft，不保存不会落盘。
- **Execution** 三选一：**Prompt only**（默认，instructions）、**Inline Python**（scripts entrypoint + JSON Schema + timeout 1–30s）、**Backend handler**（从 `/skills/handlers` 读注册表选择；显示 handler 描述与 example）。handler 模式只允许选后端已注册 id，不允许在前端写 handler 源码；inline 代码位于 Files 中、由服务端做导入 / 内建 / 路径 / 体积校验。
- **Try it**：先 Validate draft，再填示例 JSON Arguments（schema 来自当前 execution），Run draft → 显示成功 / 失败 Callout、mode、duration、result JSON 或 logs；校验问题与运行错误不只在 toast 中出现。保存前即可测试未保存的草稿。
- **视觉与无障碍**：复用现有 design tokens，不新增全局阴影 / 渐变；编辑器使用现有 code token；tab 用 `role=tablist`、roving tabindex、键盘方向键；输入与按钮有可见 focus；modal 仍使用现有 Modal 的 focus trap；深色和浅色主题均以 Blueprint Console 色调显示。截图均为 1440×1000 dark：
  - [`docs/screenshots/skill-studio-basics-1440-dark.png`](screenshots/skill-studio-basics-1440-dark.png)
  - [`docs/screenshots/skill-studio-files-1440-dark.png`](screenshots/skill-studio-files-1440-dark.png)
  - [`docs/screenshots/skill-studio-execution-1440-dark.png`](screenshots/skill-studio-execution-1440-dark.png)
  - [`docs/screenshots/skill-studio-test-1440-dark.png`](screenshots/skill-studio-test-1440-dark.png)

### 10.7 v5.3 · Skill 文件预览（2026-12-24）

- `npm run build`（TypeScript + Vite）通过（1962 modules）；后端 `93 passed, 3 skipped`。Playwright 在 1440×1000 dark / light 与 390×844 下验证了 JSON、CSV、XLSX（双 sheet）、Markdown、Python、PNG、二进制 hex、无效 JSON fallback、上传以及 Preview ↔ Edit 切换，0 console / page error。另用 API 创建含 base64 XLSX 的临时 skill，重启服务器后重新打开，Files 仍显示工作表预览；随后删除临时 skill。
- **Files 默认 Preview，Edit 显式切换**：预览表面位于文件 rail 右侧，使用独立滚动和等宽代码行号；文件头显示 路径 + 类型元信息 + “First row is header” 等局部控制。UI 不执行、不网络上传，只解析本地 draft 内容。
- **类型覆盖**：Code = Prism syntax highlighting（Python / JS / TS / JSON / YAML / shell / HTML / CSS / SQL / C/C++ / Go / Rust 等）；JSON 校验 + pretty-print，坏 JSON 显示 parser 信息并回退 raw text；CSV / TSV = 数据表 + 列数 / 行数；XLSX = `read-excel-file` 浏览器解析 + sheet tabs；Markdown = `react-markdown` + `remark-gfm`，带 fenced code highlight；图片 inline data URL；未知二进制 hex view。
- **二进制走 `SkillFile.encoding`**：`utf-8` 默认，二进制用 `base64`（XLSX / PNG 等）；浏览器 upload 自动探测 NUL / 非法 UTF-8 并设置 encoding，后端验证 base64 且保留 256 KiB 上限。这样保存 → reload → 重新预览不丢类型。
- **截图**（1440 dark 为默认）：[XLSX](screenshots/skill-file-preview-xlsx-1440-dark.png)、[Markdown](screenshots/skill-file-preview-markdown-1440-dark.png)、[Python](screenshots/skill-file-preview-python-1440-dark.png)、[CSV](screenshots/skill-file-preview-csv-1440-dark.png)、[JSON](screenshots/skill-file-preview-json-1440-dark.png)；另含 [light Markdown](screenshots/skill-file-preview-markdown-1440-light.png)、[390 JSON](screenshots/skill-file-preview-json-390-dark.png)、[invalid JSON](screenshots/skill-file-preview-invalid-json-1440-light.png)。
- **约定**：预览属于 Skill Studio 内的任务型阅读视图，不是新页面；仍受 Blueprint Console token 和 §7 reduced-motion 约束。类型专属颜色（例如 Markdown code highlight）只存在于预览内容区，不推广为界面装饰。实现见 [SKILLS.md](SKILLS.md#file-previews)。

### 10.8 v5.4 · Tools 实现方式编辑器 / Library 稳定布局（2026-12-24）

- **构建与测试**：`npm run build`（TypeScript + Vite）通过；后端 `96 passed, 3 skipped`（新增 `test_builtin_handler_catalog_lists_trusted_runtime_handlers`、`test_python_tool_runs_in_the_guarded_sandbox_and_can_be_tested`、`test_tool_implementation_validation_reports_contextual_errors`）。
- **实现方式 UI**：Builtin 的 `HandlerPicker` 从真实 `/tools/handlers` 读到 12 个 handler；搜 “summarize” 得 `data.analyze` + `text.summarize`，选中并保存后 tool 的 `implementation_type=builtin`、`handler=text.summarize`。HTTP 显示 5 个字段；Python 显示源码 + callout；MCP 无 server 时 Discover disabled + info callout。0 console / page error；`/api/v1/tools/handlers` 老进程 404 已确认为未重启而非路由，重启后 200。
- **稳定高度**：在 1440×1000 dark 和 light 测 builtin / HTTP / Python / MCP：modal 高度均 780px；Skill Studio 的 basics / instructions / files / execution / test 也均 780px。390×844 下 modal 358px 宽、780px 高，实现卡片收 1 列；无横向溢出（scrollW=390）。Files（skill）内部滚动实测 client=507px。
- **Skills 卡片对齐**：17 张卡在 1440 下高度均 336.1px；`.agent-card-desc` top 均 87.5、`.agent-card-tags` top 均 134.1、`.cap-excerpt` top 均 195.1、footer top 均 278.1。修复点是为 1/2 行 title 预留两行（h3 行高 1.35 ×2）与给描述固定 `1.55em × 2` 高度；tags 仍有 `min-height:50px`，instructions 缺席时渲染 `No playbook yet — open this skill to add instructions.`，不再 shimmer；不对按钮加 second row 或新 icon。
- **QA 产物**：`.tmp/tools_ui_qa.py` → `report.json`；`.tmp/tools_ui_qa_theme.py` → `theme_mobile_report.json`（light、390）。另经 UI 新建一个 builtin 临时 tool（`tol_2412e1b136`）→ toast + 卡片出现 → API DELETE → 恢复 6 tools；0 page error。
- **Screenshots（v5.4）**：
  - [`docs/screenshots/tools-editor-builtin-1440-dark.png`](screenshots/tools-editor-builtin-1440-dark.png)
  - [`docs/screenshots/tools-editor-handler-picker-1440-dark.png`](screenshots/tools-editor-handler-picker-1440-dark.png)
  - [`docs/screenshots/tools-editor-http-1440-dark.png`](screenshots/tools-editor-http-1440-dark.png)
  - [`docs/screenshots/tools-editor-python-1440-dark.png`](screenshots/tools-editor-python-1440-dark.png)
  - [`docs/screenshots/tools-editor-mcp-1440-dark.png`](screenshots/tools-editor-mcp-1440-dark.png)
  - [`docs/screenshots/tools-editor-handler-picker-390-dark.png`](screenshots/tools-editor-handler-picker-390-dark.png)
  - [`docs/screenshots/library-skills-aligned-1440-dark.png`](screenshots/library-skills-aligned-1440-dark.png)

## 11. v3 批准改动清单（对应用户四项）

1. **Hero 标题必须两行**：`Brief the work.` / `Watch it move.` 之间固定 `<br aria-hidden />`；40px（<=760 为 28px），1440 与 390 实测均为 2 行。hero 只保留 `View all runs`，移除原来的启动按钮与统计 meta。
2. **所有改版细节已进入本文件**：六档 `--type-*`、三档 `--space-*`、KPI 网格（1440 / 1024 四列，760 / 390 两列）、hero 两列 grid、§3.5 的 3D 参数和 reduced-motion 守卫、§6 的 Quick Launch / KPI / Hero / Hive honeycomb 配方、§10 的实测数据与截图、§8 的实现地图。
3. **Quick Launch 的 3D 悬浮**：`perspective(1100px) + rotateX/rotateY + translateY(-4px)`，指针位置驱动 ±5° / ±6°，`::after` 的 `translateZ(-28px)` 假底层和两层阴影；`focus-within` 也可触达同一信息；触屏/reduced-motion 关闭。**不是通用卡片动效**。
4. **Hive 成员蜂巢**：新增 `HiveComb.tsx`，3/4 成员分别按 2+1 / 2+2 排；hover / focus / click 逐格高亮并读出 `agent · responsibility`；空态、>7 成员 `+N more` 兜底；Hives 卡片和 HiveEditor snapshot 都用它替代旧的圆头像成员列表。桌面 30×34，coarse 44×50，颜色只用蓝色单色系且对比度 AA。

附带清理（v3）：KPI 去掉装饰图标与无用箭头，把第三行 hint 换成真实的 data state；卡片顶部的黄/亮色 border 已移除；Quick Launch 3D 是 v3 确认的唯一 transform 例外（v5 的局部例外见 §3.6）；安全基线（44px touch、focus 可见、文本对比、reduced-motion）保持。

> 历史：本仓库最早由自动工具生成的 `design-system/nexus-virtual-team/MASTER.md` 使用紫色 + 粉色渐变并带完整阴影层级；它在 2026-12-24 被本设计系统整体取代。

## 12. v4 改动清单（历史）

> v4 的“coordinator 放大 + hover dossier”已被后续版本调整：v5 取消放大、所有 cell 等大并暂时移除 dossier，v5.1 又恢复了修正后的 hover dossier。In flight、无连线与 HiveEditor 双视图仍然有效。

1. **Dashboard 一直缺少 In flight**：现在它是 `.dash-main` 左列的第一个模块，始终在 Recent runs 之上；查询活跃 states 的 run（`ACTIVE_RUN_STATUSES`），有 loading / error / empty / active 四态，空态也保留 `Launch a mission` 入口。再也不会因为 0 条活跃 run 而“消失”。
2. **HiveEditor 画布改为真正的蜂巢**：已有 hive 默认打开 Canvas，顶部 Canvas / Form editor 双子视图。coordinator 固定在中心；3 / 4 / 5 / 6 个 member 都按对应的环形 slot 完整铺开，不再只有三个位置；没有 coordinator-to-member 连线，不存在 edges / Handle。Add member 会新增一个可编辑的六边形节点并自动选中；旧的 Form 仍完整可用。
3. **Hover / focus dossier（v4 历史；v5 曾移除，v5.1 恢复）**：桌面 hover 或键盘 focus 任一节点，显示深蓝玻璃的完整 Agent dossier；v5 曾改成轻量 spotlight，v5.1 又恢复 portal dossier 并修正玻璃轮廓、调轻其他节点虚化（§3.6 / §10.4）。
4. **设计文档与截图同步**：v4 的 §3.6、§5.1、§6.2、§7、§8、§10.2 与 §12 当时已落入本文件；v5 更新见 §10.3 与 §13，v5.1 更新见 §10.4 与 §14。

## 13. v5 改动清单（对应用户三点）

> 这是 v5 当时的记录：第 3 点的“移除 dossier”已被 v5.1 取代，见 §14；第 1 / 2 点与 Dashboard 等仍有效。

1. **coordinator 与成员等大**：移除 `HUB_W / HUB_H`，所有 node 统一 204×176；`ringSlots` 用统一 `NODE_W / NODE_H` 算同尺寸蜂巢。coordinator 只在中心用 aura、crown 与 `COORDINATOR` 身份标识，不再用更大的六边形抢版式。
2. **重排节点内容与边界**：kicker（`NODE 0x` / `COORDINATOR`）+ 角色徽标、28px avatar 与 15px name 同一行、11px role、11.5px duty（最多 3 行）。button padding 改为 32/35/18，文字居中在 hex 内；删除旧的 `.hive-agent-node` 尺寸 hack；头像和名字不再贴边。详情信息不塞回 node，保持卡片可读。
3. **Hover / focus spotlight，移除 dossier**：桌面细指针 hover 或键盘 focus 当前 node 时，该 node 以玻璃高光与轻微上浮、放大成为焦点，其它 node 低透明度 + 虚化降低噪音；离开即恢复，触屏不粘滞，reduced-motion 用静态焦点而非动画。没有 CSS tooltip / portal，详情在右侧 inspector 中；删除 `AgentDossier` 组件、相关 state / 回调、样式与 dossier 截图，文档和 QA 同步换成 v5。

## 14. v5.1 改动清单（对应用户反馈）

1. **恢复 hover dossier**：重新接入 `AgentDossier` / `dossierStyle` / portal state。桌面 hover 或任意设备 keyboard `focus-visible` 任一 node 时显示深蓝玻璃详情卡；不进入布局、不抢焦点；右侧优先 / 不足换左，纵向 clamp；Escape / scroll / resize / 选中 / 离开时关闭；`pointer: coarse` 不显示。原 node spotlight 保留。
2. **修复矩形光圈、调轻虚化**：玻璃 `backdrop-filter: blur(18px) saturate(1.35)` 从被 `clip-path` 裁切的 button 移到 `::before` 裁切层，避免 Chromium 画出矩形 backdrop 轮廓；其他 node 的虚化从 `opacity .24 / blur 2.6px / saturate .55 / scale .97` 调轻为 `.4 / 1.4px / .72 / .985`。焦点环、选中状态与触屏隔离保持不变。
3. **修复 7+ 节点蜂巢排版**：不再用 `×2.05` 椭圆轨道；超过 6 个 peer 后继续使用同一尖顶六边形 `dx=156 / dy=91 / vertical=180.5` 点阵的 ring2（12 格）、ring3（18 格）…，不足整圈时镜像、对称地取顶部 / 底部 + 成对侧格。3–26 节点回归检查通过（每档最小中心距 / 节点宽 .885–.877，无重叠，0 console / page error）。
4. **文档与截图同步**：§1 原则、§3.6、§6 表格、§6.2、§7、§8、§8.2、§9、§10.4、§12 / §13 的历史标注与本节；`mission-control-hive-hover-{dark,light}.png` 更新为 v5.1 带 dossier 的截图，并新增 `mission-control-hive-canvas-10-dark.png` / `mission-control-hive-canvas-19-dark.png` 记录多圈蜂巢。

## 15. v5.2 改动清单 · Skill Studio

1. **Skill 从“说明文本”升级成能力包**：Skill 现在拥有 discovery 元数据（name / description / license / compatibility / metadata / allowed_tools）、instructions、`files`（scripts / references / assets）与 `execution`（instructions / inline / handler）。页面编辑的是同名 Agent Skills 形态的 bundle，落盘为 `SKILL.md` frontmatter + body 与可选 sidecar 文件；未保存草稿也可 Validate / Try it。
2. **Skill Studio 五 tab**：用一条 tab rail 把“简单 skill”和“复杂 skill”分开：Basics / Instructions 是任何 skill 的最短路径；Files 给脚本与资料；Execution 给 prompt-only / inline / handler 三档；Try it 给 schema-aware 试运行。整个 editor 是 Library 的 modal，不改旧页面的布局层级。
3. **可执行能力接入 Agent runtime**：可执行 skill 以 `skill__<slug>` 合成工具提供给 native 与 Deep Agents；输入按 skill `input_schema` 校验；调用创建 `tool` Step 并受 Run gate 约束；结果以 JSON 回给模型（修复了把 `{result}` 当 `output` 读取为 `null` 的问题）。`allowed_tools` 只作为 Agent Skills 的兼容元数据，不绕过平台 ToolRuntime。
4. **安全默认**：默认仍是 prompt-only；inline Python 在子进程中运行，只有白名单 imports / builtins、无文件 / 网络 / 子进程，超时与内存限制；复杂可信逻辑走后端 `@skill_handler` 注册并由页面选择。文件路径限制在三个子目录内，不能逃逸 / 覆盖任意路径。
5. **截图**：`docs/screenshots/skill-studio-{basics,files,execution,test}-1440-dark.png`；实现与验证细节见 [SKILLS.md](SKILLS.md)。

## 16. v5.3 改动清单 · Skill 文件预览

1. **Files tab 改为类型化阅读**：选中文件先看 Preview，不再先看到 textarea；Edit 只在 UTF-8 文本时显示，二进制没有伪编辑入口。代码带行号，JSON 可校验 / 格式化，CSV 与 XLSX 成为可读数据表，Markdown 渲染为文档，图片 inline，未知二进制以 hex 检查。
2. **新增 `SkillFilePreview.tsx`**：Prism `Highlight`（dark / light theme）、`react-markdown` + `remark-gfm`、`papaparse`、`read-excel-file/browser`；数据表只渲染前 200 行并给 footnote；Markdown 的 raw HTML 默认不解析。新增依赖：`prism-react-renderer`、`react-markdown`、`remark-gfm`、`papaparse`、`read-excel-file` 与 `@types/papaparse`。
3. **二进制资产可保存**：`SkillFile.encoding = "utf-8" | "base64"`；filesystem 解码写真实 bytes、load 时重新编码；`read-excel-file` 通过 `Uint8Array` 读取。
4. **验证与文档同步**：后端 93 passed, 3 skipped；前端 build 通过；Playwright 实测 8 类渲染 / fallback / upload / 切换 / light / 390；截图与 [SKILLS.md](SKILLS.md#file-previews)、README 同步。

## 17. v5.4 改动清单 · Tools 实现方式编辑器 / Library 稳定布局

1. **Tools 不再只有 JSON config**：`ToolEditorModal` 用 4 张 implementation card（Builtin / HTTP request / Python / MCP）替代原来的实现方式 select + 手输 handler input；每张卡片有说明、图标、`is-active`、`aria-checked` 与焦点环，桌面 4 列、窄屏收 2/1 列。`config` 的常见路径由专用字段生成，无需记住后端 keys。
2. **Builtin 从 handler 注册表选**：新增可搜索 `HandlerPicker`（`/tools/handlers`）— 搜索 name / id / group / description / arguments，展示描述和参数，键盘导航，loading / error / no-match 空态；handler 不可自由手输。后端 catalog 返回 12 个可信 handler；Python 也纳入 guarded inline sandbox（`implementation_type=python`，运行器与 skill inline 同级检查，权限 / 审批 / 测试走原 ToolRuntime）。
3. **上下文配置替代通用 JSON**：HTTP = URL/Method/Headers/Query/Body；Python = 源码 + 安全 callout；MCP = Server/Remote tool/Discover + 无 server 文案。输入错误在 modal 内就地提示，不依赖 toast。
4. **高度不跳动**：Tools modal 与 Skill Studio 一样固定高度（780px 上限，内部 body 滚动，sticky footer）；`SkillStudio` 的 5 个 tab 高度恒定。Skill 卡片在 1440 下等高 336.1px，title / description 各预留两行，tags 固定 50px，Instructions 空的卡片 also 保留 `.cap-excerpt` 文案，避免网格高度锯齿。
5. **验证 / 证据**：构建通过、后端 96 passed / 3 skipped；Playwright dark + light + 390 左右无溢出、0 console/page error；v5.4 截图列在 §10.8，Tools 设计说明在 §6.3；[README](../README.md) 的能力清单已同步。

## 18. v5.5 快速修复 · Quick launch More options

1. **补齐未接管的原生按钮样式**：`.more-toggle` 原先没有 CSS，在 Chrome 下呈系统灰底、2px outset 的默认按钮。现在两类 modal 共用同一条全宽虚线 disclosure 行：左侧 chevron + 12px 文案、`--field` 半透明底、9px 圆角；hover / `aria-expanded=true` 时边框转实线、背景为 `primary-softer`、文字提亮，chevron 旋转 180°。保留原有 `More options — title and input JSON` 文案与展开内容。
2. **展开层级**：`.more-toggle + .form-grid { margin-top: 10px }`，Run title / Input JSON 继续走双列 `form-grid`（窄屏单列）。`RunLauncher` 补上 `aria-controls="launcher-more-options"` 对应的 `id`，供辅助技术关联。
3. **验证 / 证据**：`npm run build` 通过；dark / light 两种主题下 1440 无横向溢出、body 无内部溢出、0 console/page error；截图 [dark](screenshots/quick-launch-more-options-1440-dark.png) / [light](screenshots/quick-launch-more-options-1440-light.png)。[TestRunDialog](../frontend/src/components/TestRunDialog.tsx) 的同一 `.more-toggle` 控件一并获得样式。

## 19. v5.6 改动清单 · Runtime Deck 与 Agent 引擎切换

1. **左下角从连接状态升级为 Runtime Deck**：`.runtime-deck` 在侧栏底部取代旧的单行 `.conn-card`，固定呈现两条实时状态（**Storage** 与 **Agent Engine**）、顶部 Crewvane Runtime 状态灯、底部版本号与 Recheck 按钮。每格由 14px 线框图标、等宽大写 kicker、可读 value、meta 与 5 格信号条组成；取真实 `/system/status`，ready / waiting / offline 由 `storage`、`agent_engine.available` 和 API 状态派生，不写死引擎或存储名称。
2. **材质**：沿用 Blueprint Console 的 `--panel-2` / `--line` / `--primary` 变量、1px hairline、蓝色左边线、右上角定位括号和非常轻的 orb 呼吸；不加渐变、不使用重阴影。`@media (min-width:1081px)` 折叠侧栏只留两枚图标堆栈与底部指示点（title/aria-label 仍提供全文），小屏恢复展开。reduced-motion 关闭 orb 动画。
3. **Agent Engine 是启动时选择**：`runtime.agent_engine=native|copilot`（`nexus serve --agent-engine`、`AVT_AGENT_ENGINE`）；UI 显示的是当前进程引擎，不做热切换。`copilot` 时显示检测到的 CLI 版本与 availability；原生显示 IN-PROCESS / LIVE。AgentForm 在 Copilot 引擎下显示仅该引擎生效的模型 / reasoning effort / context tier 三条带说明的字段（[截图](screenshots/agent-copilot-fields-1440-dark.png)）；WorkflowEditor 的 agent 节点 inspector 提供同名覆盖字段（不覆盖不显示或沿用 Agent，[截图](screenshots/workflow-copilot-overrides-1440-dark.png)）。
4. **验证 / 证据**：Copilot CLI 引擎真实调用成功（`run_50a6bb3414`，GitHub Copilot CLI，`mai-code-2-flash`，COMPLETED）；1440 深色 `/` 截图 0 console error、runtime deck 文本为 `NEXUS RUNTIME | LIVE | STORAGE | Local Files | FILESYSTEM | AGENT ENGINE | Copilot CLI | CLI · 1.0.129 | Crewvane · v0.1.0 | RECHECK`，左下角 219×191；完整 [截图](screenshots/runtime-deck-copilot-1440-dark.png)、局部 [细节](screenshots/runtime-deck-copilot-detail-dark.png)。后端 113 passed / 3 skipped，`npm run build` 通过（1965 modules）。
