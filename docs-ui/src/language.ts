export const language = document.documentElement.lang;
export const t = (en: string, ru: string, zh: string) =>
  language === "zh" ? zh : language === "ru" ? ru : en;
