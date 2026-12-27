"use strict";
const products = [
  ["Север", 32, 1450, 114900],
  ["Вектор", 32, 1600, 120000],
  ["Спектр", 64, 1500, 120001],
  ["Маяк", 16, 1280, 99900],
  ["Орбита", 32, 1350, 109900],
  ["Искра", 32, null, 104900],
].map(([name, ram, g, p], id) => ({
  name,
  ram,
  g,
  p,
  id,
  sku: "А0" + (id + 1),
  stock: id !== 4,
}));
const num = (n) => n.toLocaleString("ru-RU"),
  rub = (n) => num(n) + " ₽",
  kg = (g) => (g ? num(g / 1000) + " кг" : "Нет данных");
const initial = { p: 120000, ram: 32, g: 1600 };
let f = { ...initial },
  page = "shop",
  selected = [0, 1],
  metrics = { requests: 1, empty: 0, compare: 0, opens: 0 },
  clicks = products.map(() => 0),
  timer;
const list = () =>
  products
    .filter(
      (x) =>
        x.stock &&
        (!f.g || (x.g && x.g <= f.g)) &&
        x.ram >= f.ram &&
        (!f.p || x.p <= f.p),
    )
    .sort((a, b) => a.p - b.p);
const label = () =>
  [
    f.p && "До " + rub(f.p),
    f.ram && "От " + f.ram + " ГБ",
    f.g && "До " + kg(f.g),
  ].filter(Boolean);
const view = $("#view"),
  chat = $("#chat"),
  dialog = $("dialog");
function say(text, user = false) {
  const el = document.createElement("p");
  el.className = user ? "user" : "reply";
  el.textContent = text;
  $("#messages").append(el);
  $("#messages").scrollTop = $("#messages").scrollHeight;
}
say("Какой ноутбук вы ищете?");
say(
  "Для разработки. До 120 000 ₽, минимум 32 ГБ памяти и не тяжелее 1,6 кг.",
  true,
);
say(
  "Нашёл два подходящих ноутбука. У обоих 32 ГБ памяти. «Север» легче на 150 г и дешевле на 5 100 ₽.",
);
function toggleButton(x) {
  let yes = selected.includes(x.id);
  return `<button data-a="toggle" data-id="${x.id}" aria-pressed="${yes}" aria-label="В сравнении, ${x.name}" class="select">${yes ? icon("check") : ""}</button>`;
}
const detail = (x) =>
  `<button class="outline" data-a="detail" data-id="${x.id}">Подробнее ${icon("arrow")}</button>`;
