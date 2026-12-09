const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const byId = id => document.getElementById(id);
const state = {
  data: null,
  query: "",
  observer: null,
  cards: [],
};

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function errorText(error, fallback) {
  const message = String(error?.message || "").trim();
  if (!message || /^Plugin GET request failed\.$/.test(message)) return fallback;
  return message;
}

function showError(message) {
  byId("error").textContent = message;
  byId("error").hidden = false;
}

function clearError() {
  byId("error").hidden = true;
}

function settingValue(label, value) {
  const item = element("li");
  item.append(element("span", label), element("strong", value));
  return item;
}

function runtimeStat(label, value, note) {
  const card = element("div", null, "runtime-stat");
  card.append(
    element("span", label),
    element("strong", value),
    element("small", note || ""),
  );
  return card;
}

function renderRuntime(data) {
  const settings = data.settings;
  const resources = data.resources || [];
  const ffmpeg = data.ffmpeg || {};
  const availableResources = resources.filter(item => item.available).length;
  byId("version-badge").textContent = `v${data.plugin_version || "—"}`;
  byId("summary").textContent =
    `${resources.length ? `资源 ${availableResources}/${resources.length}` : "资源状态已读取"} · ` +
    `${ffmpeg.available ? `FFmpeg ${ffmpeg.version || "可用"}` : "FFmpeg 不可用"} · ` +
    `${settings.max_concurrent_tasks} 个并发处理名额`;
  byId("runtime-stats").replaceChildren(
    runtimeStat(
      "输出方式",
      settings.send_mode,
      settings.send_mode === "作为文件发送"
        ? "保留原始文件，适合大图或避免压缩"
        : "QQ 动图超过 10 MiB 时自动重新编码",
    ),
    runtimeStat(
      "视频默认值",
      `${settings.default_width}px · ${settings.default_fps}fps`,
      `最大宽度 ${settings.max_width}px`,
    ),
    runtimeStat(
      "FFmpeg",
      ffmpeg.available ? "可用" : "不可用",
      ffmpeg.available
        ? (ffmpeg.fps_mode_supported ? "已确认 -fps_mode 支持" : "未确认 -fps_mode 支持")
        : ffmpeg.reason,
    ),
    runtimeStat(
      "输入与任务",
      `≤ ${settings.max_size_mb} MiB`,
      `单任务超时 ${settings.task_timeout_seconds} 秒`,
    ),
  );

  byId("output-settings").replaceChildren(
    settingValue("表情输出", settings.send_mode),
    settingValue("QQ 头像补位", settings.enable_at_avatar ? "允许" : "关闭"),
    settingValue("像素化默认值", `-p ${settings.default_pixel_p}`),
    settingValue("并发名额", String(settings.max_concurrent_tasks)),
    settingValue("设置来源", "插件齿轮（本页只读）"),
  );

  byId("resource-list").replaceChildren(...resources.map(item => {
    const row = element("li");
    const name = element("span", null, "resource-name");
    name.append(
      element("i", null, item.available ? "resource-dot" : "resource-dot missing"),
      element("span", item.label),
    );
    row.append(
      name,
      element(
        "strong",
        item.available
          ? `${item.frame_count} 帧 / ${item.source === "installed" ? "本机" : "兜底"}`
          : "缺失",
      ),
    );
    return row;
  }));
}

function findMissingDetail(data, missing) {
  if (missing === "ffmpeg") {
    return {
      text: "此命令需要 FFmpeg 与 -fps_mode 支持。",
      url: data.ffmpeg?.install_url || "https://ffmpeg.org/download.html",
      label: "FFmpeg 安装",
    };
  }
  const resource = (data.resources || []).find(item => item.key === missing);
  return resource
    ? {
      text: `${resource.install} 缺少 ${resource.required}。`,
      url: resource.install_url,
      label: "安装说明",
    }
    : { text: `缺少运行依赖：${missing}。`, url: null, label: "" };
}

function missingNote(data, command) {
  if (command.runtime_available !== false) return null;
  const details = (command.missing || []).map(key => findMissingDetail(data, key));
  const note = element("div", null, "missing-note");
  note.append(element("p", details.map(item => item.text).join(" ")));
  const link = details.find(item => item.url);
  if (link) {
    const anchor = element("a", link.label, "install-link");
    anchor.href = link.url;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    note.append(anchor);
  }
  return note;
}

function armPreview(card, command) {
  const image = card.querySelector("[data-preview-poster]");
  const button = card.querySelector(".play-button");
  if (!image || !button || image.dataset.loaded === "1") return;
  image.dataset.loaded = "1";
  image.src = command.poster;
  button.disabled = false;
  button.textContent = "播放";
}

function setupPreview(card, command) {
  if (!command.preview || !command.poster) {
    card.append(element("div", "此命令没有分发示例图", "preview-placeholder"));
    return;
  }

  const frame = element("div", null, "preview-frame");
  const image = element("img");
  image.alt = `${command.title}示例封面`;
  image.dataset.previewPoster = "1";
  const button = element("button", "等待加载", "play-button");
  button.type = "button";
  button.disabled = true;
  button.setAttribute("aria-label", `播放${command.title}示例`);
  button.addEventListener("click", () => {
    frame.classList.add("loading");
    button.disabled = true;
    image.onload = () => {
      frame.classList.remove("loading");
      button.disabled = false;
      button.textContent = "重播";
      image.alt = `${command.title}动图示例`;
    };
    image.onerror = () => {
      frame.classList.remove("loading");
      button.disabled = false;
      button.textContent = "重试";
      showError(`${command.title}示例动图加载失败，请刷新页面重试。`);
    };
    image.src = `${command.preview}?v=${Date.now()}`;
  });
  frame.append(image, button);
  card.append(frame);
  state.observer?.observe(image);
  state.cards.push({ type: "preview", image, command });
}

