"use strict";
const $ = (s) => document.querySelector(s),
  screenEl = $("#screen"),
  dialog = $("dialog");
const roles = {
  owner: "Владелец",
  catalog: "Редактор каталога",
  analyst: "Аналитик",
};
const esc = (v) =>
  String(v)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const money = (n) =>
  (n / 100).toLocaleString("ru-RU", { style: "currency", currency: "RUB" });
const time = (s) =>
  new Date(s).toLocaleString("ru-RU", {
    dateStyle: "short",
    timeStyle: "short",
  });
let me,
  store,
  info,
  version = 0,
  tab = "items";
const endpoint = () => "/stores/" + store.store_id;
const btn = (a, label, i = "", cls = "") =>
  `<button type="button" class="${cls}" data-action="${a}" data-index="${i}">${label}</button>`;
const field = (name, title, value = "", type = "text", extra = "") =>
  `<label>${title}<input type="${type}" name="${name}" value="${esc(value)}" required ${extra}></label>`;
function notice(text = "") {
  $("#notice").textContent = text;
}
function login() {
  version++;
  me = store = info = null;
  dialog.close();
  dialog.replaceChildren();
  $("#logout").hidden = true;
  $("#who").textContent = "";
  screenEl.innerHTML = `<section class="signin"><div class="symbol" aria-hidden="true">✦</div><h1>Вход в кабинет</h1><p>Используйте учётную запись сотрудника магазина.</p>
 <form id="login">${field("email", "Электронная почта", "", "email", 'autocomplete="username"')}${field("password", "Пароль", "", "password", 'autocomplete="current-password" maxlength="128"')}<button class="primary">Войти</button></form>
 <small>Доступ выдаёт администратор стенда.</small></section>`;
}
async function request(path, method = "GET", body) {
  const res = await fetch("/api/v1/office" + path, {
    method,
    headers: { "X-Shop-Request": "1", "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
    signal: AbortSignal.timeout(12000),
  });
  const result = await res.json();
  if (!res.ok)
    throw Object.assign(new Error(result.message), { status: res.status });
  return result;
}
function error(e) {
  if (e.status === 401) login();
  if (e.status === 403 || (e.status === 404 && !dialog.open)) {
    dialog.close();
    screenEl.replaceChildren();
    info = null;
    screenEl.innerHTML = btn("refresh", "Обновить доступ");
  }
  const text = e.status
    ? e.message
    : "Сервис временно недоступен. Обновите страницу.";
  if (dialog.open) $("#problem").textContent = text;
  else notice(text);
}
async function refresh(sid, success = "") {
  const epoch = ++version;
  notice();
  screenEl.textContent = "Загружаем магазины…";
  try {
    const account = await request("/me");
    if (epoch !== version) return;
    me = account;
    $("#logout").hidden = false;
    $("#who").textContent = me.email;
    store = me.stores.find((s) => s.store_id === sid) || me.stores[0];
    info = null;
    if (store) {
      const data = await request(endpoint());
      if (epoch !== version) return;
      info = data;
    }
    draw();
    notice(success);
  } catch (e) {
    if (epoch === version) {
      screenEl.replaceChildren();
      error(e);
      if (e.status === 401 && !sid) notice();
    }
  }
}
function draw() {
  const add = me.can_create
    ? btn("create", "+ Новый магазин", "", "primary")
    : "";
  if (!store) {
    screenEl.innerHTML = `<section><h1>Нет доступных магазинов</h1><p>Попросите владельца назначить вам роль по адресу вашей почты.</p>${add}</section>`;
    return;
  }
  const tabs = {
    items: "Каталог",
    stats: "Аналитика",
    members: "Сотрудники",
    audit: "Журнал",
  };
  const allowed = Object.keys(tabs).filter((k) => info[k] !== undefined);
  if (!allowed.includes(tab)) tab = allowed[0];
  screenEl.innerHTML = `<div class="toolbar"><label>Магазин<select id="stores">${me.stores.map((s) => `<option value="${s.store_id}" ${s.store_id === store.store_id ? "selected" : ""}>${esc(s.host)}</option>`).join("")}</select></label>${add}</div>
 <div class="title"><div><h1>${esc(store.name)}</h1><p>${esc(store.region)} · ${roles[info.permission]}</p></div><div class="actions">${btn("refresh", "Обновить")}${info.permission === "owner" ? btn("edit", "Настройки") : ""}</div></div>
 <nav>${allowed.map((k) => btn("tab", tabs[k], k, k === tab ? "active" : "")).join("")}</nav><section id="panel"></section>`;
  const panel = $("#panel");
  if (tab === "items")
    panel.innerHTML =
      "<h2>Цены и остатки</h2><p>В поиске участвуют товары в наличии с подтверждением за последние 15 минут.</p>" +
      (info.items
        .map(
          (x, i) =>
            `<div class="row"><div><strong>${esc(x.title)}</strong><small>${esc(x.sku)} · ${x.stock} шт.</small></div><div>${money(x.price_minor)}<small class="${x.stale ? "warn" : ""}">${x.stale ? "Цена устарела" : time(x.confirmed_at)}</small></div>${btn("offer", "Изменить", i)}</div>`,
        )
        .join("") || "<p>Каталог пуст. Загрузите первую версию каталога.</p>");
  if (tab === "stats")
    panel.innerHTML =
      '<h2>События магазина</h2><p>Все зарегистрированные события за всё время</p><div class="stats">' +
      Object.entries({
        search: "Поиски",
        shown: "Показы",
        click: "Переходы",
        cart: "В корзине",
      })
        .map(
          ([k, label]) =>
            `<div>${label}<strong>${info.stats[k] || 0}</strong></div>`,
        )
        .join("") +
      "</div>";
  if (tab === "members")
    panel.innerHTML =
      '<div class="title"><h2>Сотрудники</h2>' +
      btn("member", "Назначить роль", "", "primary") +
      "</div>" +
      info.members
        .map(
          (x, i) =>
            `<div class="row"><div>${esc(x.email)}<small>${roles[x.permission]}</small></div>${x.actor_id === me.actor_id ? "<small>Это вы</small>" : '<div class="actions">' + btn("member", "Роль", i) + btn("remove", "Отозвать", i, "danger") + "</div>"}</div>`,
        )
        .join("");
  if (tab === "audit")
    panel.innerHTML =
      "<h2>Последние изменения</h2>" +
      info.audit
        .map(
          (x) =>
            `<div class="row"><div>${esc(x.action)}<small>${esc(x.target)}</small></div><div>${esc(x.email)}<small>${time(x.created_at)}</small></div></div>`,
        )
        .join("");
}
function modal(a, i) {
  const title = {
    create: "Новый магазин",
    edit: "Настройки магазина",
    offer: "Цена и остаток",
    member: "Назначить роль",
    remove: "Отозвать доступ?",
  }[a];
  let content = "";
  if (a === "create" || a === "edit")
    content =
      field(
        "name",
        "Название",
        a === "edit" ? store.name : "",
        "text",
        'maxlength="80"',
      ) +
      field(
        "region",
        "Регион",
        a === "edit" ? store.region : "Москва",
        "text",
        'maxlength="70"',
      ) +
      (a === "create"
        ? field("host", "Домен", "", "text", 'placeholder="shop.example"')
        : "<small>Идентификатор магазина<br>" + store.store_id + "</small>");
  if (a === "member") {
    const m = info.members[i];
    content =
      field(
        "email",
        "Почта сотрудника",
        m?.email || "",
        "email",
        m ? "readonly" : "",
      ) +
      '<label>Роль<select name="permission">' +
      ["analyst", "catalog", "owner"]
        .map(
          (k) =>
            `<option value="${k}" ${m?.permission === k ? "selected" : ""}>${roles[k]}</option>`,
        )
        .join("") +
      "</select></label><small>Владелец может управлять доступом других сотрудников.</small>";
  }
  if (a === "remove")
    content =
      "<p>" +
      esc(info.members[i].email) +
      " потеряет доступ к этому магазину.</p>";
  if (a === "offer") {
    const x = info.items[i];
    content =
      "<strong>" +
      esc(x.title) +
      "</strong>" +
      field(
        "price",
        "Цена, ₽",
        x.price_minor / 100,
        "number",
        'min="0.01" step="0.01" max="999999999.99"',
      ) +
      field("stock", "Остаток, шт.", x.stock, "number", 'min="0" max="999999"');
  }
  dialog.innerHTML = `<h2 id="heading">${title}</h2><form id="${a}" data-index="${i}">${content}<div id="problem" role="alert"></div><div class="actions">${btn("cancel", "Отмена")}<button class="primary">${a === "remove" ? "Отозвать доступ" : "Сохранить"}</button></div></form>`;
  dialog.showModal();
}
document.addEventListener("change", (e) => {
  if (e.target.id === "stores") refresh(e.target.value);
});
document.addEventListener("click", async (e) => {
  const button = e.target.closest("button");
  if (!button) return;
  const { action: a, index: i } = button.dataset;
  if (button.id === "logout") {
    try {
      await request("/logout", "POST");
      login();
      notice("Сеанс завершён.");
    } catch (err) {
      error(err);
    }
  } else if (a === "refresh") refresh(store?.store_id);
  else if (a === "tab") {
    tab = i;
    draw();
    $(".active").focus();
  } else if (a === "cancel") dialog.close();
  else if (a) modal(a, i);
});
document.addEventListener("submit", async (e) => {
  e.preventDefault();
  notice();
  const form = e.target,
    a = form.id,
    i = form.dataset.index,
    data = Object.fromEntries(new FormData(form));
  const submit = form.querySelector(".primary");
  submit.disabled = true;
  const epoch = version;
  try {
    let sid = store?.store_id;
    if (a === "login") {
      await request("/login", "POST", data);
      tab = "items";
    }
    if (a === "create") sid = (await request("/stores", "POST", data)).store_id;
    if (a === "edit") await request(endpoint(), "PATCH", data);
    if (a === "member") await request(endpoint() + "/members", "PUT", data);
    if (a === "remove")
      await request(
        endpoint() + "/members/" + info.members[i].actor_id,
        "DELETE",
      );
    if (a === "offer") {
      const x = info.items[i];
      await request(
        endpoint() + "/offers/" + encodeURIComponent(x.sku),
        "PUT",
        {
          price_minor: Math.round(Number(data.price) * 100),
          stock: Number(data.stock),
          confirmed_at: x.confirmed_at,
        },
      );
    }
    if (epoch === version) {
      dialog.close();
      await refresh(sid, a === "login" ? "" : "Изменения сохранены.");
    }
  } catch (err) {
    if (epoch === version) error(err);
  } finally {
    submit.disabled = false;
  }
});
window.addEventListener("pageshow", (e) => {
  if (e.persisted) location.reload();
});
refresh();
