"use strict";
async function showSupport(panel, cid) {
  const path = endpoint() + "/support";
  const box = document.createElement("div");
  panel.replaceChildren(box);
  box.textContent = "Загружаем обращения…";
  const work = async (fn) => {
    try {
      await fn();
    } catch (err) {
      if (box.isConnected) error(err);
    }
  };
  const link = (name, fn) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = name;
    b.onclick = () => work(fn);
    return b;
  };
  await work(async () => {
    const data = await request(path + (cid ? "/" + cid : ""));
    if (!box.isConnected) return;
    box.replaceChildren();
    const heading = document.createElement("h2");
    heading.textContent = cid
      ? "Диалог с покупателем"
      : "Обращения покупателей";
    box.append(heading);
    const reload = () => showSupport(panel, cid);
    box.append(link("Обновить сообщения", reload));
    if (!cid) {
      if (!data.length)
        box.append(document.createElement("p"), "Нет открытых обращений.");
      for (const c of data) {
        const row = document.createElement("div");
        row.className = "row";
        row.innerHTML =
          "<div>" +
          esc(c.title) +
          "<small>" +
          time(c.updated) +
          " · " +
          (c.status === "waiting" ? "Ожидает ответа" : "В работе") +
          "</small></div>";
        row.append(link("Открыть", () => showSupport(panel, c.id)));
        box.append(row);
      }
      return;
    }
    box.append(link("К обращениям", () => showSupport(panel)));
    for (const m of data.messages) {
      const row = document.createElement("div");
      row.className = "row";
      const body = document.createElement("div");
      body.className = "transcript";
      const line = (name, text) => {
        const who = document.createElement("strong"),
          p = document.createElement("p");
        who.textContent = name;
        p.textContent = text;
        body.append(who, p);
      };
      line(
        (m.kind === "operator" ? "Оператор" : "Покупатель") +
          " · " +
          time(m.at),
        m.text,
      );
      if (m.answers) line("Помощник", m.answers.map((a) => a.text).join(" "));
      if (m.products)
        line(
          "Подборка",
          m.products.items.map((x) => x.sku + " · " + x.title).join(", ") ||
            "Нет вариантов",
        );
      if (m.rating)
        line(
          m.rating.vote === "up" ? "Полезно" : "Не помогло",
          m.rating.comment,
        );
      row.append(body);
      box.append(row);
    }
    const form = document.createElement("form");
    form.innerHTML =
      field("reply", "Ответ покупателю", "", "text", 'maxlength="500"') +
      '<button class="primary">Ответить</button>';
    form.onsubmit = (e) => {
      e.preventDefault();
      e.stopPropagation();
      const submit = form.querySelector("button");
      submit.disabled = true;
      work(async () => {
        try {
          await request(path + "/" + cid, "POST", {
            revision: data.revision,
            text: form.elements.reply.value,
          });
          if (box.isConnected) await reload();
        } finally {
          submit.disabled = false;
        }
      });
    };
    box.append(form);
    if (data.status === "active")
      box.append(
        link("Завершить обращение", async () => {
          await request(path + "/" + cid + "/close", "PUT", {
            revision: data.revision,
          });
          if (box.isConnected) await showSupport(panel);
        }),
      );
  });
}