function card(x) {
  return `<article><div class="art"><span class="stock">В наличии</span>${toggleButton(x)}${laptop(x.id)}</div><div class="info"><small>Ноутбук · ${x.sku}</small><h2>${x.name}</h2><div class="spec">${icon("chip")}${x.ram} ГБ ${icon("weight")}${kg(x.g)}</div><strong class="price">${rub(x.p)}</strong>${detail(x)}</div></article>`;
}
function compare() {
  const items = products.filter((x) => selected.includes(x.id));
  if (items.length < 2)
    return '<p class="panel">Выберите два ноутбука с помощью отметок на карточках.</p>';
  const [a, b] = items;
  const diff = (k, u) =>
    a[k] && b[k] && a[k] !== b[k]
      ? "«" +
        (a[k] < b[k] ? a : b).name +
        "» " +
        u +
        num(Math.abs(a[k] - b[k])) +
        (k === "g" ? " г." : " ₽.")
      : "";
  return `<p class="note">${diff("p", "дешевле на ")} ${diff("g", "легче на ")}</p><div class="panel compare"><div class="pair">${items.map((x) => "<div>" + laptop(x.id) + "<h2>" + x.name + "</h2></div>").join("")}</div>
 ${[
   ["Цена", (x) => rub(x.p)],
   ["Оперативная память", (x) => x.ram + " ГБ"],
   ["Вес", (x) => kg(x.g)],
 ]
   .map(
     ([title, fn]) =>
       '<div class="row"><small>' +
       title +
       '</small><div class="pair">' +
       items.map((x) => "<strong>" + fn(x) + "</strong>").join("") +
       "</div></div>",
   )
   .join("")}<div class="pair">${items.map(detail).join("")}</div></div>`;
}
function admin() {
  return `<small>Текущий сеанс · учебные данные · Москва</small><div class="numbers">${["Запросы", "Без результатов", "Сравнения", "Открытия карточек"].map((s, i) => '<div class="panel">' + s + "<h2>" + Object.values(metrics)[i] + "</h2></div>").join("")}</div>
 <div class="panel"><h2>Интерес к товарам</h2><p>Открытия карточек за сеанс</p>${products.map((x) => `<div class="bar"><span>${x.name}</span><div><i style="width:${(100 * clicks[x.id]) / Math.max(...clicks, 1)}%"></i></div><strong>${clicks[x.id]}</strong></div>`).join("")}</div>
 <div class="panel"><h2>Состояние каталога</h2><p>Загружено 6 моделей · в наличии 5</p><p>А05 «Орбита» — нет в наличии. А06 «Искра» — не указан вес.</p></div>`;
}
function render() {
  const items = list(),
    shop = page === "shop";
  $("main").classList.toggle("admin", page === "admin");
  $("nav")
    .querySelectorAll("button")
    .forEach((e) =>
      e.setAttribute("aria-current", e.dataset.a === page ? "page" : "false"),
    );
  $("#count").textContent = selected.length;
  view.innerHTML = `<div class="heading"><h1 tabindex="-1">${shop ? "Ваша подборка" : page === "admin" ? "Аналитика магазина" : "Сравнение"}</h1>${page === "admin" ? "" : shop ? '<button class="outline" data-a="filters">' + icon("tune") + "Фильтры</button>" : '<button class="outline" data-a="shop">К подборке</button>'}</div>`;
  if (!shop) {
    view.innerHTML += page === "admin" ? admin() : compare();
    return;
  }
  view.innerHTML +=
    '<div class="tags">' +
    (label().length
      ? label()
          .map((s) => "<span>" + s + "</span>")
          .join("")
      : "Все доступные ноутбуки") +
    "</div>";
  view.innerHTML += items.length
    ? `<div class="cards">${items.map(card).join("")}</div>`
    : '<div class="panel"><h2>Нет подходящих ноутбуков</h2><p>Попробуйте увеличить бюджет или изменить ограничения по весу и памяти.</p><button class="primary" data-a="reset">Сбросить фильтры</button></div>';
  if (items.length > 1)
    view.innerHTML += `<div class="tray"><span>${selected.length === 2 ? "Выбраны две модели" : "Отметьте две модели"}</span><button class="primary" data-a="compare" ${selected.length !== 2 ? "disabled" : ""}>${icon("bars")}Сравнить ${selected.length === 2 ? "модели" : ""}</button></div>`;
}
function modal(title, body) {
  dialog.innerHTML =
    '<div class="heading"><h2 id="modalTitle">' +
    title +
    '</h2><button class="icon" data-a="close" aria-label="Закрыть">' +
    icon("x") +
    "</button></div>" +
    body;
  dialog.showModal();
}
function filters() {
  modal(
    "Фильтры",
    `<form id="filters">${[
      ["p", "Цена до, ₽"],
      ["ram", "Память от, ГБ"],
      ["g", "Вес до, г"],
    ]
      .map(
        ([k, s]) =>
          "<label>" +
          s +
          '<input name="' +
          k +
          '" type="number" min="1" max="9999999" value="' +
          (f[k] || "") +
          '"></label>',
      )
      .join("")}<button class="primary">Показать товары</button></form>`,
  );
}
function closeChat() {
  chat.classList.remove("open");
  chat.removeAttribute("role");
  view.inert = false;
  $("header").inert = false;
  $("#launcher").inert = false;
}
function apply(next) {
  clearTimeout(timer);
  view.removeAttribute("aria-busy");
  f = next;
  page = "shop";
  closeChat();
  const items = list();
  selected = items.slice(0, 2).map((x) => x.id);
  metrics.requests++;
  if (!items.length) metrics.empty++;
  const answer = items.length
    ? (items.length === 1 ? "Подходит " : "Подходят ") +
      items.map((x) => "«" + x.name + "»").join(", ") +
      ". Стоимость от " +
      rub(items[0].p) +
      "."
    : "Подходящих моделей нет. Остальные условия сохранил.";
  render();
  $("#status").textContent = answer;
  say(answer);
  view.scrollTop = 0;
  window.scrollTo(0, 0);
}
function message(text) {
  say(text, true);
  const s = text
    .toLowerCase()
    .replace(/(\d)\s+(?=\d)/g, "$1")
    .replaceAll(",", ".");
  if (/сравн/.test(s)) {
    navigate("compare");
    return;
  }
  if (/сброс|без огранич/.test(s)) {
    apply({ p: 0, ram: 0, g: 0 });
    return;
  }
  const next = { ...f };
  let found = false;
  for (const m of s.matchAll(
    /(\d+(?:\.\d+)?)\s*(тыс|кг|гб|грамм|г(?![а-я])|руб|₽|к(?![а-я]))?/g,
  )) {
    let n = Number(m[1]),
      unit = m[2] || "";
    if (unit === "гб") next.ram = n;
    else if (unit === "кг" || unit.startsWith("г"))
      next.g = Math.round(n * (unit === "кг" ? 1000 : 1));
    else if (n >= 1000 || unit || /бюджет|до |цен/.test(s))
      next.p =
        n * (unit === "тыс" || unit === "к" || (!unit && n < 1000) ? 1000 : 1);
    else continue;
    found = true;
  }
  if (
    !found ||
    Object.values(next).some(
      (v) => !Number.isSafeInteger(v) || v < 0 || v > 9999999,
    ) ||
    /(^|\s)0(?![.\d])/.test(s)
  ) {
    say(
      "Укажите бюджет, память или вес. Например, «до 120 000 ₽, 32 ГБ, до 1,6 кг».",
    );
    return;
  }
  $("#status").textContent = "Ищу товары";
  view.setAttribute("aria-busy", "true");
  clearTimeout(timer);
  timer = setTimeout(() => {
    apply(next);
    view.removeAttribute("aria-busy");
  }, 250);
}
function navigate(a) {
  clearTimeout(timer);
  view.removeAttribute("aria-busy");
  closeChat();
  page = a;
  if (a === "compare" && selected.length === 2) metrics.compare++;
  render();
  view.scrollTop = 0;
  $("h1").focus({ preventScroll: true });
  window.scrollTo(0, 0);
}
document.addEventListener("submit", (e) => {
  e.preventDefault();
  if (e.target.id === "send") {
    const text = $("#query").value.trim();
    if (text) message(text);
    $("#query").value = "";
  } else {
    const values = Object.fromEntries(
      [...new FormData(e.target)].map(([k, v]) => [k, Number(v)]),
    );
    dialog.close();
    say("Применить фильтры", true);
    apply(values);
  }
});
document.addEventListener("click", (e) => {
  const b = e.target.closest("button[data-a]");
  if (!b) return;
  const a = b.dataset.a,
    id = Number(b.dataset.id),
    x = products[id];
  if (["shop", "compare", "admin"].includes(a)) navigate(a);
  if (a === "detail") {
    metrics.opens++;
    clicks[id]++;
    modal(
      "Ноутбук «" + x.name + "»",
      laptop(id) +
        "<h2>" +
        rub(x.p) +
        "</h2><p>Артикул " +
        x.sku +
        " · Москва · В наличии</p><p>Оперативная память — " +
        x.ram +
        " ГБ<br>Вес — " +
        kg(x.g) +
        "</p><p>" +
        (f.p
          ? "В рамках бюджета. Остаток — " + rub(f.p - x.p) + "."
          : "Модель доступна в учебном магазине.") +
        "</p><small>Демонстрационная карточка · покупка недоступна</small>",
    );
  }
  if (a === "toggle") {
    if (selected.includes(id)) selected = selected.filter((n) => n !== id);
    else if (selected.length === 2) {
      modal(
        "Выбраны две модели",
        "<p>Снимите отметку с одной из них, чтобы добавить другую.</p>",
      );
      return;
    } else selected.push(id);
    render();
    $('[data-a="toggle"][data-id="' + id + '"]').focus({ preventScroll: true });
  }
  if (a === "filters") filters();
  if (a === "close") dialog.close();
  if (a === "clear")
    modal(
      "Очистить диалог?",
      '<p>Сообщения и условия подбора будут удалены.</p><button class="primary" data-a="confirm">Очистить</button>',
    );
  if (a === "confirm") {
    dialog.close();
    $("#messages").replaceChildren();
    $("#query").value = "";
    apply({ p: 0, g: 0, ram: 0 });
    metrics.requests--;
    selected = [];
    render();
    $("#messages").replaceChildren();
    say("Что важно при выборе ноутбука?");
  }
  if (a === "cheap") message("До 110 000 ₽");
  if (a === "light") message("До 1,5 кг");
  if (a === "reset") message("Сбросить все ограничения");
  if (a === "openChat") {
    chat.classList.add("open");
    chat.setAttribute("role", "dialog");
    view.inert = true;
    $("header").inert = true;
    $("#launcher").inert = true;
    $("#query").focus();
  }
  if (a === "closeChat") {
    closeChat();
    $("#launcher").focus();
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !dialog.open && chat.classList.contains("open")) {
    closeChat();
    $("#launcher").focus();
  }
});
matchMedia("(max-width: 900px)").onchange = closeChat;
render();
