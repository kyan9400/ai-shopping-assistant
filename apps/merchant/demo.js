(() => {
  const api = new Sputnik({ store: document.currentScript.dataset.store });
  const rub = (n) => (n / 100).toLocaleString("ru") + " ₽";
  function append(parent, tag, text) {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.append(node);
    return node;
  }
  async function refresh() {
    try {
      const r = await fetch("/summary");
      if (!r.ok) throw Error();
      const { cart, crm } = await r.json();
      $("#orders").textContent =
        "Корзина · " +
        cart.reduce((n, x) => n + x.quantity, 0) +
        "  /  Обращения · " +
        crm.length;
      $("#lines").textContent = cart.length ? "" : "Пока пусто";
      $("#tickets").textContent = crm.length ? "" : "Обращений пока нет";
      for (const x of cart)
        append(
          $("#lines"),
          "p",
          x.sku + " × " + x.quantity + " · " + rub(x.quantity * x.price_minor),
        );
      for (const x of crm)
        append(
          $("#tickets"),
          "p",
          {
            selection: "Подбор модели",
            delivery: "Доставка",
            availability: "Наличие",
          }[x.topic] + " · Принято",
        );
    } catch {
      $("#orders").textContent = "Корзина недоступна";
    }
  }
  $("#orders").onclick = () => {
    $("dialog").showModal();
    refresh();
  };
  window.addEventListener("sputnik:done", refresh);
  refresh();
  const grid = $("#catalog");
  api
    .graphql(
      '{ search(input:{query:"ноутбук"}) {sku title priceMinor ramGb weightG} }',
    )
    .then(({ data }) => {
      const items = data.search;
      grid.textContent = items.length
        ? ""
        : "Нет актуальных предложений. Обновите цены и остатки.";
      items.forEach((item, i) => {
        const card = append(grid, "article", "");
        card.insertAdjacentHTML("beforeend", laptop(i));
        append(card, "h2", item.title);
        append(
          card,
          "p",
          item.ramGb +
            " ГБ памяти" +
            (item.weightG
              ? " · " + (item.weightG / 1000).toLocaleString("ru") + " кг"
              : ""),
        );
        append(card, "strong", rub(item.priceMinor));
        append(card, "button", "Найти похожие →").onclick = () =>
          window.dispatchEvent(
            new CustomEvent("sputnik:open", {
              detail:
                "Ноутбук с памятью от " +
                item.ramGb +
                " ГБ до " +
                Math.ceil(item.priceMinor / 100) +
                " рублей",
            }),
          );
      });
    })
    .catch(() => {
      grid.textContent = "Не удалось загрузить каталог. Обновите страницу.";
    });
})();
