"use strict";
const states = {
  queued: "В очереди",
  running: "Проверяем файл",
  ready: "Проверено",
  blocked: "Публикация заблокирована",
  failed: "Ошибка проверки",
};
const names = {
  sku: "Артикул",
  title: "Название",
  category: "Категория",
  price: "Цена",
  stock: "Остаток",
  url: "Ссылка",
  updated_at: "Обновлено",
  ram_gb: "Память",
  weight_g: "Вес",
};
const jobButton = (op, id, text, cls = "") =>
  `<button type="button" class="${cls}" data-job="${op}" data-id="${id}">${text}</button>`;
function showImports(panel) {
  panel.innerHTML = `<div class="title"><h2>Загрузка каталога</h2><span id="current"></span></div>
 <p>Проверьте файл перед публикацией. Действующая подборка сохранится до вашего подтверждения.</p>
 <form id="upload"><label>CSV, Excel (.xlsx) или YML · до 4 МБ и 5 000 товаров
 <span class="choose"><span>Выбрать файл</span><span id="filename">Файл не выбран</span><input required name="file" type="file" accept=".csv,.xlsx,.yml"></span></label>
 <details><summary>Сопоставить столбцы CSV или Excel</summary>
 <p>Оставьте поля пустыми для стандартных заголовков. Или укажите свои названия столбцов. Цена в рублях, память в ГБ, вес в граммах.</p>
 <div class="mapping">${Object.entries(names)
   .map(
     ([k, v]) =>
       `<label>${v}<input name="${k}" maxlength="96" placeholder="${v}"></label>`,
   )
   .join("")}</div></details>
 <label class="semantic"><input name="multilingual" type="checkbox">Создать многоязычный индекс Qwen3 через Ollama</label>
 <button class="primary">Проверить файл</button></form>
 <div id="report" aria-live="polite"></div><div id="history">Загружаем историю…</div>`;
  panel.querySelector("[name=file]").onchange = (e) => {
    $("#filename").textContent = e.target.files[0]?.name || "Файл не выбран";
    panel.querySelector("#report").replaceChildren();
    panel.querySelector("#report").dataset.id = "";
    notice();
  };
  historyList(panel);
}
async function historyList(panel) {
  try {
    const h = await request(endpoint() + "/imports");
    if (!panel.isConnected) return;
    panel.querySelector("#current").textContent = h.active
      ? "Активная версия № " + h.active
      : "Нет активной версии";
    panel.querySelector("#history").innerHTML =
      "<h2>Последние проверки</h2>" +
      (h.jobs
        .map(
          (j) =>
            `<div class="row"><div><strong>${j.format.toUpperCase()} · ${states[j.state]}</strong><small>${time(j.created_at)} ${j.version_id ? "· № " + j.version_id : ""}</small></div>${jobButton("report", j.job_id, "Отчёт")}</div>`,
        )
        .join("") || "<p>Загрузок пока нет.</p>") +
      "<h2>Проверенные версии</h2>" +
      (h.versions
        .map(
          (v) =>
            `<div class="row"><div><strong>№ ${v.version_id} · товаров — ${v.received - v.rejected}</strong><small>${time(v.created_at)}</small></div>${v.version_id === h.active ? "В продаже" : jobButton("release", v.version_id, "Выбрать версию")}</div>`,
        )
        .join("") || "<p>Нет доступных версий.</p>");
    panel.querySelector("#history").dataset.active = h.active || "";
  } catch (e) {
    if (panel.isConnected) error(e);
  }
}
function watch(panel, id) {
  const el = panel.querySelector("#report");
  const basePath = endpoint();
  el.dataset.id = id;
  async function poll() {
    if (!el.isConnected || el.dataset.id !== id) return;
    try {
      const j = await request(basePath + "/imports/" + id);
      if (!el.isConnected || el.dataset.id !== id) return;
      el.dataset.active = j.active || "";
      el.innerHTML = `<h2>${states[j.state]} ${j.version_id ? "· № " + j.version_id : ""}</h2><p class="warn">${esc(j.message)}</p>`;
      if (j.state === "queued" || j.state === "running") {
        setTimeout(poll, 1200);
        return;
      }
      if (j.retryable) el.innerHTML += jobButton("retry", id, "Повторить");
      if (j.version_id) {
        el.innerHTML += `<p>Всего — ${j.received} · принято — ${j.received - j.rejected} · ошибок — ${j.rejected}</p>`;
        if (j.errors.length)
          el.innerHTML +=
            '<details open><summary>Ошибки по строкам</summary><div class="scroll">' +
            j.errors
              .map((x) => "<p>№ " + x.line + " · " + esc(x.reason) + "</p>")
              .join("") +
            "</div></details>";
        el.innerHTML +=
          "<h3>Первые строки</h3>" +
          j.preview
            .map((x) =>
              x.reason
                ? "<p>№ " + x.line + " · " + esc(x.reason) + "</p>"
                : `<div class="row"><div><strong>№ ${x.line} · ${esc(x.title)}</strong><small>${esc(x.sku)} · ${esc(x.path)}</small></div><div>${money(x.price_minor)} · ${x.stock} шт.<small>${time(x.confirmed_at)}</small></div></div>`,
            )
            .join("");
        if (j.state === "ready" && j.version_id !== j.active)
          el.innerHTML += jobButton(
            "release",
            j.version_id,
            "Опубликовать",
            "primary",
          );
      }
      historyList(panel);
    } catch (e) {
      if (el.isConnected) error(e);
    }
  }
  poll();
}
document.addEventListener("click", async (e) => {
  const button = e.target.closest("[data-job]");
  if (!button) return;
  const { job, id } = button.dataset,
    panel = $("#panel");
  notice();
  if (job === "release") {
    const previous = button.closest("[data-active]").dataset.active;
    dialog.innerHTML = `<h2 id="heading">Опубликовать версию № ${id}?</h2><form id="release" data-target="${id}" data-old="${previous}"><p>Состав каталога будет заменён целиком. Более новые цены и остатки сохранятся. Предложения старше 15 минут скрыты из поиска.</p><div id="problem" role="alert"></div><div class="actions">${btn("cancel", "Отмена")}<button class="primary">Подтвердить</button></div></form>`;
    dialog.showModal();
    return;
  }
  try {
    if (job === "retry")
      await request(endpoint() + "/imports/" + id + "/retry", "POST");
    if (!panel.isConnected) return;
    watch(panel, id);
    panel.querySelector("#report").scrollIntoView({ block: "start" });
  } catch (err) {
    if (panel.isConnected) error(err);
  }
});
document.addEventListener("submit", async (e) => {
  const form = e.target;
  if (!["upload", "release"].includes(form.id)) return;
  e.preventDefault();
  const panel = $("#panel"),
    submit = form.querySelector(".primary");
  submit.disabled = true;
  notice();
  try {
    if (form.id === "release") {
      const result = await request(
        endpoint() + "/versions/" + form.dataset.target + "/publish",
        "POST",
        { previous: Number(form.dataset.old) || null },
      );
      if (!panel.isConnected) return;
      dialog.close();
      tab = "items";
      await refresh(
        store.store_id,
        "Опубликована версия № " +
          result.active +
          ". Обновлено предложений — " +
          result.updated +
          ". Без изменений — " +
          result.ignored.length +
          ".",
      );
    } else {
      const data = new FormData(form),
        file = data.get("file"),
        fmt = file.name.split(".").pop().toLowerCase();
      if (
        !["csv", "xlsx", "yml"].includes(fmt) ||
        !file.size ||
        file.size > 4194304
      ) {
        notice("Выберите непустой CSV, XLSX или YML до 4 МБ.");
        return;
      }
      const mapping = {};
      if (fmt !== "yml")
        for (const k of Object.keys(names))
          if (data.get(k).trim()) mapping[k] = data.get(k).trim();
      const result = await request(
        endpoint() +
          "/imports?fmt=" +
          fmt +
          "&multilingual=" +
          (data.has("multilingual") ? "true" : "false") +
          "&columns=" +
          encodeURIComponent(JSON.stringify(mapping)),
        "POST",
        file,
      );
      if (!panel.isConnected) return;
      notice(
        result.duplicate
          ? "Этот файл уже загружен. Открыт существующий отчёт."
          : "Файл принят.",
      );
      watch(panel, result.job_id);
    }
  } catch (err) {
    if (panel.isConnected) error(err);
  } finally {
    submit.disabled = false;
  }
});
function showProducts(panel) {
  panel.innerHTML =
    '<h2>Цены и остатки</h2><p>В поиске участвуют товары в наличии с подтверждением за последние 15 минут.</p><input id="find" type="search" aria-label="Поиск по названию или артикулу" placeholder="Название или артикул"><div id="results"></div>';
  let offset = 0;
  const input = panel.querySelector("#find"),
    results = panel.querySelector("#results");
  function paint() {
    const q = input.value.toLowerCase().trim();
    const matches = info.items
      .map((x, i) => ({ x, i }))
      .filter(({ x }) =>
        [x.title, x.sku].some((s) => s.toLowerCase().includes(q)),
      );
    const shown = matches.slice(offset, offset + 50);
    results.innerHTML =
      shown
        .map(
          ({ x, i }) =>
            `<div class="row"><div><strong>${esc(x.title)}</strong><small>${esc(x.sku)} · ${x.stock} шт.</small></div><div>${money(x.price_minor)}<small class="${x.stale ? "warn" : ""}">${x.stale ? "Цена устарела" : time(x.confirmed_at)}</small></div>${btn("offer", "Изменить", i)}</div>`,
        )
        .join("") ||
      (q
        ? "<p>Совпадений нет.</p>"
        : "<p>Каталог пуст. Загрузите первую версию каталога.</p>");
    if (matches.length > 50)
      results.innerHTML +=
        '<div class="title">' +
        (offset ? '<button id="prev">Назад</button>' : "") +
        "<span>" +
        (offset + 1) +
        "–" +
        (offset + shown.length) +
        " из " +
        matches.length +
        "</span>" +
        (offset + 50 < matches.length
          ? '<button id="next">Далее</button>'
          : "") +
        "</div>";
  }
  input.oninput = () => {
    offset = 0;
    paint();
  };
  results.onclick = (e) => {
    if (["prev", "next"].includes(e.target.id)) {
      offset += e.target.id === "next" ? 50 : -50;
      paint();
      input.focus();
      input.scrollIntoView({ block: "center" });
    }
  };
  paint();
}
