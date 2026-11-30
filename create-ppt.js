const pptxgen = require("pptxgenjs");
const React = require("react");
const ReactDOMServer = require("react-dom/server");
const sharp = require("sharp");

// ── Icon helpers ──
const icons = {};
function renderIconSvg(IconComponent, color = "#000000", size = 256) {
  return ReactDOMServer.renderToStaticMarkup(
    React.createElement(IconComponent, { color, size: String(size) })
  );
}
async function iconToBase64Png(IconComponent, color, size = 256) {
  const svg = renderIconSvg(IconComponent, color, size);
  const pngBuffer = await sharp(Buffer.from(svg)).png().toBuffer();
  return "image/png;base64," + pngBuffer.toString("base64");
}

async function loadIcons() {
  const { FaRobot, FaSearch, FaProjectDiagram, FaServer, FaShieldAlt, FaCheckCircle, FaArrowRight, FaBrain, FaStream, FaMemory, FaDocker, FaFileAlt } = require("react-icons/fa");
  const { SiFastapi, SiNextdotjs, SiChromadb, SiPytest, SiRedis, SiPostgresql, SiCelery } = require("react-icons/si");
  const { TbEngine } = require("react-icons/tb");

  const load = async (name, comp, color) => {
    icons[name] = await iconToBase64Png(comp, color, 256);
  };

  await load("robot", FaRobot, "#1E2761");
  await load("search", FaSearch, "#1E2761");
  await load("diagram", FaProjectDiagram, "#1E2761");
  await load("server", FaServer, "#1E2761");
  await load("check", FaCheckCircle, "#16A34A");
  await load("arrow", FaArrowRight, "#1E2761");
  await load("brain", FaBrain, "#1E2761");
  await load("stream", FaStream, "#1E2761");
  await load("memory", FaMemory, "#1E2761");
  await load("docker", FaDocker, "#1E2761");
  await load("file", FaFileAlt, "#1E2761");
  await load("shield", FaShieldAlt, "#1E2761");

  // White versions for dark backgrounds
  await load("robotW", FaRobot, "#FFFFFF");
  await load("brainW", FaBrain, "#FFFFFF");
  await load("checkW", FaCheckCircle, "#FFFFFF");
  await load("searchW", FaSearch, "#FFFFFF");
  await load("diagramW", FaProjectDiagram, "#FFFFFF");
  await load("streamW", FaStream, "#FFFFFF");

  return icons;
}

// ── Color palette ──
const C = {
  navy: "1E2761",
  navyLight: "2E3B7A",
  ice: "CADCFC",
  iceDark: "A0B8E8",
  white: "FFFFFF",
  offWhite: "F5F7FA",
  dark: "0F172A",
  green: "16A34A",
  greenLight: "DCFCE7",
  orange: "EA580C",
  orangeLight: "FFF7ED",
  gray: "64748B",
  grayLight: "E2E8F0",
};

function makeShadow() {
  return { type: "outer", blur: 4, offset: 2, angle: 135, color: "000000", opacity: 0.08 };
}

