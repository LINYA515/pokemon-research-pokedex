import React, { useEffect, useRef, useState } from "react";
import { Dna, Play, LockKeyhole, Download, Check, LoaderCircle, AlertCircle } from "lucide-react";
import { curveGeometry, parseOptimizerSeed, retainLockedIds } from "./optimizer-state.js";
import { useLocale } from "./locale.jsx";
import "./TeamOptimizer.css";

const optimizerMessages = {
  "组队优化需要完整的18属性及324条克制关系。": "The optimizer requires all 18 types and 324 type matchups.",
  "首次登场世代须为1至9的整数或全部。": "Choose a generation from 1 to 9, or all generations.",
  "是否包含传说与幻须为布尔值。": "Choose whether to allow Legendary and Mythical Pokémon.",
  "宝可梦编号须为列表。": "Provide a list of Pokédex IDs.",
  "最多允许6个成员。": "A team can have up to six members.",
  "队伍包含无效或未收录的宝可梦编号。": "A team member has an invalid or unknown Pokédex ID.",
  "队伍存在重复成员，请使用不同的宝可梦。": "Choose a different Pokémon for each slot.",
  "随机种子须为0至4294967295的整数。": "Enter a whole number from 0 to 4,294,967,295.",
  "指定候选不符合世代或传说与幻筛选条件。": "Some candidates fall outside the selected filters.",
  "锁定成员不符合候选筛选条件，请调整筛选或取消锁定。": "A locked member falls outside the filters. Adjust the filters or unlock the member.",
  "符合条件的候选不足六只，无法组成完整队伍。": "Fewer than six Pokémon match these filters.",
  "已取消等待。服务端本次计算可能仍在完成，可重新开始。": "Stopped waiting. The server may still be working. You can start a new search.",
  "基础属性与种族值的教学优化，不代表真实对战胜率或全局最优。": "The score uses type matchups and base stats. It cannot predict win rates or guarantee the best possible team.",
  "不计算特性、招式、道具、天气或太晶化；2倍与4倍弱点在人数统计中均计一人。": "The model excludes abilities, moves, items, weather, and Terastallization. A 2× or 4× weakness counts once per member.",
  "世代筛选仅指首次登场世代，仍使用当前快照的18属性规则。": "The generation filter uses each species’ debut. All generations use the same 18-type chart.",
};

function EvolutionCurve({ history }) {
  const { t } = useLocale();
  const curve = curveGeometry(history);
  if (!curve || history.length < 2) return <p className="optimizer-help">{t("队伍已唯一确定，本次仅评分，没有运行进化搜索。", "Only one team was possible, so the optimizer scored it without running a search.")}</p>;
  const best = history.at(-1).best.toFixed(2);
  return (
    <figure className="optimizer-curve">
      <figcaption><strong>{t("进化过程", "Fitness by generation")}</strong><span><i className="best" />{t("历史最佳", "Best so far")}<i className="mean" />{t("种群平均", "Population mean")}</span></figcaption>
      <div className="optimizer-plot">
        <div className="optimizer-y-axis"><span>{curve.high}</span><span>{(curve.high + curve.low) / 2}</span><span>{curve.low}</span></div>
        <svg viewBox="0 0 600 160" preserveAspectRatio="none" role="img" aria-label={t(`第0至${curve.lastGeneration}代评分曲线，最终最佳分${best}`, `Fitness from generation 0 to ${curve.lastGeneration}. Final best score: ${best}`)}>
          {[0, 80, 160].map((y) => <line key={y} x1="0" y1={y} x2="600" y2={y} className="optimizer-grid-line" />)}
          <polyline points={curve.mean} className="optimizer-mean-line" />
          <polyline points={curve.best} className="optimizer-best-line" />
        </svg>
      </div>
      <div className="optimizer-x-axis">{[0, curve.lastGeneration / 2, curve.lastGeneration].map((n) => <span key={n}>{t(`第 ${n} 代`, `Gen ${n}`)}</span>)}</div>
      <p className="optimizer-help">{t("纵轴为本次评分范围；曲线来自实际计算，非对战胜率。", "The vertical axis shows fitness scores for this run. These scores do not measure win rates.")}</p>
    </figure>
  );
}

