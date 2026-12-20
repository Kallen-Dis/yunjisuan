"use strict";

const byId = (id) => document.getElementById(id);
const roleIcons = { inventory: "库", pricing: "价", planner: "策" };
const strategyNames = { dynamic: "动态调度", reuse: "动态调度＋历史复用", "round-robin": "固定轮询" };
const actionNames = { produce: "生成产物", verify: "复核主张", independent: "独立运行", no_work: "无需调用" };
const metricNames = { stock: "库存主张", quantity: "限量主张", margin: "利润主张" };
const judgmentNames = { stock: "库存依据", margin: "利润依据", selection: "选品依据", correction: "纠偏依据" };
const state = { meta: null, view: null, history: [], report: null, retest: false, busy: false,
    tab: "evidence", proof: null, strategy: localStorage.getItem("promo-strategy") || "dynamic" };
// Unsent drafts belong to one chat in this tab only.
const drafts = new Map();
let noticeTimer;

function node(tag, className = "", text = "") {
    const element = document.createElement(tag);
    element.className = className;
    element.textContent = text;
    return element;
}

function button(text, className, onClick) {
    const element = node("button", className, text);
    element.type = "button";
    element.addEventListener("click", onClick);
    return element;
}

function money(cents) {
    return cents == null ? "待核实" : new Intl.NumberFormat("zh-CN", {
        style: "currency", currency: "CNY", maximumFractionDigits: 2, minimumFractionDigits: 0,
    }).format(cents / 100);
}

function number(value) {
    return value == null ? "—" : value.toLocaleString("zh-CN");
}

function roleName(role) {
    return role === "system" ? "系统" : state.meta?.roles[role] || role || "系统";
}

function productName(sku) {
    return state.meta?.products.find((product) => product.sku === sku)?.name || sku;
}

function shortTime(iso) {
    return new Intl.DateTimeFormat("zh-CN", {
        month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit",
    }).format(new Date(iso));
}

async function request(path, payload) {
    const options = payload === undefined ? {} : {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    };
    const response = await fetch(path, options);
    const result = await response.json();
    if (!response.ok) throw Object.assign(new Error(result.error || "请求未完成。"), {code: result.code});
    return result;
}

function showError(message) {
    const notice = byId("notice");
    notice.textContent = message;
    notice.hidden = false;
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => { notice.hidden = true; }, 6000);
}

function updateControls() {
    const exhausted = state.view?.remaining === 0;
    const editable = state.view?.editable && !state.busy && !exhausted;
    byId("conditions").hidden = state.view?.strategy !== "reuse";
    byId("finish-chat").disabled = !state.view?.editable || state.busy;
    byId("finish-chat").textContent = state.view?.output?.status === "ready" ? "提交方案" : "结束并保存";
    byId("chat-actions").hidden = !state.view?.editable;
    for (const id of ["message", "open-coupon", "stock-demo", "conditions"]) {
        byId(id).disabled = !editable;
    }
    byId("send").disabled = !editable || !byId("message").value.trim();
    for (const id of ["new-chat", "open-spot", "open-settings"]) {
        byId(id).disabled = state.busy || !state.meta;
    }
    byId("composer-status").textContent = state.busy ? "正在执行，请稍候…" :
        exhausted && state.view.editable ? "回合已用完，请保存当前结果。" :
        editable ? "可输入 A 有300件，C 限量200件，B 单件利润21元。消息只用于核实。" : "当前记录可回看。";
}

async function refreshChangedSession() {
    const view = await request("/api/sessions/" + state.view.id);
    setView(view);
    await refreshHistory();
    showError(view.editable ? "会话已更新，已同步其他窗口的结果。本次操作未执行，请核对后再操作。" :
        "此会话已结束，已载入保存的记录。");
}

async function task(work) {
    if (state.busy) return;
    state.busy = true;
    updateControls();
    try {
        await work();
    } catch (error) {
        if (error.code === "session_changed") {
            try {
                await refreshChangedSession();
            } catch (refreshError) {
                showError(refreshError.message);
            }
        } else showError(error.message);
    } finally {
        state.busy = false;
        updateControls();
    }
}

function renderHistory() {
    const history = byId("history");
    history.replaceChildren();
    byId("history-count").textContent = state.history.length || "";
    for (const entry of state.history) {
        const item = button("", "history-item", () => task(async () => {
            setView(await request("/api/sessions/" + entry.id));
            document.body.dataset.history = "false";
        }));
        const label = node("div");
        label.append(node("strong", "", entry.title), node("small", "", shortTime(entry.updated)));
        const icon = node("span", "history-icon", entry.kind === "spot" ? "◇" : "▤");
        icon.setAttribute("aria-hidden", "true");
        item.append(icon, label);
        if (state.view?.id === entry.id) item.setAttribute("aria-current", "true");
        history.append(item);
    }
}

function setView(view, scroll = "end") {
    const input = byId("message");
    if (state.view?.id !== view.id || !view.editable) {
        if (state.view?.editable && input.value && state.view.id !== view.id) {
            drafts.set(state.view.id, input.value);
        }
        input.value = view.editable ? drafts.get(view.id) || "" : "";
        drafts.delete(view.id);
    }
    state.view = view;
    state.proof = null;
    state.tab = "evidence";
    sessionStorage.setItem("promo-current", view.id);
    localStorage.setItem("promo-current", view.id);
    byId("view-title").textContent = view.title;
    const status = byId("view-status");
    status.textContent = view.kind === "spot" ? "独立抽测" :
        view.editable ? strategyNames[view.strategy] : view.status !== "finished" ? "历史会话" :
        view.output?.status === "ready" ? "已提交" : "已保存，未发布";
    status.className = "status " + (view.editable ? "neutral" : view.output?.status === "blocked" ? "warn" : "");
    renderHistory();
    renderMessages(scroll);
    renderInsights();
    updateControls();
}

async function refreshHistory() {
    state.history = await request("/api/sessions");
    renderHistory();
}

function eventText(record, view) {
    const event = record.data;
    if (event.type === "initial") {
        const c = event.constraints;
        return `为${c.region}规划一场 ${c.quantity} 件的单品促销，优惠券 ${money(c.coupon)}，单件利润至少 ${money(c.min_margin)}。`;
    }
    if (event.type === "independent") {
        if (view.role === "inventory") return `查询 ${view.skus[0]} 在${view.constraints.region}的可售库存。`;
        if (view.role === "pricing") return `核算 ${view.skus[0]} 发放 ${money(view.constraints.coupon)} 优惠券后的单件利润，底线为 ${money(view.constraints.min_margin)}。`;
        return `使用${view.constraints.region}库存与 ${money(view.constraints.coupon)} 券的归档定价产物，验证 ${view.constraints.quantity} 件的活动方案。`;
    }
    if (event.text) return event.text;
    if (event.type === "confirm") return "确认当前条件";
    if (event.type === "update") {
        const names = {quantity: "限量", coupon: "券额", region: "地区", min_margin: "利润底线"};
        return Object.entries(event.changes).map(([key, v]) => names[key] + " " +
            (key === "region" ? v : key === "quantity" ? v + " 件" : money(v))).join("、") || "条件未变";
    }
    return (event.claims || []).map(c => c.sku + " " + metricNames[c.metric] + " " +
        (c.metric === "margin" ? money(c.claimed) : c.claimed + " 件")).join("、");
}

