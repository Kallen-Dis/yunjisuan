"use strict";

const byId = (id) => document.getElementById(id);
const paths = {
    inventory: "M12 2 3 7v10l9 5 9-5V7L12 2Zm-9 5 9 5 9-5m-9 5v10M7.5 4.5l9 5",
    pricing: "M3 4a1 1 0 0 1 1-1h8l9 9a1.6 1.6 0 0 1 0 2.2L14.2 21a1.6 1.6 0 0 1-2.2 0l-9-9ZM8 6.8a1.2 1.2 0 1 0 .01 2.4A1.2 1.2 0 0 0 8 6.8",
    planner: "M9.5 4C8 10 7 11 2 12.5c5 1.5 6 2.5 7.5 8.5 1.5-6 2.5-7 7.5-8.5C12 11 11 10 9.5 4Zm9-2v6m-3-3h6M19 17v4m-2-2h4",
    monitor: "M4 4h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V6q0-2 2-2ZM8 21h8m-4-3v3",
    plus: "M5 12h14M12 5v14", close: "M6 6l12 12M18 6 6 18",
    sidebar: "M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2ZM9 4v16",
    panel: "M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2Zm10 0v16",
    chat: "M20.5 11.5a8.5 8.5 0 0 1-12.3 7.6L3 20.5l1.4-5.2A8.5 8.5 0 1 1 20.5 11.5Z",
    test: "M9 3h6m-5 0v6L4 19q-.9 2 1.5 2h13q2.4 0 1.5-2L14 9V3M7.6 13h8.8",
    settings: "M10 3h4l.6 2.1 2.1 1.2 2.2-.5 2 3.5-1.5 1.6v2.3l1.5 1.6-2 3.5-2.2-.5-2.1 1.2-.6 2h-4l-.6-2-2.1-1.2-2.2.5-2-3.5 1.5-1.6v-2.3L3.1 9.3l2-3.5 2.2.5 2.1-1.2L10 3Zm5.2 9a3.2 3.2 0 1 0-6.4 0 3.2 3.2 0 0 0 6.4 0Z",
    search: "M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 5 5",
    coupon: "M3 5h18v5a2 2 0 0 0 0 4v5H3v-5a2 2 0 0 0 0-4ZM9 9h.01M15 15h.01M9 15l6-6",
    shield: "m12 2 8 3v6q0 7-8 11-8-4-8-11V5Zm-3.5 10 2.5 2.5 5-5",
    sliders: "M3 6h5m4 0h9M3 18h9m4 0h5M8 4v4h4V4ZM12 16v4h4v-4Z",
    check: "m5 12 4 4L19 6", send: "M12 19V5m-7 7 7-7 7 7",
    link: "M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.8 1.8M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.8-1.8",
    compare: "M4 20v-8h3v8ZM11 20V4h3v16ZM18 20V8h3v12Z",
    file: "M6 3h8l5 5v13H5V3Zm8 0v6h5M9 13h6m-6 4h5",
    right: "m9 6 6 6-6 6", down: "m6 9 6 6 6-6", back: "M20 12H4m6-6-6 6 6 6",
    user: "M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM5 21v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2",
    system: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM8.5 12l2.5 2.5 5-5",
};

function icon(name) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("class", "icon");
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", paths[name]);
    svg.append(path);
    return svg;
}

for (const element of document.querySelectorAll("[data-icon]")) {
    element.prepend(icon(element.dataset.icon));
}
const roleOrder = ["inventory", "pricing", "planner"];
const strategyNames = { dynamic: "动态调度", reuse: "动态调度＋历史复用", "round-robin": "固定轮询" };
const actionNames = { produce: "生成产物", verify: "复核主张", independent: "独立运行", no_work: "无需调用" };
const metricNames = { stock: "库存主张", quantity: "限量主张", margin: "利润主张" };
const judgmentNames = { stock: "库存依据", margin: "利润依据", selection: "选品依据", correction: "纠偏依据" };
const state = { meta: null, view: null, history: [], report: null, retest: false, busy: false,
    tab: "evidence", proof: null, strategy: localStorage.getItem("promo-strategy") || "dynamic" };
// Unsent drafts belong to one chat in this tab only.
const drafts = new Map();
const compactHistory = matchMedia("(max-width: 760px)");
const compactInsights = matchMedia("(max-width: 1050px)");
const spotParents = new Map(JSON.parse(sessionStorage.getItem("promo-spot-parents") || "[]"));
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

function demoState(view = state.view) {
    const hasSpot = [...spotParents.values()].includes(view?.id);
    const result = {hasSpot, couponChanged: false, reuseCount: 0,
        changed: false, correctionCount: 0, finished: Boolean(view?.final_id)};
    if (!view || view.kind !== "chat") return result;
    result.couponChanged = view.records.some((record) => record.kind === "event" &&
        record.data.type === "update" && Object.hasOwn(record.data.changes || {}, "coupon"));
    result.reuseCount = view.records.filter((record) => record.kind === "reuse").length;
    result.changed = view.strategy === "reuse" ? result.reuseCount > 0 : result.couponChanged;
    result.correctionCount = view.records.filter((record) => record.kind === "resolution" &&
        ["stock", "quantity"].includes(record.data.metric) &&
        (view.active_checks == null || view.active_checks.includes(record.id))).length;
    return result;
}

