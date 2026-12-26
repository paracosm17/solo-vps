// Optional worksheets. Inputs live only in the page and never change the host.
(() => {
  const mount = (root) => {
    if (root.childElementCount) return;
    const language = document.documentElement.lang;
    const t = (en, ru, zh) => language === "zh" ? zh : language === "ru" ? ru : en;
    const fmt = new Intl.NumberFormat(language, { maximumFractionDigits: 2 });
    const ci = root.dataset.soloPlanner === "ci";
    const panel = document.createElement("fieldset");
    const legend = document.createElement("legend");
    legend.textContent = ci
      ? t("Monthly runner minutes · example", "Минуты за месяц · пример", "每月运行器用量估算（分钟）")
      : t("Recovery drill · self-assessment", "Репетиция восстановления · самооценка", "恢复演练自查");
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
      add("runs", t("All PR runs", "Всего запусков PR", "PR 运行总次数"), 60, 1);
      add("cancelled", t("Of these, cancelled", "Из них отменено", "其中取消的次数"), 15, 1);
      add("full", t("Minutes per full run", "Минут на полный запуск", "完整运行一次所需的分钟数"), 8, .01);
      add("spent", t("Minutes before cancellation", "Минут до отмены", "取消前已运行的分钟数"), 2, .01);
      add("main", t("Total main minutes", "Всего минут main", "main 分支总分钟数"), 120, .01);
      add("budget", t("Time budget, minutes", "Лимит времени в минутах", "时间预算（分钟）"), 550, .01);
    } else {
      add("limit", t("Acceptable loss, hours", "Допустимая потеря в часах", "最多可接受的数据损失（小时）"), "", .01);
      add("age", t("Restored point age, hours", "Возраст данных в часах", "恢复点距今的时间（小时）"), "", .01);
      add("access", t("I accessed copies and keys without the VPS.", "Копии и ключи доступны мне без VPS.", "我可以在原 VPS 不可用时访问备份和密钥。"));
      add("restore", t("I restored and compared data in isolation.", "Данные восстановлены отдельно и сверены.", "我已在隔离环境中恢复并核对数据。"));
      add("alert", t("I received both outage and recovery alerts.", "Я получил оба уведомления о сбое и восстановлении.", "我收到了故障和恢复两条通知。"));
    }

    // Use integer hundredths for comparisons, including an exact budget match.
    const units = (key) => Math.round(inputs[key].valueAsNumber * 100);
    const show = (value) => fmt.format(value / 100);
    const estimate = () => {
      const runs = inputs.runs.valueAsNumber;
      const cancelled = inputs.cancelled.valueAsNumber;
      if (cancelled > runs) return t("Cancelled runs exceed all PR runs.", "Число отмен превышает число запусков PR.", "取消次数不能超过 PR 运行总次数。");
      const baseline = runs * units("full") + units("main");
      const delta = cancelled * (units("full") - units("spent"));
      const total = baseline - delta;
      const margin = units("budget") - total;
      const comparison = delta >= 0
        ? t(`Saved ${show(delta)} min.`, `Экономия ${show(delta)} мин.`, `节省 ${show(delta)} 分钟。`)
        : t(`Extra ${show(-delta)} min.`, `Дополнительно ${show(-delta)} мин.`, `额外使用 ${show(-delta)} 分钟。`);
      const budget = margin < 0
        ? t(`Over budget by ${show(-margin)} min.`, `Сверх лимита ${show(-margin)} мин.`, `超出预算 ${show(-margin)} 分钟。`)
        : t(`${show(margin)} min left.`, `Осталось ${show(margin)} мин.`, `剩余 ${show(margin)} 分钟。`);
      return t(`Without cancellation ${show(baseline)} min. With cancellation ${show(total)} min.`,
               `Без отмены ${show(baseline)} мин. С отменой ${show(total)} мин.`, `不取消时共 ${show(baseline)} 分钟，取消后共 ${show(total)} 分钟。`) + " " + comparison + " " + budget;
    };
    const recovery = () => {
      if (!inputs.access.checked) return t("First confirm access to copies and keys without the VPS.",
        "Сначала проверьте доступ к копиям и ключам без VPS.", "先确认原 VPS 不可用时仍能访问备份和密钥。");
      if (!inputs.restore.checked) return t("Restore to an isolated destination and compare data.",
        "Восстановите данные отдельно и сравните результат.", "请在隔离环境中恢复数据并比较结果。");
      const gap = units("age") - units("limit");
      if (gap > 0) return t(`The tested point exceeds your limit by ${show(gap)} h. Rehearse a newer copy.`,
        `Возраст данных превышает лимит на ${show(gap)} ч. Проверьте более свежую копию.`, `恢复点超出上限 ${show(gap)} 小时。请使用更新的备份进行演练。`);
      if (!inputs.alert.checked) return t("Check delivery of both alerts on a disposable endpoint.",
        "Проверьте доставку обоих уведомлений на тестовом адресе.", "请使用测试地址确认两条通知都能送达。");
      return t("Within your stated limit. Record the evidence. This does not approve a move.",
        "По вашим ответам лимит соблюдён. Сохраните подтверждения. Разрешения на переезд нет.", "根据你的回答，数据损失在允许范围内。请记录验证结果。这并不代表已获准迁移。");
    };
    const output = document.createElement("output");
    output.setAttribute("aria-live", "polite");
    const update = () => {
      const invalid = Object.values(inputs).some((input) => !input.validity.valid);
      output.textContent = invalid
        ? t("Complete all numbers from 0 to 1,000,000. Use whole counts and up to two decimals for time.",
            "Заполните все числа от 0 до 1 000 000. Количество — целое, время — до двух знаков после запятой.", "请填写 0 到 1,000,000 之间的数值。次数必须是整数，时间最多保留两位小数。")
        : (ci ? estimate() : recovery());
    };
    const reset = document.createElement("button");
    reset.type = "button";
    reset.textContent = ci ? t("Reset example", "Вернуть пример", "恢复示例") : t("Clear answers", "Очистить ответы", "清空答案");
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