function message(text, role, record, subtitle, content) {
    const isUser = role === "user";
    const item = node("article", "message" + (isUser ? " user" : ""));
    const avatar = node("span", "avatar " + (isUser ? "user-avatar" : role), isUser ? "我" : roleIcons[role] || "✓");
    avatar.setAttribute("aria-hidden", "true");
    const bubble = node("div", "bubble");
    const heading = node("div", "speaker", isUser ? "你" : roleName(role));
    if (subtitle) heading.append(node("span", "speaker-tag", subtitle));
    bubble.append(heading, node("p", "", text));
    if (content) bubble.append(content);
    if (record) bubble.append(button("查看产物与证据", "message-link", () => openProof(state.view, record)));
    item.append(...(isUser ? [bubble, avatar] : [avatar, bubble]));
    return item;
}

function resultTable(view) {
    const rows = view.output.rows;
    if (!rows) return planCard(view.output);
    const table = node("table", "review-table spot-output");
    const header = node("tr");
    const titles = view.role === "inventory" ? ["商品", "仓库", "可售"] : ["商品", "券后价", "单件利润", "达标"];
    for (const title of titles) header.append(node("th", "", title));
    const head = node("thead");
    head.append(header);
    const body = node("tbody");
    for (const [sku, row] of Object.entries(rows)) {
        const values = view.role === "inventory" ?
            [sku, row.warehouse || "待核实", row.available == null ? "待核实" : row.available + " 件"] :
            [sku, money(row.pay_price), money(row.margin), row.eligible ? "通过" : "未通过"];
        const line = node("tr");
        for (const value of values) line.append(node("td", "", value));
        body.append(line);
    }
    table.append(head, body);
    return table;
}

function renderMessages(scroll) {
    const list = byId("messages");
    list.replaceChildren();
    const view = state.view;
    if (!view) {
        list.append(node("p", "section-note", "新建会话即可开始促销决策。"));
        return;
    }
    const intro = node("section", "thread-intro");
    intro.append(node("h2", "", view.kind === "spot" ? "独立任务验证" : "促销方案讨论"));
    intro.append(node("p", "", view.kind === "spot" ?
        "本次仅执行选中的角色。结果可回查输入和所引用的资料。" :
        `华东与华南模拟库存 · ${strategyNames[view.strategy]} · ${view.metrics.turns} 个调度回合`));
    const model = view.records.find(r => r.kind === "session")?.data.model_name ||
        view.records.find(r => r.kind === "model_call")?.data.model;
    const mode = view.mode === "offline" ? "离线规则" : view.mode === "local-llm" ? "本地模型" : "在线模型";
    intro.append(node("p", "section-note", "本次记录 · " + mode + (model ? " · " + model : "")));
    list.append(intro);
    const byRecord = new Map(view.records.map(r => [r.id, r]));
    for (const record of view.records) {
        const data = record.data;
        if (record.kind === "event" && eventText(record, view)) {
            list.append(message(eventText(record, view), "user"));
            if (data.retained_margins?.length) {
                const info = node("div", "dispatch");
                info.append(button("券额未变，保留利润金额核查，按新底线重新判断是否达标", "message-link",
                    () => openProof(view, record.id)));
                list.append(info);
            }
            if (data.repeat_of?.length) {
                const info = node("div", "dispatch");
                info.append(button("本条消息合并了 " + data.repeat_of.length + " 项重复主张", "message-link",
                    () => openProof(view, record.id)));
                list.append(info);
            }
            for (const ref of new Set(data.prior_checks || [])) {
                if (!ref) continue;
                const check = byRecord.get(ref).data;
                const value = check.metric === "margin" ? money(check.claimed) : check.claimed + " 件";
                const status = check.status === "pending" ? "仍待核实" :
                    check.status === "rejected" ? "仍不采纳" : check.metric === "quantity" ? "库存足够" : "已核实";
                const line = node("div", "dispatch");
                const label = `${check.sku} ${metricNames[check.metric]} ${value} · ${status} · 沿用核查 ${ref}`;
                line.append(button(label, "message-link", () => openProof(view, ref)));
                list.append(line);
            }
        } else if (record.kind === "resolution" && data.clauses) {
            const text = data.clauses.map(c => `“${c.text}” · ${c.reason}`).join("\n");
            list.append(message(text, "system", record.id, "待澄清，未采纳"));
        } else if (record.kind === "reuse") {
            const line = node("div", "dispatch");
            const label = data.operation === "rescreen" ?
                `定价与利润 · 按新底线 ${money(data.inputs.min_margin)} 重新筛选，沿用 ${data.from} 的金额` :
                `${roleName(data.role)} · 条件恢复，复用 ${data.from}，未调用模型`;
            line.append(button(label, "message-link", () => openProof(view, record.id)));
            list.append(line);
        } else if (record.kind === "dispatch") {
            const line = node("div", "dispatch");
            const label = `${data.turn ? "回合 " + data.turn + " · " : ""}${roleName(data.role)} · ${actionNames[data.action]}`;
            line.append(button(label, "message-link", () => openProof(view, record.id)));
            list.append(line);
        } else if (record.kind === "message") {
            const output = byRecord.get(record.refs[0])?.data.output;
            const call = view.records[record.seq - 3]; // model_call, artifact, message
            const gaps = call?.kind === "model_call" ? call.data.missing_results : null;
            if (call?.kind === "model_call" && call.data.citation_error) {
                const info = node("div", "dispatch");
                info.append(button("模型引用不完整，查看未采用的说明", "message-link", () => openProof(view, call.id)));
                list.append(info);
            }
            if (data.origin === "llm" && (view.kind === "chat" || gaps?.length) && output) {
                const details = node("details");
                details.append(node("summary", "", gaps?.length ?
                    "模型原文 · 未完整说明 " + gaps.join("、") : "模型原文（不参与决策）"), node("p", "", data.text));
                const states = { pending: "待核实", verified: "已核实", rejected: "已拒绝" };
                const result = (output.resolutions || []).map(r => {
                    const value = r.metric === "margin" ? money(r.verified) : r.verified + " 件";
                    const proposed = r.metric === "margin" ? money(r.claimed) : r.claimed + " 件";
                    const fact = r.metric === "quantity" ? "可售上限" : "核实值";
                    const note = r.verified == null ? "" : `，${fact} ${value}`;
                    const verdict = r.metric === "quantity" && r.status === "verified" ? "库存足够" : states[r.status];
                    return `${r.sku} · ${metricNames[r.metric]} ${proposed} · ${verdict}${note}`;
                }).join("\n");
                const content = node("div");
                if (!result) content.append(resultTable({role: data.speaker, output}));
                content.append(details);
                list.append(message(result, data.speaker, record.refs[0], "结构化结果", content));
            } else {
                list.append(message(data.text, data.speaker, record.refs[0],
                    data.origin === "llm" ? "模型说明" : "核验结果",
                    view.kind === "spot" ? resultTable(view) : null));
            }
        } else if (record.kind === "final") {
            const result = data.status === "ready" ? `已提交 ${data.sku} · 限量 ${data.quantity} 件` :
                data.reason === "turn_budget_exhausted" ? "调度回合已用完，评估未完成，未提交方案。" : "当前条件下方案无法发布。";
            list.append(message(result, "system", record.id, "最终结论"));
        }
    }
    const viewport = byId("chat-scroll");
    viewport.scrollTop = scroll === "end" ? viewport.scrollHeight : 0;
}