function demoNext(view = state.view) {
    const progress = demoState(view);
    if (!view || view.kind !== "chat") return null;
    if (progress.finished) return state.tab === "compare" ? null : "tab-compare";
    if (!view.editable) return null;
    if (view.remaining === 0) return "finish-chat";
    if (!progress.hasSpot && !progress.changed && !progress.correctionCount) return "open-spot";
    if (!progress.changed) return "open-coupon";
    if (!progress.correctionCount) return "stock-demo";
    return "finish-chat";
}

function markDemoNext() {
    const next = state.busy ? null : demoNext();
    for (const id of ["open-spot", "open-coupon", "stock-demo", "finish-chat", "tab-compare"]) {
        byId(id).classList.toggle("is-next", id === next);
    }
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
    const readonly = Boolean(state.view && !state.view.editable);
    byId("conditions").hidden = state.view?.strategy !== "reuse";
    byId("finish-chat").disabled = !state.view?.editable || state.busy;
    byId("finish-chat").querySelector("span").textContent = state.view?.output?.status === "ready" ? "提交方案" : "结束并保存";
    byId("chat-actions").hidden = !state.view?.editable;
    byId("composer-area").classList.toggle("readonly", readonly);
    byId("composer-area").classList.toggle("ready", readonly && Boolean(state.view?.final_id) &&
        state.view.output?.status === "ready");
    byId("composer").hidden = readonly;
    byId("composer-caption").hidden = readonly;
    for (const id of ["message", "open-coupon", "stock-demo", "conditions"]) {
        byId(id).disabled = !editable;
    }
    byId("send").disabled = !editable || !byId("message").value.trim();
    for (const id of ["new-chat", "open-spot", "open-settings"]) {
        byId(id).disabled = state.busy || !state.meta;
    }
    for (const control of document.querySelectorAll(".agent-shortcut")) control.disabled = state.busy;
    byId("return-chat").disabled = state.busy;
    let status;
    if (state.busy) status = "正在执行，请稍候…";
    else if (readonly && state.view.kind === "spot") status = "独立抽测已完成。右侧可直接查看产物与证据。";
    else if (readonly && state.view.final_id) status = state.view.output?.status === "ready" ?
        "方案已提交。右侧可继续回查证据，或按顶部导览重新演练。" :
        "结论已保存，当前不可发布。右侧可查看阻塞原因与依据。";
    else if (readonly) status = "历史会话已归档。右侧可查看当前产物与证据。";
    else if (exhausted) status = "回合已用完，请保存当前结果。";
    else status = "消息用于核实，调整券额请用上方按钮";
    if (readonly && byId("show-insights").getAttribute("aria-expanded") === "false") {
        status = status.replace("右侧", "点右上角侧栏按钮");
    }
    byId("composer-status").textContent = status;
    markDemoNext();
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
    const query = byId("history-search").value.trim().toLowerCase();
    for (const entry of state.history) {
        const tag = entry.kind === "chat" && entry.coupon != null ? " · " + (entry.sku || "待定") + " / " + money(entry.coupon) + "券" : "";
        const detail = shortTime(entry.updated) + tag;
        if (query && !(entry.title + " " + detail).toLowerCase().includes(query)) continue;
        const item = button("", "history-item", () => task(async () => {
            setView(await request("/api/sessions/" + entry.id));
            closeDrawers();
        }));
        const label = node("div");
        label.append(node("strong", "", entry.title), node("small", "", detail));
        item.append(icon(entry.kind === "spot" ? "test" : "chat"), label);
        if (state.view?.id === entry.id) item.setAttribute("aria-current", "true");
        history.append(item);
    }
    if (query && !history.childElementCount) history.append(node("p", "section-note", "没有匹配的会话"));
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
    byId("return-chat").hidden = !spotParents.has(view.id);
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
    updateControls();
    resizeMessage();
    renderHistory();
    renderMessages(scroll);
    renderInsights();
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

function roleAvatar(role) {
    const avatar = node("span", "avatar " + role);
    avatar.append(icon(role));
    return avatar;
}

function message(text, role, record, subtitle, content, dispatch) {
    const isUser = role === "user";
    const item = node("article", "message " + role);
    const avatar = roleAvatar(role);
    const bubble = node("div", "bubble");
    if (!isUser) {
        const heading = node("div", "speaker", roleName(role));
        if (dispatch) {
            const {turn, action} = dispatch.data;
            const title = (turn ? "回合 " + turn + " · " : "") + actionNames[action];
            const explanation = button(title, "turn-link", () => openProof(state.view, dispatch.id));
            explanation.title = "查看调度依据";
            explanation.append(icon("right"));
            heading.append(explanation);
        } else if (subtitle) heading.append(node("span", "speaker-tag", subtitle));
        if (record) {
            const link = button("查看证据", "message-link", () => openProof(state.view, record));
            link.prepend(icon("file"));
            link.title = "查看产物与证据";
            heading.append(link);
        }
        bubble.append(heading);
    }
    if (text) bubble.append(node("p", "", text));
    if (content) bubble.append(content);
    item.append(...(isUser ? [bubble, avatar] : [avatar, bubble]));
    return item;
}

function productResults(view, role, output) {
    const stock = role === "inventory";
    const grid = node("div", "product-results");
    for (const [sku, row] of Object.entries(output.rows)) {
        const value = stock ? (row.available == null ? "待核实" : row.available + " 件") : money(row.margin);
        const cell = button("", "product-result", () => openProof(view, row.fact_id));
        cell.title = sku + " · " + productName(sku) + "，查看" + (stock ? "库存" : "利润") + "依据";
        cell.append(node("span", "result-sku", sku), node("strong", "", value));
        if (stock && row.available == null) cell.classList.add("unknown");
        if (!stock && !row.eligible) {
            cell.classList.add("ineligible");
            cell.append(node("span", "sr-only", "未达标"));
        }
        grid.append(cell);
    }
    return grid;
}

function verificationRows(view, resolutions) {
    const list = node("div", "verification-rows");
    const labels = {stock: "库存", quantity: "限量", margin: "单件利润"};
    for (const check of resolutions) {
        const amount = value => check.metric === "margin" ? money(value) : value + " 件";
        const row = button("", "verification-row", () => openProof(view, check.id));
        const reference = check.metric === "quantity" ? "可售上限 " : "核实值 ";
        const note = check.verified == null ? "缺少核实依据" : reference + amount(check.verified);
        row.append(node("span", "", check.sku + " " + labels[check.metric] + " " + amount(check.claimed)),
            node("span", "verified-value", note), node("span", "verdict " + check.status, resolutionStatus(check)), icon("right"));
        list.append(row);
    }
    return list;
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

function demoHint(view, progress, next) {
    if (next === "tab-compare") {
        return view.output?.status === "ready" ?
            "方案已提交，可对比两种策略的调度回合和用量。" :
            "当前条件无法发布。结论已保存，可继续查看对照。";
    }
    if (next === "open-spot") return "点击「独立抽测」，选一个智能体验证结果。";
    if (view.remaining === 0) return "调度回合已用完，请结束并保存当前结果。";
    if (view.strategy === "reuse" && next === "open-coupon") {
        return progress.couponChanged ? "恢复到初始券额，观察是否复用定价结果。" :
            "将券额改为 35 元再恢复到 20 元，查看定价复用记录。";
    }
    if (next === "open-coupon") return "将优惠券改为 35 元，观察定价和选品如何变化。";
    if (next === "stock-demo") return "点击「库存纠偏」，查看智能体如何核实错误消息。";
    if (next === "finish-chat") return view.output?.status === "ready" ?
        "提交当前方案，沿证据链回查决策依据。" : "当前无法发布。可调整条件，或结束并保存。";
    if (progress.finished && state.tab === "compare") return "选择案例，查看不同调度策略的实际运行记录。";
    return "当前记录可回看，也可以新建会话重新演练。";
}

function demoGuide(view) {
    if (view.kind !== "chat") return null;
    const progress = demoState(view);
    const next = demoNext(view);
    const aside = node("aside", "demo-guide");
    aside.setAttribute("aria-label", "答辩演示主线");
    const track = node("div", "guide-track");
    const help = button("答辩主线", "guide-title", () => {
        aside.classList.toggle("collapsed");
        help.setAttribute("aria-expanded", String(!aside.classList.contains("collapsed")));
        localStorage.setItem("promo-guide-folded", String(aside.classList.contains("collapsed")));
    });
    help.append(icon("down"));
    const folded = localStorage.getItem("promo-guide-folded") === "true";
    aside.classList.toggle("collapsed", folded);
    help.setAttribute("aria-expanded", String(!folded));
    help.title = "展开或收起操作提示";
    track.append(help);
    const steps = node("ol", "guide-steps");
    const items = [
        {done: progress.hasSpot, label: "独立抽测", target: "open-spot"},
        {done: progress.changed, label: view.strategy === "reuse" ? "改券试复用" : "改券重调度", target: "open-coupon"},
        {done: progress.correctionCount > 0, label: "库存纠偏", target: "stock-demo"},
        {done: progress.finished, label: "提交并回查", target: "finish-chat"},
    ];
    items.forEach((item, index) => {
        const current = item.target === next;
        const line = node("li", "guide-step" + (item.done ? " done" : "") + (current ? " current" : ""));
        const mark = node("span", "guide-number", item.done ? "" : String(index + 1));
        if (item.done) mark.append(icon("check"));
        mark.setAttribute("aria-hidden", "true");
        const step = button("", "step-action", () => {
            if (state.busy) return;
            if (item.done && item.target === "finish-chat") openProof(view, view.final_id);
            else byId(item.target).click();
        });
        if (current) step.setAttribute("aria-current", "step");
        step.disabled = item.target !== "open-spot" && !(item.done && item.target === "finish-chat") &&
            (!view.editable || (view.remaining === 0 && item.target !== "finish-chat"));
        if (item.target === "finish-chat" && view.editable && !current) {
            step.disabled = true;
            step.title = "完成前面的步骤，或直接用下方按钮提交方案";
        }
        step.append(mark, node("span", "", item.label));
        line.append(step);
        if (item.done) line.setAttribute("aria-label", item.label + "，已完成");
        else if (current) line.setAttribute("aria-label", item.label + "，当前步骤");
        steps.append(line);
    });
    track.append(steps);
    if (progress.finished) {
        const again = button("重新演练", "guide-restart", () => task(newChat));
        again.title = "新建一个当前策略的空白会话";
        track.append(again);
    }
    const tip = node("p", "guide-next");
    tip.append(node("span", "", demoHint(view, progress, next)));
    if (next === "tab-compare") {
        const compare = button("查看对照", "guide-restart", () => {
            showInsights();
            byId("tab-compare").click();
        });
        tip.append(compare);
    }
    aside.append(track, tip);
    return aside;
}

function renderDemoGuide(view) {
    const slot = byId("demo-guide-slot");
    slot.replaceChildren();
    const guide = demoGuide(view);
    slot.hidden = !guide;
    if (guide) slot.append(guide);
}

let followLatest = true;
function updateChatFade() {
    const viewport = byId("chat-scroll");
    viewport.classList.toggle("is-scrolled", viewport.scrollTop > 3);
    const remaining = viewport.scrollHeight - viewport.clientHeight - viewport.scrollTop;
    followLatest = remaining <= 5;
    byId("jump-latest").hidden = remaining < 100;
}

function renderMessages(scroll) {
    const list = byId("messages");
    list.replaceChildren();
    const view = state.view;
    renderDemoGuide(view);
    if (!view) {
        list.append(node("p", "section-note", "新建会话即可开始促销决策。"));
        return;
    }
    const intro = node("p", "thread-intro");
    const model = view.records.find(r => r.kind === "session")?.data.model_name ||
        view.records.find(r => r.kind === "model_call")?.data.model;
    const mode = view.mode === "offline" ? "离线规则" : view.mode === "local-llm" ? "本地模型" : "在线模型";
    const modeLine = mode + (model && view.mode !== "offline" ? " · " + model : "");
    intro.textContent = view.kind === "spot" ? "独立抽测 · " + modeLine :
        `${view.metrics.turns} 个调度回合 · ${modeLine}`;
    list.append(intro);
    const byRecord = new Map(view.records.map(r => [r.id, r]));
    let dispatch;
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
            if (data.action !== "no_work") {
                dispatch = record;
                continue;
            }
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
            const checks = output?.resolutions?.length ? verificationRows(view, output.resolutions) : null;
            if (data.origin === "llm" && (view.kind === "chat" || gaps?.length) && output) {
                const details = node("details");
                details.append(node("summary", "", gaps?.length ?
                    "模型原文 · 未完整说明 " + gaps.join("、") : "模型原文（不参与决策）"), node("p", "", data.text));
                const content = node("div");
                content.append(checks || resultTable({role: data.speaker, output}));
                content.append(details);
                list.append(message("", data.speaker, record.refs[0], "结构化结果", content, dispatch));
            } else if (checks) {
                list.append(message("", data.speaker, record.refs[0], "核验结果", checks, dispatch));
            } else if (data.origin === "offline" && view.kind === "chat" && output?.rows) {
                const stock = data.speaker === "inventory";
                const eligible = Object.values(output.rows).filter(row => row.eligible).length;
                const text = stock ? `已核对${output.region}仓，各商品可售库存如下。` :
                    `用券 ${money(output.coupon)} 后，${eligible} 款商品的单件利润不低于 ${money(output.min_margin)}。`;
                list.append(message(text, data.speaker, record.refs[0], "核验结果",
                    productResults(view, data.speaker, output), dispatch));
            } else if (data.origin === "offline" && view.kind === "chat" && output?.status === "ready" && output.sku) {
                const text = `选择 ${output.sku} · ${productName(output.sku)}，限量 ${output.quantity} 件，单件利润 ${money(output.margin)}。`;
                list.append(message(text, data.speaker, record.refs[0], "核验结果", null, dispatch));
            } else {
                list.append(message(data.text, data.speaker, record.refs[0],
                    data.origin === "llm" ? "模型说明" : "核验结果",
                    view.kind === "spot" ? resultTable(view) : null, dispatch));
            }
            dispatch = null;
        } else if (record.kind === "final") {
            const result = data.status === "ready" ? `已提交 ${data.sku} · 限量 ${data.quantity} 件` :
                data.reason === "turn_budget_exhausted" ? "调度回合已用完，评估未完成，未提交方案。" : "当前条件下方案无法发布。";
            list.append(message(result, "system", record.id, "最终结论"));
        }
    }
    const viewport = byId("chat-scroll");
    viewport.scrollTop = scroll === "end" ? viewport.scrollHeight : 0;
    updateChatFade();
    if (scroll === "end") {
        // Scrollbars can change text wrapping after the first layout pass.
        requestAnimationFrame(() => {
            viewport.scrollTop = viewport.scrollHeight;
            updateChatFade();
        });
    }
}