async function copyInvocation(command, button) {
  const value = command.invocation;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value);
    } else {
      const helper = element("textarea");
      helper.value = value;
      helper.setAttribute("readonly", "");
      helper.style.position = "fixed";
      helper.style.opacity = "0";
      document.body.append(helper);
      helper.select();
      if (!document.execCommand("copy")) throw new Error("copy failed");
      helper.remove();
    }
    byId("copy-notice").textContent = `已复制：${value}`;
    button.textContent = "已复制";
    setTimeout(() => { button.textContent = "复制"; }, 1500);
    clearError();
  } catch {
    showError("浏览器未允许写剪贴板，请选择命令文字手动复制。");
  }
}

function buildCard(data, command) {
  const card = element("article", null, "command-card");
  if (command.runtime_available === false) card.classList.add("missing-resource");
  const searchText = [
    command.title,
    command.command,
    command.invocation,
    command.input,
    command.output,
    ...(command.badges || []),
    ...(command.parameters || []).flatMap(item => [
      item.flag,
      item.example,
      item.description,
    ]),
  ].join(" ").toLocaleLowerCase("zh-CN");
  card.dataset.search = searchText;

  const head = element("div", null, "card-head");
  head.append(
    element("h3", command.title),
    element(
      "span",
      command.runtime_available === false ? "缺少依赖" : "可复制",
      `runtime-badge ${command.runtime_available === false ? "missing" : "ok"}`,
    ),
  );
  card.append(head);
  setupPreview(card, command);

  const body = element("div", null, "card-body");
  const badges = element("div", null, "badges");
  badges.append(...(command.badges || []).map((text, index) => element(
    "span",
    text,
    `badge ${index === 1 ? "warm" : ""}`,
  )));
  body.append(badges, element("p", command.input, "card-input"));

  const line = element("div", null, "command-line");
  line.append(element("code", command.invocation));
  const copy = element("button", "复制", "copy-button");
  copy.type = "button";
  copy.setAttribute("aria-label", `复制命令：${command.invocation}`);
  copy.addEventListener("click", () => copyInvocation(command, copy));
  line.append(copy);
  body.append(line);

  if (command.parameters?.length) {
    const details = element("details", null, "parameters");
    details.append(element("summary", `可选参数 ${command.parameters.length} 项`));
    const list = element("ul");
    list.append(...command.parameters.map(parameter => {
      const item = element("li");
      item.append(
        element("code", `${parameter.flag}${parameter.example ? ` ${parameter.example}` : ""}`),
        element("span", parameter.description),
      );
      return item;
    }));
    details.append(list);
    body.append(details);
  }

  const warning = missingNote(data, command);
  if (warning) body.append(warning);

  const output = element(
    "p",
    `输出：${command.output} · 当前按「${data.settings.send_mode}」发送`,
    "output-note",
  );
  body.append(output);
  card.append(body);
  return card;
}

function renderGroups(data) {
  state.observer?.disconnect();
  state.cards = [];
  state.observer = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const card = state.cards.find(item => item.image === entry.target);
      if (card) armPreview(entry.target.closest(".command-card"), card.command);
      state.observer.unobserve(entry.target);
    }
  }, { rootMargin: "100px 0px" });

  const groupNodes = (data.groups || []).map(group => {
    const section = element("section", null, "command-group");
    section.dataset.group = group.id;
    const head = element("div", null, "group-head");
    const copy = element("div");
    copy.append(element("h2", group.title), element("p", group.description));
    head.append(copy, element("span", `${group.commands.length} 条`, "badge"));
    const grid = element("div", null, "command-grid");
    grid.append(...group.commands.map(command => buildCard(data, command)));
    section.append(head, grid);
    return section;
  });
  byId("groups").replaceChildren(...groupNodes);
  filterCards();
}

function filterCards() {
  const terms = state.query
    .trim()
    .toLocaleLowerCase("zh-CN")
    .split(/\s+/)
    .filter(Boolean);
  let visible = 0;
  let total = 0;

  for (const group of document.querySelectorAll(".command-group")) {
    let groupVisible = 0;
    for (const card of group.querySelectorAll(".command-card")) {
      total += 1;
      const match = terms.every(term => card.dataset.search.includes(term));
      card.hidden = !match;
      if (match) {
        visible += 1;
        groupVisible += 1;
      }
    }
    group.hidden = groupVisible === 0;
  }

  byId("empty").hidden = visible > 0 || total === 0;
  byId("filter-summary").textContent = state.data
    ? `显示 ${visible} / ${total} 条命令`
    : "";
}

async function load() {
  clearError();
  byId("refresh").disabled = true;
  byId("summary").textContent = "正在读取模板和运行能力…";
  try {
    const data = await bridge.apiGet("gif-guide/status");
    state.data = data;
    renderRuntime(data);
    renderGroups(data);
  } catch (error) {
    byId("summary").textContent = "无法读取 GIF 模板状态";
    showError(errorText(error, "读取失败，请确认插件已启用并从扩展页面打开。"));
  } finally {
    byId("refresh").disabled = false;
  }
}

byId("refresh").addEventListener("click", load);
byId("search").addEventListener("input", event => {
  state.query = event.target.value;
  filterCards();
});

try {
  await bridge.ready();
  await load();
} catch {
  byId("summary").textContent = "无法连接 AstrBot";
  showError("页面桥接未就绪，请重新打开扩展页面。");
}
