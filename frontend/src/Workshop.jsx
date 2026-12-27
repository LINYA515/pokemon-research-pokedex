import React, { useEffect, useRef, useState } from "react";
import { Sparkles, Flame, Droplets, Leaf, Zap, RefreshCw, ArrowUpRight, Download, LoaderCircle, Image, BookOpen, AlertCircle } from "lucide-react";
import { useLocale } from "./locale.jsx";
import "./Workshop.css";

const THEMES = [
  ["fire", "火焰", "Fire", Flame, "#d36a4c"],
  ["water", "水流", "Water", Droplets, "#4a8fc0"],
  ["grass", "草木", "Grass", Leaf, "#568d62"],
  ["electric", "雷电", "Electric", Zap, "#aa8825"],
];
// Keep the original API messages in state so switching languages also updates active errors.
const GENERATION_MESSAGES = {
  "基础模型可用；LoRA 尚未导入或完成本机验证，当前可使用基础模型预览。": "You can use the base model now. Import and verify a LoRA adapter to use it here.",
  "本机图像模型尚未完成加载验证；可以先准备提示词，训练权重就绪后再生成。": "You can edit prompts now. Verify the local image model before generating images.",
  "图像模型配置无效，请检查本机配置与权重清单。": "Check the local image model configuration and the list of weight files.",
  "请选择已支持的主题、身体形态和成长阶段。": "Choose a supported theme, body shape, and growth stage.",
  "服务在任务完成前重启，请重新生成。": "The service restarted before the image was ready. Please generate it again.",
  "生成服务正在退出，请稍后重试。": "The image service is shutting down. Please try again later.",
  "已有图片正在生成，请等待当前任务完成。": "An image is already in progress. Wait for it to finish.",
  "模型未就绪。": "The model is not ready.",
  "生成超过10分钟，已结束推理进程。": "Generation stopped after 10 minutes.",
  "本机生成失败，请检查推理环境、显存及任务日志后重试。": "Generation failed. Check the local environment, GPU memory, and job log before retrying.",
  "未找到该创作记录。": "Creation not found.",
};
const pending = (job) => job?.status === "queued" || job?.status === "running";
const mergeJob = (items, job) => [job, ...items.filter((item) => item.id !== job.id)];

function ResultImage({ job }) {
  const { t } = useLocale();
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [job.id, job.image_url]);
  if (failed) return <div className="workshop-result-empty"><AlertCircle size={28} /><p>{t("图片暂时无法读取", "The image could not be loaded.")}</p><button className="workshop-secondary" onClick={() => setFailed(false)}>{t("重新加载图片", "Reload image")}</button></div>;
  return <img src={job.image_url} alt={t(`创作 ${job.id} 的生成结果`, `Generated image for creation ${job.id}`)} onError={() => setFailed(true)} />;
}

