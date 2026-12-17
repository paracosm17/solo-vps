// Optional worksheets. Inputs live only in the page and never change the host.
(() => {
  const mount = (root) => {
    if (root.childElementCount) return;
    const ru = document.documentElement.lang === "ru";
    const t = (en, russian) => ru ? russian : en;
    const fmt = new Intl.NumberFormat(ru ? "ru" : "en", { maximumFractionDigits: 2 });
    const ci = root.dataset.soloPlanner === "ci";
    const panel = document.createElement("fieldset");
    const legend = document.createElement("legend");
    legend.textContent = ci
      ? t("Monthly runner minutes · example", "Минуты за месяц · пример")
      : t("Recovery drill · self-assessment", "Репетиция восстановления · самооценка");
    const fields = document.createElement("div");
    const inputs = {};
    const add = (id, label, initial, step) => {
      const wrap = document.createElement("label");
      const input = document.createElement("input");
      input.autocomplete = "off";
      input.dataset.field = id;
      if (step) {
        input.type = "number";
        input.min = "0";
        input.max = "1000000";
        input.step = step;
        input.defaultValue = initial;
        input.required = true;
        wrap.append(label, input);
      } else {
        input.type = "checkbox";
        wrap.className = "solo-choice";
        wrap.append(input, label);
      }
      inputs[id] = input;
      fields.append(wrap);
    };
    if (ci) {
      add("runs", t("All PR runs", "Всего запусков PR"), 60, 1);
      add("cancelled", t("Of these, cancelled", "Из них отменено"), 15, 1);
      add("full", t("Minutes per full run", "Минут на полный запуск"), 8, .01);
      add("spent", t("Minutes before cancellation", "Минут до отмены"), 2, .01);
      add("main", t("Total main minutes", "Всего минут main"), 120, .01);
      add("budget", t("Time budget, minutes", "Лимит времени в минутах"), 550, .01);
    } else {
      add("limit", t("Acceptable loss, hours", "Допустимая потеря в часах"), "", .01);
      add("age", t("Restored point age, hours", "Возраст данных в часах"), "", .01);
      add("access", t("I accessed copies and keys without the VPS.", "Копии и ключи доступны мне без VPS."));
      add("restore", t("I restored and compared data in isolation.", "Данные восстановлены отдельно и сверены."));
      add("alert", t("I received both outage and recovery alerts.", "Я получил оба уведомления о сбое и восстановлении."));
    }

    // Use integer hundredths for comparisons, including an exact budget match.
    const units = (key) => Math.round(inputs[key].valueAsNumber * 100);
    const show = (value) => fmt.format(value / 100);
    const estimate = () => {
      const runs = inputs.runs.valueAsNumber;
      const cancelled = inputs.cancelled.valueAsNumber;
      if (cancelled > runs) return t("Cancelled runs exceed all PR runs.", "Число отмен превышает число запусков PR.");
      const baseline = runs * units("full") + units("main");
      const delta = cancelled * (units("full") - units("spent"));
      const total = baseline - delta;
      const margin = units("budget") - total;
      const comparison = delta >= 0
        ? t(`Saved ${show(delta)} min.`, `Экономия ${show(delta)} мин.`)
        : t(`Extra ${show(-delta)} min.`, `Дополнительно ${show(-delta)} мин.`);
      const budget = margin < 0
        ? t(`Over budget by ${show(-margin)} min.`, `Сверх лимита ${show(-margin)} мин.`)
        : t(`${show(margin)} min left.`, `Осталось ${show(margin)} мин.`);
      return t(`Without cancellation ${show(baseline)} min. With cancellation ${show(total)} min.`,
               `Без отмены ${show(baseline)} мин. С отменой ${show(total)} мин.`) + " " + comparison + " " + budget;
    };
    const recovery = () => {
      if (!inputs.access.checked) return t("First confirm access to copies and keys without the VPS.",
        "Сначала проверьте доступ к копиям и ключам без VPS.");
      if (!inputs.restore.checked) return t("Restore to an isolated destination and compare data.",
        "Восстановите данные отдельно и сравните результат.");
      const gap = units("age") - units("limit");
      if (gap > 0) return t(`The tested point exceeds your limit by ${show(gap)} h. Rehearse a newer copy.`,
        `Возраст данных превышает лимит на ${show(gap)} ч. Проверьте более свежую копию.`);
      if (!inputs.alert.checked) return t("Check delivery of both alerts on a disposable endpoint.",
        "Проверьте доставку обоих уведомлений на тестовом адресе.");
      return t("Within your stated limit. Record the evidence. This does not approve a move.",
        "По вашим ответам лимит соблюдён. Сохраните подтверждения. Разрешения на переезд нет.");
    };
    const output = document.createElement("output");
    output.setAttribute("aria-live", "polite");
    const update = () => {
      const invalid = Object.values(inputs).some((input) => !input.validity.valid);
      output.textContent = invalid
        ? t("Complete all numbers from 0 to 1,000,000. Use whole counts and up to two decimals for time.",
            "Заполните все числа от 0 до 1 000 000. Количество — целое, время — до двух знаков после запятой.")
        : (ci ? estimate() : recovery());
    };
    const reset = document.createElement("button");
    reset.type = "button";
    reset.textContent = ci ? t("Reset example", "Вернуть пример") : t("Clear answers", "Очистить ответы");
    reset.addEventListener("click", () => {
      for (const input of Object.values(inputs)) {
        if (input.type === "checkbox") input.checked = false;
        else input.value = input.defaultValue;
      }
      update();
    });
    panel.append(legend, fields, output, reset);
    root.append(panel);
    panel.addEventListener("input", update);
    update();
  };

  const init = () => document.querySelectorAll("[data-solo-planner]").forEach(mount);
  if (typeof document$ !== "undefined") document$.subscribe(init);
  else if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