function planCard(output, view) {
    const card = node("section", "summary-card");
    const header = node("div", "summary-header");
    const unfinished = output.reason === "turn_budget_exhausted";
    const heading = unfinished ? "评估未完成" : output.sku ? `${output.sku} · ${productName(output.sku)}` : "当前条件无法发布";
    header.append(node("h3", "", heading), node("span", output.status === "ready" ? "status" : "status warn",
        output.status === "ready" ? "可发布" : "待处理"));
    card.append(header);
    if (unfinished) {
        card.append(node("p", "section-note", "调度回合已用完，旧方案已失效。"));
        const steps = view?.remaining_steps || [];
        if (steps.length) {
            const work = steps.map(step => roleName(step.role) + " · " +
                (step.action === "no_work" ? "轮询等待" : actionNames[step.action]));
            card.append(node("p", "section-note", `条件不变时还需 ${steps.length} 回合 · ` + work.join(" → ")));
        }
        for (const q of output.unverified_claims || view?.pending || []) {
            const amount = q.metric === "margin" ? money(q.claimed) : q.claimed + " 件";
            const label = `${q.sku} · ${metricNames[q.metric]} ${amount} 未复核`;
            card.append(view && q.event ? button(label, "evidence-link", () => openProof(view, q.event)) :
                node("p", "section-note", label));
        }
        return card;
    }
    if (output.sku) {
        const stats = node("dl", "stats");
        for (const [title, value] of [["限量", output.quantity + " 件"], ["券额", money(output.coupon)], ["单件利润", money(output.margin)]]) {
            const cell = node("div");
            cell.append(node("dt", "", title), node("dd", "", value));
            stats.append(cell);
        }
        card.append(stats);
    } else if (output.alternative) {
        card.append(node("p", "section-note", `备选 ${output.alternative.sku}，${output.alternative.quantity} 件，需批准`));
    }
    if (output.pending_skus?.length) {
        const note = node("p", "section-note", `库存尚待核实 · ${output.pending_skus.join("、")}`);
        note.style.marginTop = "7px";
        card.append(note);
    }
    return card;
}

function openProof(source, id) {
    const previous = state.proof?.source === source ? [...state.proof.previous, state.proof.id].slice(-32) : [];
    state.proof = { source, id, previous };
    state.tab = "evidence";
    document.body.dataset.insights = "true";
    renderInsights();
}

function proofLabel(record) {
    if (!record) return "缺少记录";
    const data = record.data;
    const labels = {
        evidence: data.locator || record.id, artifact: roleName(data.role) + "产物",
        reuse: "历史复用", judgment: "业务判断", dispatch: "调度依据", constraint: "任务约束",
        message: roleName(data.speaker) + "发言", dispatch_result: "执行结果",
        resolution: "主张处置", event: "会话输入", final: "最终结论", model_call: "模型调用",
    };
    return labels[record.kind] || record.kind;
}

function resolutionStatus(data) {
    if (data.reason === "no_supported_claim") return "未识别到可核查内容";
    if (data.clauses) return "当时未采纳，需澄清";
    if (data.status === "rejected") return "已拒绝";
    if (data.status === "verified") return data.metric === "quantity" ? "库存足够" : "已核实";
    return "待核实";
}

// These links explain the discussion. They are not inputs to the business proof.
function discussionLinks(card, source, record, index) {
    const links = node("div", "proof-buttons");
    function link(r, label) {
        if (r && r !== record && !record.refs.includes(r.id)) {
            links.append(button((label || proofLabel(r)) + " · " + r.id, "chip-button", () => openProof(source, r.id)));
        }
    }
    const rows = source.records;
    if (record.kind === "final") {
        for (const [key, id] of Object.entries(record.data.judgments || {})) link(index.get(id), judgmentNames[key]);
        for (const r of rows) {
            if (r.kind === "resolution" && r.data.clauses) link(r, "当时未采纳的原话");
            if (r.kind === "resolution" && r.data.reason === "no_supported_claim") link(r, "未触发核查的消息");
        }
    }
    if (record.kind === "event") {
        for (const r of rows) {
            if (r.refs[0] !== record.id) continue;
            if (r.kind === "resolution") link(r, (r.data.sku || "") + " " + resolutionStatus(r.data));
            if (r.kind === "dispatch") link(r, "第 " + r.data.turn + " 回合");
            if (r.kind === "reuse") link(r, roleName(r.data.role) + "复用");
        }
    }
    if (record.kind === "judgment" || record.kind === "resolution") {
        for (const r of rows) {
            if (r.kind === "artifact" && r.refs.includes(record.id)) link(r);
        }
    }
    if (["dispatch", "dispatch_result", "artifact"].includes(record.kind)) {
        const result = record.kind === "dispatch_result" ? record : rows.find(r =>
            r.kind === "dispatch_result" && (record.kind === "dispatch" ?
                r.refs[0] === record.id : r.data.artifact_id === record.id));
        link(result, result?.data.status === "no_work" ? "执行结果 · 空转" : "执行结果");
        const artifact = record.kind === "artifact" ? record : index.get(result?.data.artifact_id);
        if (artifact) {
            link(artifact);
            link(rows.find(r => r.kind === "message" && r.refs[0] === artifact.id));
        }
    }
    if (links.childElementCount) card.append(node("h3", "", "关联记录"), links);
}

