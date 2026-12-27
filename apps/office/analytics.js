"use strict";
const numberRU = (n) => n.toLocaleString("ru-RU", { maximumFractionDigits: 1 });
const ratio = (n, d) => (d ? numberRU((100 * n) / d) + " %" : "—");
const card = (label, value, hint) =>
  "<div><small>" +
  label +
  "</small><strong>" +
  value +
  "</strong><small>" +
  hint +
  "</small></div>";
function funnelBars(f) {
  return [
    ["Поиск", f.searches],
    ["Показ", f.shown],
    ["Карточка", f.clicks],
    ["Корзина", f.through],
  ]
    .map(
      ([label, n], i) =>
        '<div class="step"><span>' +
        label +
        '</span><svg role="img" aria-label="' +
        label +
        " · " +
        n +
        '" viewBox="0 0 240 18" preserveAspectRatio="none"><rect width="240" height="18" rx="4" fill="#efeff6"/><rect width="' +
        (f.searches ? (240 * n) / f.searches : 0) +
        '" height="18" rx="4" fill="' +
        ["#5041c7", "#7061df", "#9387ea", "#13745c"][i] +
        '"/></svg><b>' +
        numberRU(n) +
        "</b><small>" +
        ratio(n, f.searches) +
        "</small></div>",
    )
    .join("");
}
function results({
  funnel: f,
  quality: q,
  arms,
  comparison,
  conflicts,
  missing,
  incomplete,
  benchmark: b,
}) {
  const groups = Object.values(arms),
    hasCart = groups.some((g) => g.converted);
  const metric = q.p95 == null ? "—" : numberRU(q.p95) + " мс";
  const g = groups
    .map(
      (x, i) =>
        '<div class="arm"><strong>' +
        ["А · Обычный поиск", "Б · Гибридный поиск", "В · Диалог"][i] +
        "</strong><b>" +
        (hasCart ? ratio(x.converted, x.mature) : ratio(x.clicks, x.searches)) +
        "</b><small>" +
        x.visitors +
        " посет. · " +
        x.searches +
        " сесс. · " +
        x.clicks +
        " перех.</small><small>" +
        x.mature +
        " полных окон · " +
        (hasCart ? x.converted + " с корзиной" : "нет подтверждений") +
        "</small></div>",
    )
    .join("");
  const diff = incomplete
    ? "Сравнение приостановлено до проверки событий."
    : comparison
      ? "Разница В − Б составляет " +
        numberRU(comparison.delta * 100) +
        " п. п. Приближённый 95%-й интервал от " +
        numberRU(comparison.low * 100) +
        " до " +
        numberRU(comparison.high * 100) +
        " п. п."
      : "Недостаточно данных для оценки разницы между диалогом и гибридным поиском.";
  return (
    (incomplete
      ? '<p class="gapWarning">Отчёт неполный. Нарушен порядок или пропущены события в ' +
        missing +
        " сессиях. Конфликтов вариантов — " +
        conflicts +
        ".</p>"
      : "") +
    '<div class="stats">' +
    card("Сессии", numberRU(f.searches), "С первым поиском") +
    card("Доля переходов", ratio(f.clicks, f.searches), "От всех сессий") +
    card(
      "В корзину",
      f.converted ? ratio(f.converted, f.mature) : "—",
      f.converted
        ? f.converted + " из " + f.mature + " полных окон"
        : "Нет подтверждений",
    ) +
    card("Время ответа · p95", metric, q.turns + " запросов к ИИ") +
    '</div><div class="analysisPair"><div><h3>Воронка подбора</h3>' +
    funnelBars(f) +
    "<small>Шаги по порядку за 30 минут. Подтверждённых корзин с учётом прямых добавлений — " +
    f.carts +
    ". Исключено конфликтов — " +
    conflicts +
    ".</small></div>" +
    "<div><h3>Качество ответов RAG</h3><dl>" +
    [
      ["Факты с подтверждением", ratio(q.supported, q.claims)],
      ["Без подтверждения", q.claims - q.supported + " из " + q.claims],
      ["Ответы модели", q.llm],
      ["По каталогу", q.fallback],
      ["Без данных / без товаров", q.unknown + " / " + q.empty],
      ["Ошибки и обрывы", q.errors],
      ["Первая фраза · p95", q.first_p95 == null ? "—" : q.first_p95 + " мс"],
    ]
      .map(([k, v]) => "<div><dt>" + k + "</dt><dd>" + v + "</dd></div>")
      .join("") +
    "</dl><small>Проверяем текст и ссылки по снимку каталога.</small></div></div>" +
    "<h3>Эксперимент · " +
    (hasCart ? "добавление в корзину" : "доля переходов") +
    '</h3><div class="arms">' +
    g +
    '</div><p class="interpret">' +
    diff +
    " Обычные посещения в сравнении не участвуют.</p>" +
    "<h3>Контрольные запросы</h3><p>" +
    (b
      ? "Версия " +
        b.version +
        " · " +
        time(b.measured) +
        " · " +
        ({
          lexical: "По словам",
          hybrid: "Гибридный поиск",
          fallback: "Резервный поиск",
        }[b.channel] || "Поиск") +
        " · Топ-1 — " +
        b.hits +
        " из " +
        b.total +
        " · MRR@3 — " +
        b.mrr.toFixed(3).replace(".", ",")
      : "За выбранный период нет проверки текущей версии каталога.") +
    "</p>"
  );
}
function showAnalytics(panel) {
  panel.innerHTML =
    '<div class="title"><h2>Аналитика магазина</h2><label>Период<select id="period"><option value="1">За сутки</option><option value="7" selected>За 7 дней</option><option value="30">За 30 дней</option><option value="90">За 90 дней</option></select></label></div><div id="report" aria-live="polite"></div>';
  const box = $("#report"),
    select = $("#period"),
    path = endpoint();
  let seq = 0;
  const refresh = async () => {
    const id = ++seq;
    box.textContent = "Рассчитываем показатели…";
    try {
      const data = await request(path + "/analytics?days=" + select.value);
      if (id !== seq || !box.isConnected) return;
      box.innerHTML = results(data);
    } catch (e) {
      if (id === seq && box.isConnected) {
        box.textContent = "Не удалось загрузить показатели.";
        error(e);
      }
    }
  };
  select.onchange = refresh;
  refresh();
}
