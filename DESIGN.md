# SLAI Pet Scene Interaction Design System

## 1. Atmosphere & Identity

这是一个以宠物和房间为主角的深色场景界面。用户先看到小光所在的空间，再看到状态和操作；聊天是发生在场景里的对白，不是占据页面左侧的 Agent 工作区。视觉签名是“暖色气泡贴着 Live2D 角色说话”，动作、状态变化和声音都从同一处产生。

## 2. Color

| Role | Token | Value | Usage |
|---|---|---:|---|
| Scene base | `--scene-ink` | `#090b13` | 页面底色与遮罩 |
| Scene glass | `--scene-glass` | `rgba(18, 23, 39, 0.82)` | 场景浮层 |
| Scene line | `--scene-line` | `rgba(255, 255, 255, 0.14)` | 轻分隔与焦点边框 |
| Text primary | `--scene-text` | `#fffaf1` | 气泡和主要文字 |
| Text muted | `--scene-muted` | `rgba(255, 255, 255, 0.66)` | 状态说明 |
| Warm accent | `--scene-warm` | `#ffc968` | 点击、喂食、成长反馈 |
| Pink accent | `--scene-pink` | `#ff9fc4` | 亲密和用户消息 |
| Mint status | `--scene-mint` | `#77e0b0` | 在线和成功状态 |
| Error | `--scene-danger` | `#ff9b9b` | 状态同步失败 |

Accent 只用于可操作元素和有意义的反馈，不用作无意义的装饰色。

## 3. Typography

- Primary: `Inter`, `"Microsoft YaHei"`, `system-ui`, sans-serif.
- Body: 16px / 1.6，中文消息不低于 14px。
- Caption: 12px / 1.4，用于场景状态和动作提示。
- Label: 11px / 1.35，用于浮动控制和状态标记。

## 4. Spacing & Layout

- 4px 是基础间距单位。
- 场景占满可用视口，Live2D 是视觉中心。
- 上游对话侧栏默认隐藏；稳定的场景输入条固定在底部，作为唯一常驻的对话入口。
- 左上角保留一个“功能”入口，承载设置、历史、新对话、模式、生活中心和视觉工具，不把聊天重新塞回侧栏。
- 场景消息固定在右侧；左下保留摄像头、屏幕、浏览器工具面板的位置，避免工具面板盖住对话。
- 成长状态 HUD 作为可折叠浮层保留，不承担聊天记录职责。
- 角色点击区域跟随最大可见 Live2D canvas，采用透明按钮，不依赖模型内部命中测试。
- 375px、768px、1280px 三档都不产生主内容横向滚动。

## 5. Components

### Scene Conversation

- Structure: floating message stack inside the scene, user bubble and pet bubble.
- States: empty, user sending, pet speaking, action reaction, error.
- Accessibility: `aria-live="polite"`; user input remains a native textarea.
- Motion: enter/exit uses opacity and translate only; reduced motion keeps the message visible without movement.

### Pet Interaction Zone

- Structure: transparent native button positioned over the Live2D character.
- States: idle, focus, pressed, reacting, unavailable.
- Accessibility: keyboard Enter and Space trigger the same click action; label explains the action.
- Motion: the selected real model motion and a short scene pulse; no decorative loop.

### Care HUD

- Structure: compact status card with growth, world state, and care actions.
- States: connected, loading, busy, error, collapsed.
- Accessibility: every action is a native button with visible focus and disabled feedback.
- Motion: state changes use the existing reaction timeline and reduced-motion fallback.

### Scene Composer & Utility Dock

- Scene Composer: left control rail with AI state, microphone toggle and raise-hand trigger, plus a native textarea and visible “发送” button. The three upstream controls are proxied rather than reimplemented, while text is forwarded to the upstream send path.
- Utility Dock: a compact menu for functions that previously lived in the hidden upstream sidebar. Camera, screen and browser tools open as a temporary media sheet; the default scene remains sidebar-free.
- Accessibility: the state indicator uses `role="status"`; microphone and raise-hand controls expose labels and focus states; the textarea remains keyboard-submit capable. `Enter` sends; `Shift+Enter` keeps a newline.

## 6. Motion & Interaction

| Token | Value | Usage |
|---|---:|---|
| `--motion-micro` | 140ms | button press and focus feedback |
| `--motion-standard` | 240ms | scene message entry |
| `--motion-reaction` | 2800ms | click reaction bubble and native motion window |

点击宠物先产生本地即时气泡和 Live2D 动作，再按需要调用后端状态动作。点击与拖动在本轮不混用，避免误触；键盘触发与鼠标触发保持一致。所有新增动画只使用 `transform`、`opacity` 和 `filter`，并在 `prefers-reduced-motion: reduce` 下保留文字和状态反馈。

## 7. Depth & Surface

Strategy: mixed. 场景本身使用上游背景和 Live2D 光影；新增浮层使用半透明暖色玻璃、轻边框和低强度阴影。消息气泡不再包住整块聊天列表，而是贴近角色和输入位置，保持开放空间。

## 8. Accessibility Constraints & Accepted Debt

- WCAG 2.2 AA 目标；所有新增按钮可键盘操作，有可见焦点。
- 动作反馈必须有文字替代，不能只依赖 Live2D 动画或声音。
- `prefers-reduced-motion` 保留交互结果并减少位移和循环动画。
- 现有上游主页面仍由编译后的静态 React 资源提供；本次通过 `pet-status.js` 和 `pet-status.css` 做同源增强，不改写上游 bundle。后续若接入上游源码，应把场景聊天和动作事件迁移为正式组件与类型化事件协议。