function recordDetails(record, index) {
    const data = record.data;
    const detail = node("div", "proof-stack");
    if (record.kind === "model_call" && data.citation_error) {
        const issue = data.citation_error;
        detail.append(node("p", "", "未采用的模型原文 · " + issue.summary),
            node("p", "section-note", "模型已引用 " + issue.supplied.join("、")),
            node("p", "", "缺少对应依据 " + issue.missing.join("、") + "，已采用规则说明。"));
    }
    if (record.kind === "dispatch" && data.ready_actions) {
        const event = index.get(record.refs[0]);
        const trigger = event?.data;
        const choices = Object.entries(data.ready_actions).map(([role, action]) =>
            roleName(role) + " · " + actionNames[action]);
        const why = {
            fixed_rotation: data.action === "no_work" ? "按固定次序轮到该角色，当前无任务，消耗一回合。" : "按固定次序执行本轮任务。",
            unverified_claim: "先核实群聊中的说法，再生成方案。",
            missing_or_stale_artifact: data.role === "planner" ? "库存与定价已就绪，需按当前条件生成方案。" :
                "当前条件下缺少有效产物，按候选顺序补齐。"
        };
        if (trigger?.type) detail.append(node("p", "section-note", "触发输入 · " + (eventText(event, {}) || trigger.type)));
        detail.append(node("p", "section-note", "可执行 · " + choices.join("、")),
            node("p", "", "第 " + data.turn + " 回合 · " + roleName(data.role) + " · " + actionNames[data.action]),
            node("p", "section-note", why[data.reason] || data.reason));
    }
    if (record.kind === "dispatch_result") {
        detail.append(node("p", "", data.status === "no_work" ? "本回合空转，没有生成产物或发言。" :
            roleName(data.role) + "已完成任务，产物 " + data.artifact_id));
    }
    if (record.kind === "message") {
        const origin = {llm: "模型原文", offline: "离线说明", fallback: "回退说明"};
        detail.append(node("p", "section-note", roleName(data.speaker) + " · " + (origin[data.origin] || data.origin)),
            node("p", "", data.text));
    }
    if (record.kind === "final") {
        detail.append(node("p", "", data.status === "ready" ?
            data.sku + " · 限量 " + data.quantity + " 件 · 单件利润 " + money(data.margin) :
            data.finish_reason === "turn_budget_exhausted" ? "回合已用完，未形成完整方案。" : "当前条件下没有已确认可发布的商品。"));
        if (data.pending_skus?.length) detail.append(node("p", "section-note", "库存未核实 · " + data.pending_skus.join("、")));
        for (const item of data.unverified_claims || []) {
            detail.append(node("p", "section-note", item.sku + " · " + metricNames[item.metric] + "未复核"));
        }
    }
    if (record.kind === "resolution") {
        detail.append(node("p", "", resolutionStatus(data)));
        for (const c of data.clauses || []) detail.append(node("p", "section-note", c.text + " · " + c.reason));
    }

    if (record.kind === "reuse") {
        const v = data.inputs;
        const match = data.role === "inventory" ? v.region :
            `券额 ${money(v.coupon)}，利润底线 ${money(v.min_margin)}`;
        detail.append(node("p", "section-note", data.operation === "rescreen" ?
            `券额仍为 ${money(v.coupon)}，沿用 ${data.from} 的券后价和单件利润。按新底线 ${money(v.min_margin)} 重新核算是否达标和最大可发券额，未调用模型。` :
            `${match} 与 ${data.from} 一致。商品与库存快照未变，已关联第 ${data.version} 版约束，策划仍需重新执行。`));
    }
    if (record.kind === "judgment" && ["unit_economics", "supplied_pricing"].includes(data.judgment) && data.value?.formula?.length === 4) {
        const result = data.value;
        const [price, coupon, cost, fee] = result.formula;
        const floor = record.refs.map(id => index.get(id)?.data).find(r => r?.field === "min_margin")?.value;
        const sku = index.get(record.refs[0])?.data.value?.sku;
        detail.append(node("p", "section-note", (sku ? sku + " · " : "") +
            "售价 − 券额 − 成本 − 费用 = 单件利润"));
        detail.append(node("p", "section-note",
            [price, coupon, cost, fee].map(money).join(" − ") + " = " + money(result.margin)));
        if (floor != null) {
            const reason = result.pay_price <= 0 ? "券后价必须大于零" :
                result.margin < floor ? "低于利润底线" : "达到利润底线";
            detail.append(node("p", "section-note", `本次核算底线 ${money(floor)}，${reason}。`));
            detail.append(node("p", "section-note", result.max_coupon == null ?
                "不发券也无法达标。" : "最大可发券额 " + money(result.max_coupon)));
        }
    }
    if (record.kind === "judgment" && ["available_stock", "supplied_inventory"].includes(data.judgment)) {
        const row = index.get(record.refs[0])?.data.value;
        const value = data.judgment === "supplied_inventory" ? data.value.available : data.value;
        if (row?.sku) detail.append(node("p", "section-note",
            `${row.region} · ${row.sku} · ` + (value == null ? "缺少库存记录，仍待核实" :
                `${row.on_hand} 现货 − ${row.reserved} 已锁定 − ${row.safety} 安全库存，可售 ${value} 件`)));
    }
    if (record.kind === "judgment" && data.judgment?.startsWith("supplied_")) {
        const raw = index.get(record.refs[0])?.data;
        if (raw?.snapshot) detail.append(node("p", "section-note",
            `导入行 ${data.value.fact_id} · 已与 ${raw.snapshot} 核对`));
    }
    if (record.kind === "event" && data.type !== "independent") {
        detail.append(node("p", "section-note", eventText(record, {})));
        for (const [pos, first] of data.repeat_of || []) {
            const claim = data.claims[first - 1];
            const n = claim.metric === "margin" ? money(claim.claimed) : claim.claimed + " 件";
            detail.append(node("p", "section-note",
                `第 ${pos} 项与第 ${first} 项合并核查 · ${claim.sku} ${metricNames[claim.metric]} ${n}`));
        }
        if (data.retained_margins) {
            detail.append(node("p", "section-note", "下列核查仅沿用利润金额，达标结果以新定价产物为准。"));
        }
    }
    if (record.kind === "evidence") {
        detail.append(node("p", "section-note", [data.source, data.json_pointer, data.snapshot].filter(Boolean).join(" · ")));
        const source = data.value;
        if (source?.on_hand != null) {
            detail.append(node("p", "section-note",
                `${source.on_hand} 现货 − ${source.reserved} 已锁定 − ${source.safety} 安全库存 = ${Math.max(0, source.on_hand - source.reserved - source.safety)} 件可售`));
        }
    }
    if (record.kind === "resolution" && data.claimed != null) {
        const quantities = data.metric === "margin" ? [money(data.claimed), money(data.verified)] :
            [data.claimed + " 件", data.verified == null ? "待核实" : data.verified + " 件"];
        detail.append(node("p", "section-note", `${metricNames[data.metric]} · ${quantities[0]} ｜核实 ${quantities[1]}`));
    }
    const raw = node("details");
    raw.append(node("summary", "", "查看原始记录"), node("pre", "raw", JSON.stringify(record, null, 2)));
    detail.append(raw);
    return detail;
}

function proofCard(proof) {
    const { source, id } = proof;
    const index = new Map(source.records.map((record) => [record.id, record]));
    const record = index.get(id);
    if (!record) return node("p", "section-note", "未找到该证据记录。");
    const card = node("section", "detail-card");
    const header = node("div", "card-row");
    const archived = source !== state.view;
    header.append(node("h3", "", proofLabel(record)), button(archived ? "返回对照" : "返回概览", "evidence-link", () => {
        state.tab = archived ? "compare" : "evidence";
        state.proof = null;
        renderInsights();
    }));
    if (proof.previous.length) {
        header.prepend(button("上一级", "evidence-link", () => {
            state.proof = {source, id: proof.previous.at(-1), previous: proof.previous.slice(0, -1)};
            renderInsights();
        }));
    }
    card.append(header, node("code", "", record.id), recordDetails(record, index));
    discussionLinks(card, source, record, index);
    if (record.refs.length) {
        card.append(node("h3", "", "直接引用"));
        const refs = node("div", "proof-buttons");
        for (const ref of record.refs) refs.append(button(`${proofLabel(index.get(ref))} · ${ref}`, "chip-button", () => openProof(source, ref)));
        card.append(refs);
    }
    if (record.kind === "resolution") {
        const repeats = source.records.filter(r => r.kind === "event" && r.data.prior_checks?.includes(id));
        if (repeats.length) {
            card.append(node("h3", "", "沿用本次核查的消息"));
            for (const r of repeats) {
                card.append(button(`${r.id} · ${r.data.text || "结构化主张"}`,
                    "evidence-link", () => openProof(source, r.id)));
            }
        }
    }
    const found = new Set([id]);
    const queue = ["dispatch", "event"].includes(record.kind) ? [] : [...record.refs];
    const origins = [];
    for (const ref of queue) {
        if (found.has(ref) || !index.has(ref)) continue;
        found.add(ref);
        const child = index.get(ref);
        if (child.kind === "evidence") origins.push(child);
        if (!["dispatch", "event", "reuse"].includes(child.kind)) queue.push(...child.refs);
    }
    if (origins.length) {
        card.append(node("h3", "", "可回查的原始记录"));
        const links = node("div", "proof-buttons");
        for (const item of origins) links.append(button(item.id, "chip-button", () => openProof(source, item.id)));
        card.append(links);
    }
    return card;
}

