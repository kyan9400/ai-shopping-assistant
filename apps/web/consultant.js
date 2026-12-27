"use strict";
const api = "/api/v1/consult",
  sample = "Для разработки до 120 000 рублей, 32 ГБ, до 1,6 кг";
const trial = new URLSearchParams(location.search).get("trial") === "1";
let variant = "";
const mobile = matchMedia("(max-width: 900px)"),
  dialog = $("dialog"),
  log = $("#messages"),
  view = $("#view"),
  input = $("#query");
let items = [],
  active,
  timer,
  account = {},
  thread = null,
  loading = true;
const rub = (n) => (n / 100).toLocaleString("ru-RU") + " ₽";
const ram = (x) => (x.ram_gb ? x.ram_gb + " ГБ" : "Память неизвестна");
const weight = (x) => (x.weight_g ? x.weight_g + " г" : "Вес неизвестен");
function add(parent, tag, text, cls = "") {
  const e = document.createElement(tag);
  e.className = cls;
  e.textContent = text;
  parent.append(e);
  return e;
}
function chat(open) {
  const overlay =
    open && mobile.matches && !document.body.classList.contains("plain");
  $("#chat").classList.toggle("open", overlay);
  for (const el of [view, $("header"), $("#launcher")]) el.inert = overlay;
  if (open) input.focus();
  else if (mobile.matches) $("#launcher").focus();
}
mobile.onchange = () => chat(false);
document.onkeydown = (e) => {
  if (
    e.key === "Escape" &&
    !dialog.open &&
    $("#chat").classList.contains("open")
  )
    chat(false);
};
function say(text, cls = "") {
  const p = add(log, "p", text, cls);
  log.scrollTop = log.scrollHeight;
  return p;
}
function controls() {
  const human = thread && thread.status !== "bot";
  $(".quick").hidden = !!human;
  $(".chatTop strong").textContent = human ? "Оператор" : "ИИ-помощник";
  $(".chatTop small").textContent = human
    ? thread.status === "waiting"
      ? "Ожидаем ответа"
      : "На связи"
    : account.profile
      ? "История сохраняется"
      : "Гостевой режим";
  $("#handoff").textContent = human ? "К помощнику" : "Оператор";
  $("#favorites").textContent =
    "Избранное" +
    (account.favorites?.length ? " · " + account.favorites.length : "");
  $("#profile").textContent = account.profile?.name || "Мой профиль";
  for (const b of document.querySelectorAll(
    ".tools button,#profile,.save,.rating",
  ))
    b.disabled = loading || !!active;
  $('[data-a="clear"]').disabled = loading || !!(account.profile && active);
  document
    .querySelectorAll(
      '#send button,.quick button,[data-a="compare"],[data-a="sample"]',
    )
    .forEach(
      (b) =>
        (b.disabled =
          loading ||
          !!active ||
          (b.dataset.a === "compare" && (items.length < 2 || human))),
    );
}
function home() {
  items = [];
  log.replaceChildren();
  delete log.dataset.mode;
  say(
    "Расскажите, для чего нужен ноутбук. Укажите бюджет, объём памяти и допустимый вес. Я проверю наличие и сравню варианты.",
  );
  view.innerHTML =
    '<div class="intro">' +
    laptop(0) +
    '<h1>Какой ноутбук вам подойдёт?</h1><p>Задайте вопрос в чате или начните с примера. Каждую рекомендацию можно проверить по карточке товара.</p><button class="primary" data-a="sample">Для разработки до 120 000 ₽ · 32 ГБ · до 1,6 кг</button></div>';
  if (trial)
    $(".intro p").textContent =
      "Укажите задачу, цену, вес и объём памяти или начните с примера.";
  controls();
}
function render(data, historical = false) {
  items = data.items;
  view.innerHTML = '<h1></h1><div class="tags"></div><div class="cards"></div>';
  $("h1").textContent = items.length
    ? "Ваша подборка"
    : "Нет подходящих ноутбуков";
  const f = data.filters;
  for (const tag of [
    f.max_price_minor && "до " + rub(f.max_price_minor),
    f.min_ram_gb && "от " + f.min_ram_gb + " ГБ",
    f.max_weight_g && "до " + f.max_weight_g + " г",
  ])
    if (tag) add($(".tags"), "span", tag);
  if (historical) add($(".tags"), "span", "Из истории · проверьте цену");
  if (data.personalized) add($(".tags"), "span", "Учтено избранное");
  if (!items.length)
    add(
      view,
      "p",
      trial
        ? "Попробуйте изменить условия поиска."
        : "Измените условия в чате или очистите диалог.",
    );
  items.forEach((x, i) => {
    const card = add($(".cards"), "article", "");
    card.innerHTML =
      '<div class="art"><span class="stock">В наличии</span>' +
      laptop(i) +
      '</div><div class="info"></div>';
    const box = card.lastElementChild;
    add(box, "small", "[" + (i + 1) + "] · " + x.sku);
    add(box, "h2", x.title);
    const spec = add(box, "div", "", "spec");
    spec.innerHTML = icon("chip") + ram(x) + icon("weight") + weight(x);
    add(box, "strong", rub(x.price_minor), "price");
    if (historical) card.querySelector(".stock").textContent = "Из истории";
    const save = add(
      box,
      "button",
      account.favorites?.includes(x.sku) ? "♥ В избранном" : "♡ В избранное",
      "save",
    );
    save.dataset.sku = x.sku;
    save.setAttribute(
      "aria-pressed",
      String(!!account.favorites?.includes(x.sku)),
    );
    save.onclick = () => toggleFavorite(x.sku);
    add(box, "button", "Проверить цену и открыть", "outline").onclick = () =>
      inspect(x);
  });
}
async function request(path, body, signal) {
  const r = await fetch(api + path, {
    method: body ? "POST" : "DELETE",
    headers: {
      "X-Shop-Request": "1",
      "Content-Type": "application/json",
      ...(trial ? { "X-Shop-Experiment": "1" } : {}),
    },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok) throw new Error((await r.json()).message);
  return r;
}
const problem = (e) =>
  e.constructor === Error
    ? e.message
    : "Не удалось связаться с магазином. Повторите запрос.";
let inspection = 0;
async function inspect({ sku, version, price_minor }) {
  const seq = ++inspection;
  dialog.innerHTML =
    '<h2 id="modalTitle">Проверяю предложение…</h2><section></section><button class="outline">Закрыть</button>';
  $("dialog button").onclick = () => dialog.close();
  dialog.showModal();
  const box = $("dialog section");
  try {
    const x = await (
      await request(
        (thread ? "/chats/" + thread.id : "") + "/check",
        { sku, version, price_minor },
        AbortSignal.timeout(8000),
      )
    ).json();
    if (seq !== inspection) return;
    $("#modalTitle").textContent = x.title;
    add(box, "p", x.sku + " · " + rub(x.price_minor) + " · В наличии");
    add(box, "p", ram(x) + " · " + weight(x));
    add(
      box,
      "p",
      "Каталог №" +
        x.version +
        " · Проверено " +
        new Date(x.confirmed_at).toLocaleString("ru-RU"),
    );
    add(box, "p", "Учебный адрес товара").append(
      document.createElement("br"),
      x.url,
    );
  } catch (e) {
    if (seq === inspection) $("#modalTitle").textContent = problem(e);
  }
}
function receive(block) {
  const [kind, payload] = block.split("\ndata: "),
    d = JSON.parse(payload);
  switch (kind) {
    case "event: status":
      $("#progress").textContent = d.text;
      break;
    case "event: products":
      render(d);
      break;
    case "event: answer": {
      const p = say(d.text);
      p.append(document.createElement("br"));
      for (const c of d.citations) {
        const x = items[c.number - 1],
          b = add(p, "button", "[" + c.number + "] " + c.sku, "cite");
        b.title =
          "Проверить источник · " + x.title + " · каталог №" + c.version;
        b.onclick = () => inspect(x);
      }
      log.scrollTop = log.scrollHeight;
      break;
    }
    case "event: notice":
      say(d.text);
      break;
    case "event: error":
      throw new Error(d.text);
    case "event: done":
      if (d.id && thread) {
        thread.revision = d.revision;
        ratingButton(d.id);
      }
      log.dataset.mode = d.mode;
      break;
  }
}
async function ask(text) {
  if (loading || active || !text.trim() || (trial && !variant)) return;
  if (trial && variant === "C") document.body.classList.remove("plain");
  if (trial) $("#trialError").textContent = "";
  chat(true);
  input.value = "";
  delete log.dataset.mode;
  say(text, "user");
  const ctrl = (active = new AbortController());
  controls();
  clearTimeout(timer);
  if (!account.profile) timer = setTimeout(clear, 1800000);
  try {
    if (account.profile && !thread) await createThread();
    if (thread && thread.status !== "bot") {
      await call("/chats/" + thread.id + "/send", "POST", {
        text,
        revision: thread.revision,
      });
      await restore(thread.id);
      return;
    }
    const r = await request(
      thread ? "/chats/" + thread.id + "/turn" : "",
      thread ? { text, revision: thread.revision } : { text },
      AbortSignal.any([ctrl.signal, AbortSignal.timeout(20000)]),
    );
    let buf = "";
    for await (const part of r.body.pipeThrough(new TextDecoderStream())) {
      if (active !== ctrl) return;
      buf += part;
      const blocks = buf.split("\n\n");
      buf = blocks.pop();
      blocks.forEach(receive);
    }
    if (!log.dataset.mode) throw new Error("Ответ прерван. Повторите запрос.");
  } catch (e) {
    if (active === ctrl) {
      input.value = text;
      if (trial) $("#trialError").textContent = problem(e);
      say(problem(e));
    }
  } finally {
    if (active === ctrl) {
      active = null;
      $("#progress").textContent = "";
      controls();
    }
  }
}
async function clear() {
  if (account.profile) {
    if (thread) confirmRemoval(false);
    else home();
    return;
  }
  active?.abort();
  clearTimeout(timer);
  dialog.close();
  input.value = "";
  $("#progress").textContent = "";
  const ctrl = (active = new AbortController());
  home();
  try {
    await request("", undefined, AbortSignal.timeout(6000));
  } catch {
    if (active !== ctrl) return;
    say("Сервер не подтвердил очистку. Повторите сброс.");
    return;
  }
  if (active === ctrl) {
    active = null;
    controls();
  }
}
$("#send").onsubmit = (e) => {
  e.preventDefault();
  ask(input.value);
};
document.onclick = (e) => {
  const a = e.target.closest("[data-a]")?.dataset.a;
  if (a === "clear") clear();
  if (a === "openChat" || a === "closeChat") chat(a === "openChat");
  const text = {
    sample,
    cheap: "До 110 000 ₽",
    light: "До 1,5 кг",
    compare: "Сравни первые два",
  }[a];
  if (text) ask(text);
};
home();
