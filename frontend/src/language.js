export const LANGUAGE_KEY = "pokedex-language";

export function languageOf(value) {
  return value === "en" ? "en" : "zh";
}

export function readLanguage() {
  try {
    return languageOf(localStorage.getItem(LANGUAGE_KEY));
  } catch {
    return "zh";
  }
}

export function saveLanguage(lang) {
  try {
    localStorage.setItem(LANGUAGE_KEY, languageOf(lang));
    return true;
  } catch {
    return false;
  }
}

// Most names can be displayed directly from the English identifier.
const spellings = {
  "nidoran-f": "Nidoran♀", "nidoran-m": "Nidoran♂", farfetchd: "Farfetch’d",
  "mr-mime": "Mr. Mime", "ho-oh": "Ho-Oh", "mime-jr": "Mime Jr.",
  "porygon-z": "Porygon-Z", flabebe: "Flabébé", "type-null": "Type: Null",
  "jangmo-o": "Jangmo-o", "hakamo-o": "Hakamo-o", "kommo-o": "Kommo-o",
  sirfetchd: "Sirfetch’d", "mr-rime": "Mr. Rime", "wo-chien": "Wo-Chien",
  "chien-pao": "Chien-Pao", "ting-lu": "Ting-Lu", "chi-yu": "Chi-Yu",
};

export function englishName(record) {
  const slug = record?.name_en;
  if (!slug) return record?.name || "";
  return record.display_en || spellings[slug] || slug.replaceAll("-", " ").replace(/\b[a-z]/g, (letter) => letter.toUpperCase());
}