function decisionReview(view) {
    const review = view.review;
    const section = node("section", "detail-card");
    section.append(node("h3", "", "选品说明"), node("p", "section-note", review.summary));
    for (const group of review.conflicts || []) {
        section.append(node("p", "", group.summary));
        const refs = node("div", "proof-buttons");
        for (const claim of group.claims) {
            for (const ref of claim.refs) {
                refs.append(button(claim.label + " · " + ref, "chip-button", () => openProof(view, ref)));
            }
        }
        refs.append(button("当前依据 · " + group.fact, "chip-button", () => openProof(view, group.fact)));
        section.append(refs);
    }
    if (review.options.length) {
        section.append(node("h3", "", "可行调整试算"),
            node("p", "section-note", "地区和利润底线保持不变。下列方案均未采用。"));
        const choices = [...(review.extra_options || []), ...review.options];
        if (view.remaining === 1 && view.editable) choices.sort((a, b) => a.turns - b.turns || b.quantity - a.quantity);
        for (const v of choices) {
            const changes = [];
            if (v.cut_quantity) changes.push("限量减 " + v.cut_quantity + " 件");
            if (v.cut_coupon) changes.push("券额减 " + money(v.cut_coupon));
            const label = v.sku + " · " + v.quantity + " 件 · " + money(v.coupon) + " 券";
            section.append(node("p", "", label), node("p", "section-note",
                changes.join("、") + "，单件利润 " + money(v.margin)));
            if (view.kind === "chat" && view.editable && view.strategy === "reuse" && view.remaining > 0) {
                if (v.turns > view.remaining) {
                    section.append(node("p", "section-note", `需 ${v.turns} 回合，剩余 ${view.remaining} 回合不足。`));
                    continue;
                }
                if (v.pricing_source) {
                    section.append(button("沿用定价 " + v.pricing_source + " · 只需重新策划", "evidence-link",
                        () => openProof(view, v.pricing_source)));
                }
                const fill = button("填入调整表单", "evidence-link", () => {
                    if (state.busy || state.view !== view) return;
                    fillConditions({...view.constraints, quantity: v.quantity, coupon: v.coupon});
                    byId("conditions-dialog").showModal();
                });
                fill.setAttribute("aria-label", label + "，填入调整表单");
                section.append(fill);
            }
        }
    }
    const details = node("details");
    details.append(node("summary", "", "逐项查看筛选原因和依据"));
    for (const row of review.details) {
        const links = node("div", "proof-buttons");
        for (const [key, title] of [["stock", "库存"], ["pricing", "定价"]]) {
            links.append(button(row.sku + " " + title, "chip-button", () => openProof(view, row[key])));
        }
        details.append(node("p", "section-note", row.sku + " · " + row.reason), links);
    }
    section.append(details);
    return section;
}

function conditionComparison(view) {
    const x = view.impact;
    const labels = { region: "地区", quantity: "限量", coupon: "券额", min_margin: "利润底线" };
    const value = (name, c) => name === "region" ? c[name] :
        name === "quantity" ? c[name] + "件" : money(c[name]);
    const combination = fields => fields.map(k => labels[k]).join("＋");
    const outcome = sku => sku || "不可发布";
    const first = x.cases[0].sku, last = x.cases.at(-1).sku;
    const section = node("section", "detail-card");
    section.append(node("h3", "", "最近一次条件调整 · " + outcome(first) + " → " + outcome(last)));
    section.append(node("p", "section-note", x.changed.map(k =>
        labels[k] + " " + value(k, x.before) + " → " + value(k, x.after)).join("，")));
    if (!first && !last) {
        const offer = id => {
            const alt = view.records.find(r => r.id === id)?.data.output?.alternative;
            return alt ? alt.sku + " 限量 " + alt.quantity + " 件" : "无可行限量";
        };
        section.append(node("p", "section-note", "保持各自券额时的备选 · " +
            offer(x.previous) + " → " + offer(x.current)));
    } else if (x.changed.length > 1) {
        const causes = x.minimal.map(combination).join(" 或 ");
        section.append(node("p", "section-note", causes ?
            "从原条件出发，得到新选品结果的最小组合为 " + causes + "。" :
            "全部调整后选品结果未变。"));
    }
    const evidence = (label, id) => button(label, "evidence-link", () => openProof(view, id));
    for (const item of x.details) {
        const issues = [];
        if (item.available == null) issues.push(["库存待核实", item.stock]);
        else if (item.available < x.after.quantity) issues.push(["可售 " + item.available + " 件，低于限量", item.stock]);
        if (item.pay_price <= 0) issues.push(["券后价不大于零", item.price]);
        if (item.margin < x.after.min_margin) issues.push(["利润 " + money(item.margin) + "，低于底线", item.price]);
        if (!issues.length && item.sku !== last) issues.push(["满足条件，" + last + " 优先", "rules"]);
        for (const [reason, id] of issues) {
            const line = node("div", "proof-buttons");
            line.append(evidence(item.sku + " · " + reason, id));
            section.append(line);
        }
    }
    const details = node("details");
    details.append(node("summary", "", "查看条件对照与依据"));
    const refs = node("div", "proof-buttons");
    refs.append(evidence("调整前方案", x.previous), evidence("调整后方案", x.current));
    details.append(refs);
    if (x.cases.length > 2) {
        details.append(node("p", "section-note", "只改变列出的条件，其余沿用调整前的值。以下为试算，不改变正式方案。"));
        for (const row of x.cases.slice(1, -1)) {
            details.append(node("p", "section-note", combination(row.fields) + " → " + outcome(row.sku)));
        }
    }
    for (const item of x.comparisons) {
        const amount = n => n == null ? "待核实" : item.metric === "margin" ? money(n) : n + "件";
        const metric = item.metric === "margin" ? "利润" : "可售量";
        const line = node("div", "proof-buttons");
        line.append(evidence("原核查", item.resolution), evidence("新依据", item.proof));
        details.append(node("p", "section-note", item.sku + " 原" + metricNames[item.metric] + " " +
            amount(item.claimed) + "。调整前" + metric + " " + amount(item.was) +
            "，调整后" + metric + " " + amount(item.now) + "。原核查仅适用于当时条件。"), line);
    }
    section.append(details);
    return section;
}