async function main() {
  await loadIcons();

  const pres = new pptxgen();
  pres.layout = "LAYOUT_16x9";
  pres.author = "xiaoman";
  pres.title = "RAG 电商智能客服系统";

  // ═══ SLIDE 1: COVER ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.navy };
    // Top accent bar
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 0.06, fill: { color: C.ice } });
    // Left accent bar
    s.addShape(pres.shapes.RECTANGLE, { x: 0.8, y: 1.2, w: 0.06, h: 2.4, fill: { color: C.ice } });
    // Robot icon circle
    s.addShape(pres.shapes.OVAL, { x: 4.5, y: 1.5, w: 1.0, h: 1.0, fill: { color: "FFFFFF", transparency: 15 } });
    s.addImage({ data: icons.robotW, x: 4.65, y: 1.65, w: 0.7, h: 0.7 });
    // Title
    s.addText("RAG 电商智能客服系统", { x: 1.2, y: 2.8, w: 7.6, h: 0.8, fontFace: "Arial Black", fontSize: 40, color: C.white, bold: true, align: "center" });
    // Subtitle
    s.addText("从零构建的新一代 AI 客服 — 让机器真正理解你的商品", { x: 1.2, y: 3.6, w: 7.6, h: 0.6, fontFace: "Arial", fontSize: 16, color: C.ice, align: "center" });
    // Divider
    s.addShape(pres.shapes.RECTANGLE, { x: 3.5, y: 4.4, w: 3.0, h: 0.02, fill: { color: C.ice, transparency: 40 } });
    // Author
    s.addText("xiaoman  |  2026", { x: 1.2, y: 4.7, w: 7.6, h: 0.5, fontFace: "Arial", fontSize: 12, color: C.ice, align: "center", transparency: 30 });
  }

  // ═══ SLIDE 2: 项目背景 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.offWhite };
    // Section header
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("项目背景：电商客服的三大痛点", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    const pains = [
      { title: "人力成本高", desc: "7×24 小时值守需要排班，人力成本持续增长。高峰期响应慢，客户流失严重。" },
      { title: "知识割裂", desc: "商品信息分散在后台、手册、培训文档中。客服需要记忆海量信息，培训周期长。" },
      { title: "传统机器人太笨", desc: "关键词匹配式客服只会弹固定话术。用户换种问法就识别不了，体验极差。" },
    ];

    pains.forEach((p, i) => {
      const y = 1.6 + i * 1.3;
      // Card
      s.addShape(pres.shapes.RECTANGLE, { x: 0.8, y, w: 8.4, h: 1.05, fill: { color: C.white }, shadow: makeShadow() });
      // Red accent
      s.addShape(pres.shapes.RECTANGLE, { x: 0.8, y, w: 0.07, h: 1.05, fill: { color: C.orange } });
      // Number
      s.addText(`0${i + 1}`, { x: 1.2, y: y + 0.12, w: 0.6, h: 0.4, fontFace: "Arial Black", fontSize: 24, color: C.orange, margin: 0 });
      // Title
      s.addText(p.title, { x: 1.8, y: y + 0.1, w: 7, h: 0.35, fontFace: "Arial", fontSize: 16, color: C.navy, bold: true, margin: 0 });
      // Desc
      s.addText(p.desc, { x: 1.8, y: y + 0.48, w: 6.8, h: 0.4, fontFace: "Arial", fontSize: 12, color: C.gray, margin: 0 });
    });
  }

  // ═══ SLIDE 3: 解决方案 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.offWhite };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("解决方案：RAG + Agent 智能客服", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    // Left: workflow
    const steps = [
      { label: "用户提问", desc: "自然语言输入" },
      { label: "Agent 路由", desc: "智能判断意图" },
      { label: "知识检索", desc: "向量+关键词混合搜索" },
      { label: "LLM 生成", desc: "DeepSeek 理解+回答" },
      { label: "流式返回", desc: "逐字展示给用户" },
    ];

    steps.forEach((st, i) => {
      const y = 1.5 + i * 0.75;
      // Icon circle
      s.addShape(pres.shapes.OVAL, { x: 0.8, y, w: 0.5, h: 0.5, fill: { color: C.navy } });
      s.addText(`${i + 1}`, { x: 0.8, y, w: 0.5, h: 0.5, fontFace: "Arial Black", fontSize: 16, color: C.white, align: "center", valign: "middle", margin: 0 });
      s.addText(st.label, { x: 1.5, y: y + 0.02, w: 2.2, h: 0.3, fontFace: "Arial", fontSize: 14, color: C.navy, bold: true, margin: 0 });
      s.addText(st.desc, { x: 1.5, y: y + 0.28, w: 2.2, h: 0.2, fontFace: "Arial", fontSize: 10, color: C.gray, margin: 0 });
      // Arrow
      if (i < steps.length - 1) {
        s.addText("↓", { x: 0.95, y: y + 0.52, w: 0.2, h: 0.2, fontFace: "Arial", fontSize: 12, color: C.iceDark, align: "center" });
      }
    });

    // Right: key insight card
    s.addShape(pres.shapes.RECTANGLE, { x: 5.0, y: 1.5, w: 4.2, h: 3.6, fill: { color: C.white }, shadow: makeShadow() });
    s.addShape(pres.shapes.RECTANGLE, { x: 5.0, y: 1.5, w: 4.2, h: 0.06, fill: { color: C.navy } });
    s.addText("核心思路", { x: 5.3, y: 1.8, w: 3.6, h: 0.4, fontFace: "Arial Black", fontSize: 16, color: C.navy, margin: 0 });
    s.addText([
      { text: "不动模型，给它配知识库", options: { breakLine: true, bullet: true, fontSize: 13 } },
      { text: "用户问题 → 检索相关文档 → 喂给 LLM → 生成回答", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "", options: { breakLine: true, fontSize: 6 } },
      { text: "零成本拥有企业级 AI 客服", options: { breakLine: true, bullet: true, fontSize: 13 } },
      { text: "不需要训练模型，不需要 GPU 集群", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "", options: { breakLine: true, fontSize: 6 } },
      { text: "灌入文档即可上岗", options: { breakLine: true, bullet: true, fontSize: 13 } },
      { text: "支持 PDF / Word / Markdown / TXT 自动解析", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
    ], { x: 5.3, y: 2.3, w: 3.6, h: 2.5, fontFace: "Arial", color: C.navy, valign: "top" });
  }

  // ═══ SLIDE 4: 技术架构 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.white };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("核心技术架构", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    // Architecture layers
    const layers = [
      { name: "前端层", tech: "Next.js 14 + React + Tailwind CSS", color: "3B82F6", y: 1.5, desc: "SSR 渲染 / 响应式布局 / SSE 流式接收" },
      { name: "API 层", tech: "FastAPI + Uvicorn + SSE", color: "16A34A", y: 2.3, desc: "JWT 认证 / 参数校验 / 流式响应" },
      { name: "RAG 管线", tech: "LangGraph + ChromaDB + BM25", color: "EA580C", y: 3.1, desc: "Agent 路由 → 混合检索 → 重排序 → 生成" },
      { name: "数据层", tech: "PostgreSQL + Redis + Celery", color: "8B5CF6", y: 3.9, desc: "ORM 模型 / 异步任务 / 缓存管理" },
    ];

    layers.forEach((l) => {
      s.addShape(pres.shapes.RECTANGLE, { x: 0.8, y: l.y, w: 8.4, h: 0.65, fill: { color: C.offWhite } });
      s.addShape(pres.shapes.RECTANGLE, { x: 0.8, y: l.y, w: 0.07, h: 0.65, fill: { color: l.color } });
      s.addText(l.name, { x: 1.2, y: l.y + 0.05, w: 1.5, h: 0.3, fontFace: "Arial Black", fontSize: 13, color: l.color, margin: 0 });
      s.addText(l.tech, { x: 1.2, y: l.y + 0.32, w: 3.8, h: 0.25, fontFace: "Arial", fontSize: 9, color: C.gray, margin: 0 });
      s.addText(l.desc, { x: 5.2, y: l.y + 0.08, w: 3.8, h: 0.5, fontFace: "Arial", fontSize: 11, color: C.navy, margin: 0, valign: "middle" });
    });

    // Bottom: data flow
    s.addShape(pres.shapes.RECTANGLE, { x: 0.8, y: 4.8, w: 8.4, h: 0.55, fill: { color: C.navy } });
    s.addText([
      { text: "数据流：", options: { bold: true, fontSize: 11 } },
      { text: "用户提问 → Agent 路由 → 混合检索 → 文档评估 → LLM 生成 → SSE 流式 → 前端展示", options: { fontSize: 11 } },
    ], { x: 1.0, y: 4.8, w: 8.0, h: 0.55, fontFace: "Arial", color: C.white, valign: "middle", margin: 0 });
  }

  // ═══ SLIDE 5: Agent 路由器 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.white };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("Agent 路由器：双层决策机制", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    // Two layers
    // Layer 1
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 1.5, w: 4.2, h: 3.2, fill: { color: C.offWhite }, shadow: makeShadow() });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 1.5, w: 4.2, h: 0.06, fill: { color: C.green } });
    s.addText("第一层：规则引擎", { x: 0.8, y: 1.75, w: 3.6, h: 0.35, fontFace: "Arial Black", fontSize: 15, color: C.green, margin: 0 });
    s.addText([
      { text: "零延迟、零成本", options: { breakLine: true, bullet: true, fontSize: 12, bold: true } },
      { text: "30+ 正则模式覆盖 90% 常见场景", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "问候 → 闲聊    |    价格/配置 → 检索", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "优先级最高，命中即决策", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
    ], { x: 0.8, y: 2.2, w: 3.6, h: 2.2, fontFace: "Arial", color: C.navy, valign: "top" });

    // Layer 2
    s.addShape(pres.shapes.RECTANGLE, { x: 5.3, y: 1.5, w: 4.2, h: 3.2, fill: { color: C.offWhite }, shadow: makeShadow() });
    s.addShape(pres.shapes.RECTANGLE, { x: 5.3, y: 1.5, w: 4.2, h: 0.06, fill: { color: C.orange } });
    s.addText("第二层：LLM 路由", { x: 5.6, y: 1.75, w: 3.6, h: 0.35, fontFace: "Arial Black", fontSize: 15, color: C.orange, margin: 0 });
    s.addText([
      { text: "高精度兜底，处理模糊问题", options: { breakLine: true, bullet: true, fontSize: 12, bold: true } },
      { text: "规则无法判断时调用 DeepSeek", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "Temperature=0，结果稳定可预期", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "失败自动 fallback 到检索（安全策略）", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
    ], { x: 5.6, y: 2.2, w: 3.6, h: 2.2, fontFace: "Arial", color: C.navy, valign: "top" });

    // Bottom note
    s.addText("➤ 结果：闲聊类秒回（0 API 成本），查询类精准检索。融合规则的速度优势和 LLM 的语义理解能力。", { x: 0.5, y: 5.0, w: 9.0, h: 0.4, fontFace: "Arial", fontSize: 11, color: C.gray, margin: 0 });
  }

  // ═══ SLIDE 6: 混合检索 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.white };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("混合检索：向量 + BM25 + RRF 融合", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    // Three columns
    const cols = [
      { title: "向量检索", sub: "ChromaDB", items: ["语义相似度匹配", "Cosine 距离", "字符 n-gram 特征", "API 嵌入模型可选"], color: "3B82F6" },
      { title: "关键词检索", sub: "BM25Okapi", items: ["精确字符匹配", "TF-IDF 加权", "中文逐字分词", "实时增量索引"], color: "16A34A" },
      { title: "RRF 融合", sub: "Reciprocal Rank Fusion", items: ["排名加权融合", "k=60 平滑参数", "取长补短互补", "Top-5 最终结果"], color: "EA580C" },
    ];

    cols.forEach((col, i) => {
      const x = 0.5 + i * 3.15;
      s.addShape(pres.shapes.RECTANGLE, { x, y: 1.5, w: 2.85, h: 3.6, fill: { color: C.offWhite }, shadow: makeShadow() });
      s.addShape(pres.shapes.RECTANGLE, { x, y: 1.5, w: 2.85, h: 0.06, fill: { color: col.color } });
      s.addText(col.title, { x: x + 0.2, y: 1.75, w: 2.45, h: 0.3, fontFace: "Arial Black", fontSize: 14, color: col.color, margin: 0 });
      s.addText(col.sub, { x: x + 0.2, y: 2.05, w: 2.45, h: 0.2, fontFace: "Arial", fontSize: 9, color: C.gray, margin: 0 });
      col.items.forEach((item, j) => {
        s.addText([
          { text: "✓ ", options: { color: col.color, bold: true } },
          { text: item, options: {} },
        ], { x: x + 0.2, y: 2.5 + j * 0.5, w: 2.45, h: 0.4, fontFace: "Arial", fontSize: 11, color: C.navy, margin: 0 });
      });
    });

    // Result
    s.addText("向量检索擅长语义理解，BM25 擅长精准匹配，RRF 融合后命中率比纯向量检索明显提升。", { x: 0.5, y: 5.2, w: 9.0, h: 0.3, fontFace: "Arial", fontSize: 11, color: C.gray, margin: 0 });
  }

  // ═══ SLIDE 7: LangGraph 状态图 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.white };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("LangGraph 六节点状态图编排", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    // Flow diagram
    const nodes = [
      { label: "分析", desc: "问题特征", color: "3B82F6" },
      { label: "路由", desc: "Agent 决策", color: "8B5CF6" },
      { label: "检索", desc: "向量+BM25", color: "EA580C" },
      { label: "评估", desc: "重排+过滤", color: "F59E0B" },
      { label: "生成", desc: "LLM 回答", color: "16A34A" },
      { label: "幻觉检测", desc: "引用验证", color: "EF4444" },
    ];

    nodes.forEach((n, i) => {
      const x = 0.3 + i * 1.6;
      // Node box
      s.addShape(pres.shapes.RECTANGLE, { x, y: 1.8, w: 1.35, h: 1.0, fill: { color: n.color } });
      s.addText(n.label, { x, y: 1.9, w: 1.35, h: 0.45, fontFace: "Arial Black", fontSize: 14, color: C.white, align: "center", valign: "middle", margin: 0 });
      s.addText(n.desc, { x, y: 2.35, w: 1.35, h: 0.35, fontFace: "Arial", fontSize: 9, color: C.white, align: "center", valign: "middle", margin: 0, transparency: 20 });
      // Arrow
      if (i < nodes.length - 1) {
        s.addText("→", { x: x + 1.35, y: 1.8, w: 0.25, h: 1.0, fontFace: "Arial", fontSize: 18, color: C.gray, align: "center", valign: "middle" });
      }
    });

    // Features below
    const features = [
      { title: "自动重试", desc: "检索无结果时自动改写查询，最多重试 2 次" },
      { title: "条件分支", desc: "闲聊直接回复，检索走 RAG 管线，互不干扰" },
      { title: "状态管理", desc: "TypedDict 定义状态，类型安全，节点间数据传递清晰" },
      { title: "可扩展", desc: "每个节点独立可替换，后续可拆成微服务" },
    ];

    features.forEach((f, i) => {
      const x = 0.3 + i * 2.5;
      s.addShape(pres.shapes.RECTANGLE, { x, y: 3.3, w: 2.2, h: 1.8, fill: { color: C.offWhite }, shadow: makeShadow() });
      s.addText(f.title, { x: x + 0.15, y: 3.45, w: 1.9, h: 0.35, fontFace: "Arial", fontSize: 12, color: C.navy, bold: true, margin: 0 });
      s.addText(f.desc, { x: x + 0.15, y: 3.85, w: 1.9, h: 1.0, fontFace: "Arial", fontSize: 10, color: C.gray, margin: 0 });
    });
  }

  // ═══ SLIDE 8: 流式输出与记忆 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.white };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("SSE 流式输出 + 多轮对话记忆", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    // Left: SSE
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 1.5, w: 4.2, h: 3.5, fill: { color: C.offWhite }, shadow: makeShadow() });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 1.5, w: 4.2, h: 0.06, fill: { color: C.navy } });
    s.addText("SSE 流式输出", { x: 0.8, y: 1.75, w: 3.6, h: 0.35, fontFace: "Arial Black", fontSize: 15, color: C.navy, margin: 0 });
    s.addText([
      { text: "Server-Sent Events 协议", options: { breakLine: true, bullet: true, bold: true } },
      { text: "比 WebSocket 更简单，HTTP 原生支持", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "", options: { breakLine: true, fontSize: 6 } },
      { text: "逐字展示，体验流畅", options: { breakLine: true, bullet: true, bold: true } },
      { text: "Token 级流式返回，用户无需等待完整生成", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "", options: { breakLine: true, fontSize: 6 } },
      { text: "引用来源实时推送", options: { breakLine: true, bullet: true, bold: true } },
      { text: "文档引用在流式开始前推送，前端即时展示", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
    ], { x: 0.8, y: 2.2, w: 3.6, h: 2.5, fontFace: "Arial", color: C.navy, valign: "top", fontSize: 12 });

    // Right: Memory
    s.addShape(pres.shapes.RECTANGLE, { x: 5.3, y: 1.5, w: 4.2, h: 3.5, fill: { color: C.offWhite }, shadow: makeShadow() });
    s.addShape(pres.shapes.RECTANGLE, { x: 5.3, y: 1.5, w: 4.2, h: 0.06, fill: { color: C.navy } });
    s.addText("多轮对话 Memory", { x: 5.6, y: 1.75, w: 3.6, h: 0.35, fontFace: "Arial Black", fontSize: 15, color: C.navy, margin: 0 });
    s.addText([
      { text: "Token 感知的滑动窗口", options: { breakLine: true, bullet: true, bold: true } },
      { text: "3000 token 上下文，智能截断历史", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "", options: { breakLine: true, fontSize: 6 } },
      { text: "最少保留 3 轮完整对话", options: { breakLine: true, bullet: true, bold: true } },
      { text: "保证指代消解（'那个' '它' 能正确理解）", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
      { text: "", options: { breakLine: true, fontSize: 6 } },
      { text: "历史摘要压缩（可选）", options: { breakLine: true, bullet: true, bold: true } },
      { text: "超长对话自动提取早期关键信息为摘要", options: { breakLine: true, bullet: true, fontSize: 11, color: C.gray } },
    ], { x: 5.6, y: 2.2, w: 3.6, h: 2.5, fontFace: "Arial", color: C.navy, valign: "top", fontSize: 12 });
  }

  // ═══ SLIDE 9: 工程能力 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.white };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("工程能力：测试 · 部署 · 文档解析", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    // Three cards
    const eng = [
      {
        icon: "check",
        title: "219 个单元测试",
        color: C.green,
        items: [
          "pytest + httpx.AsyncClient",
          "隔离 SQLite 测试数据库",
          "覆盖认证/知识库/路由/检索/安全",
          "11 个测试文件，自动化回归",
        ],
      },
      {
        icon: "docker",
        title: "Docker Compose 一键部署",
        color: C.navy,
        items: [
          "7 个容器化服务协同",
          "Nginx 反向代理 + 限流",
          "PostgreSQL 生产级数据库",
          "Celery 异步索引任务",
        ],
      },
      {
        icon: "file",
        title: "文档自动解析入库",
        color: C.orange,
        items: [
          "PDF / Word / Markdown / TXT",
          "编码自动检测（UTF-8→GBK→...）",
          "LangChain 文本分块",
          "拖拽上传，自动分词+向量化",
        ],
      },
    ];

    eng.forEach((e, i) => {
      const x = 0.5 + i * 3.15;
      s.addShape(pres.shapes.RECTANGLE, { x, y: 1.5, w: 2.85, h: 3.8, fill: { color: C.offWhite }, shadow: makeShadow() });
      s.addShape(pres.shapes.RECTANGLE, { x, y: 1.5, w: 2.85, h: 0.06, fill: { color: e.color } });
      s.addImage({ data: icons[e.icon], x: x + 0.2, y: 1.7, w: 0.4, h: 0.4 });
      s.addText(e.title, { x: x + 0.7, y: 1.75, w: 1.9, h: 0.35, fontFace: "Arial Black", fontSize: 13, color: e.color, margin: 0 });
      e.items.forEach((item, j) => {
        s.addText([
          { text: "• ", options: { color: e.color } },
          { text: item, options: {} },
        ], { x: x + 0.2, y: 2.4 + j * 0.55, w: 2.45, h: 0.45, fontFace: "Arial", fontSize: 10, color: C.gray, margin: 0 });
      });
    });
  }

  // ═══ SLIDE 10: 技术栈 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.offWhite };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("全栈技术清单", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    const categories = [
      { name: "后端框架", items: ["FastAPI", "Uvicorn", "Pydantic", "SQLAlchemy 2.0"] },
      { name: "AI / RAG", items: ["LangGraph", "DeepSeek API", "ChromaDB", "Sklearn TF-IDF"] },
      { name: "前端框架", items: ["Next.js 14", "React 18", "TypeScript", "Tailwind CSS"] },
      { name: "基础设施", items: ["PostgreSQL", "Redis", "Celery", "Docker Compose"] },
      { name: "测试", items: ["pytest", "httpx", "pytest-asyncio"] },
      { name: "部署", items: ["Nginx", "Let's Encrypt", "systemd"] },
    ];

    categories.forEach((cat, i) => {
      const col = i % 3;
      const row = Math.floor(i / 3);
      const x = 0.5 + col * 3.15;
      const y = 1.5 + row * 1.95;
      s.addShape(pres.shapes.RECTANGLE, { x, y, w: 2.85, h: 1.65, fill: { color: C.white }, shadow: makeShadow() });
      s.addShape(pres.shapes.RECTANGLE, { x, y, w: 2.85, h: 0.06, fill: { color: C.navy } });
      s.addText(cat.name, { x: x + 0.15, y: y + 0.2, w: 2.55, h: 0.3, fontFace: "Arial Black", fontSize: 12, color: C.navy, margin: 0 });
      s.addText(cat.items.join("  ·  "), { x: x + 0.15, y: y + 0.6, w: 2.55, h: 0.9, fontFace: "Arial", fontSize: 10, color: C.gray, margin: 0 });
    });
  }

  // ═══ SLIDE 11: 项目成果 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.white };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 1.1, fill: { color: C.navy } });
    s.addText("项目成果与数据", { x: 0.8, y: 0.2, w: 8.4, h: 0.7, fontFace: "Arial Black", fontSize: 26, color: C.white, margin: 0 });

    // Big number callouts
    const stats = [
      { num: "219", label: "单元测试", sub: "覆盖 11 个测试文件" },
      { num: "6", label: "编排节点", sub: "LangGraph 状态图" },
      { num: "7", label: "微服务", sub: "Docker 容器化" },
      { num: "4", label: "文档格式", sub: "PDF/Word/MD/TXT" },
    ];

    stats.forEach((st, i) => {
      const x = 0.5 + i * 2.35;
      s.addShape(pres.shapes.RECTANGLE, { x, y: 1.5, w: 2.05, h: 2.0, fill: { color: C.offWhite }, shadow: makeShadow() });
      s.addText(st.num, { x, y: 1.6, w: 2.05, h: 0.9, fontFace: "Arial Black", fontSize: 48, color: C.navy, align: "center", valign: "middle", margin: 0 });
      s.addText(st.label, { x, y: 2.5, w: 2.05, h: 0.4, fontFace: "Arial", fontSize: 14, color: C.navy, bold: true, align: "center", margin: 0 });
      s.addText(st.sub, { x, y: 2.85, w: 2.05, h: 0.35, fontFace: "Arial", fontSize: 10, color: C.gray, align: "center", margin: 0 });
    });

    // Bottom: feature list
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 3.9, w: 9.0, h: 1.5, fill: { color: C.offWhite } });
    s.addText("核心功能清单", { x: 0.8, y: 4.0, w: 4.0, h: 0.35, fontFace: "Arial Black", fontSize: 13, color: C.navy, margin: 0 });

    const checklist = [
      "Agent 路由器 — 闲置问题秒回，查询类精准检索",
      "混合检索 — 向量 + BM25 + RRF 融合，命中率显著提升",
      "LangGraph 编排 — 6 节点可扩展状态图",
      "SSE 流式 + 多轮记忆 — 流畅体验，上下文不丢失",
      "文档解析 — 拖拽上传 PDF/Word，自动分词入库",
      "Docker 部署 — 7 个服务一键启动",
    ];
    checklist.forEach((item, i) => {
      const col = i < 3 ? 0 : 1;
      s.addText(`✓ ${item}`, { x: 0.8 + col * 4.5, y: 4.45 + (i % 3) * 0.28, w: 4.3, h: 0.25, fontFace: "Arial", fontSize: 10, color: C.gray, margin: 0 });
    });
  }

  // ═══ SLIDE 12: 总结 ═══
  {
    const s = pres.addSlide();
    s.background = { color: C.navy };
    s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 10, h: 0.06, fill: { color: C.ice } });

    s.addText("总结与展望", { x: 0.8, y: 0.5, w: 8.4, h: 0.8, fontFace: "Arial Black", fontSize: 32, color: C.white, align: "center", margin: 0 });

    // Summary points
    const summaryPts = [
      "从 0 到 1 独立完成全栈 RAG 智能客服系统",
      "架构对标第三代 AI 客服标准，与行业头部方案同款技术路线",
      "完善的工程实践：测试、文档、部署、安全",
      "可无缝切换到通义千问、智谱 GLM 等国产大模型",
    ];

    summaryPts.forEach((pt, i) => {
      s.addShape(pres.shapes.RECTANGLE, { x: 1.5, y: 1.7 + i * 0.65, w: 7.0, h: 0.5, fill: { color: C.white, transparency: 90 } });
      s.addText(`✦  ${pt}`, { x: 1.7, y: 1.7 + i * 0.65, w: 6.6, h: 0.5, fontFace: "Arial", fontSize: 13, color: C.white, valign: "middle", margin: 0 });
    });

    // Divider
    s.addShape(pres.shapes.RECTANGLE, { x: 3.5, y: 4.3, w: 3.0, h: 0.02, fill: { color: C.ice, transparency: 40 } });

    // Future
    s.addText("下一步方向", { x: 0.8, y: 4.5, w: 8.4, h: 0.4, fontFace: "Arial Black", fontSize: 14, color: C.ice, align: "center", margin: 0 });
    s.addText("API 嵌入模型  →  语义向量库升级  →  多语言支持  →  语音交互", { x: 0.8, y: 4.9, w: 8.4, h: 0.35, fontFace: "Arial", fontSize: 11, color: C.ice, align: "center", margin: 0, transparency: 30 });

    // Gitee
    s.addText("gitee.com/yamjin/ragzhinengkefu", { x: 0.8, y: 5.3, w: 8.4, h: 0.3, fontFace: "Arial", fontSize: 10, color: C.ice, align: "center", margin: 0, transparency: 40 });
  }

  // ── Write file ──
  await pres.writeFile({ fileName: "C:\\Users\\李勇超\\Desktop\\rag-ecommerce\\rag-ecommerce-project.pptx" });
  console.log("PPT saved: rag-ecommerce-project.pptx");
}

main().catch(err => { console.error(err); process.exit(1); });
