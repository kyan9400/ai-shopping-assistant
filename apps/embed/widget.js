(() => {
  "use strict";
  const script = document.currentScript;
  const sdk = new Sputnik({
    store: script.dataset.store,
    sessionUrl: script.dataset.session,
  });
  const host = document.createElement("sputnik-assistant");
  const root = host.attachShadow({ mode: "open" });
  root.innerHTML = `<link rel="stylesheet"><button class="launch" aria-expanded="false">✦ Подобрать ноутбук</button>
<section role="dialog" aria-label="Помощник покупателя" hidden>
<header><strong>✦ &nbsp;Спутник</strong><button aria-label="Закрыть">×</button></header>
<div class="body">
<h2>Какой ноутбук ищете?</h2><p>Укажите бюджет и задачи. Я проверю цены и наличие в магазине.</p>
<button class="suggest">Для работы до 120 000 ₽</button>
<div class="answers"></div>
<div class="items"></div>
<button class="compare" hidden>Сравнить первые два</button>
<details><summary>Помощь специалиста</summary>
<label>Тема<select><option value="selection">Подбор модели</option><option value="availability">Наличие</option><option value="delivery">Доставка</option></select></label>
<label><input type="checkbox"> Согласен передать тему и идентификаторы сеанса и корзины в CRM магазина</label>
<button class="crm" disabled>Отправить обращение</button></details>
</div>
<footer><div role="status"></div><form><input type="text" aria-label="Вопрос" required maxlength="300" placeholder="Например, полегче"><button aria-label="Отправить">↑</button></form></footer>
</section>`;
  const q = (s) => root.querySelector(s),
    launch = q(".launch"),
    panel = q("section"),
    input = q("form input"),
    status = q("[role=status]"),
    list = q(".items"),
    answers = q(".answers");
  q("link").href = new URL("widget.css", script.src);
  function toggle(open) {
    launch.hidden = open;
    panel.hidden = !open;
    launch.setAttribute("aria-expanded", String(open));
    (open ? input : launch).focus();
  }
  launch.onclick = () => toggle(true);
  q("header button").onclick = () => toggle(false);
  root.addEventListener("keydown", (e) => {
    if (e.key === "Escape") toggle(false);
  });
  window.addEventListener("sputnik:open", (e) => {
    toggle(true);
    if (e.detail) ask(e.detail);
  });
  const note = (text) => {
    status.textContent = text;
  };
  function add(parent, tag, text) {
    const el = document.createElement(tag);
    el.textContent = text;
    parent.append(el);
    return el;
  }
  async function send(btn, command) {
    btn.disabled = true;
    note("Жду подтверждения магазина…");
    try {
      const id = (btn.dataset.operation ??= crypto.randomUUID());
      const op = await command(id);
      const result = await sdk.wait(op.id);
      btn.textContent = result.kind === "cart" ? "В корзине" : "Отправлено";
      note(result.message);
      window.dispatchEvent(new CustomEvent("sputnik:done", { detail: result }));
    } catch (e) {
      note(e.message);
      btn.disabled = false;
    }
  }
  const consent = q("[type=checkbox]"),
    crm = q(".crm");
  consent.onchange = () => {
    crm.disabled = !consent.checked;
  };
  crm.onclick = async () => {
    if (!consent.checked) return;
    consent.disabled = q("select").disabled = true;
    await send(crm, (id) =>
      sdk.crm({ topic: q("select").value, consent: true }, id),
    );
    if (!crm.disabled) consent.disabled = q("select").disabled = false;
  };
  function render(items) {
    list.replaceChildren();
    q(".compare").hidden = items.length < 2;
    items.forEach((item, i) => {
      const row = add(list, "article", ""),
        col = add(row, "div", "");
      add(col, "strong", i + 1 + ". " + item.title);
      add(
        col,
        "small",
        item.ram_gb +
          " ГБ" +
          (item.weight_g
            ? " · " + (item.weight_g / 1000).toLocaleString("ru") + " кг"
            : "") +
          " · " +
          item.sku,
      );
      add(col, "b", (item.price_minor / 100).toLocaleString("ru") + " ₽");
      const btn = add(row, "button", "В корзину");
      btn.onclick = () => send(btn, (id) => sdk.cart(item, 1, id));
    });
  }
  let busy = false;
  async function ask(text) {
    if (busy || !text.trim()) return;
    busy = true;
    input.value = "";
    q("form button").disabled = true;
    q("h2").textContent = text;
    q("p").hidden = q(".suggest").hidden = true;
    q(".body").scrollTop = 0;
    answers.replaceChildren();
    render([]);
    note("Проверяю предложения…");
    try {
      await sdk.chat(text, (type, data) => {
        if (type === "products") render(data.items);
        if (type === "answer" || type === "notice")
          add(
            answers,
            "p",
            data.text +
              (data.citations?.length
                ? " [" + data.citations.map((c) => c.number).join(", ") + "]"
                : ""),
          );
        if (type === "done") note("");
      });
    } catch (e) {
      note(e.message);
    } finally {
      busy = false;
      q("form button").disabled = false;
    }
  }
  q(".suggest").onclick = () => ask("Для работы до 120 000 рублей");
  q(".compare").onclick = () => ask("Сравни первые два");
  q("form").onsubmit = (e) => {
    e.preventDefault();
    ask(input.value);
  };
  document.body.append(host);
})();