// The catalogue searches PokéAPI identifiers, which omit accents and punctuation.
export function catalogSearch(value) {
  return value.trim().normalize("NFD").replace(/[\u0300-\u036f.'’:]/g, "")
    .replace(/♀/g, "-f").replace(/♂/g, "-m").replace(/\s+/g, "-");
}

const typeNames = {
  一般: "Normal", 格斗: "Fighting", 飞行: "Flying", 毒: "Poison",
  地面: "Ground", 岩石: "Rock", 虫: "Bug", 幽灵: "Ghost", 钢: "Steel",
  火: "Fire", 水: "Water", 草: "Grass", 电: "Electric", 超能力: "Psychic",
  冰: "Ice", 龙: "Dragon", 恶: "Dark", 妖精: "Fairy",
};

// Only localize known UI notices. Never rewrite a question, answer or source passage.
const notices = new Map([
  ["无法连接本地服务，请确认服务正在运行后重试。", "Could not reach the local service. Check that it is running and try again."],
  ["请求未完成，请稍后重试。", "Request failed. Please try again."],
  ["图鉴数据库不存在，请先执行数据构建脚本。", "Pokédex database missing. Run the data build script first."],
  ["图鉴中没有该宝可梦。", "This Pokémon is missing from the Pokédex."],
  ["队伍包含未收录的宝可梦。", "A team member is missing from the Pokédex."],
  ["已加入队伍", "Added to your team"],
  ["浏览器无法保存队伍，仅在本次打开期间保留。", "Your team will only be kept in this tab."],
  ["浏览器无法保存收藏，仅在本次打开期间保留。", "Favorites will only be kept in this tab."],
  ["浏览器无法保存浏览记录，仅在本次打开期间保留。", "Browsing history will only be kept in this tab."],
  ["已取消页面等待；不能保证服务端已经停止处理此请求。", "Stopped waiting. The server may still process the request."],
  ["未构建", "Not built"],
  ["本地快照", "Local snapshot"],
  ["TF-IDF 字符 n-gram（稀疏词面检索）", "Character n-gram TF-IDF"],
  ["本地 E5 兼容稠密嵌入 + NumPy 精确内积", "Local E5 embeddings + NumPy exact inner product"],
  ["本地 E5 兼容稠密嵌入 + FAISS IndexFlatIP", "Local E5 embeddings + FAISS IndexFlatIP"],
  ["离线语义索引与当前文档或模型不匹配，未加载旧索引。", "The index does not match the documents or model. Using lexical search."],
  ["当前未配置语言模型，使用程序计算与原始证据回答，不是LLM生成结果。", "No language model configured. The answer uses local data and calculations."],
  ["已阻止远端明文HTTP请求。请使用HTTPS地址；仅本机模型服务允许HTTP。", "Remote HTTP requests are blocked. Use HTTPS for remote models."],
  ["缺少本机DeepSeek API密钥，尚未接入模型；未发起网络请求，保留确定性证据回答。", "No DeepSeek API key configured. The answer uses local evidence. No network request was sent."],
  ["模型服务地址格式无效；请填写兼容接口的基础HTTPS地址，不要包含密钥或chat/completions路径。", "Invalid model endpoint. Use an HTTPS base URL without a key or the chat/completions path."],
  ["语言模型未成功返回，已保留确定性证据回答；请检查模型服务和配置。", "The model did not respond. Showing the local answer. Check the service settings."],
  ["仅按当前数据快照的默认形态和18属性基础防御倍率分析；不包含特性、道具、招式、天气或太晶化效果，不代表完整对战建议。", "Based on default forms and 18 type matchups only. Abilities, items, moves, weather and Terastallization are excluded."],
  ["R0仅检索文本Top-6；不能保证集合完整或执行属性规则。", "R0 retrieves up to six passages. It may miss entries and does not apply type rules."],
  ["数量核对仅检查执行和输出完整性，不能证明自然语言条件解析正确；请核对检索轨迹。", "Matching counts cannot verify the interpretation of your question. Check the query steps."],
  ["传说与幻是独立标签；“非传说”不自动排除幻之宝可梦。", "Legendary and Mythical are separate tags. Excluding one does not exclude the other."],
  ["检索配置", "Retrieval method"], ["边界检查", "Scope check"], ["语言模型", "Language model"],
  ["数据来源", "Data source"], ["队伍规则计算", "Team calculation"], ["NetworkX关系遍历", "NetworkX traversal"],
  ["规则执行", "Type calculation"], ["参数化条件执行", "Query filters"], ["完整性核对", "Count check"],
  ["完整SQL查询", "Full SQL query"], ["实体精确查询", "Exact match"], ["文本Top-k", "Top passages"],
  ["未执行不完整或有歧义的条件。", "The filters were incomplete or ambiguous. No query ran."],
  ["证据限定生成；结构化结果保持原样。", "The model used the supplied evidence and kept structured results intact."],
  ["SQLite、文本索引和NetworkX是同一PokéAPI快照的不同表示，不是独立事实来源。", "SQLite, the text index and NetworkX share one PokéAPI snapshot."],
  ["查找进化链无向连通分量，保留有向进化边；形态变化不视作进化。", "Find the connected evolution family and preserve the direction of each evolution. Exclude form changes."],
  ["双属性倍率为两列倍率的乘积；任何一列免疫均使乘积为0。", "Multiply the two type modifiers. Either immunity makes the product zero."],
]);

function englishNotice(text) {
  if (typeof text !== "string") return text;
  if (notices.has(text)) return notices.get(text);
  const hits = text.match(/^(.+)返回(\d+)条；k=6。$/);
  if (hits) return `${englishNotice(hits[1])} · ${hits[2]} matches (k = 6)`;
  return text
    .replace(/^(.+) 稠密嵌入 \+ FAISS IndexFlatIP（已校验快照）$/, "$1 embeddings + FAISS IndexFlatIP (verified)")
    .replace(/^本地E5兼容模型 /, "Local E5 ")
    .replace(/^语义索引中有(\d+)篇资料按512 token截断；原文仍可查看。$/, "$1 documents indexed at 512 tokens. Full text available.")
    .replace(/^本地稠密索引未启用（(.+)），已回退 TF-IDF。$/, "Semantic search unavailable ($1). Using TF-IDF.")
    .replace(/^匹配(\d+)条；返回(\d+)条；读取(\d+)批。R1和R2均不截断合法结果。$/, "Matched: $1 · Returned: $2 · Batches: $3. Both R1 and R2 return all requested matches.")
    .replace(/^已解析为标准实体 (#\d+)；从SQLite读取数值。$/, "Matched $1 and read values from SQLite.")
    .replace(/^对(\d+)名成员分别计算18类攻击倍率。$/, "Checked all 18 attacking types for $1 team members.");
}

export function localeFor(lang) {
  const en = lang === "en";
  return {
    lang,
    t: (zh, english) => en ? english : zh,
    name: (record) => en ? englishName(record) : record?.name || "",
    typeName(type) {
      const label = typeof type === "string" ? type : type?.name;
      return en ? typeNames[label] || englishName(type) || label : label;
    },
    message: en ? englishNotice : (text) => text,
  };
}