export default function Workshop({ api, isActive }) {
  const { lang, t, message } = useLocale();
  const labels = {
    queued: t("等待生成", "Queued"),
    running: t("正在生成", "Generating"),
    succeeded: t("已完成", "Complete"),
    failed: t("生成失败", "Failed"),
  };
  const dateLabel = (value) => value ? new Date(value).toLocaleString(t("zh-CN", "en-US"), { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }) : "";

  function generationMessage(text) {
    if (!text || lang === "zh") return text;
    const tokens = text.match(/^描述包含 (\d+) 个词元，超过 SD1\.5 的 (\d+) 个词元上限，请缩短描述。$/);
    if (tokens) return `This prompt has ${tokens[1]} tokens. Shorten it to ${tokens[2]} tokens or fewer for SD 1.5.`;
    return GENERATION_MESSAGES[text] || message(text);
  }

  const [requirements, setRequirements] = useState({ theme: "fire", body: "quadruped", stage: "juvenile" });
  const [service, setService] = useState(null);
  const [serviceError, setServiceError] = useState("");
  const [preview, setPreview] = useState(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState("");
  const [prompt, setPrompt] = useState("");
  const [promptMode, setPromptMode] = useState("enhanced");
  const [seed, setSeed] = useState("42");
  const [useLora, setUseLora] = useState(false);
  const [jobs, setJobs] = useState([]);
  const [historyError, setHistoryError] = useState("");
  const [selectedId, setSelectedId] = useState(null);
  const [showReference, setShowReference] = useState(true);
  const [activeId, setActiveId] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [previewRefresh, setPreviewRefresh] = useState(0);
  const [pollError, setPollError] = useState(false);
  const mounted = useRef(false);
  const submission = useRef(null);
  const previewKey = useRef("");
  const requestKey = JSON.stringify(requirements);
  const previewCurrent = !!preview && previewKey.current === `${requestKey}:${previewRefresh}`;
  const selectedJob = jobs.find((job) => job.id === selectedId) || jobs[0];
  const seedValid = /^\d+$/.test(seed) && Number(seed) <= 4294967295;
  const modelReady = useLora ? service?.lora_ready && service?.base_ready : service?.base_ready;

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; submission.current?.abort(); };
  }, []);

  useEffect(() => {
    if (!isActive) return;
    const controller = new AbortController();
    setServiceError("");
    setHistoryError("");
    api("/generations/status", undefined, controller.signal).then((data) => {
      if (!controller.signal.aborted) setService(data);
    }).catch((error) => {
      if (!controller.signal.aborted) { setService(null); setServiceError(error.message); }
    });
    api("/generations", undefined, controller.signal).then((data) => {
      if (controller.signal.aborted) return;
      const items = data.items || [];
      setJobs(items);
      const running = items.find(pending);
      setActiveId(running?.id || null);
    }).catch((error) => { if (!controller.signal.aborted) setHistoryError(error.message); });
    return () => controller.abort();
  }, [api, isActive, refresh]);

  useEffect(() => {
    if (!isActive || (preview && previewKey.current === `${requestKey}:${previewRefresh}`)) return;
    const controller = new AbortController();
    setPreview(null);
    setPreviewBusy(true);
    setPreviewError("");
    api("/generations/preview", requirements, controller.signal).then((data) => {
      if (controller.signal.aborted) return;
      setPreview(data);
      setPrompt(data.enhanced_prompt);
      setPromptMode("enhanced");
      previewKey.current = `${requestKey}:${previewRefresh}`;
    }).catch((error) => { if (!controller.signal.aborted) setPreviewError(error.message); })
      .finally(() => { if (!controller.signal.aborted) setPreviewBusy(false); });
    return () => controller.abort();
  }, [api, isActive, requestKey, previewRefresh]);

  useEffect(() => {
    if (!isActive || !activeId) return;
    const controller = new AbortController();
    let timer;
    setPollError(false);
    const poll = async () => {
      try {
        const job = await api(`/generations/${encodeURIComponent(activeId)}`, undefined, controller.signal);
        if (controller.signal.aborted) return;
        setJobs((items) => mergeJob(items, job));
        setPollError(false);
        if (pending(job)) timer = setTimeout(poll, 1500);
        else setActiveId(null);
      } catch (error) {
        if (controller.signal.aborted) return;
        setPollError(true);
        timer = setTimeout(poll, 5000);
      }
    };
    poll();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [api, activeId, isActive]);

  async function generate(event) {
    event.preventDefault();
    if (submission.current || activeId || !previewCurrent || !modelReady || !seedValid || !prompt.trim()) return;
    const controller = new AbortController();
    submission.current = controller;
    setSubmitting(true);
    setSubmitError("");
    try {
      const job = await api("/generations", { ...requirements, prompt: prompt.trim(), seed: Number(seed), use_lora: useLora }, controller.signal);
      if (!mounted.current) return;
      setJobs((items) => mergeJob(items, job));
      setSelectedId(job.id);
      setShowReference(false);
      setActiveId(pending(job) ? job.id : null);
    } catch (error) {
      if (mounted.current && !controller.signal.aborted) { setSubmitError(error.message); setRefresh((value) => value + 1); }
    } finally {
      submission.current = null;
      if (mounted.current) setSubmitting(false);
    }
  }

  const update = (key, value) => { setRequirements((current) => ({ ...current, [key]: value })); setSubmitError(""); };
  return (
    <section className="workshop-page" aria-labelledby="workshop-title">
      <div className="workshop-heading">
        <div><h1 id="workshop-title">{t("创作工坊", "Workshop")}</h1><p>{t("从图鉴知识出发，设计你的新伙伴。", "Design a new companion using Pokédex entries.")}</p></div>
        <button className="workshop-secondary" onClick={() => setRefresh((value) => value + 1)}><RefreshCw size={15} />{t("刷新状态", "Refresh")}</button>
      </div>
      <div className={`workshop-status ${service?.lora_ready ? "is-ready" : ""}`} role="status">
        <Sparkles size={19} />
        <div><strong>{serviceError ? t("无法读取模型状态", "Model status unavailable") : !service ? t("正在检查生成服务", "Checking the image service…") : service.lora_ready ? t("LoRA 创作模型已就绪", "LoRA model ready") : service.base_ready ? t("基础模型已就绪 · LoRA 待接入", "Base model ready · LoRA unavailable") : t("生成模型尚未就绪", "Image model not ready")}</strong>
          <p>{generationMessage(serviceError || service?.warning) || (service?.lora_ready ? t("可以使用已加载的创作模型生成概念图。", "You can now generate concept art with LoRA.") : t("可先整理创作需求、查看参考资料并编辑提示词。LoRA 完成本机加载验证后即可使用。", "Choose your settings, check the references, and edit your prompt. LoRA becomes available after local verification."))}</p></div>
      </div>
      <div className="workshop-layout">
        <form className="workshop-controls" onSubmit={generate}>
          <div className="workshop-section-title"><span>01</span><h2>{t("描述新伙伴", "Design a companion")}</h2></div>
          <fieldset className="workshop-theme-field"><legend>{t("视觉主题", "Visual theme")}</legend><div className="workshop-themes">
            {THEMES.map(([key, zh, en, Icon, color]) => <button type="button" key={key} style={{ "--theme-color": color }} aria-pressed={requirements.theme === key} className={requirements.theme === key ? "selected" : ""} onClick={() => update("theme", key)}><Icon size={20} /><span>{t(zh, en)}</span></button>)}
          </div></fieldset>
          <div className="workshop-pair">
            <label>{t("身体形态", "Body shape")}<select value={requirements.body} onChange={(event) => update("body", event.target.value)}><option value="biped">{t("双足", "Biped")}</option><option value="quadruped">{t("四足", "Quadruped")}</option><option value="serpentine">{t("蛇形", "Serpentine")}</option></select></label>
            <label>{t("成长阶段", "Growth stage")}<select value={requirements.stage} onChange={(event) => update("stage", event.target.value)}><option value="juvenile">{t("幼年期", "Juvenile")}</option><option value="adult">{t("成年期", "Adult")}</option></select></label>
          </div>
          <div className="workshop-section-title"><span>02</span><h2>{t("整理创作提示", "Prepare the prompt")}</h2></div>
          <div className="workshop-prompt-tabs" role="group" aria-label={t("提示词来源", "Prompt source")}>
            <button type="button" aria-pressed={promptMode === "raw"} disabled={!preview || previewBusy} onClick={() => { setPrompt(preview.raw_prompt); setPromptMode("raw"); }}>{t("原始描述", "Original")}</button>
            <button type="button" aria-pressed={promptMode === "enhanced"} disabled={!preview || previewBusy} onClick={() => { setPrompt(preview.enhanced_prompt); setPromptMode("enhanced"); }}><BookOpen size={14} />{t("图鉴增强", "Expanded")}</button>
            {promptMode === "custom" && <span>{t("已手动编辑", "Edited")}</span>}
          </div>
          {previewBusy && <p className="workshop-inline" role="status"><LoaderCircle size={15} className="workshop-spin" />{t("正在整理参考资料…", "Gathering references…")}</p>}
          {previewError && <div className="workshop-error" role="alert"><p>{generationMessage(previewError)}</p><button type="button" onClick={() => setPreviewRefresh((value) => value + 1)}>{t("重试", "Retry")}</button></div>}
          <label className="workshop-prompt-label">{t("生成提示词（可编辑）", "Edit prompt")}<textarea value={prompt} maxLength={2000} disabled={!preview || previewBusy} onChange={(event) => { setPrompt(event.target.value); setPromptMode("custom"); }} placeholder={t("选择创作条件后，提示词会显示在这里。", "Choose your settings to preview a prompt.")} spellCheck={false} /></label>
          <p className="workshop-help">{t("改变主题、形态或阶段会重新整理提示词。视觉主题是创作要求，不代表官方属性判定。", "Changing the theme, shape, or stage replaces your prompt. Themes only guide the artwork.")}</p>
          <p className="workshop-help">{t("SD1.5 最多接受 77 个词元，过长提示会提示缩短。", "SD 1.5 accepts up to 77 tokens.")}</p>
          {preview?.evidence?.length > 0 && <details className="workshop-evidence"><summary><BookOpen size={14} />{t("查看图鉴参考", "Pokédex references")}<span>{preview.evidence.length}{t(" 条", "")}</span></summary><div>{preview.evidence.map((item, index) => <article key={item.id || index}><strong>{item.title}</strong><p lang={item.language}>{item.text}</p>{/^https?:\/\//.test(item.source || "") && <a href={item.source} target="_blank" rel="noreferrer">{t("查看来源", "View source")}<ArrowUpRight size={12} /></a>}</article>)}</div><p className="workshop-help">{t("参考资料提供已有物种的事实；新伙伴的造型属于创作设定。", "These entries describe existing Pokémon. Use them as inspiration for your design.")}</p></details>}
          <div className="workshop-section-title"><span>03</span><h2>{t("生成与保存", "Generate and save")}</h2></div>
          <fieldset className="workshop-models"><legend>{t("生成模型", "Image model")}</legend><label><input type="radio" name="creation-model" checked={!useLora} onChange={() => setUseLora(false)} />{t("基础模型", "Base model")}<small>{t("未微调", "No adapter")}</small></label><label className={!service?.lora_ready ? "is-unavailable" : ""}><input type="radio" name="creation-model" checked={useLora} disabled={!service?.lora_ready} onChange={() => setUseLora(true)} />{t("LoRA 创作", "LoRA")}<small>{service?.lora_ready ? t("已加载", "Loaded") : t("待接入", "Unavailable")}</small></label></fieldset>
          <label className="workshop-seed">{t("随机种子", "Seed")}<input type="text" inputMode="numeric" value={seed} maxLength={10} aria-invalid={!seedValid} onChange={(event) => setSeed(event.target.value)} /></label>
          {!seedValid && <p className="workshop-error" role="alert">{t("种子须为 0 至 4294967295 的整数。", "Enter a whole number from 0 to 4294967295.")}</p>}
          {submitError && <p className="workshop-error" role="alert">{generationMessage(submitError)}</p>}
          <button className="primary workshop-generate" type="submit" disabled={!modelReady || !previewCurrent || previewBusy || !prompt.trim() || !seedValid || submitting || !!activeId}>{submitting || activeId ? <LoaderCircle size={17} className="workshop-spin" /> : <Sparkles size={17} />}{submitting ? t("正在提交…", "Submitting…") : activeId ? t("正在生成，请稍候", "Generating…") : modelReady ? t("生成概念图", "Generate image") : t("等待生成模型就绪", "Waiting for model")}</button>
          <p className="workshop-help">{t("每次生成一张图片，结果与参数自动保存在本机。", "Generate one image at a time. Images and settings are saved locally.")}</p>
        </form>
        <div className="workshop-output">
          <div className="workshop-section-title"><span><Image size={17} /></span><h2>{t("创作预览", "Preview")}</h2>{showReference ? <small>{t("示例预览", "Reference")}</small> : selectedJob && <small>{labels[selectedJob.status] || selectedJob.status}</small>}</div>
          <div className="workshop-prompt-tabs" role="group" aria-label={t("预览内容", "Preview content")}>
            <button type="button" aria-pressed={showReference} onClick={() => setShowReference(true)}>{t("图鉴参考示例", "Pokédex reference")}</button>
            <button type="button" aria-pressed={!showReference} onClick={() => setShowReference(false)}>{t("生成结果", "Result")}</button>
          </div>
          <div className={`workshop-canvas ${!showReference && selectedJob?.status === "succeeded" ? "has-result" : ""}`} aria-live="polite">
            {showReference && <figure className="workshop-reference"><img src="/api/artwork/25?size=512" alt={t("皮卡丘图鉴参考插画", "Pikachu artwork from the Pokédex")} /><figcaption><strong>{t("皮卡丘 · 图鉴参考示例", "Pikachu · Reference")}</strong><p>{t("示例图片，非本项目生成结果", "The workshop did not generate this image.")}</p><small>{t("图片来源：PokeAPI / sprites · official-artwork", "Source: PokéAPI / sprites · official-artwork")}</small></figcaption></figure>}
            {!showReference && !selectedJob && <div className="workshop-result-empty"><div className="workshop-empty-symbol"><Sparkles size={38} /></div><h3>{t("你的新伙伴将在这里出现", "No images yet")}</h3><p>{t("先准备创作提示，模型就绪后即可生成。", "Set up a prompt and choose a ready model.")}<br />{t("这里仅展示真实生成结果。", "Generated images will appear here.")}</p></div>}
            {!showReference && selectedJob?.status === "succeeded" && selectedJob.image_url && <ResultImage job={selectedJob} />}
            {!showReference && selectedJob?.status === "succeeded" && !selectedJob.image_url && <div className="workshop-result-empty"><AlertCircle size={32} /><h3>{t("生成图片暂不可用", "Image unavailable")}</h3><p>{t("任务已结束，但尚未读取到图片位置。请刷新状态。", "The job finished, but the image is missing. Refresh the status.")}</p></div>}
            {!showReference && selectedJob && pending(selectedJob) && <div className="workshop-result-empty"><LoaderCircle size={36} className="workshop-spin" /><h3>{labels[selectedJob.status]}</h3><p>{t("生成任务正在本机运行，完成后会自动显示。", "Your image will appear when local generation finishes.")}<br />{t("可以切换到其他页面，回来查看结果。", "You can browse the Pokédex while you wait.")}</p></div>}
            {!showReference && selectedJob?.status === "failed" && <div className="workshop-result-empty"><AlertCircle size={34} /><h3>{t("这次生成未完成", "Generation failed")}</h3><p>{generationMessage(selectedJob.error) || t("请检查模型状态后重新尝试。", "Check the model status and try again.")}</p></div>}
          </div>
          {pollError && <p className="workshop-error" role="status">{t("暂时无法更新任务状态，正在重试。请勿重复提交。", "Retrying the status check. Please don’t submit the same request again.")}</p>}
          {!showReference && selectedJob && <div className="workshop-result-meta"><div><strong>{t("创作", "Creation")} {selectedJob.id.slice(0, 8)}</strong><span>{selectedJob.use_lora ? t("LoRA 创作", "LoRA") : t("基础模型 · 未微调", "Base model")} · {t("种子", "Seed")} {selectedJob.seed}</span><small>{dateLabel(selectedJob.created_at)}{Number.isFinite(selectedJob.duration_s) ? ` · ${selectedJob.duration_s.toFixed(1)} ${t("秒", "s")}` : ""}</small></div>{selectedJob.status === "succeeded" && selectedJob.image_url && <a className="workshop-secondary" href={selectedJob.image_url} download={`creation-${selectedJob.id}.png`}><Download size={15} />{t("保存图片", "Save image")}</a>}<details><summary>{t("查看本次生成提示", "View prompt")}</summary><p>{selectedJob.prompt}</p></details></div>}
          <div className="workshop-history-heading"><h2>{t("创作记录", "History")}</h2><span>{jobs.length}{t(" 条", "")}</span></div>
          {historyError && <p className="workshop-error" role="alert">{t("记录读取失败：", "Couldn’t load history. ")}{generationMessage(historyError)}</p>}
          {!jobs.length && !historyError && <p className="workshop-history-empty">{t("尚无创作记录。生成后，图片和创作参数会保留在这里。", "Your generated images and settings will appear here.")}</p>}
          <div className="workshop-history">{jobs.map((job) => <button key={job.id} type="button" className={!showReference && selectedJob?.id === job.id ? "selected" : ""} onClick={() => { setSelectedId(job.id); setShowReference(false); }} aria-pressed={!showReference && selectedJob?.id === job.id}><span className="workshop-history-icon">{job.status === "succeeded" ? <Image size={20} /> : pending(job) ? <LoaderCircle size={20} className="workshop-spin" /> : <AlertCircle size={20} />}</span><span><strong>{t("创作", "Creation")} {job.id.slice(0, 8)}</strong><small>{job.use_lora ? "LoRA" : t("基础模型", "Base model")} · {dateLabel(job.created_at)}</small></span><em>{labels[job.status] || job.status}</em></button>)}</div>
        </div>
      </div>
    </section>
  );
}