function planCard(output, view) {
    const card = node("section", "summary-card plan-card");
    const header = node("div", "summary-header");
    const unfinished = output.reason === "turn_budget_exhausted";
    const heading = unfinished ? "评估未完成" : output.sku ? productName(output.sku) : "当前条件无法发布";
    const description = node("div", "product-info");
    const name = node("h3", "", heading);
    if (output.sku) {
        name.append(node("span", "sku-label", "商品 " + output.sku));
        const photo = node("span", "product-photo");
        photo.dataset.sku = output.sku;
        photo.setAttribute("aria-hidden", "true");
        header.append(photo);
    }
    description.append(name);
    if (output.pay_price != null) {
        const price = node("p", "after-coupon", "券后价 ");
        price.append(node("strong", "", money(output.pay_price)));
        description.append(price);
    }
    header.append(description);
    if (!view || !output.sku) {
        header.append(node("span", output.sku ? "status" : "status warn", output.sku ? "可发布" : "待处理"));
    }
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
    if (output.pending_skus?.length) card.append(node("p", "stock-pending",
        `商品 ${output.pending_skus.join("、")} 库存待核实`));
    return card;
}

function openProof(source, id) {
    const previous = state.proof?.source === source ? [...state.proof.previous, state.proof.id].slice(-32) : [];
    const scroll = state.proof?.scroll ?? byId("insight-content").scrollTop;
    state.proof = { source, id, previous, scroll };
    state.tab = "evidence";
    showInsights();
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
        byId("insight-content").scrollTop = proof.scroll;
    }));
    if (proof.previous.length) {
        header.prepend(button("上一级", "evidence-link", () => {
            state.proof = {...proof, id: proof.previous.at(-1), previous: proof.previous.slice(0, -1)};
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
        for (const item of origins) links.append(button(proofLabel(item) + " · " + item.id,
            "chip-button", () => openProof(source, item.id)));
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

function sessionHighlights(view, output) {
    if (view.kind !== "chat") return null;
    const byRecord = new Map(view.records.map((record) => [record.id, record]));
    const initial = view.records.find((record) => record.kind === "event" && record.data.type === "initial")?.data.constraints;
    const draft = view.draft_artifact_ids || {};
    const current = view.artifact_ids || {};
    const draftSku = byRecord.get(draft.planner)?.data.output?.sku || null;
    const currentSku = output?.sku || null;
    const labels = {region: "地区", quantity: "限量", coupon: "券额", min_margin: "利润底线"};
    const format = (key, value) => key === "region" ? value : key === "quantity" ? value + " 件" : money(value);
    const changed = initial ? Object.keys(labels).filter((key) => initial[key] !== view.constraints[key]) : [];
    const reused = roleOrder.filter((role) => draft[role] && draft[role] === current[role]);
    const refreshed = roleOrder.filter((role) => draft[role] && current[role] && draft[role] !== current[role]);
    const reuse = view.records.filter((record) => record.kind === "reuse");
    const active = new Set(view.active_checks || []);
    const checks = view.records.filter((record) => record.kind === "resolution" &&
        record.data.metric && active.has(record.id));
    if (!changed.length && !reuse.length && !checks.length && !view.final_id) return null;

    const card = node("section", "story-card");
    const head = node("div", "story-head");
    head.append(node("span", "story-eyebrow", "本轮看点"));
    const ready = output?.status === "ready";
    card.append(head);

    let headline;
    if (!draft.planner || !output) headline = "等待形成方案";
    else if (changed.length || reuse.length) {
        const movement = draftSku && currentSku ? (draftSku === currentSku ? `仍选 ${currentSku}` : `${draftSku} → ${currentSku}`) :
            currentSku ? `当前 ${currentSku}` : "方案待重新形成";
        headline = movement;
    } else if (view.final_id) {
        headline = ready ? `初稿已提交：${currentSku} · ${output.quantity} 件` : "初稿已保存，当前无法发布";
    } else headline = `初稿：${draftSku || "—"}${ready ? " · 可发布" : " · 待处理"}`;
    head.append(node("span", "story-headline", headline));

    const points = [];
    const roleShorts = {inventory: "库存", pricing: "定价", planner: "策划"};
    if (changed.length && initial) {
        points.push("条件变化：" + changed.map((key) => `${labels[key]} ${format(key, initial[key])} → ${format(key, view.constraints[key])}`).join("；"));
    }
    if (changed.length || reuse.length) {
        if (reused.length) points.push("沿用：" + reused.map((role) => `${roleShorts[role]} ${draft[role]}`).join("、"));
        if (refreshed.length) points.push("更新：" + refreshed.map((role) => `${roleShorts[role]} ${current[role]}`).join("、"));
    }
    if (reuse.length) {
        const origins = [...new Set(reuse.map((record) => record.data.from).filter(Boolean))];
        points.push(`历史复用 ${reuse.length} 次` + (origins.length ? `：${origins.join("、")}` : ""));
    }
    if (checks.length) {
        const count = (status) => checks.filter((record) => record.data.status === status).length;
        const verdicts = [];
        if (count("rejected")) verdicts.push("已拒绝 " + count("rejected"));
        if (count("verified")) verdicts.push("已核实 " + count("verified"));
        if (count("pending")) verdicts.push("仍待核实 " + count("pending"));
        points.push(`纠偏记录 ${checks.length} 条` + (verdicts.length ? "：" + verdicts.join("、") : ""));
    }
    if (!changed.length && !reuse.length && !checks.length && view.final_id) points.push("业务条件已核对，结论已写入证据日志。");
    if (points.length) {
        const list = node("ul", "story-points");
        for (const text of points) list.append(node("li", "", text));
        card.append(list);
    }
    return card;
}

function renderEvidence(container) {
    const view = state.view;
    if (state.proof) {
        container.append(node("h2", "section-title", "证据追溯"), proofCard(state.proof));
        return;
    }
    const title = node("h2", "section-title", view?.kind === "spot" ? "抽测产物" : "当前方案");
    container.append(title);
    if (!view?.output && view?.remaining !== 0) {
        container.append(node("p", "section-note", "生成产物后，这里会显示可回查的依据。"));
        return;
    }
    const output = view.output || {reason: "turn_budget_exhausted"};
    const highlights = sessionHighlights(view, output);
    if (output.sku) {
        const verdict = view.final_id ? "已提交" : view.editable ? "可发布" : "符合条件";
        title.append(node("span", "status", verdict));
    }
    if (output.status || !view.output) container.append(planCard(output, view));
    if (highlights) container.append(highlights);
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
        if (!output.sku) container.append(node("p", "section-note",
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
    const links = node("div", "proof-list");
    const symbols = {stock: "inventory", margin: "pricing", selection: "planner", correction: "shield"};
    const summaries = {
        stock: output.available == null ? "" : "可售 " + output.available + " 件",
        margin: output.margin == null ? "" : "利润 " + money(output.margin),
        selection: output.sku ? "选中 " + output.sku : "",
    };
    function proofRow(label, id, symbol, text) {
        const row = button("", "proof-row", () => openProof(view, id));
        const badge = node("span", "proof-icon " + symbol);
        badge.append(icon(symbol));
        row.append(badge, node("span", "", label), node("small", "", text || id), icon("right"));
        return row;
    }
    for (const [key, id] of Object.entries(output.judgments || {})) {
        links.append(proofRow(judgmentNames[key], id, symbols[key], summaries[key]));
    }
    if (view.final_id || view.artifact_id) {
        links.append(proofRow(view.final_id ? "最终结论" : "产物记录", view.final_id || view.artifact_id, "file"));
    }
    if (links.childElementCount) container.append(node("h3", "subheading", "决策依据"), links);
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
                button("重新加载当前对照", "evidence-link", () => loadComparison(state.retest)));
            if (state.meta.has_retest) {
                container.append(button(state.retest ? "查看首轮归档（原版）" : "查看提交版复测（优化版）",
                    "evidence-link", () => loadComparison(!state.retest)));
            }
            return;
        }
        container.append(node("p", "section-note", "正在加载归档结果。"));
        return;
    }
    const source = state.retest ? "提交版复测（优化版）" : "首轮归档（原版）";
    const cases = new Set(state.report.map(row => row.case));
    const models = new Set(state.report.map(row => row.model_name || row.model_mode));
    container.append(node("p", "section-note", `${source} · ${cases.size} 个案例`),
        node("p", "model-name", [...models].join("、")));
    if (state.meta.has_retest) {
        container.append(button(state.retest ? "切回首轮归档（原版）" : "查看提交版复测（优化版）", "compare-toggle",
            () => task(async () => {
                const next = !state.retest;
                const report = await request(next ? "/api/retests" : "/api/comparisons");
                state.report = report;
                state.retest = next;
                if (state.tab === "compare") renderInsights();
            })));
    }
    const overview = node("div", "compare-overview");
    const summaries = new Map();
    const longest = Math.max(1, ...Object.keys(strategyNames).map(key => state.report
        .filter(row => row.strategy === key).reduce((sum, row) => sum + row.turns, 0)));
    for (const [key, label] of Object.entries(strategyNames)) {
        const runs = state.report.filter((row) => row.strategy === key);
        if (!runs.length) continue;
        const sum = metric => runs.every(row => Number.isSafeInteger(row[metric]) && row[metric] >= 0)
            ? runs.reduce((total, row) => total + row[metric], 0) : null;
        const summary = {runs: runs.length, passed: runs.filter((row) => row.passed).length,
            turns: sum("turns"), calls: sum("model_calls"), tokens: sum("total_tokens"),
            noops: sum("noop_turns"), complete: sum("complete_model_calls"),
            evidenceValid: sum("evidence_valid"), evidenceTotal: sum("evidence_total")};
        summaries.set(key, summary);
        const card = node("section", "summary-card");
        const bar = node("div", "turn-bar");
        bar.style.setProperty("--turns", (100 * summary.turns / longest) + "%");
        const turns = node("p", "compare-primary", " 回合");
        turns.prepend(node("strong", "", number(summary.turns)));
        card.append(node("strong", "", label), turns, bar,
            node("p", "", `${number(summary.calls)} 次调用`),
            node("p", "", summary.tokens == null ? "Token 用量不完整" : `${number(summary.tokens)} Token`),
            node("p", "", `业务 ${summary.passed}/${summary.runs} · 证据 ${number(summary.evidenceValid)}/${number(summary.evidenceTotal)}`));
        overview.append(card);
    }
    container.append(overview);
    const dynamic = summaries.get("dynamic");
    const polling = summaries.get("round-robin");
    if (dynamic && polling) {
        const box = node("details", "compare-insight");
        box.append(node("summary", "", "答辩口径 · 只比较同一版本"));
        const turnDifference = polling.turns - dynamic.turns;
        let turns = `同版本实测：动态 ${number(dynamic.turns)} 回合，固定轮询 ${number(polling.turns)} 回合。`;
        if (turnDifference > 0) turns += `动态少 ${turnDifference} 回合` + (polling.noops === turnDifference ? `，轮询多出的回合正好都是空转。` : "。");
        else if (turnDifference < 0) turns += `动态多 ${-turnDifference} 回合。`;
        else turns += "两者回合数相同。";
        const sameCost = dynamic.calls != null && polling.calls != null &&
            dynamic.calls === polling.calls && dynamic.tokens != null && polling.tokens === dynamic.tokens;
        let cost;
        if (sameCost) cost = `两种策略各调用模型 ${number(dynamic.calls)} 次、各用 ${number(dynamic.tokens)} Token。动态调度减少的是空转回合，不是模型调用或 Token。`;
        else if (dynamic.tokens == null || polling.tokens == null) cost = "至少一组的 Token 用量不完整，不能据此比较成本。";
        else cost = `模型调用：动态 ${number(dynamic.calls)} 次、轮询 ${number(polling.calls)} 次；Token：动态 ${number(dynamic.tokens)}、轮询 ${number(polling.tokens)}。`;
        box.append(node("p", "", cost));
        const complete = dynamic.complete == null || polling.complete == null ? "当前归档没有完整的模型说明计数。" :
            `模型说明完整：动态 ${dynamic.complete}/${dynamic.calls}、轮询 ${polling.complete}/${polling.calls}。`;
        box.append(node("p", "", `业务通过：动态 ${dynamic.passed}/${dynamic.runs}、轮询 ${polling.passed}/${polling.runs}；` + complete));
        box.append(node("p", "", state.retest ?
            "当前是提交版复测。与首轮归档相比的 Token 降幅属于跨版本差异，不能算作动态调度相对轮询的收益。" :
            "当前是首轮归档。按现行标准，部分旧模型说明不完整；答辩建议先展示提交版复测。"));
        box.append(node("p", "", "两版按当前标准复核原始发言，检查说明完整性、证据引用和用量记录。"));
        container.append(node("p", "compare-key", turns), box);
    }
    for (const caseId of cases) {
        const runs = state.report.filter((row) => row.case === caseId);
        const card = node("details", "case-card");
        const heading = node("summary");
        heading.append(node("span", "case-id", caseId), node("span", "", runs[0].name), icon("down"));
        card.append(heading);
        card.dataset.case = caseId;
        card.open = caseId === state.openCase;
        card.addEventListener("toggle", () => {
            if (card.open) state.openCase = caseId;
            else if (state.openCase === caseId) state.openCase = null;
        });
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
    if (state.view?.final_id) renderDemoGuide(state.view);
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
            role === "pricing" ? "D" : "B"));
    }
    if (role === "inventory") {
        fields.append(selectField("region", "区域", state.meta.regions.map((name) => [name, name]), "华南"));
        hint.textContent = "推荐边界样例已预填：B、华南，可售 150 件（SC 仓）。也可换商品或地区，或选择 E 查看库存缺失时的处理。";
    } else if (role === "pricing") {
        const floor = state.meta.defaults.min_margin / 100;
        fields.append(numberField("coupon", "券额（元）", 20.01, 0, 0.01),
            numberField("min_margin", "最低利润（元）", floor, 0, 0.01));
        hint.textContent = "推荐边界样例已预填：D、券额 20.01 元。单件利润将比 " + money(state.meta.defaults.min_margin) + " 底线少 0.01 元。";
    } else {
        fields.append(numberField("quantity", "活动数量（件）", 211, 1, 1));
        const inputs = state.meta.planner_inputs;
        hint.textContent = inputs ?
            `使用${inputs.region}库存与 ${money(inputs.coupon)} 券归档定价，最低单件利润 ${money(inputs.min_margin)}。预填 211 件会阻塞并给出 B 的 210 件备选；改为 210 件可观察通过。` :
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
    clearSearch();
    setView(view);
    closeDrawers();
    await refreshHistory();
}

byId("new-chat").addEventListener("click", () => task(newChat));
function openSpot(role) {
    closeDrawers();
    if (role) byId("spot-role").value = role;
    renderSpotFields();
    byId("spot-dialog").showModal();
    byId("spot-role").focus();
}
byId("open-spot").addEventListener("click", () => openSpot());
byId("return-chat").addEventListener("click", () => task(async () => {
    const origin = spotParents.get(state.view.id);
    if (origin) setView(await request("/api/sessions/" + origin));
}));
byId("history-search").addEventListener("input", renderHistory);
function clearSearch() {
    byId("history-search").value = "";
    byId("history-search").hidden = true;
    byId("find-history").setAttribute("aria-expanded", "false");
}
byId("find-history").addEventListener("click", () => {
    const search = byId("history-search");
    if (search.hidden) {
        search.hidden = false;
        byId("find-history").setAttribute("aria-expanded", "true");
        search.focus();
    } else {
        clearSearch();
        renderHistory();
    }
});
byId("spot-role").addEventListener("change", renderSpotFields);
byId("spot-form").addEventListener("submit", (event) => {
    event.preventDefault();
    const payload = Object.fromEntries(new FormData(event.target));
    if (payload.quantity !== undefined) payload.quantity = Number(payload.quantity);
    const dialog = byId("spot-dialog");
    const controls = [...event.target.elements];
    const submit = event.target.querySelector('[type="submit"]');
    task(async () => {
        const hint = byId("spot-hint");
        hint.textContent = "正在核对输入并运行抽测…";
        submit.textContent = "正在运行…";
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
            submit.textContent = "运行抽测";
        }
        if (dialog.open) dialog.close();
        if (view.role === "planner") {
            const {region, coupon, min_margin} = view.constraints;
            state.meta.planner_inputs = {region, coupon, min_margin};
            state.meta.planner_error = null;
        }
        const origin = state.view?.kind === "chat" ? state.view.id : spotParents.get(state.view?.id);
        if (origin) {
            spotParents.set(view.id, origin);
            sessionStorage.setItem("promo-spot-parents", JSON.stringify([...spotParents]));
        }
        clearSearch();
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
    byId("conditions-form").elements.region.focus();
});
byId("restore-defaults").addEventListener("click", () => fillConditions(state.meta.defaults));
byId("open-coupon").addEventListener("click", () => {
    const current = state.view.constraints.coupon / 100;
    byId("coupon-amount").value = current === 35 ? 20 : 35;
    byId("coupon-dialog").showModal();
    previewAdjustment(byId("coupon-form"));
    byId("coupon-amount").focus();
    byId("coupon-amount").select();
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
function resizeMessage() {
    const field = byId("message");
    field.style.height = "auto";
    if (field.value && field.scrollHeight) field.style.height = field.scrollHeight + "px";
}
byId("message").addEventListener("input", () => {
    resizeMessage();
    updateControls();
});
byId("chat-scroll").addEventListener("scroll", updateChatFade, {passive: true});
byId("jump-latest").addEventListener("click", () => {
    const viewport = byId("chat-scroll");
    viewport.scrollTop = viewport.scrollHeight;
    viewport.focus({preventScroll: true});
});
// Keep the latest turn visible when the panel width or the composer height changes.
new ResizeObserver(() => {
    const viewport = byId("chat-scroll");
    if (followLatest) viewport.scrollTop = viewport.scrollHeight;
    updateChatFade();
}).observe(byId("chat-scroll"));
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
    state.proof = null;
    renderInsights();
    updateControls();
});
byId("tab-compare").addEventListener("click", async () => {
    state.tab = "compare";
    state.proof = null;
    renderInsights();
    updateControls();
    if (!state.report) await loadComparison(Boolean(state.meta?.has_retest));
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
    byId("strategy").focus();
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
function syncPanels() {
    const drawer = document.body.dataset.drawer;
    const historyOpen = compactHistory.matches ? drawer === "history" : !document.body.classList.contains("hide-history");
    const insightsOpen = compactInsights.matches ? drawer === "insights" : !document.body.classList.contains("hide-insights");
    byId("show-history").setAttribute("aria-expanded", String(historyOpen));
    byId("show-insights").setAttribute("aria-expanded", String(insightsOpen));
    byId("scrim").hidden = !drawer;
    byId("sidebar").inert = Boolean(drawer && drawer !== "history");
    byId("insights").inert = Boolean(drawer && drawer !== "insights");
    document.querySelector(".conversation").inert = Boolean(drawer);
    document.querySelector(".topbar").inert = Boolean(drawer);
    if (state.view && !state.view.editable) updateControls();
}

function closeDrawers() {
    const drawer = document.body.dataset.drawer;
    delete document.body.dataset.drawer;
    syncPanels();
    if (drawer) byId("show-" + drawer).focus();
}

function showDrawer(name) {
    document.body.dataset.drawer = name;
    syncPanels();
    byId("close-" + name).focus();
}

function showInsights() {
    if (compactInsights.matches) showDrawer("insights");
    else {
        document.body.classList.remove("hide-insights");
        syncPanels();
    }
}

for (const [name, query] of [["history", compactHistory], ["insights", compactInsights]]) {
    byId("show-" + name).addEventListener("click", () => {
        if (query.matches) showDrawer(name);
        else {
            document.body.classList.toggle("hide-" + name);
            syncPanels();
        }
    });
    byId("close-" + name).addEventListener("click", closeDrawers);
    query.addEventListener("change", closeDrawers);
}
byId("scrim").addEventListener("click", closeDrawers);
document.addEventListener("keydown", event => {
    if (event.key === "Escape" && !document.querySelector("dialog[open]")) {
        if (document.activeElement === byId("history-search")) {
            clearSearch();
            renderHistory();
            byId("find-history").focus();
        } else closeDrawers();
    }
});
syncPanels();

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
    for (const id of roleOrder) {
        const name = meta.roles[id];
        byId("spot-role").add(new Option(name, id));
        const shortcut = button(name, "agent-shortcut", () => openSpot(id));
        shortcut.prepend(roleAvatar(id));
        shortcut.append(icon("right"));
        byId("agent-shortcuts").append(shortcut);
    }
    const previous = state.history.find((entry) => entry.id === sessionStorage.getItem("promo-current"))
        || state.history.find((entry) => entry.id === localStorage.getItem("promo-current")) || state.history[0];
    if (previous) setView(await request("/api/sessions/" + previous.id));
    else await newChat();
});