function renderEvidence(container) {
    const view = state.view;
    if (state.proof) {
        container.append(node("h2", "section-title", "证据追溯"), proofCard(state.proof));
        return;
    }
    container.append(node("h2", "section-title", view?.kind === "spot" ? "抽测产物" : "当前方案"));
    if (!view?.output && view?.remaining !== 0) {
        container.append(node("p", "section-note", "生成产物后，这里会显示可回查的依据。"));
        return;
    }
    const output = view.output || {reason: "turn_budget_exhausted"};
    if (output.status || !view.output) container.append(planCard(output, view));
    if (view.metrics?.model_calls) {
        const m = view.metrics;
        const usage = m.total_tokens == null ? "Token 用量不完整" :
            `输入 ${number(m.input_tokens)} · 输出 ${number(m.output_tokens)} Token`;
        container.append(node("p", "section-note",
            `模型调用 ${m.model_calls} 次 · 回退 ${m.failed_model_calls} 次 · ${usage}` +
            (view.kind === "spot" && m.failed_model_calls ? " · 已采用规则说明" : "")));
    }
    const quality = view.assessment;
    if (quality?.model_verified != null) {
        const verdict = quality.model_verified ? "模型核验通过" : "模型核验未通过";
        const calls = view.metrics.model_calls;
        container.append(node("p", "section-note",
            `${verdict} · 说明完整 ${quality.complete_model_calls}/${calls} · 漏答 ${quality.incomplete_model_calls} 次`));
    }
    if (view.kind === "chat") {
        const c = view.constraints;
        container.append(node("p", "section-note",
            `${c.region} · 限量 ${c.quantity} 件 · 券额 ${money(c.coupon)} · 利润底线 ${money(c.min_margin)}`));
        const alt = output.alternative;
        if (alt?.requires_approval && view.editable && view.remaining > 0 && view.strategy === "reuse") {
            const accept = button(`确认改为 ${alt.quantity} 件并重新策划`, "chip-button", () => {
                if (state.busy || state.view !== view) return;
                sendAction({action: "approve_limit", plan_id: view.artifact_id,
                    sku: alt.sku, quantity: alt.quantity});
            });
            container.append(accept, node("p", "section-note", "只调整限量，核对新方案后再提交。"));
        }
        for (const review of output.limit_reviews || []) {
            const labels = {
                price_blocked: `库存足够，但券后价格或利润不达标（利润 ${money(review.margin)}）`,
                different_limit: `库存足够，建议数量与正式限量 ${c.quantity} 件不同`,
                lower_priority: `满足条件，按优先级选用 ${output.sku}`,
                matches_plan: "符合当前方案"
            };
            container.append(button(`${review.sku} 建议 ${review.quantity} 件 · ${labels[review.status]}`,
                "evidence-link", () => openProof(view, review.resolution)));
        }
    }
    const links = node("div", "proof-buttons");
    for (const [key, id] of Object.entries(output.judgments || {})) {
        links.append(button(judgmentNames[key], "chip-button", () => openProof(view, id)));
    }
    if (view.final_id || view.artifact_id) {
        links.append(button(view.final_id ? "最终结论" : "产物记录", "chip-button",
            () => openProof(view, view.final_id || view.artifact_id)));
    }
    container.append(links);
    if (view.review && view.review.plan === view.artifact_id) container.append(decisionReview(view));
    if (view.impact) container.append(conditionComparison(view));
    const cards = node("section", "detail-card");
    cards.append(node("h3", "", view.kind === "spot" ? "输入与证据" : "复核记录"));
    if (view.kind === "spot") {
        const rows = output.rows || {};
        for (const [sku, entry] of Object.entries(rows)) {
            cards.append(button(`${sku} · ${productName(sku)}`, "evidence-link", () => openProof(view, entry.fact_id)));
        }
        if (!Object.keys(rows).length) cards.append(node("p", "section-note", "策划使用归档的库存与定价产物。"));
    } else {
        const resolutions = view.records.filter((item) => item.kind === "resolution");
        const correction = output.judgments?.correction;
        const active = new Set(view.active_checks ?? view.records.find(r => r.id === correction)?.refs ?? []);
        if (view.draft_artifact_ids.inventory && view.artifact_ids.inventory === view.draft_artifact_ids.inventory) {
            const reused = view.artifact_ids.planner !== view.draft_artifact_ids.planner;
            cards.append(node("p", "section-note", `${reused ? "沿用初稿库存产物" : "当前库存产物"} · ${view.artifact_ids.inventory}`));
        }
        if (view.strategy === "reuse") {
            const restored = view.records.filter(r => r.kind === "reuse");
            const repeated = view.records.reduce((total, r) =>
                total + (r.data.prior_checks?.filter(Boolean).length || 0), 0);
            cards.append(node("p", "section-note",
                `实际调度 ${view.metrics.turns} 回合 · 历史复用 ${restored.length} 次`));
            if (repeated) cards.append(node("p", "section-note", `沿用核查 ${repeated} 条`));
            for (const r of restored) {
                const action = r.data.operation === "rescreen" ? "按新底线筛选" : "复用" + roleName(r.data.role);
                cards.append(button(`第 ${r.data.version} 版 · ${action} ${r.data.from}`,
                    "evidence-link", () => openProof(view, r.id)));
            }
        }
        if (!resolutions.length && !view.pending?.length) cards.append(node("p", "section-note", "尚无待核实主张。"));
        for (const entry of resolutions) {
            const data = entry.data;
            const known = view.active_checks != null || output.judgments?.selection;
            const historical = data.metric && known && !active.has(entry.id);
            const status = historical ? "旧条件" : data.metric && !known ? "历史记录" : resolutionStatus(data);
            const line = node("div", "card-row compare-row");
            line.append(button(data.metric ? `${data.sku} ${metricNames[data.metric]} ${data.metric === "margin" ? money(data.claimed) : data.claimed + " 件"}` : data.reason === "no_supported_claim" ? "群聊消息" : "群聊主张",
                "evidence-link", () => openProof(view, entry.id)),
            node("span", "status " + (historical || data.reason === "no_supported_claim" ? "neutral" : data.status === "verified" ? "" : "warn"), status));
            cards.append(line);
        }
    }
    container.append(cards);
}

