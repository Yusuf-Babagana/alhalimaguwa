/* Dashboard behaviour: charts, pack rows, and the product picker for sales and purchases. */
(function () {
  "use strict";
  const $ = (selector, root) => (root || document).querySelector(selector);
  const $$ = (selector, root) => Array.from((root || document).querySelectorAll(selector));
  const read = (id) => JSON.parse(document.getElementById(id).textContent);

  // Charts
  if (window.Chart) {
    const NAVY = "#172B4D", BLUE = "#2563EB", AMBER = "#E5A83B", GRID = "#E9EEF5";
    const PARTS = ["#16A34A", "#E5A83B", "#2563EB", "#DC2626", "#64748B"];
    Chart.defaults.font.family = "Inter, system-ui, Arial, sans-serif";
    Chart.defaults.color = "#5B6B82";
    Chart.defaults.animation = false;
    const short = (value, symbol) => symbol + new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(value);
    const full = (value, symbol) => symbol + new Intl.NumberFormat("en").format(value);
    $$("[data-chart]").forEach((canvas) => {
      const data = read(canvas.dataset.chart), type = canvas.dataset.type, sideways = type === "bars";
      const money = { beginAtZero: true, border: { display: false }, grid: { color: GRID }, ticks: { maxTicksLimit: 5, callback: (v) => short(v, data.symbol) } };
      const names = { grid: { display: false }, ticks: { maxRotation: 0, autoSkipPadding: 16 } };
      if (sideways) names.ticks.callback = function (i) { const t = this.getLabelForValue(i); return t.length > 24 ? t.slice(0, 23) + "…" : t; };
      if (type === "doughnut") {
        new Chart(canvas, {
          type: "doughnut",
          data: { labels: data.labels, datasets: [{ data: data.values, backgroundColor: data.labels.map((l, i) => PARTS[i % PARTS.length]), borderWidth: 3, borderColor: "#fff" }] },
          options: { maintainAspectRatio: false, cutout: "68%", plugins: { legend: { position: "bottom", labels: { usePointStyle: true, boxWidth: 8 } } } },
        });
        return;
      }
      new Chart(canvas, {
        type: type === "line" ? "line" : "bar",
        data: { labels: data.labels, datasets: (data.series || [{ values: data.values }]).map((series, i) => ({
          label: series.name, data: series.values,
          backgroundColor: type === "line" ? "rgba(37,99,235,.10)" : [BLUE, AMBER][i], borderColor: BLUE, tension: .3,
          borderWidth: type === "line" ? 2 : 0, fill: type === "line", pointRadius: 0, pointHitRadius: 16, pointHoverRadius: 5,
          borderRadius: 6, maxBarThickness: 30,
        })) },
        options: {
          maintainAspectRatio: false, indexAxis: sideways ? "y" : "x",
          interaction: { mode: "index", axis: sideways ? "y" : "x", intersect: false },
          scales: sideways ? { x: money, y: names } : { x: names, y: money },
          plugins: { legend: { display: !!data.series, position: "bottom", labels: { boxWidth: 10, boxHeight: 10 } },
            tooltip: { displayColors: !!data.series, callbacks: { label: (item) => (data.series ? item.dataset.label + ": " : "") + full(item.raw, data.symbol) } } },
        },
      });
    });
  }

  // Report dates only matter for "Choose dates"
  const period = $("[data-period]");
  if (period) {
    const update = () => $$("[data-dates]").forEach((el) => { el.hidden = period.value !== "custom"; $("input", el).disabled = el.hidden; });
    period.addEventListener("change", update);
    update();
  }

  // Product form: add and remove pack sizes
  const packs = $("[data-packs]");
  if (packs) {
    const total = $("[name$=TOTAL_FORMS]");
    $("[data-add-pack]").addEventListener("click", () => {
      const holder = document.createElement("div");
      holder.innerHTML = $("[data-pack-template]").innerHTML.replace(/__prefix__/g, total.value);
      const form = holder.firstElementChild;
      packs.append(form);
      total.value = Number(total.value) + 1;
      $("input:not([type=hidden]):not([type=checkbox])", form).focus();
    });
    packs.addEventListener("change", (event) => {
      if (event.target.name.endsWith("-DELETE")) event.target.closest("[data-pack-form]").classList.toggle("is-removed", event.target.checked);
    });
  }

  // Staff form: a role ticks its usual permissions
  const permissions = $("[data-permissions]");
  if (permissions) {
    const role = $("[name=role]"), defaults = read("role-defaults");
    const apply = () => $$("input", permissions).forEach((box) => { box.checked = defaults[role.value].includes(box.value); });
    role.addEventListener("change", apply);
    if (!$$("input:checked", permissions).length) apply();
  }

  // Sale and purchase forms
  const lines = $("[data-lines]");
  if (lines) {
    const sale = lines.dataset.lines === "sale", rows = $("[data-rows]", lines), search = $("[data-search]", lines);
    const results = $("[data-results]", lines), form = lines.closest("form"), customer = form.elements.customer;
    const number = (text) => Number(String(text).replace(/,/g, "")) || 0;
    const show = (value) => lines.dataset.symbol + new Intl.NumberFormat("en", { maximumFractionDigits: 2 }).format(value);

    const total = () => {
      let sum = 0;
      $$("tr", rows).forEach((row) => {
        const amount = number($("[name=quantity]", row).value) * number($("[name=price], [name=cost]", row).value);
        $("[data-amount]", row).textContent = show(amount);
        sum += amount;
      });
      $("[data-goods]", lines).textContent = show(sum);
      $("[data-none]", lines).hidden = rows.children.length > 0;
    };

    // Ask the server for the price, so staff see exactly what the order will charge.
    const quote = async (row) => {
      if (!sale) return total();
      const price = $("[name=price]", row);
      if (price.dataset.typed) return total();
      const query = new URLSearchParams({ variant: row.dataset.row, quantity: $("[name=quantity]", row).value || 1, customer: customer.value });
      const response = await fetch(lines.dataset.priceUrl + "?" + query);
      if (response.ok) {
        const data = await response.json();
        price.value = data.price;
        const quantity = number($("[name=quantity]", row).value);
        $("[data-note]", row).textContent = (quantity > data.stock ? "Not enough: only " : "") + data.stock + " in stock, " + data.rule.toLowerCase();
      }
      total();
    };

    const add = (pack) => {
      let row = $('[data-row="' + pack.id + '"]', rows);
      if (row) {
        const quantity = $("[name=quantity]", row);
        quantity.value = number(quantity.value) + 1;
      } else {
        row = $("[data-row-template]", lines).content.firstElementChild.cloneNode(true);
        row.dataset.row = pack.id;
        $("[name=variant]", row).value = pack.id;
        $("[data-name]", row).textContent = pack.name;
        $("[data-note]", row).textContent = pack.stock + " in stock";
        if (!sale) $("[name=cost]", row).value = pack.cost || "";
        rows.append(row);
      }
      results.hidden = true;
      search.value = "";
      quote(row);
      $("[name=quantity]", row).select();
    };

    let timer;
    const find = async () => {
      const asked = search.value;
      const response = await fetch(lines.dataset.packsUrl + "?q=" + encodeURIComponent(asked));
      if (!response.ok || asked !== search.value) return; // an older answer must not replace a newer one
      const found = (await response.json()).results;
      results.replaceChildren(...found.map((pack) => {
        const item = document.createElement("li"), button = document.createElement("button");
        const name = document.createElement("span"), info = document.createElement("span");
        button.type = "button";
        name.textContent = pack.name;
        info.textContent = pack.price + ", " + pack.stock + " in stock";
        info.className = "muted";
        button.append(name, info);
        button.addEventListener("click", () => add(pack));
        item.append(button);
        return item;
      }));
      if (!found.length) {
        const item = document.createElement("li");
        item.className = "p-3 muted";
        item.textContent = "No item found.";
        results.append(item);
      }
      results.hidden = false;
    };
    search.addEventListener("input", () => { results.replaceChildren(); clearTimeout(timer); timer = setTimeout(find, 200); });
    search.addEventListener("focus", find);
    search.addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault(); const first = $("button", results); if (first && !results.hidden) first.click(); }
      if (event.key === "Escape") results.hidden = true;
      if (event.key === "ArrowDown") { event.preventDefault(); const first = $("button", results); if (first) first.focus(); }
    });
    document.addEventListener("click", (event) => { if (!event.target.closest(".picker")) results.hidden = true; });
    rows.addEventListener("input", (event) => {
      const row = event.target.closest("tr");
      if (event.target.name === "price") event.target.dataset.typed = event.target.value ? "1" : "";
      if (event.target.name === "quantity") quote(row); else total();
    });
    rows.addEventListener("click", (event) => {
      if (event.target.closest("[data-remove]")) { event.target.closest("tr").remove(); total(); }
    });
    if (customer) customer.addEventListener("change", () => $$("tr", rows).forEach(quote));
    total();
  }
})();
