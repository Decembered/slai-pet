(() => {
  "use strict";

  const labels = {
    hunger: "饱腹",
    energy: "精力",
    mood: "心情",
    health: "健康",
    cleanliness: "清洁",
    intimacy: "亲密",
  };
  const activityNames = {
    resting: "休息中",
    eating: "吃东西",
    tired: "有点累",
    playing: "玩耍中",
    bathing: "洗澡中",
    sleeping: "睡着了",
  };
  const locationNames = { pet_home: "宠物家园" };
  const particleGlyphs = { fish: "🐟", star: "✨", bubble: "🫧", zzz: "💤" };
  // Every action is one validated POST to the domain service: the browser
  // never computes state deltas itself.
  const petActions = {
    feed: { path: "/api/pet/feed", busy: "小光正在吃小鱼干…", body: { food: "小鱼干" } },
    play: { path: "/api/pet/play", busy: "小光正在陪你玩…", body: { game: "追激光笔" } },
    clean: { path: "/api/pet/clean", busy: "小光正在洗澡…", body: { method: "洗澡" } },
    sleep: { path: "/api/pet/sleep", busy: "小光正在准备睡觉…", body: {} },
  };
  const seenReactionIds = new Set();
  const seenDeltaIds = new Set();
  const MOTION_PRIORITY_FORCE = 3;
  const INVALID_MOTION_HANDLE = -1;
  const SOUND_MUTED_KEY = "slai-pet-sound-muted";
  // Short self-authored chimes synthesised with WebAudio: no bundled audio
  // asset, therefore no third-party licence to clear.
  const SOUND_LIBRARY = {
    feed_chime: { type: "triangle", gain: 0.16, notes: [[880, 0, 0.12], [1174.66, 0.08, 0.14], [1567.98, 0.17, 0.22]] },
    play_chime: { type: "square", gain: 0.11, notes: [[659.25, 0, 0.1], [987.77, 0.09, 0.16]] },
    clean_chime: { type: "sine", gain: 0.14, notes: [[1318.51, 0, 0.1], [1760, 0.08, 0.18]] },
    sleep_chime: { type: "sine", gain: 0.12, notes: [[523.25, 0, 0.2], [392, 0.16, 0.3]] },
  };
  let currentProfile = null;
  let live2dCapabilities = null;
  let reconnectAttempt = 0;
  let reconnectTimer = null;
  let eventSocket = null;
  let audioContext = null;
  let soundMuted = false;
  let expressionRestoreTimer = null;
  let speechHideTimer = null;
  let worldLayer = null;
  let worldLayerFlip = false;
  let worldTimer = null;
  let currentWorldEventId = null;
  let currentBackgroundKey = null;
  let drawerPanel = null;
  let bubbleAnchorObserver = null;
  let sleepIdleTimer = null;
  let lastActivity = null;
  let lastStateTimestamp = 0;
  let anchorFrame = null;
  let reactionEndAt = 0;
  let bubbleSequence = 0;
  let activeBubble = null;
  const bubbleQueue = [];
  const BUBBLE_QUEUE_LIMIT = 12;
  const BUBBLE_MAX_AGE_MS = 45000;
  const PROACTIVE_ENABLED_KEY = "slai-pet-proactive-enabled";
  const PROACTIVE_LAST_KEY = "slai-pet-proactive-last";
  const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches || false;
  const recentSpeech = [];
  const RECENT_SPEECH_LIMIT = 30;
  const SPEECH_BASE_MS = 2400;
  const SPEECH_PER_CHAR_MS = 90;
  const SPEECH_MAX_MS = 12000;
  try {
    soundMuted = window.localStorage.getItem(SOUND_MUTED_KEY) === "true";
  } catch (_) {
    soundMuted = false;
  }

  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function createPanel() {
    const panel = node("aside");
    panel.id = "slai-pet-panel";
    panel.setAttribute("aria-label", "宠物成长状态");

    const head = node("div", "slai-pet-head");
    head.append(node("div", "slai-pet-orb", "☀"));
    const title = node("div", "slai-pet-title");
    const name = node("strong", "", "小光");
    name.dataset.field = "name";
    const persona = node("span", "", "SLAI Pet · 正在载入状态");
    persona.dataset.field = "persona";
    title.append(name, persona);
    const drawerToggle = node("button", "slai-pet-icon-button slai-pet-drawer-toggle", "☰");
    drawerToggle.type = "button";
    drawerToggle.dataset.action = "drawer";
    drawerToggle.title = "打开最近对话与共同记忆";
    drawerToggle.setAttribute("aria-expanded", "false");
    drawerToggle.addEventListener("click", () => toggleDrawer(drawerToggle));

    const sound = node("button", "slai-pet-icon-button slai-pet-sound-toggle", soundMuted ? "🔇" : "🔊");
    sound.type = "button";
    sound.dataset.action = "sound";
    sound.title = soundMuted ? "开启反应音效" : "关闭反应音效";
    sound.setAttribute("aria-pressed", String(!soundMuted));
    sound.addEventListener("click", () => {
      soundMuted = !soundMuted;
      try {
        window.localStorage.setItem(SOUND_MUTED_KEY, String(soundMuted));
      } catch (_) {
        /* storage unavailable: keep the in-memory preference only */
      }
      sound.textContent = soundMuted ? "🔇" : "🔊";
      sound.title = soundMuted ? "开启反应音效" : "关闭反应音效";
      sound.setAttribute("aria-pressed", String(!soundMuted));
      if (!soundMuted) playReactionSound("feed_chime");
    });

    const toggle = node("button", "slai-pet-icon-button", "⌃");
    toggle.type = "button";
    toggle.title = "收起宠物状态";
    toggle.addEventListener("click", () => {
      const collapsed = panel.classList.toggle("is-collapsed");
      toggle.textContent = collapsed ? "⌄" : "⌃";
      toggle.title = collapsed ? "展开宠物状态" : "收起宠物状态";
      localStorage.setItem("slai-pet-panel-collapsed", String(collapsed));
    });
    head.append(title, drawerToggle, sound, toggle);

    const body = node("div", "slai-pet-body");
    const meta = node("div", "slai-pet-meta");
    meta.append(node("i", "slai-pet-dot"));
    const activity = node("b", "", "同步中");
    activity.dataset.field = "activity";
    const location = node("span", "", "宠物家园");
    location.dataset.field = "location";
    meta.append(activity, node("span", "", "·"), location);
    body.append(meta);

    const world = node("div", "slai-pet-world");
    world.dataset.field = "world";
    const worldHead = node("div", "slai-pet-world-head");
    const phase = node("b", "", "…");
    phase.dataset.field = "world-phase";
    const behavior = node("span", "slai-pet-world-behavior", "…");
    behavior.dataset.field = "world-behavior";
    worldHead.append(phase, behavior);
    const worldNote = node("span", "slai-pet-world-note", "");
    worldNote.dataset.field = "world-note";
    const worldRemaining = node("span", "slai-pet-world-remaining", "");
    worldRemaining.dataset.field = "world-remaining";
    world.append(worldHead, worldNote, worldRemaining);
    body.append(world);

    const stats = node("div", "slai-pet-stats");
    Object.entries(labels).forEach(([key, label]) => {
      const row = node("div", "slai-pet-stat");
      row.dataset.key = key;
      row.append(node("span", "slai-pet-stat-label", label));
      const track = node("div", "slai-pet-track");
      const fill = node("div", "slai-pet-fill");
      fill.dataset.fill = key;
      track.append(fill);
      const value = node("span", "slai-pet-stat-value", "--");
      value.dataset.value = key;
      row.append(track, value);
      stats.append(row);
    });
    body.append(stats);

    const growth = node("div", "slai-pet-growth");
    const growthHead = node("div", "slai-pet-growth-head");
    const level = node("b", "slai-pet-level-badge", "Lv.1");
    level.dataset.field = "level";
    const expText = node("span", "", "0 / 20 EXP");
    expText.dataset.field = "experience";
    growthHead.append(level, expText);
    const expTrack = node("div", "slai-pet-exp-track");
    const expFill = node("div", "slai-pet-exp-fill");
    expFill.dataset.field = "experience-fill";
    expTrack.append(expFill);
    const growthTitle = node("div", "slai-pet-growth-title", "新来的微光");
    growthTitle.dataset.field = "growth-title";
    const growthMeta = node("div", "slai-pet-growth-meta");
    [["maturity", "成熟"], ["days-together", "相伴"], ["care-streak", "连续照料"]].forEach(([key, label]) => {
      const item = node("span");
      const value = node("b", "", "--");
      value.dataset.field = key;
      item.append(value, document.createTextNode(label));
      growthMeta.append(item);
    });
    growth.append(growthHead, growthTitle, expTrack, growthMeta);
    body.append(growth);

    const tags = node("div", "slai-pet-tags");
    tags.dataset.field = "capabilities";
    body.append(tags);

    const actions = node("div", "slai-pet-actions");
    const feed = node("button", "slai-pet-feed", "喂一份小鱼干");
    feed.type = "button";
    feed.dataset.action = "feed";
    const refresh = node("button", "slai-pet-refresh", "↻");
    refresh.type = "button";
    refresh.title = "刷新状态";
    refresh.dataset.action = "refresh";
    actions.append(feed, refresh);
    body.append(actions);

    const careActions = node("div", "slai-pet-care-actions");
    [
      ["play", "陪玩", "陪小光玩一会儿"],
      ["clean", "洗澡", "给小光洗澡"],
      ["sleep", "睡觉", "让小光去睡觉"],
    ].forEach(([action, label, title]) => {
      const button = node("button", "slai-pet-care", label);
      button.type = "button";
      button.title = title;
      button.dataset.action = action;
      careActions.append(button);
    });
    body.append(careActions);

    const message = node("p", "slai-pet-message", "正在连接真实宠物状态…");
    message.dataset.field = "message";
    body.append(message);
    panel.append(head, body);

    if (localStorage.getItem("slai-pet-panel-collapsed") === "true") {
      panel.classList.add("is-collapsed");
      toggle.textContent = "⌄";
    }
    document.body.append(panel);
    return panel;
  }

  function createReactionLayer() {
    const layer = node("div", "slai-pet-reaction-layer");
    layer.setAttribute("aria-live", "polite");
    layer.setAttribute("aria-atomic", "true");
    layer.setAttribute("role", "status");
    const bubble = node("div", "slai-pet-head-bubble");
    bubble.dataset.field = "reaction-bubble";
    const marker = node("span", "slai-pet-bubble-marker");
    marker.dataset.field = "bubble-marker";
    const text = node("span", "slai-pet-bubble-text");
    text.dataset.field = "bubble-text";
    const expand = node("button", "slai-pet-bubble-expand", "展开");
    expand.type = "button";
    expand.hidden = true;
    expand.addEventListener("click", () => {
      const expanded = bubble.classList.toggle("is-expanded");
      expand.textContent = expanded ? "收起" : "展开";
      positionReactionLayer(layer);
    });
    const pager = node("div", "slai-pet-bubble-pager");
    pager.dataset.field = "bubble-pager";
    pager.hidden = true;
    const previous = node("button", "", "‹");
    previous.type = "button";
    previous.dataset.page = "previous";
    const pageLabel = node("span", "", "1 / 1");
    pageLabel.dataset.field = "bubble-page-label";
    const next = node("button", "", "›");
    next.type = "button";
    next.dataset.page = "next";
    previous.addEventListener("click", () => turnBubblePage(-1));
    next.addEventListener("click", () => turnBubblePage(1));
    pager.append(previous, pageLabel, next);
    bubble.append(marker, text, pager, expand);
    const effects = node("div", "slai-pet-stage-effects");
    effects.dataset.field = "stage-effects";
    const deltas = node("div", "slai-pet-deltas");
    deltas.dataset.field = "deltas";
    layer.append(deltas, bubble);
    document.body.append(effects, layer);
    return layer;
  }

  function setMessage(panel, text, isError = false) {
    const message = panel.querySelector('[data-field="message"]');
    message.textContent = text;
    message.dataset.error = String(isError);
  }

  function renderState(panel, state, growth) {
    panel.querySelector('[data-field="activity"]').textContent = activityNames[state.activity] || state.activity;
    panel.querySelector('[data-field="location"]').textContent = locationNames[state.location] || state.location;
    Object.keys(labels).forEach((key) => {
      const raw = Math.max(0, Math.min(100, Number(state[key]) || 0));
      const value = key === "hunger" ? 100 - raw : raw;
      panel.querySelector(`[data-fill="${key}"]`).style.width = `${value}%`;
      panel.querySelector(`[data-value="${key}"]`).textContent = Math.round(value);
    });
    const currentGrowth = growth || {
      level: state.level,
      experience_total: state.experience,
      experience_in_level: state.experience,
      experience_to_next_level: 20,
      maturity: state.maturity,
      days_together: 1,
      care_streak: 0,
    };
    panel.querySelector('[data-field="level"]').textContent = `Lv.${currentGrowth.level}`;
    panel.querySelector('[data-field="experience"]').textContent = `${currentGrowth.experience_in_level} / ${currentGrowth.experience_to_next_level} EXP`;
    panel.querySelector('[data-field="experience-fill"]').style.width = `${Math.min(100, 100 * currentGrowth.experience_in_level / Math.max(1, currentGrowth.experience_to_next_level))}%`;
    panel.querySelector('[data-field="maturity"]').textContent = `${Math.round(currentGrowth.maturity)} `;
    panel.querySelector('[data-field="days-together"]').textContent = `${currentGrowth.days_together}天 `;
    panel.querySelector('[data-field="care-streak"]').textContent = `${currentGrowth.care_streak}天 `;
    const titles = currentGrowth.unlocked_titles || [];
    panel.querySelector('[data-field="growth-title"]').textContent = titles.length
      ? `当前称号 · ${titles[titles.length - 1]}`
      : "当前称号 · 新来的微光";
    panel.dataset.growthLevel = String(currentGrowth.level);
    syncActivityMotion(state.activity);
  }

  function applyStateSnapshot(panel, state, growth) {
    const timestamp = Date.parse(state?.last_updated_at || "") || Date.now();
    if (timestamp < lastStateTimestamp) return false;
    lastStateTimestamp = timestamp;
    renderState(panel, state, growth);
    return true;
  }

  function render(panel, payload) {
    const { profile, state } = payload;
    currentProfile = profile;
    if (payload.live2d) live2dCapabilities = payload.live2d;
    panel.querySelector('[data-field="name"]').textContent = profile.name || "小光";
    panel.querySelector('[data-field="persona"]').textContent = `${profile.persona} · ${profile.voice || "默认音色"}`;
    applyStateSnapshot(panel, state, payload.growth);
    const tags = panel.querySelector('[data-field="capabilities"]');
    tags.replaceChildren(...profile.capabilities.map((item) => node("span", "slai-pet-tag", item)));
    setMessage(panel, `“${profile.catchphrase}” · 状态已持久化`);
  }

  // The Live2D stage owns a dedicated container in the app bundle; fall back to
  // the largest canvas only when that container is not present.
  function findLive2dCanvas() {
    const container = document.getElementById("live2d");
    const scoped = container ? container.querySelector("canvas") : null;
    const candidates = scoped ? [scoped] : [...document.querySelectorAll("canvas")];
    return candidates
      .map((canvas) => ({ canvas, rect: canvas.getBoundingClientRect() }))
      .filter(({ rect }) => rect.width > 80 && rect.height > 80)
      .sort((left, right) => right.rect.width * right.rect.height - left.rect.width * left.rect.height)[0];
  }

  // The head is not always at the centre of the canvas: the model can be moved
  // or rescaled. Use the model matrix offset as a hint, clamped so a surprising
  // value can never push the bubble off the character.
  function headAnchor(rect) {
    let verticalHint = 0;
    try {
      const adapter = getLive2dAdapter();
      const position = adapter && typeof adapter.getModelPosition === "function"
        ? adapter.getModelPosition()
        : null;
      if (position && Number.isFinite(position.y)) {
        verticalHint = Math.max(-0.35, Math.min(0.35, -position.y / 2));
      }
    } catch (_) {
      verticalHint = 0;
    }
    return {
      x: rect.left + rect.width * 0.5,
      y: rect.top + rect.height * (0.18 + verticalHint),
    };
  }

  function positionReactionLayer(layer) {
    const target = findLive2dCanvas();
    if (!target) {
      layer.style.left = "42vw";
      layer.style.top = "20vh";
      return null;
    }
    const anchor = headAnchor(target.rect);
    const width = layer.offsetWidth || 260;
    const margin = 12;
    const left = Math.min(
      Math.max(anchor.x, margin + width / 2),
      Math.max(margin + width / 2, window.innerWidth - margin - width / 2),
    );
    const top = Math.min(
      Math.max(anchor.y, 64),
      Math.max(64, window.innerHeight - 120),
    );
    layer.style.left = `${left}px`;
    layer.style.top = `${top}px`;
    watchAnchor(layer, target.canvas);
    return target.canvas;
  }

  // Keep the bubble glued to the model when the window, the sidebar or the
  // canvas itself changes size.
  function watchAnchor(layer, canvas) {
    if (bubbleAnchorObserver || typeof ResizeObserver !== "function") return;
    bubbleAnchorObserver = new ResizeObserver(() => {
      if (layer.classList.contains("is-visible")) positionReactionLayer(layer);
    });
    try {
      bubbleAnchorObserver.observe(canvas);
    } catch (_) {
      bubbleAnchorObserver = null;
    }
  }

  function getLive2dAdapter() {
    try {
      const factory = window.getLAppAdapter;
      if (typeof factory !== "function") return null;
      const adapter = factory();
      if (!adapter || typeof adapter.startMotion !== "function") return null;
      return adapter;
    } catch (_) {
      return null;
    }
  }

  function startCapabilityMotion(groupName) {
    const motions = (live2dCapabilities && live2dCapabilities.motions) || [];
    const motion = motions.find(
      (item) => String(item.group || "").toLowerCase() === groupName.toLowerCase(),
    );
    if (!motion || !Number.isInteger(motion.index)) return false;
    const adapter = getLive2dAdapter();
    if (!adapter) return false;
    try {
      const handle = adapter.startMotion(motion.group, motion.index, MOTION_PRIORITY_FORCE);
      return handle !== INVALID_MOTION_HANDLE && handle !== undefined && handle !== null;
    } catch (_) {
      return false;
    }
  }

  // Sleep is a persistent domain activity. The reaction starts Sleep once;
  // afterwards this keeps a gentle native breathing loop active. Offline
  // recovery can wake the pet without a reaction, so that transition plays
  // the native Wake motion here.
  function syncActivityMotion(activity) {
    const previous = lastActivity;
    lastActivity = activity;
    if (activity === "sleeping") {
      if (previous === null) {
        sleepIdleTimer = window.setTimeout(() => {
          if (lastActivity === "sleeping") startCapabilityMotion("SleepIdle");
        }, 600);
      } else if (previous !== "sleeping") {
        window.clearTimeout(sleepIdleTimer);
        sleepIdleTimer = window.setTimeout(() => {
          if (lastActivity === "sleeping") startCapabilityMotion("SleepIdle");
        }, 3200);
      }
      return;
    }
    if (previous === "sleeping") {
      window.clearTimeout(sleepIdleTimer);
      sleepIdleTimer = null;
      startCapabilityMotion("Wake");
    }
  }

  function expressionNameFromLabel(label) {
    if (!label || !live2dCapabilities) return null;
    const names = live2dCapabilities.expressions || [];
    const map = live2dCapabilities.emotion_map || {};
    const index = map[String(label).toLowerCase()];
    if (Number.isInteger(index) && names[index]) return names[index];
    return names.find((name) => name.toLowerCase() === String(label).toLowerCase()) || null;
  }

  function neutralExpressionName() {
    return expressionNameFromLabel("neutral");
  }

  // The server resolves reactions against the assets the model really ships.
  // When an older payload arrives without `render`, degrade to the fallback
  // expression using the capabilities reported by /api/pet/state.
  function renderPlanFor(reaction, render) {
    if (render) return render;
    const name = expressionNameFromLabel(reaction && reaction.fallback_expression);
    if (!name) return null;
    return { motion: null, expression: { name }, degraded: true, reason: "client_fallback" };
  }

  function applyLive2dRender(render, durationMs) {
    const adapter = getLive2dAdapter();
    if (!adapter) return "no-adapter";
    try {
      const motion = render && render.motion;
      if (motion && Number.isInteger(motion.index)) {
        const handle = adapter.startMotion(motion.group || "", motion.index, MOTION_PRIORITY_FORCE);
        if (handle !== INVALID_MOTION_HANDLE && handle !== undefined && handle !== null) return "motion";
      }
      const expression = render && render.expression && render.expression.name;
      if (expression && typeof adapter.setExpression === "function") {
        adapter.setExpression(expression);
        window.clearTimeout(expressionRestoreTimer);
        const restore = neutralExpressionName();
        if (restore && restore !== expression) {
          expressionRestoreTimer = window.setTimeout(() => {
            try {
              adapter.setExpression(restore);
            } catch (_) {
              /* the model may have been swapped meanwhile */
            }
          }, Math.max(600, Number(durationMs) || 3200));
        }
        return "expression";
      }
    } catch (_) {
      return "error";
    }
    return "unavailable";
  }

  function ensureAudioContext() {
    if (audioContext) return audioContext;
    const Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) return null;
    try {
      audioContext = new Ctor();
    } catch (_) {
      audioContext = null;
    }
    return audioContext;
  }

  // Never let audio failures break a reaction: autoplay policy, a missing
  // WebAudio implementation or a suspended context all degrade to silence.
  function playReactionSound(soundId) {
    if (soundMuted || !soundId) return false;
    const spec = SOUND_LIBRARY[soundId];
    if (!spec) return false;
    try {
      const context = ensureAudioContext();
      if (!context) return false;
      if (context.state === "suspended") context.resume().catch(() => {});
      if (context.state !== "running") return false;
      const startedAt = context.currentTime;
      spec.notes.forEach(([frequency, offset, length]) => {
        const oscillator = context.createOscillator();
        const envelope = context.createGain();
        oscillator.type = spec.type || "sine";
        oscillator.frequency.setValueAtTime(frequency, startedAt + offset);
        envelope.gain.setValueAtTime(0.0001, startedAt + offset);
        envelope.gain.exponentialRampToValueAtTime(spec.gain || 0.12, startedAt + offset + 0.02);
        envelope.gain.exponentialRampToValueAtTime(0.0001, startedAt + offset + length);
        oscillator.connect(envelope);
        envelope.connect(context.destination);
        oscillator.start(startedAt + offset);
        oscillator.stop(startedAt + offset + length + 0.05);
      });
      return true;
    } catch (_) {
      return false;
    }
  }

  function createDrawer() {
    const drawer = node("aside");
    drawer.id = "slai-pet-drawer";
    drawer.hidden = true;
    drawer.setAttribute("aria-label", "小光的生活、记忆与作品中心");

    const head = node("div", "slai-pet-drawer-head");
    head.append(node("strong", "", "小光的侧边栏"));
    const close = node("button", "slai-pet-icon-button", "×");
    close.type = "button";
    close.title = "收起侧边栏";
    close.addEventListener("click", () => toggleDrawer(null, false));
    head.append(close);

    const tabs = node("div", "slai-pet-drawer-tabs");
    tabs.setAttribute("role", "tablist");
    const sections = node("div", "slai-pet-drawer-sections");

    [
      ["recent", "最近对话"],
      ["memory", "共同记忆"],
      ["life", "成长生活"],
      ["artifacts", "作品 Skill"],
    ].forEach(([key, label], index) => {
      const tab = node("button", "slai-pet-drawer-tab", label);
      tab.type = "button";
      tab.dataset.tab = key;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-selected", String(index === 0));
      tab.addEventListener("click", () => selectDrawerTab(key));
      tabs.append(tab);

      const section = node("div", "slai-pet-drawer-section");
      section.dataset.section = key;
      section.hidden = index !== 0;
      sections.append(section);
    });

    const recent = sections.querySelector('[data-section="recent"]');
    const list = node("ul", "slai-pet-speech-list");
    list.dataset.field = "speech-list";
    recent.append(
      node("p", "slai-pet-drawer-hint", "这里显示小光刚刚说过的话，只是短期显示缓冲，不是长期记忆。"),
      list,
    );

    const memory = sections.querySelector('[data-section="memory"]');
    const memorySearch = node("input", "slai-pet-search");
    memorySearch.type = "search";
    memorySearch.placeholder = "搜索已确认的共同记忆";
    memorySearch.setAttribute("aria-label", "搜索共同记忆");
    memorySearch.addEventListener("input", () => loadMemories(memorySearch.value));
    const candidates = node("div", "slai-pet-candidates");
    candidates.dataset.field = "memory-candidates";
    const memories = node("div", "slai-pet-memory-list");
    memories.dataset.field = "memory-list";
    memory.append(
      node("p", "slai-pet-drawer-hint", "长期记忆有来源、隐私级别和删除入口；最近对话不会自动冒充记忆。"),
      memorySearch,
      candidates,
      memories,
    );

    const life = sections.querySelector('[data-section="life"]');
    const proactiveToggle = node("label", "slai-pet-setting");
    const proactiveCheckbox = document.createElement("input");
    proactiveCheckbox.type = "checkbox";
    proactiveCheckbox.checked = window.localStorage.getItem(PROACTIVE_ENABLED_KEY) !== "false";
    proactiveCheckbox.addEventListener("change", () => window.localStorage.setItem(PROACTIVE_ENABLED_KEY, String(proactiveCheckbox.checked)));
    proactiveToggle.append(proactiveCheckbox, document.createTextNode("允许小光主动分享生活（夜间默认免打扰）"));
    const lifeSummary = node("div", "slai-pet-life-summary");
    lifeSummary.dataset.field = "life-summary";
    const dailyNote = node("article", "slai-pet-daily-note");
    dailyNote.dataset.field = "daily-note";
    const plan = node("ol", "slai-pet-plan");
    plan.dataset.field = "today-plan";
    const lifeEvents = node("div", "slai-pet-life-events");
    lifeEvents.dataset.field = "life-events";
    const social = node("div", "slai-pet-social");
    social.dataset.field = "social-bonds";
    life.append(proactiveToggle, node("p", "slai-pet-section-title", "今天的小光"), lifeSummary, dailyNote, plan, node("p", "slai-pet-section-title", "最近生活"), lifeEvents, node("p", "slai-pet-section-title", "家园朋友"), social);

    const artifactSection = sections.querySelector('[data-section="artifacts"]');
    const skillList = node("div", "slai-pet-skill-list");
    skillList.dataset.field = "skill-list";
    const artifactActions = node("div", "slai-pet-artifact-actions");
    [["writing", "写一封鼓励信"], ["rhythm", "来一段闪光节拍"]].forEach(([kind, label]) => {
      const button = node("button", "slai-pet-mini-action", label);
      button.type = "button";
      button.addEventListener("click", () => createDemoArtifact(kind, button));
      artifactActions.append(button);
    });
    const artifactList = node("div", "slai-pet-artifact-list");
    artifactList.dataset.field = "artifact-list";
    artifactSection.append(node("p", "slai-pet-drawer-hint", "作品是真实的本地私有文件；不可用的供应商会明确标出。"), skillList, artifactActions, artifactList);

    drawer.append(head, tabs, sections);
    document.body.append(drawer);
    return drawer;
  }

  function selectDrawerTab(key) {
    if (!drawerPanel) return;
    drawerPanel.querySelectorAll("[data-tab]").forEach((tab) => {
      tab.setAttribute("aria-selected", String(tab.dataset.tab === key));
    });
    drawerPanel.querySelectorAll("[data-section]").forEach((section) => {
      section.hidden = section.dataset.section !== key;
    });
    if (key === "memory") loadMemories();
    if (key === "artifacts") loadArtifacts();
    if (key === "life") {
      const panel = document.getElementById("slai-pet-panel");
      if (panel) loadWorld(panel);
    }
  }

  function toggleDrawer(toggleButton, force) {
    if (!drawerPanel) return;
    const open = force === undefined ? drawerPanel.hidden : force;
    drawerPanel.hidden = !open;
    const button = toggleButton || document.querySelector('[data-action="drawer"]');
    if (button) button.setAttribute("aria-expanded", String(open));
    try {
      window.localStorage.setItem("slai-pet-drawer-open", String(open));
    } catch (_) {
      /* storage unavailable: keep the in-memory state only */
    }
  }

  function renderRecentSpeech() {
    if (!drawerPanel) return;
    const list = drawerPanel.querySelector('[data-field="speech-list"]');
    if (!list) return;
    list.replaceChildren(
      ...recentSpeech
        .slice()
        .reverse()
        .map((item) => {
          const entry = node("li", "slai-pet-speech-item");
          const time = new Date(item.occurred_at || Date.now());
          entry.append(
            node("span", "slai-pet-speech-time", Number.isNaN(time.getTime()) ? "" : time.toLocaleTimeString()),
            node("span", "slai-pet-speech-text", item.text || ""),
          );
          return entry;
        }),
    );
  }

  function rememberSpeech(message) {
    if (recentSpeech.some((item) => item.sequence === message.sequence)) return;
    recentSpeech.push(message);
    while (recentSpeech.length > RECENT_SPEECH_LIMIT) recentSpeech.shift();
    renderRecentSpeech();
  }

  async function loadRecentSpeech() {
    try {
      const response = await fetch("/api/pet/speech/recent?limit=20", { cache: "no-store" });
      if (!response.ok) return;
      const payload = await response.json();
      (payload.items || []).forEach((item) => {
        if (!recentSpeech.some((existing) => existing.sequence === item.sequence)) {
          recentSpeech.push(item);
        }
      });
      while (recentSpeech.length > RECENT_SPEECH_LIMIT) recentSpeech.shift();
      renderRecentSpeech();
    } catch (_) {
      /* the drawer is optional: never block startup on it */
    }
  }

  const memoryCategoryLabels = {
    user_profile: "用户资料", preference: "偏好", shared_experience: "共同经历",
    promise_and_todo: "约定", pet_life: "小光生活", artifact: "共同作品",
  };

  function memoryCard(item) {
    const card = node("article", "slai-pet-memory-card");
    const head = node("div", "slai-pet-card-head");
    head.append(
      node("span", "slai-pet-memory-category", memoryCategoryLabels[item.category] || item.category),
      node("time", "", new Date(item.updated_at).toLocaleDateString()),
    );
    const title = node("strong", "", `${item.pinned ? "📌 " : ""}${item.title}`);
    const summary = node("p", "", item.summary);
    const source = node("small", "", `为什么记得：${item.source_type} · 保存于 ${new Date(item.created_at).toLocaleString()} · ${item.privacy_level}`);
    const actions = node("div", "slai-pet-card-actions");
    const pin = node("button", "", item.pinned ? "已置顶" : "置顶");
    pin.type = "button";
    pin.disabled = item.pinned;
    pin.addEventListener("click", async () => {
      await fetch(`/api/pet/memories/${encodeURIComponent(item.memory_id)}/pin`, { method: "POST" });
      loadMemories();
    });
    const edit = node("button", "", "编辑");
    edit.type = "button";
    edit.addEventListener("click", async () => {
      const next = window.prompt("修改记忆摘要", item.summary);
      if (!next || next === item.summary) return;
      await fetch(`/api/pet/memories/${encodeURIComponent(item.memory_id)}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: "default", summary: next }),
      });
      loadMemories();
    });
    const remove = node("button", "slai-pet-danger", "删除");
    remove.type = "button";
    let armed = false;
    remove.addEventListener("click", async () => {
      if (!armed) {
        armed = true;
        remove.textContent = "确认删除";
        window.setTimeout(() => { armed = false; remove.textContent = "删除"; }, 3500);
        return;
      }
      await fetch(`/api/pet/memories/${encodeURIComponent(item.memory_id)}?user_id=default`, { method: "DELETE" });
      loadMemories();
    });
    actions.append(pin, edit, remove);
    card.append(head, title, summary, source, actions);
    return card;
  }

  function candidateCard(item) {
    const card = node("article", "slai-pet-candidate-card");
    card.append(node("strong", "", `待确认 · ${item.title}`), node("p", "", item.summary));
    if (item.sensitive) card.append(node("small", "", "敏感信息：必须由你明确确认"));
    const actions = node("div", "slai-pet-card-actions");
    [["confirm", "确认保存"], ["reject", "不保存"]].forEach(([action, label]) => {
      const button = node("button", action === "reject" ? "slai-pet-danger" : "", label);
      button.type = "button";
      button.addEventListener("click", async () => {
        await fetch(`/api/pet/memory-candidates/${encodeURIComponent(item.candidate_id)}/${action}?user_id=default`, { method: "POST" });
        loadMemories();
      });
      actions.append(button);
    });
    card.append(actions);
    return card;
  }

  async function loadMemories(query = "") {
    if (!drawerPanel) return;
    try {
      const [memoryResponse, candidateResponse] = await Promise.all([
        fetch(`/api/pet/memories?user_id=default&limit=50&query=${encodeURIComponent(query)}`, { cache: "no-store" }),
        fetch("/api/pet/memory-candidates?user_id=default&status=pending", { cache: "no-store" }),
      ]);
      const memoryPayload = await memoryResponse.json();
      const candidatePayload = await candidateResponse.json();
      const memoryList = drawerPanel.querySelector('[data-field="memory-list"]');
      const candidateList = drawerPanel.querySelector('[data-field="memory-candidates"]');
      const memories = memoryPayload.items || [];
      const candidates = candidatePayload.items || [];
      memoryList.replaceChildren(...(memories.length ? memories.map(memoryCard) : [node("div", "slai-pet-empty-state", "还没有已确认的长期记忆。") ]));
      candidateList.replaceChildren(...candidates.map(candidateCard));
    } catch (_) {
      /* memory centre is independently recoverable */
    }
  }

  function renderArtifacts(skills, artifacts) {
    if (!drawerPanel) return;
    const skillList = drawerPanel.querySelector('[data-field="skill-list"]');
    skillList.replaceChildren(...skills.map((skill) => {
      const item = node("div", `slai-pet-skill ${skill.availability === "available" ? "is-available" : "is-unavailable"}`);
      item.append(node("strong", "", skill.display_name), node("span", "", skill.availability === "available" ? "可用" : `不可用：${skill.unavailable_reason}`));
      return item;
    }));
    const list = drawerPanel.querySelector('[data-field="artifact-list"]');
    list.replaceChildren(...(artifacts.length ? artifacts.map((item) => {
      const card = node("article", "slai-pet-artifact-card");
      card.append(node("strong", "", item.title), node("p", "", item.summary));
      const actions = node("div", "slai-pet-card-actions");
      const open = node("a", "", "打开作品");
      open.href = `/api/pet/artifacts/${encodeURIComponent(item.artifact_id)}/content?user_id=default`;
      open.target = "_blank";
      open.rel = "noopener";
      actions.append(open);
      const rename = node("button", "", "改名");
      rename.type = "button";
      rename.addEventListener("click", async () => {
        const title = window.prompt("给作品改个名字", item.title);
        if (!title || title === item.title) return;
        await fetch(`/api/pet/artifacts/${encodeURIComponent(item.artifact_id)}`, {
          method: "PATCH", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ user_id: "default", title }),
        });
        loadArtifacts();
      });
      const remove = node("button", "slai-pet-danger", "删除");
      remove.type = "button";
      let armed = false;
      remove.addEventListener("click", async () => {
        if (!armed) {
          armed = true; remove.textContent = "确认删除";
          window.setTimeout(() => { armed = false; remove.textContent = "删除"; }, 3500);
          return;
        }
        await fetch(`/api/pet/artifacts/${encodeURIComponent(item.artifact_id)}?user_id=default`, { method: "DELETE" });
        loadArtifacts();
      });
      actions.append(rename, remove);
      if (item.metadata?.notes_hz) {
        const play = node("button", "", "播放节拍");
        play.type = "button";
        play.addEventListener("click", () => playNoteSequence(item.metadata.notes_hz, item.metadata.beat_ms));
        actions.append(play);
      }
      card.append(actions);
      return card;
    }) : [node("div", "slai-pet-empty-state", "还没有作品，先请小光写一封信吧。") ]));
  }

  async function loadArtifacts() {
    if (!drawerPanel) return;
    try {
      const [skillResponse, artifactResponse] = await Promise.all([
        fetch("/api/pet/skills", { cache: "no-store" }),
        fetch("/api/pet/artifacts?user_id=default&limit=20", { cache: "no-store" }),
      ]);
      renderArtifacts((await skillResponse.json()).items || [], (await artifactResponse.json()).items || []);
    } catch (_) {
      /* artifact centre is optional during startup */
    }
  }

  function playNoteSequence(notes, beat = 260) {
    if (soundMuted || !Array.isArray(notes)) return;
    const context = ensureAudioContext();
    if (!context) return;
    if (context.state === "suspended") context.resume().catch(() => {});
    notes.slice(0, 16).forEach((frequency, index) => {
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      const at = context.currentTime + index * beat / 1000;
      oscillator.frequency.value = Number(frequency) || 440;
      gain.gain.setValueAtTime(0.0001, at);
      gain.gain.exponentialRampToValueAtTime(0.08, at + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, at + beat / 1000 * 0.8);
      oscillator.connect(gain); gain.connect(context.destination);
      oscillator.start(at); oscillator.stop(at + beat / 1000);
    });
  }

  async function createDemoArtifact(kind, button) {
    button.disabled = true;
    try {
      const path = kind === "writing" ? "/api/pet/skills/writing" : "/api/pet/skills/rhythm";
      const body = kind === "writing"
        ? { kind: "letter", topic: "今天也愿意继续努力的你", tone: "温暖坚定" }
        : { topic: "今天的闪光", mood: "明亮" };
      const response = await fetch(path, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: "default", request_id: `ui-${kind}-${Date.now()}`, ...body }),
      });
      if (!response.ok) throw new Error("作品创建失败");
      await loadArtifacts();
    } finally {
      button.disabled = false;
    }
  }

  // --- Living world: time of day drives the background ---------------------

  // The app renders its background as an <img> served from /bg/. Find it by
  // that data, not by a generated class name, and attach our own cross-fading
  // layer as a sibling instead of taking over React's element.
  function findBackgroundHost() {
    const appBackground = document.querySelector('img[src*="/bg/"]');
    if (appBackground && appBackground.parentElement) return appBackground.parentElement;
    const stage = document.getElementById("live2d");
    if (stage) return stage;
    return null;
  }

  function ensureWorldLayer() {
    if (worldLayer && worldLayer.isConnected) return worldLayer;
    const host = findBackgroundHost();
    const layer = node("div");
    layer.id = "slai-pet-world-bg";
    layer.setAttribute("aria-hidden", "true");
    layer.append(
      node("div", "slai-pet-world-layer is-front"),
      node("div", "slai-pet-world-layer"),
      node("div", "slai-pet-world-tint"),
    );
    if (host) {
      layer.classList.add("is-hosted");
      host.append(layer);
    } else {
      // No stage yet: sit behind everything at the page level.
      document.body.prepend(layer);
    }
    worldLayer = layer;
    return layer;
  }

  function applyWorldBackground(background) {
    if (!background) return;
    const key = `${background.url || ""}|${background.gradient}|${background.tint}`;
    if (key === currentBackgroundKey) return;
    currentBackgroundKey = key;

    const layer = ensureWorldLayer();
    const layers = [...layer.querySelectorAll(".slai-pet-world-layer")];
    const incoming = layers[worldLayerFlip ? 0 : 1];
    const outgoing = layers[worldLayerFlip ? 1 : 0];
    worldLayerFlip = !worldLayerFlip;

    incoming.style.backgroundImage = background.url
      ? `url("${background.url}")`
      : background.gradient;
    incoming.classList.add("is-front");
    outgoing.classList.remove("is-front");

    const tint = layer.querySelector(".slai-pet-world-tint");
    if (tint) tint.style.background = background.tint || "transparent";
  }

  function renderWorld(panel, payload) {
    const strip = panel.querySelector('[data-field="world"]');
    if (!strip || !payload || !payload.event) return;
    const { event, now } = payload;
    strip.querySelector('[data-field="world-phase"]').textContent = now.phase_label;
    strip.querySelector('[data-field="world-behavior"]').textContent = event.behavior_label;
    strip.querySelector('[data-field="world-note"]').textContent = event.note || "";
    strip.dataset.phase = now.phase;
    strip.dataset.reason = event.reason;

    const until = new Date(event.expected_end_at);
    const remain = strip.querySelector('[data-field="world-remaining"]');
    if (!Number.isNaN(until.getTime())) {
      const minutes = Math.max(0, Math.round((until.getTime() - Date.now()) / 60000));
      remain.textContent = minutes >= 60
        ? `约 ${Math.round(minutes / 60)} 小时后换下一件事`
        : `约 ${minutes} 分钟后换下一件事`;
    } else {
      remain.textContent = "";
    }

    applyWorldBackground(payload.background);
    renderLifeCentre(payload);
    maybeShowProactive(panel, payload.proactive);

    // The offline summary is shown once per event, never replayed as a queue
    // of animations the user missed.
    if (payload.offline_summary && event.event_id !== currentWorldEventId) {
      setMessage(panel, payload.offline_summary);
    }
    currentWorldEventId = event.event_id;
  }

  function maybeShowProactive(panel, proactive) {
    if (!proactive || !proactive.key) return;
    let enabled = true;
    let last = "";
    try {
      enabled = window.localStorage.getItem(PROACTIVE_ENABLED_KEY) !== "false";
      last = window.localStorage.getItem(PROACTIVE_LAST_KEY) || "";
    } catch (_) { /* local preference unavailable */ }
    const hour = new Date().getHours();
    if (!enabled || hour >= 22 || hour < 8 || last === proactive.key) return;
    try { window.localStorage.setItem(PROACTIVE_LAST_KEY, proactive.key); } catch (_) { /* ignore */ }
    const layer = document.querySelector(".slai-pet-reaction-layer");
    if (!layer) return;
    enqueueBubble(panel, layer, {
      text: proactive.text, variant: "proactive", priority: 2, duration: 6500,
    });
  }

  function renderLifeCentre(payload) {
    if (!drawerPanel) return;
    const event = payload.event || {};
    const encounter = payload.social?.encounter;
    const summary = drawerPanel.querySelector('[data-field="life-summary"]');
    if (summary) {
      summary.textContent = encounter
        ? `正在${event.behavior_label} · ${encounter.activity}`
        : `正在${event.behavior_label || "生活"} · ${event.note || "按自己的节奏度过今天"}`;
    }
    const plan = drawerPanel.querySelector('[data-field="today-plan"]');
    if (plan) {
      plan.replaceChildren(...(payload.today_plan || []).map((item) => {
        const entry = node("li", `is-${item.status}`);
        const start = new Date(item.started_at);
        entry.append(
          node("time", "", `${String(start.getHours()).padStart(2, "0")}:00`),
          node("strong", "", item.behavior_label),
          node("span", "", item.interest),
        );
        return entry;
      }));
    }
    const dailyNote = drawerPanel.querySelector('[data-field="daily-note"]');
    if (dailyNote && payload.daily_note) {
      dailyNote.replaceChildren(
        node("strong", "", payload.daily_note.title),
        node("p", "", payload.daily_note.summary),
        node("small", "", `${payload.daily_note.event_count} 段真实生活记录 · 每天仅一篇`),
      );
    }
    const lifeEvents = drawerPanel.querySelector('[data-field="life-events"]');
    if (lifeEvents) {
      const events = payload.recent_life_events || [];
      lifeEvents.replaceChildren(...(events.length ? events.map((item) => {
        const card = node("article", "slai-pet-life-card");
        card.append(node("strong", "", item.summary), node("time", "", new Date(item.ended_at).toLocaleString()));
        return card;
      }) : [node("div", "slai-pet-empty-state", "今天的生活记录正在慢慢发生。") ]));
    }
    const social = drawerPanel.querySelector('[data-field="social-bonds"]');
    if (social) {
      const bonds = payload.social?.bonds || [];
      social.replaceChildren(...(bonds.length ? bonds.map((bond) => {
        const row = node("div", "slai-pet-bond");
        row.append(node("strong", "", bond.display_name), node("span", "", `熟悉度 ${bond.closeness} · 相遇 ${bond.shared_events} 次`));
        return row;
      }) : [node("div", "slai-pet-empty-state", "小光正在家园里认识新朋友。") ]));
    }
  }

  async function loadWorld(panel) {
    try {
      const response = await fetch("/api/pet/world?user_id=default", { cache: "no-store" });
      if (!response.ok) return;
      renderWorld(panel, await response.json());
    } catch (_) {
      /* the world strip is decorative: never block the status card on it */
    }
  }

  function rememberReaction(eventId) {
    if (!eventId) return true;
    if (seenReactionIds.has(eventId)) return false;
    seenReactionIds.add(eventId);
    if (seenReactionIds.size > 200) {
      seenReactionIds.delete(seenReactionIds.values().next().value);
    }
    return true;
  }

  const bubbleLabels = { reaction: "即时反应", proactive: "小光主动说", memory: "想起一件事", speech: "" };

  function semanticPages(text, pageSize = 82) {
    const sentences = String(text).match(/[^。！？!?；;\n]+[。！？!?；;\n]?/g) || [String(text)];
    const pages = [];
    let current = "";
    sentences.forEach((sentence) => {
      if (current && current.length + sentence.length > pageSize) {
        pages.push(current.trim()); current = "";
      }
      if (sentence.length > pageSize) {
        if (current) { pages.push(current.trim()); current = ""; }
        for (let index = 0; index < sentence.length; index += pageSize) pages.push(sentence.slice(index, index + pageSize));
      } else current += sentence;
    });
    if (current.trim()) pages.push(current.trim());
    return pages.length ? pages : [""];
  }

  function turnBubblePage(direction) {
    if (!activeBubble) return;
    activeBubble.page = Math.max(0, Math.min(activeBubble.pages.length - 1, activeBubble.page + direction));
    renderActiveBubble(activeBubble.layer);
  }

  function renderActiveBubble(layer) {
    if (!activeBubble) return;
    const bubble = layer.querySelector('[data-field="reaction-bubble"]');
    const body = layer.querySelector('[data-field="bubble-text"]');
    const marker = layer.querySelector('[data-field="bubble-marker"]');
    const pager = layer.querySelector('[data-field="bubble-pager"]');
    const expand = layer.querySelector(".slai-pet-bubble-expand");
    const pageText = activeBubble.pages[activeBubble.page] || "";
    body.textContent = pageText;
    marker.textContent = bubbleLabels[activeBubble.variant] || "";
    marker.hidden = !marker.textContent;
    bubble.className = `slai-pet-head-bubble is-${activeBubble.variant}`;
    pager.hidden = activeBubble.pages.length <= 1;
    pager.querySelector('[data-field="bubble-page-label"]').textContent = `${activeBubble.page + 1} / ${activeBubble.pages.length}`;
    pager.querySelector('[data-page="previous"]').disabled = activeBubble.page === 0;
    pager.querySelector('[data-page="next"]').disabled = activeBubble.page >= activeBubble.pages.length - 1;
    expand.hidden = pageText.length <= 60;
    expand.textContent = "展开";
  }

  function enqueueBubble(panel, layer, item) {
    const entry = {
      ...item,
      panel,
      layer,
      sequence: ++bubbleSequence,
      createdAt: Date.now(),
      pages: semanticPages(item.text),
      page: 0,
    };
    if (activeBubble && entry.priority > activeBubble.priority) {
      if (activeBubble.variant === "speech") bubbleQueue.push({ ...activeBubble, createdAt: Date.now(), page: 0 });
      window.clearTimeout(speechHideTimer);
      activeBubble = null;
    }
    bubbleQueue.push(entry);
    bubbleQueue.sort((left, right) => right.priority - left.priority || left.sequence - right.sequence);
    while (bubbleQueue.length > BUBBLE_QUEUE_LIMIT) bubbleQueue.pop();
    pumpBubble(panel, layer);
  }

  function pumpBubble(panel, layer) {
    if (activeBubble) return;
    const now = Date.now();
    while (bubbleQueue.length && now - bubbleQueue[0].createdAt > BUBBLE_MAX_AGE_MS) bubbleQueue.shift();
    const next = bubbleQueue.shift();
    if (!next) return;
    activeBubble = next;
    renderActiveBubble(layer);
    const canvas = positionReactionLayer(layer);
    layer.classList.add("is-visible");
    panel.classList.toggle("is-reacting", next.variant === "reaction");
    followBubble(layer);
    window.clearTimeout(speechHideTimer);
    speechHideTimer = window.setTimeout(() => {
      activeBubble = null;
      layer.classList.remove("is-visible");
      panel.classList.remove("is-reacting");
      canvas?.classList.remove("slai-pet-live2d-reacting");
      pumpBubble(panel, layer);
    }, next.duration);
  }

  function followBubble(layer) {
    window.cancelAnimationFrame(anchorFrame);
    const tick = () => {
      if (!layer.classList.contains("is-visible")) return;
      positionReactionLayer(layer);
      anchorFrame = window.requestAnimationFrame(tick);
    };
    anchorFrame = window.requestAnimationFrame(tick);
  }

  function showSpeech(panel, layer, message) {
    const text = String(message.text || "").trim();
    if (!text) return;
    rememberSpeech(message);
    enqueueBubble(panel, layer, {
      text: message.truncated ? `${text}…` : text,
      variant: message.bubble_type || "speech",
      priority: message.bubble_type === "proactive" ? 2 : 1,
      duration: Math.min(SPEECH_MAX_MS, SPEECH_BASE_MS + text.length * SPEECH_PER_CHAR_MS),
    });
  }

  function emitParticles(layer, particleName, count = 9) {
    const glyph = particleGlyphs[particleName];
    if (!glyph) return;
    for (let index = 0; index < (reducedMotion ? 3 : count); index += 1) {
      const particle = node("span", `slai-pet-fish-particle is-${particleName}`, glyph);
      particle.style.setProperty("--pet-particle-x", `${(Math.random() - 0.5) * 210}px`);
      particle.style.setProperty("--pet-particle-delay", `${index * 45}ms`);
      layer.append(particle);
      window.setTimeout(() => particle.remove(), 1800);
    }
  }

  function playTimelineStage(layer, stage, render) {
    if (stage.motion) {
      const motion = (live2dCapabilities?.motions || []).find((item) => String(item.group).toLowerCase() === String(stage.motion).toLowerCase());
      if (motion) applyLive2dRender({ motion, expression: null }, stage.duration_ms);
      else applyLive2dRender(render, stage.duration_ms);
    } else if (stage.expression) {
      applyLive2dRender({ expression: { name: expressionNameFromLabel(stage.expression) } }, stage.duration_ms);
    }
    if (stage.sound) playReactionSound(stage.sound);
    if (stage.particle) emitParticles(layer, stage.particle);
    const effects = document.querySelector('[data-field="stage-effects"]');
    if (effects && stage.screen_effect) {
      effects.dataset.effect = stage.screen_effect;
      effects.classList.add("is-active");
      window.setTimeout(() => effects.classList.remove("is-active"), Math.max(180, stage.duration_ms));
    }
  }

  function playReaction(panel, layer, eventId, reaction, render) {
    if (!reaction || !rememberReaction(eventId)) return;
    const duration = Number(reaction.duration_ms) || 3200;
    reactionEndAt = Date.now() + duration;
    const nativeMode = applyLive2dRender(renderPlanFor(reaction, render), duration);
    const timeline = Array.isArray(reaction.timeline) && reaction.timeline.length
      ? reaction.timeline
      : [{ start_ms: 0, duration_ms: duration, particle: reaction.particle, sound: reaction.sound }];
    timeline.forEach((stage) => window.setTimeout(() => playTimelineStage(layer, stage, render), reducedMotion ? Math.min(stage.start_ms, 120) : stage.start_ms));
    const canvas = positionReactionLayer(layer);
    canvas?.classList.add("slai-pet-live2d-reacting");
    enqueueBubble(panel, layer, {
      text: reaction.bubble || "好开心！", variant: "reaction", priority: 3, duration,
    });
    setMessage(panel, reaction.bubble || "小光做出了回应");
    window.dispatchEvent(new CustomEvent("slai-pet-reaction", {
      detail: { eventId, reaction, render: render || null, nativeMode, timeline },
    }));
  }

  function showStateChanges(layer, eventId, changes, experienceGranted) {
    if (eventId && seenDeltaIds.has(eventId)) return;
    if (eventId) {
      seenDeltaIds.add(eventId);
      if (seenDeltaIds.size > 200) seenDeltaIds.delete(seenDeltaIds.values().next().value);
    }
    const deltaLayer = layer.querySelector('[data-field="deltas"]');
    if (!deltaLayer) return;
    const names = { energy: "精力", mood: "心情", health: "健康", cleanliness: "清洁", intimacy: "亲密", maturity: "成熟" };
    const entries = [];
    Object.entries(changes || {}).forEach(([key, change]) => {
      let delta = Number(change?.delta);
      if (!Number.isFinite(delta) || delta === 0) return;
      const label = key === "hunger" ? "饱腹" : names[key];
      if (!label || key === "experience") return;
      if (key === "hunger") delta = -delta;
      entries.push(`${label} ${delta > 0 ? "+" : ""}${Math.round(delta * 10) / 10}`);
    });
    if (Number(experienceGranted) > 0) entries.push(`经验 +${experienceGranted}`);
    deltaLayer.replaceChildren(...entries.map((text, index) => {
      const chip = node("span", "slai-pet-delta", text);
      chip.style.setProperty("--pet-delta-delay", `${index * 80}ms`);
      return chip;
    }));
    if (entries.length) window.setTimeout(() => deltaLayer.replaceChildren(), 2600);
  }

  function celebrateLevelUp(panel, layer, payload) {
    const level = Number(payload.level || payload.growth?.level || 1);
    const effects = document.querySelector('[data-field="stage-effects"]');
    if (effects) { effects.dataset.effect = "level-up"; effects.classList.add("is-active"); }
    emitParticles(layer, "star", 16);
    enqueueBubble(panel, layer, {
      text: `升级啦！小光现在是 Lv.${level}，新的光芒被点亮了！`,
      variant: "proactive", priority: 2, duration: 5200,
    });
    panel.classList.add("is-level-up");
    window.setTimeout(() => panel.classList.remove("is-level-up"), 2800);
  }

  async function loadState(panel) {
    const response = await fetch("/api/pet/state?user_id=default", { cache: "no-store" });
    if (!response.ok) throw new Error(`状态接口返回 ${response.status}`);
    const payload = await response.json();
    render(panel, payload);
    return payload;
  }

  function actionButtons(panel) {
    return [...panel.querySelectorAll("[data-action]")].filter(
      (button) => button.dataset.action !== "refresh" && button.dataset.action !== "sound",
    );
  }

  async function runPetAction(panel, reactionLayer, actionName) {
    const action = petActions[actionName];
    if (!action) return;
    const buttons = actionButtons(panel);
    buttons.forEach((button) => {
      button.disabled = true;
    });
    setMessage(panel, action.busy);
    try {
      const response = await fetch(action.path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          user_id: "default",
          ...action.body,
          // A fresh id per click: retries of the same click stay idempotent
          // server side, but a new click is a new intent.
          request_id: `ui-${actionName}-${Date.now()}-${Math.random().toString(16).slice(2)}`,
        }),
      });
      if (!response.ok) throw new Error(`接口返回 ${response.status}`);
      const result = await response.json();
      if (currentProfile && result.state) applyStateSnapshot(panel, result.state, result.growth);
      showStateChanges(reactionLayer, result.event_id, result.changes, result.growth?.last_experience_source?.amount);
      playReaction(panel, reactionLayer, result.event_id, result.reaction, result.render);
      setMessage(panel, result.message);
      loadWorld(panel);
    } catch (error) {
      setMessage(panel, `操作失败：${error.message}`, true);
    } finally {
      buttons.forEach((button) => {
        button.disabled = false;
      });
    }
  }

  function connectEventStream(panel, reactionLayer) {
    window.clearTimeout(reconnectTimer);
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${protocol}//${window.location.host}/api/pet/events?user_id=default`;
    eventSocket = new WebSocket(url);

    eventSocket.addEventListener("open", () => {
      reconnectAttempt = 0;
    });
    eventSocket.addEventListener("message", (event) => {
      let payload;
      try {
        payload = JSON.parse(event.data);
      } catch (_) {
        return;
      }
      if (payload.type === "pet_events_ready") {
        loadState(panel).catch((error) => setMessage(panel, `状态读取失败：${error.message}`, true));
      } else if (payload.type === "pet_state_changed" && payload.state) {
        applyStateSnapshot(panel, payload.state);
        showStateChanges(reactionLayer, payload.event_id, payload.changes, payload.experience_granted);
        setMessage(panel, "真实状态已同步");
        loadWorld(panel);
      } else if (payload.type === "pet_reaction") {
        playReaction(panel, reactionLayer, payload.event_id, payload.reaction, payload.render);
      } else if (payload.type === "pet_growth_changed" && payload.growth) {
        loadState(panel).catch(() => {});
      } else if (payload.type === "pet_leveled_up") {
        celebrateLevelUp(panel, reactionLayer, payload);
      } else if (payload.type === "pet_memory_candidate_created") {
        loadMemories();
        enqueueBubble(panel, reactionLayer, {
          text: "我整理出一条想记住的事，等你到“共同记忆”里确认哦。",
          variant: "memory", priority: 2, duration: 6200,
        });
      } else if (["pet_memory_created", "pet_memory_updated", "pet_memory_deleted"].includes(payload.type)) {
        loadMemories();
      } else if (payload.type === "pet_artifact_created") {
        loadArtifacts();
        enqueueBubble(panel, reactionLayer, {
          text: "作品已经真实保存好啦，可以在“作品 Skill”里打开。",
          variant: "proactive", priority: 2, duration: 6200,
        });
      } else if (payload.type === "pet_speech") {
        showSpeech(panel, reactionLayer, payload);
      }
    });
    eventSocket.addEventListener("close", () => {
      const delay = Math.min(10000, 1000 * (2 ** reconnectAttempt));
      reconnectAttempt += 1;
      reconnectTimer = window.setTimeout(() => connectEventStream(panel, reactionLayer), delay);
    });
    eventSocket.addEventListener("error", () => eventSocket.close());
  }

  window.addEventListener("DOMContentLoaded", () => {
    const panel = createPanel();
    const reactionLayer = createReactionLayer();
    drawerPanel = createDrawer();
    let drawerWasOpen = false;
    try {
      drawerWasOpen = window.localStorage.getItem("slai-pet-drawer-open") === "true";
    } catch (_) {
      drawerWasOpen = false;
    }
    if (drawerWasOpen) toggleDrawer(null, true);
    loadRecentSpeech();
    loadMemories();
    loadArtifacts();
    loadWorld(panel);
    // The world moves on its own: a slow tick is enough for phase changes.
    worldTimer = window.setInterval(() => loadWorld(panel), 60000);
    window.addEventListener("resize", () => {
      if (reactionLayer.classList.contains("is-visible")) positionReactionLayer(reactionLayer);
    });
    Object.keys(petActions).forEach((actionName) => {
      const button = panel.querySelector(`[data-action="${actionName}"]`);
      if (button) {
        button.addEventListener("click", () => runPetAction(panel, reactionLayer, actionName));
      }
    });
    panel.querySelector('[data-action="refresh"]').addEventListener("click", () => loadState(panel).catch((error) => setMessage(panel, `状态读取失败：${error.message}`, true)));
    loadState(panel).catch((error) => setMessage(panel, `状态读取失败：${error.message}`, true));
    connectEventStream(panel, reactionLayer);
    window.setInterval(() => loadState(panel).catch(() => {}), 60000);
  });

  window.addEventListener("beforeunload", () => {
    window.clearTimeout(reconnectTimer);
    window.clearTimeout(speechHideTimer);
    window.clearTimeout(expressionRestoreTimer);
    window.clearTimeout(sleepIdleTimer);
    bubbleAnchorObserver?.disconnect();
    window.cancelAnimationFrame(anchorFrame);
    window.clearInterval(worldTimer);
    eventSocket?.close();
  });
})();