function renderCompare(container) {
    container.append(node("h2", "section-title", "动态调度与固定轮询"));
    if (!state.report) {
        if (state.reportError) {
            container.append(node("p", "section-note", state.reportError),
                button("重新加载原报告", "evidence-link", () => loadComparison(false)));
            if (state.meta.has_retest) {
                container.append(button("查看优化版复测", "evidence-link", () => loadComparison(true)));
            }
            return;
        }
        container.append(node("p", "section-note", "正在加载归档结果。"));
        return;
    }
    const source = state.retest ? "优化版复测" : "原报告实测";
    const cases = new Set(state.report.map(row => row.case));
    const models = new Set(state.report.map(row => row.model_name || row.model_mode));
    container.append(node("p", "section-note", `${source} · ${[...models].join("、")} · ${cases.size} 个案例`));
    container.append(node("p", "section-note", "两版均按当前标准复核原始发言。模型须完整说明业务结果、引用对应证据并记录用量。漏答和规则回退分开统计。"));
    if (state.meta.has_retest) {
        container.append(button(state.retest ? "查看原报告实测" : "查看优化版复测", "evidence-link",
            () => task(async () => {
                const next = !state.retest;
                const report = await request(next ? "/api/retests" : "/api/comparisons");
                state.report = report;
                state.retest = next;
                if (state.tab === "compare") renderInsights();
            })));
    }
    const overview = node("div", "compare-overview");
    for (const [key, label] of Object.entries(strategyNames)) {
        const runs = state.report.filter((row) => row.strategy === key);
        if (!runs.length) continue;
        const sum = metric => runs.every(row => Number.isSafeInteger(row[metric]) && row[metric] >= 0)
            ? runs.reduce((total, row) => total + row[metric], 0) : null;
        const card = node("section", "summary-card");
        card.append(node("strong", "", label), node("p", "", `${number(sum("turns"))} 回合 · ${number(sum("model_calls"))} 次调用`),
            node("p", "", sum("total_tokens") == null ? "Token 用量不完整" : `${number(sum("total_tokens"))} Token`));
        overview.append(card);
    }
    container.append(overview);
    for (const caseId of cases) {
        const runs = state.report.filter((row) => row.case === caseId);
        const card = node("section", "case-card");
        card.append(node("h3", "", `${caseId} · ${runs[0].name}`));
        for (const run of runs) {
            const row = node("div", "compare-row");
            const label = `${strategyNames[run.strategy]} · ${number(run.turns)} 回合 · 业务${run.passed ? "通过" : "未通过"}`;
            row.append(node("span", "", label), button("查看记录", "evidence-link", () => task(async () => {
                const trace = await request((state.retest ? "/api/retests/" : "/api/comparisons/") + run.run_id);
                openProof(trace, trace.final_id);
            })));
            card.append(row);
            const verification = run.model_verified == null ? "未做模型核验" :
                run.model_verified ? "模型核验通过" : "模型核验未通过";
            card.append(node("p", "section-note", verification));
            if (run.complete_model_calls != null) {
                card.append(node("p", "section-note",
                    `说明完整 ${run.complete_model_calls}/${run.model_calls} · 漏答 ${run.incomplete_model_calls} 次 · 回退 ${run.failed_model_calls} 次`));
            }
            card.append(node("p", "section-note", `${number(run.model_calls)} 次调用 · ${number(run.total_tokens)} Token · 证据 ${run.evidence_valid}/${run.evidence_total}`));
            const detail = node("details");
            const correction = run.corrections_expected == null ? "" :
                ` · 纠偏 ${run.corrections_handled}/${run.corrections_expected}`;
            if (run.archived_model_verified === true && run.model_verified === false) {
                card.append(node("p", "section-note", "原报告按调用成功和用量记录判定通过。按当前标准，模型说明未通过复核。"));
            }
            detail.append(node("summary", "", "用量明细"),
                node("p", "section-note", `输入 ${number(run.input_tokens)} · 输出 ${number(run.output_tokens)} Token${correction}`));
            card.append(detail);
        }
        container.append(card);
    }
}

function renderInsights() {
    const panel = byId("insight-content");
    panel.replaceChildren();
    byId("tab-evidence").setAttribute("aria-pressed", String(state.tab === "evidence"));
    byId("tab-compare").setAttribute("aria-pressed", String(state.tab === "compare"));
    if (state.tab === "compare") renderCompare(panel);
    else renderEvidence(panel);
    panel.scrollTop = 0;
}

function selectField(name, label, options, value) {
    const field = node("label", "", label);
    const input = node("select");
    input.name = name;
    for (const [key, text] of options) {
        const item = node("option", "", text);
        item.value = key;
        input.append(item);
    }
    input.value = value;
    if (name === "quantity") input.addEventListener("input", () => validateQuantity(input));
    field.append(input);
    return field;
}

// Check the typed value before Number() can round a fraction to a whole unit.
function validateQuantity(input) {
    const valid = /^\d+(?:\.0+)?$/.test(input.value) && Number.isSafeInteger(Number(input.value));
    input.setCustomValidity(valid || !input.value ? "" : "请填写可精确表示的整数件数。");
}

function numberField(name, label, value, min, step) {
    const field = node("label", "", label);
    const input = node("input");
    Object.assign(input, { name, type: "number", min, step, value, required: true });
    if (name === "quantity") input.addEventListener("input", () => validateQuantity(input));
    field.append(input);
    return field;
}

function renderSpotFields() {
    const role = byId("spot-role").value;
    const fields = byId("spot-fields");
    const hint = byId("spot-hint");
    fields.replaceChildren();
    if (role !== "planner") {
        fields.append(selectField("sku", "商品", state.meta.products.map((p) => [p.sku, p.sku + " · " + p.name]),
            role === "pricing" ? "D" : "A"));
    }
    if (role === "inventory") {
        fields.append(selectField("region", "区域", state.meta.regions.map((name) => [name, name]), "华南"));
        hint.textContent = "可对比同一商品在华东和华南的可售量，或选择 E 检查库存缺失时的处理。";
    } else if (role === "pricing") {
        fields.append(numberField("coupon", "券额（元）", 21, 0, 0.01),
            numberField("min_margin", "最低利润（元）", 15, 0, 0.01));
        hint.textContent = "可固定商品和最低利润，只调整券额，比较单件利润及达标结果。";
    } else {
        fields.append(numberField("quantity", "活动数量（件）", 210, 1, 1));
        const inputs = state.meta.planner_inputs;
        hint.textContent = inputs ?
            `使用${inputs.region}库存与 ${money(inputs.coupon)} 券归档定价，最低单件利润 ${money(inputs.min_margin)}。可比较不同活动数量下的选品结果。` :
            state.meta.planner_error;
    }
}

async function sendAction(payload) {
    await task(async () => {
        const last = state.view.records.at(-1).id;
        const url = "/api/sessions/" + state.view.id + "/events";
        let view;
        try {
            view = await request(url, {...payload, last});
        } catch (error) {
            if (error.code !== "incomplete_plan") throw error;
            const dialog = byId("budget-dialog");
            byId("budget-warning").textContent = error.message;
            dialog.returnValue = "cancel";
            const closed = new Promise(resolve => dialog.addEventListener("close", resolve, {once: true}));
            dialog.showModal();
            await closed;
            if (dialog.returnValue !== "send") return;
            view = await request(url, {...payload, last, accept_incomplete: true});
        }
        if (payload.action === "message") byId("message").value = "";
        setView(view);
        await refreshHistory();
    });
}

async function newChat() {
    const view = await request("/api/sessions", { strategy: state.strategy });
    setView(view);
    document.body.dataset.history = "false";
    await refreshHistory();
}

