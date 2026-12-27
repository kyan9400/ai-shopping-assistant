(() => {
  "use strict";
  const base = new URL(document.currentScript.src).origin;
  class Sputnik {
    #session;
    constructor({ store, sessionUrl = "/session", api = base }) {
      this.root = api + "/api/v1/commerce/" + encodeURIComponent(store) + "/";
      this.url = new URL(sessionUrl, location.href);
      if (this.url.origin !== location.origin)
        throw Error("Сеанс должен выдавать сервер магазина.");
    }
    async #issue() {
      const r = await fetch(this.url, {
        method: "POST",
        headers: { "X-Shop-Request": "1" },
        signal: AbortSignal.timeout(10000),
      });
      if (!r.ok) throw Error("Не удалось подключиться к магазину.");
      return (await r.json()).token;
    }
    async #request(path, data, id, signal, retry = true) {
      const token = await (this.#session ??= this.#issue().catch((e) => {
        this.#session = null;
        throw e;
      }));
      const headers = { Authorization: "Bearer " + token };
      if (id) headers["Idempotency-Key"] = id;
      if (data) headers["Content-Type"] = "application/json";
      let response;
      try {
        response = await fetch(this.root + path, {
          method: data ? "POST" : "GET",
          credentials: "omit",
          headers,
          body: JSON.stringify(data),
          signal: signal || AbortSignal.timeout(30000),
        });
      } catch (e) {
        if (id && retry) return this.#request(path, data, id, signal, false);
        throw Error("Связь прервана. Проверьте соединение.");
      }
      if (response.status === 401 && retry) {
        this.#session = null;
        return this.#request(path, data, id, signal, false);
      }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw Error(
          body.message || body.detail || "Не удалось выполнить запрос.",
        );
      }
      return path === "chat" ? response : response.json();
    }
    search(input) {
      return this.#request("search", input);
    }
    compare(skus) {
      return this.#request("compare", { skus });
    }
    graphql(query, variables = {}) {
      return this.#request("graphql", { query, variables });
    }
    check({ sku, version, price_minor }) {
      return this.#request("check", { sku, version, price_minor });
    }
    cart(
      { sku, version, price_minor },
      quantity = 1,
      id = crypto.randomUUID(),
    ) {
      return this.#request("cart", { sku, version, price_minor, quantity }, id);
    }
    crm(payload, id = crypto.randomUUID()) {
      return this.#request("crm", payload, id);
    }
    operation(id) {
      return this.#request("operations/" + encodeURIComponent(id));
    }
    async wait(id) {
      for (let i = 0; i < 50; i++) {
        const op = await this.operation(id);
        if (op.state === "done") return op;
        if (op.state === "failed") throw Error(op.message);
        await new Promise((r) => setTimeout(r, 900));
      }
      throw Error("Подтверждение задерживается. Проверьте статус ещё раз.");
    }
    async chat(text, onEvent, signal) {
      const r = await this.#request("chat", { text }, null, signal);
      const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      try {
        while (true) {
          const { value, done } = await reader.read();
          if (done) throw Error("Ответ прерван. Повторите запрос.");
          buffer += value;
          let end;
          while ((end = buffer.indexOf("\n\n")) >= 0) {
            const [type, payload] = buffer.slice(0, end).split("\n");
            buffer = buffer.slice(end + 2);
            const event = type.slice(7),
              data = JSON.parse(payload.slice(6));
            if (event === "error") throw Error(data.text);
            onEvent(event, data);
            if (event === "done") return;
          }
        }
      } finally {
        await reader.cancel();
      }
    }
  }
  window.Sputnik = Sputnik;
})();
