import React, { createContext, useContext, useEffect, useLayoutEffect, useState } from "react";
import { LANGUAGE_KEY, languageOf, localeFor, readLanguage, saveLanguage } from "./language.js";

const Locale = createContext(null);
const locales = { zh: localeFor("zh"), en: localeFor("en") };

export function useLocale() {
  return useContext(Locale);
}

export function LocaleProvider({ children }) {
  const [lang, setLang] = useState(readLanguage);
  const [showWarning, setShowWarning] = useState(false);
  const locale = locales[lang];

  useEffect(() => {
    if (!showWarning) return;
    const timer = setTimeout(() => setShowWarning(false), 3500);
    return () => clearTimeout(timer);
  }, [showWarning, lang]);

  useLayoutEffect(() => {
    document.documentElement.lang = locale.t("zh-CN", "en");
    document.title = locale.t("宝可梦图鉴 · 大木博士研究室", "Pokédex · Professor Oak’s Lab");
  }, [locale]);

  useEffect(() => {
    function sync(event) {
      if (event.key !== LANGUAGE_KEY && event.key !== null) return;
      setLang(languageOf(event.newValue));
      setShowWarning(false);
    }
    window.addEventListener("storage", sync);
    return () => window.removeEventListener("storage", sync);
  }, []);

  function choose(next) {
    setLang(next);
    setShowWarning(!saveLanguage(next));
  }

  return <Locale.Provider value={{ ...locale, choose, showWarning }}>{children}</Locale.Provider>;
}

export function LanguageSwitch() {
  const { lang, choose, t, showWarning } = useLocale();
  return (
    <div className="language-switch" role="group" aria-label={t("界面语言", "Interface language")}>
      <button type="button" lang="zh-CN" aria-label="简体中文" title="简体中文" aria-pressed={lang === "zh"} onClick={() => choose("zh")}>中文</button>
      <button type="button" lang="en" aria-label="English" title="English" aria-pressed={lang === "en"} onClick={() => choose("en")}>EN</button>
      {showWarning && <span className="language-warning" role="status">{t("浏览器无法保存语言偏好，仅在当前页面生效。", "Storage blocked. Language applies to this page only.")}</span>}
    </div>
  );
}