export default function TeamOptimizer({ api, team, currentMembers, onApply, onSelect, Art, TypeBadge, download }) {
  const { lang, t, name, typeName, message } = useLocale();
  const localize = (text) => lang === "en" ? optimizerMessages[text] ?? message(text) : text;
  const [generation, setGeneration] = useState("");
  const [includeSpecial, setIncludeSpecial] = useState(false);
  const [lockedIds, setLockedIds] = useState([]);
  const [seed, setSeed] = useState("42");
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const activeRequest = useRef(null);
  const requestSequence = useRef(0);
  const effectiveLocks = retainLockedIds(lockedIds, team);
  const requestKey = JSON.stringify([generation, includeSpecial, effectiveLocks, seed]);
  const latestKey = useRef(requestKey);
  latestKey.current = requestKey;
  const teamKey = team.join(",");
  const seedNumber = parseOptimizerSeed(seed);
  const visibleResult = result?.requestKey === requestKey ? result.data : null;
  const applied = visibleResult && team.length === 6 && visibleResult.pokemon_ids.every((id) => team.includes(id));
  const knownMembers = [...currentMembers, ...(visibleResult?.members || [])];

  useEffect(() => {
    setLockedIds((previous) => {
      const retained = retainLockedIds(previous, team);
      return retained.length === previous.length ? previous : retained;
    });
  }, [teamKey]);

  useEffect(() => {
    requestSequence.current += 1;
    activeRequest.current?.abort();
    activeRequest.current = null;
    setBusy(false);
    setError("");
    setResult(null);
    return () => {
      requestSequence.current += 1;
      activeRequest.current?.abort();
      activeRequest.current = null;
    };
  }, [requestKey]);

  async function run(event) {
    event.preventDefault();
    if (activeRequest.current || seedNumber === null) return;
    const controller = new AbortController();
    activeRequest.current = controller;
    const sequence = ++requestSequence.current;
    const startedKey = requestKey;
    const current = () => !controller.signal.aborted && sequence === requestSequence.current && latestKey.current === startedKey;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const data = await api("/team/optimize", {
        generation: generation ? Number(generation) : null,
        include_special: includeSpecial,
        locked_ids: effectiveLocks,
        seed: seedNumber,
      }, controller.signal);
      if (current()) setResult({ requestKey: startedKey, data });
    } catch (failure) {
      if (current()) setError(failure.message);
    } finally {
      if (current()) {
        activeRequest.current = null;
        setBusy(false);
      }
    }
  }

  function cancelWaiting() {
    requestSequence.current += 1;
    activeRequest.current?.abort();
    activeRequest.current = null;
    setBusy(false);
    setError("已取消等待。服务端本次计算可能仍在完成，可重新开始。");
  }

  return (
    <section className="team-optimizer" aria-labelledby="team-optimizer-heading">
      <div className="optimizer-heading">
        <div><Dna size={21} /><h2 id="team-optimizer-heading">{t("遗传算法组队", "Genetic team optimizer")}</h2></div>
        <span>{t("属性互补 · 可复现实验", "Type coverage · Repeatable search")}</span>
      </div>
      <p className="optimizer-intro">{t("从候选宝可梦中搜索六名成员，兼顾抗性覆盖、共同弱点与种族值。可以先锁定喜欢的成员。", "Find six Pokémon that balance resistances, shared weaknesses, and base stats. Lock any members you want to keep.")}</p>
      <form onSubmit={run} className="optimizer-form">
        <div className="optimizer-fields">
          <label htmlFor="optimizer-generation">{t("首次登场世代", "Debut generation")}
            <select id="optimizer-generation" value={generation} onChange={(event) => setGeneration(event.target.value)}>
              <option value="">{t("全部世代", "All generations")}</option>
              {Array.from({ length: 9 }, (_, index) => <option value={index + 1} key={index}>{t(`第 ${index + 1} 世代首次登场`, `Generation ${index + 1}`)}</option>)}
            </select>
          </label>
          <label htmlFor="optimizer-seed">{t("随机种子", "Random seed")}
            <input id="optimizer-seed" type="text" inputMode="numeric" value={seed} onChange={(event) => setSeed(event.target.value)} aria-invalid={seedNumber === null} aria-describedby="optimizer-seed-help" autoComplete="off" />
          </label>
          <label className="optimizer-checkbox"><input type="checkbox" checked={includeSpecial} onChange={(event) => setIncludeSpecial(event.target.checked)} />{t("允许传说与幻之宝可梦", "Allow Legendary and Mythical Pokémon")}</label>
        </div>
        <p id="optimizer-seed-help" className={`optimizer-help${seedNumber === null ? " optimizer-invalid" : ""}`}>{seedNumber === null ? t("随机种子须为 0–4294967295 之间的整数。", "Enter a whole number from 0 to 4,294,967,295.") : t("相同条件和种子得到相同结果；世代筛选仍使用当前快照的 18 属性规则。", "The same settings and seed give the same result. All generations use the current 18-type chart.")}</p>
        <fieldset className="optimizer-locks">
          <legend><LockKeyhole size={14} />{t("锁定当前成员", "Lock team members")} <span>{effectiveLocks.length} / 6</span></legend>
          {team.length ? <div className="optimizer-lock-list">{team.map((id) => {
            const member = knownMembers.find((item) => item.id === id);
            return <label key={id} className={effectiveLocks.includes(id) ? "is-locked" : ""}><input type="checkbox" checked={effectiveLocks.includes(id)} onChange={(event) => setLockedIds((ids) => event.target.checked ? [...ids, id] : ids.filter((item) => item !== id))} />{member ? name(member) : `#${String(id).padStart(4, "0")}`}</label>;
          })}</div> : <p className="optimizer-help">{t("当前队伍为空，可直接生成；在图鉴加入成员后即可锁定。", "Start with an empty team or add Pokémon from the Pokédex to lock them in.")}</p>}
        </fieldset>
        <div className="optimizer-run-row">
          <button type="submit" className="primary" disabled={busy || seedNumber === null}>{busy ? <LoaderCircle size={16} className="spin" /> : <Play size={16} />}{busy ? t("正在优化", "Optimizing…") : t("开始优化", "Optimize team")}</button>
          {busy ? <button type="button" className="optimizer-secondary" onClick={cancelWaiting}>{t("取消等待", "Stop waiting")}</button> : <span className="optimizer-help">{t("种群 80 · 进化 100 代 · 精英保留 2", "80 teams · 100 generations · 2 elites")}</span>}
        </div>
      </form>
      {busy && <p role="status" className="optimizer-pending">{t("正在本机计算候选队伍；修改条件会取消本次等待。", "Evaluating teams locally. Changing the filters will stop waiting for this result.")}</p>}
      {error && <div className="optimizer-error" role="alert"><AlertCircle size={17} /><p>{localize(error)}<span>{t("检查条件后点击“开始优化”重试。", "Check the settings and select “Optimize team” to retry.")}</span></p></div>}
      {visibleResult && <div className="optimizer-result" role="region" aria-label={t("组队优化结果", "Team optimization results")}>
        <div className="optimizer-result-heading" role="status">
          <div><span>{t("本次推荐评分", "Team score")}</span><strong>{visibleResult.score.toFixed(2)}<small>/ 100</small></strong></div>
          <p>{visibleResult.candidate_count}{t(" 个候选 · ", " candidates · ")}{visibleResult.evaluations.toLocaleString(lang)}{t(" 次评价", visibleResult.evaluations === 1 ? " evaluation" : " evaluations")}<br />{t("实际耗时 ", "Elapsed ")}{(visibleResult.elapsed_ms / 1000).toFixed(2)}{t(" 秒 · 种子 ", " s · Seed ")}{visibleResult.parameters.seed}</p>
        </div>
        <div className="optimizer-components">
          <div><span>{t("抗性与免疫覆盖", "Types covered")}</span><strong>{visibleResult.components.coverage_count} / 18</strong><small>{t("贡献 ", "")}{visibleResult.components.weighted.coverage.toFixed(2)} / 50 {t("分", "pts")}</small></div>
          <div><span>{t("同一属性最多弱点人数", "Largest shared weakness")}</span><strong>{visibleResult.components.max_weak_count} / 6</strong><small>{t("安全项 ", "Safety ")}{visibleResult.components.weighted.weakness_safety.toFixed(2)} / 25 {t("分", "pts")}</small></div>
          <div><span>{t("队伍种族值总和", "Base stat total")}</span><strong>{visibleResult.components.stat_total.toLocaleString(lang)}</strong><small>{t("贡献 ", "")}{visibleResult.components.weighted.stats.toFixed(2)} / 25 {t("分", "pts")}</small></div>
        </div>
        <p className="optimizer-weakness"><strong>{t("弱点最集中的属性：", "Most common weaknesses: ")}</strong>{visibleResult.components.worst_types.map((type) => typeName(type.type_name)).join(t("、", ", ")) || t("无", "None")}{t("。2 倍与 4 倍弱点均计一名成员。", ". Both 2× and 4× weaknesses count once per member.")}</p>
        <div className="optimizer-members">{visibleResult.members.map((member) => <article key={member.id}>
          <button type="button" onClick={() => onSelect(member.id)} aria-label={t(`查看${member.name}详情`, `View ${name(member)} details`)}><Art pokemon={member} /><small>#{String(member.id).padStart(4, "0")}{effectiveLocks.includes(member.id) ? t(" · 已锁定", " · Locked") : ""}</small><h3>{name(member)}</h3></button>
          <div className="type-row">{member.types.map((type) => <TypeBadge key={type.id} type={type} />)}</div>
          <span className="optimizer-member-stat">{t("种族值", "Base total")} {member.total}</span>
        </article>)}</div>
        <EvolutionCurve history={visibleResult.history} />
        <div className="optimizer-actions">
          <button type="button" className="primary" onClick={() => onApply([...visibleResult.pokemon_ids])} disabled={applied}><Check size={16} />{applied ? t("已应用到队伍", "Team applied") : t("应用到我的队伍", "Use this team")}</button>
          <button type="button" className="optimizer-secondary" onClick={() => download(`pokedex-optimization-seed-${visibleResult.parameters.seed}.json`, visibleResult)}><Download size={15} />{t("导出实验 JSON", "Export run as JSON")}</button>
        </div>
        <p className="optimizer-help">{!applied && t("推荐结果仅作预览，点击应用才会替换队伍。", "Select “Use this team” to replace your current team. ")}{t("数据版本：", "Data version: ")}{visibleResult.data_version === "本地快照" ? t("本地快照", "Local snapshot") : visibleResult.data_version}</p>
        {visibleResult.warnings.map((warning, index) => <p className="optimizer-help" key={index}>{localize(warning)}</p>)}
      </div>}
      <details className="optimizer-method">
        <summary>{t("评分与搜索规则", "Scoring and search rules")}</summary>
        <p>{t("总分 = 50 × 抗性覆盖比例 + 25 × 共同弱点安全项 + 25 × 种族值比例。", "Score = 50 × defensive coverage + 25 × safety + 25 × base stat ratio.")}</p>
        <p>{t("安全项 = 1 − max(0，同一属性最多弱点人数 − 2) / 4；种族值比例 = 队伍种族值总和 / 4320。权重预先固定；不计特性、招式与道具，不代表实战胜率。", "Safety = 1 − max(0, M − 2) / 4, where M is the maximum number of members weak to one type. Base stat ratio = team base stat total / 4,320. Weights are fixed. Scoring excludes abilities, moves, and items and cannot predict win rates.")}</p>
        <p>{t("三人锦标赛选择，交叉概率 90%，后代变异概率 20%。锁定六名成员时只评分，不搜索；算法不保证全局最优。", "The search uses three-way tournaments, 90% crossover, and 20% mutation per offspring. Lock all six members to score the team without a search. The algorithm cannot guarantee a global optimum.")}</p>
      </details>
    </section>
  );
}
