"use strict";
async function call(path, method = "GET", body) {
  const res = await fetch(api + path, {
    method,
    headers: { "X-Shop-Request": "1", "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(10000),
  });
  const result = await res.json();
  if (!res.ok) throw new Error(result.message);
  return result;
}
function panel(title) {
  dialog.innerHTML =
    '<div class="dialogHead"><h2 id="modalTitle" tabindex="-1"></h2><button class="icon" aria-label="Закрыть">×</button></div><section class="choices"></section><p role="alert"></p>';
  $("#modalTitle").textContent = title;
  $("dialog button").onclick = () => dialog.close();
  if (!dialog.open) dialog.showModal();
  $("#modalTitle").focus();
  return $(".choices");
}
async function action(work) {
  if (loading || active) return;
  loading = true;
  controls();
  try {
    await work();
  } catch (e) {
    const alert = $("dialog [role=alert]");
    if (dialog.open && alert) alert.textContent = problem(e);
    else say(problem(e));
  } finally {
    loading = false;
    controls();
  }
}
function button(parent, label, work, cls = "outline") {
  const el = add(parent, "button", label, cls);
  el.type = "button";
  el.onclick = () => action(work);
  return el;
}
async function refreshProfile() {
  account = await call("/profile");
}
function showProfile() {
  const existing = account.profile,
    p = existing || {};
  const box = panel(existing ? "Мой профиль" : "Сохранить историю");
  add(
    box,
    "small",
    existing
      ? "Эти условия применяются к новым диалогам."
      : "Профиль действует 90 дней в этом браузере. Любой, кто им пользуется, сможет читать переписку. После сохранения начнётся новый диалог. Гостевые сообщения не переносятся.",
  );
  const form = add(box, "form", "", "choices");
  form.id = "preferences";
  form.innerHTML =
    '<label>Как к вам обращаться<input name="name" required maxlength="40" placeholder="Например, Анна"></label><label>Бюджет, ₽<input name="price" type="number" step="0.01" min="0.01" max="999999999.99" placeholder="Без ограничения"></label><div class="duo"><label>Память от, ГБ<input name="ram" type="number" min="1" max="99999"></label><label>Вес до, г<input name="grams" type="number" min="1" max="999999"></label></div><label>Важнее всего<select name="priority"><option value="balanced">Баланс</option><option value="budget">Низкая цена</option><option value="light">Малый вес</option><option value="memory">Объём памяти</option></select></label><label class="opt"><input type="checkbox" name="use"> Учитывать пять последних избранных товаров</label><button class="primary">Сохранить профиль</button>';
  const f = form.elements;
  f.namedItem("name").value = p.name || "";
  f.price.value = p.max_price_minor ? p.max_price_minor / 100 : "";
  f.ram.value = p.min_ram_gb || "";
  f.grams.value = p.max_weight_g || "";
  f.priority.value = p.priority || "balanced";
  f.use.checked = !!p.use_favorites;
  form.onsubmit = (e) => {
    e.preventDefault();
    action(async () => {
      await call("/profile", "PUT", {
        name: f.namedItem("name").value.trim(),
        max_price_minor: Math.round(Number(f.price.value) * 100) || null,
        min_ram_gb: Number(f.ram.value) || null,
        max_weight_g: Number(f.grams.value) || null,
        priority: f.priority.value,
        use_favorites: f.use.checked,
      });
      if (!existing) {
        clearTimeout(timer);
        await call("", "DELETE");
      }
      await refreshProfile();
      dialog.close();
      if (!existing || !thread) start();
      else
        say("Профиль обновлён. Новые условия применятся в следующем диалоге.");
    });
  };
  if (existing)
    button(
      box,
      "Удалить профиль и переписку",
      () => confirmRemoval(true),
      "danger",
    );
}
function start() {
  thread = null;
  input.value = "";
  home();
  if (account.profile)
    log.firstElementChild.textContent =
      account.profile.name +
      ", что подберём? Учту настройки профиля. Вы можете уточнить условия прямо в чате.";
}
function confirmRemoval(all) {
  const box = panel(all ? "Удалить профиль?" : "Удалить диалог?");
  add(
    box,
    "p",
    all
      ? "Исчезнут все диалоги, оценки, избранное и настройки. Восстановить их нельзя."
      : "Переписка и оценки будут удалены без возможности восстановления. Настройки и избранное останутся.",
  );
  button(
    box,
    "Удалить навсегда",
    async () => {
      await call(all ? "/profile" : "/chats/" + thread.id, "DELETE");
      dialog.close();
      if (all) account = {};
      start();
    },
    "danger",
  );
}
async function createThread() {
  const result = await call("/chats", "POST");
  thread = { id: result.id, revision: 0, status: "bot" };
}
async function showHistory() {
  if (!account.profile) return showProfile();
  const box = panel("Мои диалоги");
  await refreshProfile();
  button(
    box,
    "+ Новый диалог",
    () => {
      dialog.close();
      start();
      chat(true);
    },
    "primary",
  );
  if (!account.chats.length) add(box, "p", "Сохранённых диалогов пока нет.");
  for (const c of account.chats) {
    const row = button(
      box,
      c.title,
      async () => {
        await restore(c.id);
        dialog.close();
        chat(true);
      },
      "historyRow",
    );
    add(
      row,
      "small",
      new Date(c.updated).toLocaleString("ru-RU") +
        (c.status === "bot" ? "" : " · Оператор"),
    );
  }
}
async function restore(id, received) {
  const result = received || (await call("/chats/" + id));
  thread = result;
  home();
  for (const m of result.messages) {
    if (m.kind === "operator") {
      say("Оператор · " + m.text, "operator");
      continue;
    }
    say(m.text, "user");
    if (m.kind !== "bot") continue;
    render(m.products, true);
    for (const a of m.answers) {
      if (!a.citations) say(a.text);
      else receive("event: answer\ndata: " + JSON.stringify(a));
    }
    ratingButton(m.id, m.rating);
    log.dataset.mode = m.mode;
  }
  if (thread.status !== "bot")
    say(
      thread.status === "waiting"
        ? "Ожидаем оператора. Можете дополнить вопрос."
        : "Оператор подключён. Ваши сообщения видит сотрудник магазина.",
    );
  controls();
  log.scrollTop = log.scrollHeight;
}
function ratingButton(id, previous) {
  const row = add(log, "div", "", "feedback");
  const label = (r) =>
    r?.vote === "up"
      ? "Полезно · изменить"
      : r?.vote === "down"
        ? "Не помогло · изменить"
        : "Оценить ответ";
  const edit = button(
    row,
    label(previous),
    () => {
      const box = panel("Помог ли ответ?");
      const field = add(box, "label", "Комментарий по желанию");
      const comment = add(field, "textarea", "");
      comment.maxLength = 300;
      comment.value = previous?.comment || "";
      for (const [vote, title] of [
        ["up", "Полезно"],
        ["down", "Не помогло"],
        ["none", "Удалить оценку"],
      ]) {
        if (vote === "none" && !previous) continue;
        button(box, title, async () => {
          const data = { vote, comment: comment.value.trim() };
          await call("/chats/" + thread.id + "/feedback/" + id, "PUT", data);
          previous = vote === "none" ? null : data;
          edit.textContent = label(previous);
          dialog.close();
        });
      }
    },
    "rating",
  );
  log.scrollTop = log.scrollHeight;
}
function syncFavorites() {
  for (const b of document.querySelectorAll(".save")) {
    const selected = account.favorites?.includes(b.dataset.sku);
    b.textContent = selected ? "♥ В избранном" : "♡ В избранное";
    b.setAttribute("aria-pressed", String(!!selected));
  }
}
async function updateFavorite(sku) {
  if (!account.profile) return showProfile();
  const data = await call("/profile/favorite", "PUT", {
    sku,
    selected: !account.favorites.includes(sku),
  });
  account.favorites = data.favorites;
  syncFavorites();
}
function toggleFavorite(sku) {
  action(() => updateFavorite(sku));
}
async function favorites() {
  if (!account.profile) return showProfile();
  const box = panel("Избранное");
  await refreshProfile();
  if (!account.favorites.length)
    add(box, "p", "Сохраняйте интересные модели из подборки.");
  for (const sku of account.favorites) {
    const row = add(box, "div", "", "favoriteRow"),
      title = account.available[sku];
    add(row, "strong", sku + " · " + (title || "Сейчас недоступен"));
    if (title)
      button(row, "Найти в каталоге", () => {
        dialog.close();
        start();
        setTimeout(() => ask(sku), 0);
      });
    button(
      row,
      "Убрать",
      async () => {
        await updateFavorite(sku);
        await favorites();
      },
      "danger",
    );
  }
}
function handoff() {
  if (!account.profile) return showProfile();
  const share = !thread || thread.status === "bot";
  const box = panel(
    share ? "Передать диалог оператору?" : "Завершить разговор?",
  );
  add(
    box,
    "p",
    share
      ? "Владелец магазина увидит сообщения этого диалога, подборки и оценки. Не отправляйте платёжные данные и пароли."
      : "Оператор потеряет доступ к переписке. Вам снова будет отвечать ИИ.",
  );
  button(
    box,
    share ? "Передать диалог" : "Вернуться к помощнику",
    async () => {
      if (!thread) await createThread();
      await call("/chats/" + thread.id + "/handoff", "PUT", {
        share,
        revision: thread.revision,
      });
      await restore(thread.id);
      dialog.close();
      chat(true);
    },
    "primary",
  );
}
$("#history").onclick = () => action(showHistory);
$("#favorites").onclick = () => action(favorites);
$("#handoff").onclick = () => action(handoff);
$("#profile").onclick = showProfile;
let polling = false;
setInterval(async () => {
  if (
    polling ||
    !thread ||
    thread.status === "bot" ||
    document.hidden ||
    active ||
    loading ||
    dialog.open
  )
    return;
  polling = true;
  const original = thread;
  try {
    const result = await call("/chats/" + original.id);
    if (
      thread === original &&
      !active &&
      !loading &&
      !dialog.open &&
      result.revision !== thread.revision
    )
      await restore(thread.id, result);
    $("#progress").textContent = "";
  } catch {
    if (!active)
      $("#progress").textContent = "Связь прервана. Проверяю повторно…";
  } finally {
    polling = false;
  }
}, 4000);
async function init() {
  controls();
  try {
    if (trial) {
      document.body.classList.add("trial", "plain");
      const error = add($(".bottom"), "small", "", "trialError");
      error.id = "trialError";
      error.setAttribute("role", "alert");
      input.placeholder = "Поиск ноутбука по условиям";
      try {
        variant = (await call("/trial", "POST", {})).cohort;
        home();
      } catch (e) {
        error.textContent = problem(e);
        view.replaceChildren();
        input.disabled = true;
      }
      return;
    }
    await refreshProfile();
    if (account.chats?.length) await restore(account.chats[0].id);
    else start();
  } catch (e) {
    say(problem(e));
  } finally {
    loading = false;
    controls();
  }
}
init();
