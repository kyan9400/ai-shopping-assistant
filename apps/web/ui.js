"use strict";
const $ = (s) => document.querySelector(s);
const paths = {
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  bars: "M5 19V9m7 10V4m7 15V7",
  chart: "M3 4v16h18 M6 14l5-6 4 4 6-8",
  star: "M10 3Q11 12 20 13Q11 14 10 23Q9 14 1 13Q9 12 10 3Z M19 1v7m-3.5-3.5h7",
  reset: "M4 10a8 8 0 1 1 1 7 M4 4v6h6",
  x: "M5 5l14 14M5 19L19 5",
  send: "M12 20V4m-7 7 7-7 7 7",
  arrow: "M3 12h17m-7-7 7 7-7 7",
  tune: "M3 7h3m4 0h11M3 17h11m4 0h3M6 4h4v6H6zM14 14h4v6h-4z",
  check: "M4 12l5 5L20 6",
  chip: "M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
  weight: "M5 9h14l3 12H2z M9 6a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
};
const icon = (k) =>
  '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' +
  paths[k] +
  '"/></svg>';
document
  .querySelectorAll("[data-i]")
  .forEach((e) => e.insertAdjacentHTML("afterbegin", icon(e.dataset.i)));
function laptop(id) {
  const colors = [
    ["#120d48", "#5843ed", "#c1cfff", "#748aff"],
    ["#072335", "#0b798e", "#95fff6", "#26bdb4"],
    ["#402016", "#c04429", "#ffce74", "#ef8365"],
  ][id % 3];
  const key = "l" + id;
  return `<svg class="laptop" aria-hidden="true" viewBox="0 0 340 202"><defs>
 <linearGradient id="${key}a" x2="0.35" y2="1"><stop stop-color="${colors[0]}"/><stop offset=".54" stop-color="${colors[1]}"/><stop offset="1" stop-color="${colors[2]}"/></linearGradient>
 <linearGradient id="${key}b" x2=".95" y2=".38">${[0, 1, 2, 3, 1, 0].map((c, i) => '<stop offset="' + i / 5 + '" stop-color="' + colors[c] + '"/>').join("")}</linearGradient>
 <linearGradient id="${key}c"><stop stop-color="#777987"/><stop offset=".08" stop-color="#dadce1"/><stop offset=".48" stop-color="#989ca9"/><stop offset=".9" stop-color="#d2d5de"/><stop offset="1" stop-color="#606573"/></linearGradient>
 <clipPath id="${key}d"><rect x="43" y="12" width="254" height="155" rx="4"/></clipPath></defs>
 <rect x="37" y="6" width="266" height="170" rx="9" stroke="#888995" stroke-width="2" fill="#17181e"/>
 <g clip-path="url(#${key}d)"><rect width="310" height="180" fill="url(#${key}a)"/>
 <g transform="${id % 2 ? "translate(340 0) scale(-1 1)" : ""}">${Array.from({ length: 8 }, (_, i) => `<path d="M-25 180 C165 230 75 -44 211 54 S318 11 365 -32 L375 224H-25Z" transform="translate(${i * 5} ${i * 9}) rotate(${-i * 4} 170 100)" fill="url(#${key}b)" stroke="${colors[2]}" stroke-width=".6"/>`).join("")}</g></g>
 <path d="M37 174H303L330 184Q329 190 319 191H21Q11 190 10 184Z" fill="url(#${key}c)"/><path d="M46 175H294L311 181H29Z" fill="#484b55"/><path d="M10 184H330" stroke="#fafafa"/><path d="M147 184h46l-4 3h-38Z" fill="#707381"/></svg>`;
}
