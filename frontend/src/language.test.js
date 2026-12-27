import test from "node:test";
import assert from "node:assert/strict";
import { LANGUAGE_KEY, catalogSearch, localeFor, readLanguage, saveLanguage } from "./language.js";

function mockStorage(t, get) {
  const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", { configurable: true, get });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "localStorage", original);
    else delete globalThis.localStorage;
  });
}

test("默认使用中文，保留有效偏好，损坏的语言值回退到中文", (t) => {
  const values = new Map();
  mockStorage(t, () => ({
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  }));
  assert.equal(readLanguage(), "zh");
  for (const lang of ["en", "zh"]) {
    assert.equal(saveLanguage(lang), true);
    assert.equal(values.get(LANGUAGE_KEY), lang);
    assert.equal(readLanguage(), lang);
  }
  values.set(LANGUAGE_KEY, "broken");
  assert.equal(readLanguage(), "zh");
});

test("浏览器禁用本机存储时读取回退且保存不抛错", (t) => {
  mockStorage(t, () => { throw new Error("Storage disabled"); });
  assert.equal(readLanguage(), "zh");
  assert.equal(saveLanguage("en"), false);
});

test("物种名和属性按界面语言显示，保留英文特殊拼写及缺失回退", () => {
  const zh = localeFor("zh"), en = localeFor("en");
  const record = { name: "魔墙人偶", name_en: "mr-mime" };
  assert.equal(zh.name(record), "魔墙人偶");
  assert.equal(en.name(record), "Mr. Mime");
  assert.equal(en.name({ name_en: "iron-hands" }), "Iron Hands");
  assert.equal(en.name({ name: "未知" }), "未知");
  assert.equal(zh.typeName({ name: "水", name_en: "water" }), "水");
  assert.equal(en.typeName({ name: "水", name_en: "water" }), "Water");
  assert.equal(en.typeName("超能力"), "Psychic");
});

test("图鉴能按带标点、空格、变音符号和性别符号的英文展示名搜索", () => {
  for (const slug of ["mr-mime", "farfetchd", "flabebe", "type-null", "nidoran-f", "nidoran-m", "iron-hands"]) {
    const display = localeFor("en").name({ name_en: slug });
    assert.equal(catalogSearch(display).toLowerCase(), slug);
  }
  assert.equal(catalogSearch(" 皮卡丘 "), "皮卡丘");
  assert.equal(catalogSearch("#0025"), "#0025");
});

test("翻译已知通知和查询统计，保留用户问题及未知原文", () => {
  const zh = localeFor("zh"), en = localeFor("en");
  assert.equal(zh.message("已加入队伍"), "已加入队伍");
  assert.equal(en.message("已加入队伍"), "Added to your team");
  assert.match(en.message("匹配128条；返回128条；读取2批。R1和R2均不截断合法结果。"), /Matched: 128 .*Returned: 128 .*Batches: 2/);
  const question = "如何确认皮卡丘已加入队伍？";
  assert.equal(en.message(question), question);
  assert.equal(en.message("Example: 水 + 地面"), "Example: 水 + 地面");
});