byId("new-chat").addEventListener("click", () => task(newChat));
byId("open-spot").addEventListener("click", () => {
    renderSpotFields();
    byId("spot-dialog").showModal();
});
byId("spot-role").addEventListener("change", renderSpotFields);
byId("spot-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const payload = Object.fromEntries(new FormData(event.target));
    if (payload.quantity !== undefined) payload.quantity = Number(payload.quantity);
    const dialog = byId("spot-dialog");
    const controls = [...event.target.elements];
    task(async () => {
        const hint = byId("spot-hint");
        hint.textContent = "正在核对输入并运行抽测…";
        controls.forEach(control => { control.disabled = true; });
        let view;
        try {
            view = await request("/api/spot-checks", payload);
        } catch (error) {
            if (!dialog.open) throw error;
            hint.textContent = error.message;
            return;
        } finally {
            controls.forEach(control => { control.disabled = false; });
        }
        if (dialog.open) dialog.close();
        if (view.role === "planner") {
            const {region, coupon, min_margin} = view.constraints;
            state.meta.planner_inputs = {region, coupon, min_margin};
            state.meta.planner_error = null;
        }
        setView(view);
        await refreshHistory();
    });
});
function adjustmentPayload(form) {
    const fields = Object.fromEntries(new FormData(form));
    if (form.id === "coupon-form") return {action: "coupon", coupon: fields.coupon};
    return {action: "conditions", ...fields, quantity: Number(fields.quantity)};
}

let estimateTimer, estimateVersion = 0;
function previewAdjustment(form) {
    const view = state.view;
    const version = ++estimateVersion;
    const submit = form.querySelector('[type="submit"]');
    const status = form.querySelector('[role="status"]');
    clearTimeout(estimateTimer);
    submit.disabled = true;
    status.textContent = "正在核对调度回合…";
    if (form.elements.quantity) validateQuantity(form.elements.quantity);
    if (!form.checkValidity()) {
        status.textContent = "请先补全并检查活动条件。";
        return;
    }
    const payload = {...adjustmentPayload(form), last: view.records.at(-1).id};
    estimateTimer = setTimeout(async () => {
        try {
            const cost = await request("/api/sessions/" + view.id + "/preview", payload);
            if (version !== estimateVersion || state.view !== view) return;
            const steps = cost.steps.map(s => roleName(s.role) + (s.action === "no_work" ? "（轮询等待）" : ""));
            const reused = Object.entries(cost.reused).map(([role, item]) =>
                (item.rescreen ? "重筛" : "复用") + roleName(role) + " " + item.source);
            const work = [...reused, ...steps].join(" → ");
            status.textContent = cost.turns ?
                "需 " + cost.turns + " 回合，剩余 " + cost.remaining + " 回合。" + work +
                (cost.fits ? "" : "。回合不足，请调整输入或取消，原方案保留。") :
                "条件未变，无需重新调度。";
            submit.disabled = !cost.fits || !cost.turns;
        } catch (error) {
            if (version !== estimateVersion || state.view !== view || !form.closest("dialog").open) return;
            if (error.code === "session_changed") {
                form.closest("dialog").close();
                await task(refreshChangedSession);
            } else status.textContent = error.message;
        }
    }, 100);
}

function fillConditions(c) {
    const fields = byId("conditions-form").elements;
    fields.region.value = c.region;
    fields.quantity.value = c.quantity;
    fields.coupon.value = c.coupon / 100;
    fields.min_margin.value = c.min_margin / 100;
    previewAdjustment(byId("conditions-form"));
}
byId("conditions").addEventListener("click", () => {
    fillConditions(state.view.constraints);
    byId("conditions-dialog").showModal();
});
byId("restore-defaults").addEventListener("click", () => fillConditions(state.meta.defaults));
byId("open-coupon").addEventListener("click", () => {
    const current = state.view.constraints.coupon / 100;
    byId("coupon-amount").value = current === 35 ? 20 : 35;
    byId("coupon-dialog").showModal();
    previewAdjustment(byId("coupon-form"));
});
for (const id of ["conditions-form", "coupon-form"]) {
    const form = byId(id);
    form.addEventListener("input", () => previewAdjustment(form));
    form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (form.querySelector('[type="submit"]').disabled) return;
        const payload = adjustmentPayload(form);
        form.closest("dialog").close();
        sendAction(payload);
    });
}
byId("stock-demo").addEventListener("click", () => sendAction({ action: "stock-demo" }));
byId("finish-chat").addEventListener("click", () => sendAction({ action: "finish" }));
byId("message").addEventListener("input", updateControls);
byId("message").addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        if (!byId("send").disabled) byId("composer").requestSubmit();
    }
});
byId("composer").addEventListener("submit", (event) => {
    event.preventDefault();
    const text = byId("message").value.trim();
    if (text && state.view?.editable) sendAction({ action: "message", text });
});
byId("tab-evidence").addEventListener("click", () => {
    state.tab = "evidence";
    renderInsights();
});
byId("tab-compare").addEventListener("click", async () => {
    state.tab = "compare";
    state.proof = null;
    renderInsights();
    if (!state.report) await loadComparison(false);
});

async function loadComparison(retest) {
    if (state.loadingReport) return;
    state.loadingReport = true;
    state.reportError = null;
    if (state.tab === "compare") renderInsights();
    try {
        state.report = await request(retest ? "/api/retests" : "/api/comparisons");
        state.retest = retest;
    } catch (error) {
        state.reportError = error.message;
    } finally {
        state.loadingReport = false;
        if (state.tab === "compare") renderInsights();
    }
}
byId("open-settings").addEventListener("click", () => {
    byId("strategy").value = state.strategy;
    byId("settings-dialog").showModal();
});
byId("settings-form").addEventListener("submit", (event) => {
    event.preventDefault();
    state.strategy = byId("strategy").value;
    localStorage.setItem("promo-strategy", state.strategy);
    byId("settings-dialog").close();
});
for (const control of document.querySelectorAll("[data-close]")) {
    control.addEventListener("click", () => byId(control.dataset.close).close());
}
byId("show-insights").addEventListener("click", () => {
    document.body.dataset.history = "false";
    document.body.dataset.insights = String(document.body.dataset.insights !== "true");
});
byId("show-history").addEventListener("click", () => {
    document.body.dataset.insights = "false";
    document.body.dataset.history = String(document.body.dataset.history !== "true");
});

task(async () => {
    const [meta, history] = await Promise.all([request("/api/meta"), request("/api/sessions")]);
    state.meta = meta;
    if (meta.unavailable_archives?.length) {
        const warning = node("details", "section-note");
        warning.append(node("summary", "", meta.unavailable_archives.length + " 份历史记录未通过读取检查，原文件已保留"),
            node("p", "", meta.unavailable_archives.join("、")));
        byId("history").before(warning);
    }
    for (const region of meta.regions) byId("area").add(new Option(region, region));
    state.history = history;
    const offline = meta.model.mode === "offline";
    byId("model-label").textContent = offline ? "离线演示" : "真实模型";
    byId("model-details").textContent = offline ? "本地规则与模拟数据" : meta.model.name;
    byId("settings-model").textContent = offline ? "服务当前使用离线规则说明。" : `服务当前使用 ${meta.model.name}。`;
    for (const [id, name] of Object.entries(meta.roles)) byId("spot-role").add(new Option(name, id));
    const previous = state.history.find((entry) => entry.id === sessionStorage.getItem("promo-current"))
        || state.history.find((entry) => entry.id === localStorage.getItem("promo-current")) || state.history[0];
    if (previous) setView(await request("/api/sessions/" + previous.id));
    else await newChat();
});
