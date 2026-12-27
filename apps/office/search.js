"use strict";
function showDiscovery(panel) {
  panel.innerHTML = `<h2>Подбор ноутбуков</h2><p>Проверьте, какие товары увидит покупатель в этом магазине.</p>
 <form id="discover">
 <label>Запрос<input name="query" maxlength="500" required placeholder="Например, для разработки до 120 000 ₽"></label>
 <div class="discovery-fields">
 <label>Бюджет, ₽<input type="number" min="1" max="999999999" name="price" placeholder="Любой"></label>
 <label>Память от, ГБ<input type="number" min="1" max="8192" name="ram" placeholder="Любая"></label>
 <label>Вес до, г<input type="number" min="1" max="100000" name="weight" placeholder="Любой"></label>
 <label>Приоритет<select name="priority"><option value="balanced">По запросу</option><option value="budget">Ниже цена</option><option value="light">Меньше вес</option><option value="memory">Больше памяти</option></select></label></div>
 <div class="search-actions"><button class="primary">Подобрать</button><button type="reset">Сбросить выбор</button></div></form>
 <div id="signals"></div><div id="summary" role="status"></div><div id="matches"></div>`;
  const form = panel.querySelector("#discover"),
    summary = panel.querySelector("#summary"),
    signals = panel.querySelector("#signals"),
    matches = panel.querySelector("#matches");
  let liked = [],
    seq = 0,
    timer,
    context = null;
  const reset = () => {
    clearTimeout(timer);
    seq++;
    liked = [];
    context = null;
    form.querySelector(".primary").disabled = false;
    matches.replaceChildren();
    signals.replaceChildren();
    summary.textContent = "";
  };
  form.onreset = reset;
  function expire() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (panel.isConnected) {
        form.reset();
        summary.textContent = "Выбор очищен после 30 минут бездействия.";
      }
    }, 1800000);
  }
  form.oninput = expire;
  async function find() {
    const id = ++seq;
    expire();
    const values = new FormData(form);
    const body = {
      query: values.get("query").trim(),
      priority: values.get("priority"),
      favorites: liked,
    };
    if (context) body.reference_sku = context;
    if (values.get("price"))
      body.max_price_minor = Number(values.get("price")) * 100;
    if (values.get("ram")) body.min_ram_gb = Number(values.get("ram"));
    if (values.get("weight")) body.max_weight_g = Number(values.get("weight"));
    signals.textContent = context
      ? "Похожие на " + context
      : liked.length
        ? "Выбрано для подбора: " + liked.join(", ")
        : "";
    matches.replaceChildren();
    summary.textContent = "Проверяем предложения…";
    form.querySelector(".primary").disabled = true;
    try {
      const result = await request(endpoint() + "/search", "POST", body);
      if (!panel.isConnected || id !== seq) return;
      const f = result.filters;
      const filters = [
        f.max_price_minor && "до " + money(f.max_price_minor),
        f.min_ram_gb && "от " + f.min_ram_gb + " ГБ",
        f.max_weight_g && "до " + f.max_weight_g + " г",
      ].filter(Boolean);
      const label = result.multilingual
        ? "Многоязычный поиск"
        : result.channel === "hybrid"
          ? "Гибридный поиск"
          : "Поиск по словам";
      summary.textContent = [
        label,
        "Версия № " + result.version,
        ...filters,
        result.message,
      ].join(" · ");
      if (
        (liked.length || context) &&
        !result.personalized &&
        result.items.length
      )
        signals.textContent +=
          " · Сходство недоступно для этой версии или артикула.";
      matches.innerHTML = result.items
        .map(
          (
            x,
            i,
          ) => `<article class="suggestion"><div class="title"><h3>${i + 1}. ${esc(x.title)}</h3><strong>${money(x.price_minor)}</strong></div>
 <small>${esc(x.sku)} · В наличии · ${x.ram_gb ? x.ram_gb + " ГБ" : "Память не указана"} · ${x.weight_g ? x.weight_g + " г" : "Вес не указан"} · ${time(x.confirmed_at)}</small>
 <p>${esc(x.reasons.join(" · "))}</p>
 <div class="search-actions">
 <a href="${esc(x.url)}" rel="noopener noreferrer" target="_blank">Карточка товара ↗</a>
 ${result.channel === "lexical" ? "" : `<button data-like="${esc(x.sku)}" aria-pressed="${liked.includes(x.sku)}">${liked.includes(x.sku) ? "Убрать из выбора" : "Учесть в подборе"}</button><button data-similar="${esc(x.sku)}">Похожие</button>`}
 </div></article>`,
        )
        .join("");
    } catch (e) {
      if (panel.isConnected && id === seq) {
        summary.textContent = "";
        error(e);
      }
    } finally {
      if (id === seq) form.querySelector(".primary").disabled = false;
    }
  }
  form.onsubmit = (e) => {
    e.preventDefault();
    context = null;
    find();
  };
  matches.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.like) {
      const sku = b.dataset.like;
      context = null;
      liked = liked.includes(sku)
        ? liked.filter((v) => v !== sku)
        : [...liked, sku].slice(-5);
    } else context = b.dataset.similar;
    find();
  };
}
