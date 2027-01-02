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
const strategyNames = { dynamic: "动态调度", reuse: "动态调度＋历史复用", "round-robin": "固定轮询",
    "dynamic-history": "动态调度＋跨底线重筛", "rotation-history": "固定轮询＋跨底线重筛" };
// Browser preferences are optional. Server-side saves must still report failures.
function readPreference(store, key) {
    try {
        return window[store].getItem(key);
    } catch {
        return null;
    }
}

function savePreference(store, key, value) {
    try {
        window[store].setItem(key, value);
    } catch {
        // Continue with the current in-memory settings if browser storage is unavailable.
    }
}

const savedStrategy = readPreference("localStorage", "promo-lab-strategy");
const savedBudget = Number(readPreference("localStorage", "promo-lab-budget"));
const actionNames = { produce: "生成产物", verify: "核对消息", independent: "独立运行", no_work: "无需调用" };
const metricNames = { stock: "反馈库存", quantity: "建议限量", margin: "单件利润" };
const judgmentNames = { stock: "库存依据", margin: "利润依据", selection: "选品依据", correction: "纠偏依据" };
const state = { meta: null, view: null, history: [], report: null, retest: false, busy: false,
    tab: "evidence", proof: null, strategy: Object.hasOwn(strategyNames, savedStrategy) ? savedStrategy : "dynamic",
    budget: Number.isSafeInteger(savedBudget) && savedBudget >= 3 ? savedBudget : 24 };
// Unsent drafts belong to one chat in this tab only.
const drafts = new Map();
const compactHistory = matchMedia("(max-width: 760px)");
const compactInsights = matchMedia("(max-width: 1050px)");
function loadSpotParents() {
    try {
        return new Map(JSON.parse(readPreference("sessionStorage", "promo-spot-parents") || "[]"));
    } catch {
        return new Map();
    }
}
const spotParents = loadSpotParents();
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
    const row = state.view?.records?.find(r => r.id === "product:" + sku);
    return row?.data.value?.name || state.meta?.products.find((product) => product.sku === sku)?.name || sku;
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
        record.data.status === "rejected" && ["stock", "quantity"].includes(record.data.metric) &&
        (view.active_checks == null || view.active_checks.includes(record.id))).length;
    return result;
}

function demoNext(view = state.view) {
    const progress = demoState(view);
    if (!view || view.kind !== "chat") return null;
    if (progress.finished) return state.tab === "compare" ? null : "tab-compare";
    if (!view.editable) return null;
    if (view.output?.stock_conflict || view.combination_error) return null;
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
    let response, result;
    try {
        response = await fetch(path, options);
        result = await response.json();
    } catch {
        const message = payload === undefined ? "连接中断，请检查工作台是否仍在运行。" :
            "未收到完整回复，请重新打开记录核对结果，避免重复提交。";
        throw Object.assign(new Error(message), {code: "reply_missing"});
    }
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

const questions = new Map();
const selectedSkus = new Map();

function canAsk(v) {
    return v?.kind === "chat" && v.status === "finished" && v.artifact_id &&
        v.output?.reason !== "turn_budget_exhausted" && !v.output?.stock_conflict;
}

function sceneName(key) {
    if (key === "standard") return "基础 · 5 款";
    if (key === "numbered") return "长编号 · 5 款";
    return number(state.meta.scenarios[key]) + " 款 · 离线";
}

function selectSku(view, selected) {
    const trigger = byId("review-sku");
    trigger.value = selected || view.output.sku || view.output.alternative?.sku || view.output.candidates[0].sku;
    trigger.textContent = "追问 " + trigger.value + " ▾";
}

// Single-session events and combination records have separate ID spaces.
function stockLimits(view) {
    const limits = view?.review?.limits || view?.stock_limits;
    const c = view?.output?.stock_conflict;
    if (!c) return limits;
    const report = c.reports.reduce((a, b) => a.count <= b.count ? a : b);
    return {...limits, [c.sku]: {count: report.count, event: report.event, pending: c.pending, joint_ref: c.joint_ref}};
}

function stockBound(view, sku) {
    return stockLimits(view)?.[sku];
}

function openCount(view, cap) {
    if (cap.event) openProof(view, cap.event);
    else if (cap.joint_ref && state.view === view) window.openJointProof(cap.joint_ref);
}

function countLink(view, cap) {
    const label = cap.joint_ref ? (cap.event ? "查看组合盘点依据" : "查看组合讨论") : "查看盘点消息";
    return button(label + " · " + (cap.event || cap.joint_ref), "evidence-link", () => openCount(view, cap));
}

byId("review-sku").addEventListener("click", () => {
    const view = state.view;
    const dialog = byId("sku-dialog");
    const list = byId("sku-list");
    list.replaceChildren();
    const names = new Map(view.records.filter(r => r.id.startsWith("product:"))
        .map(r => [r.data.value.sku, r.data.value.name]));
    const label = row => row.sku + " · " + names.get(row.sku);
    searchable(list, view.output.candidates, "搜索商品编号或名称", label, (box, row) => {
        const suffix = row.sku === view.output.sku ? " · 已入选" :
            row.available == null || stockBound(view, row.sku)?.pending ? " · 库存待核实" : "";
        const pick = button(label(row) + suffix, "sku-choice", () => {
            selectedSkus.set(view.id, row.sku);
            selectSku(view, row.sku);
            dialog.close();
            byId("message").focus();
        });
        pick.setAttribute("aria-pressed", String(row.sku === byId("review-sku").value));
        box.append(pick);
    });
    dialog.showModal();
    list.querySelector("input,button")?.focus();
});

function questionLabel(record, index, view) {
    const d = record.data;
    if (record.kind === "event") {
        if (d.type === "update") return d.approved_plan ? "批准备选" : "调整条件";
        if (d.type === "message") return "群聊原文";
    }
    if (record.kind === "dispatch") return roleName(d.role) + "调度";
    if (record.kind === "resolution" && d.sku) return d.sku + " " + resolutionStatus(d);
    if (record.kind === "artifact" && d.role === "planner") {
        return d.output.sku ? "方案选中 " + d.output.sku : "方案阻塞";
    }
    if (record.kind === "judgment") {
        const source = index.get(record.refs[0])?.data?.value;
        const sku = source?.sku || "";
        if (d.judgment === "unit_economics") return sku + " 利润 " + money(d.value.margin);
        if (d.judgment === "available_stock") {
            const label = stockBound(view, sku) ? " 账面可售 " : " 可售 ";
            return sku + (d.value == null ? " 库存待核实" : label + d.value + " 件");
        }
        if (d.judgment === "promotion_decision") return "选品判断";
        if (d.judgment === "claim_handling") return "纠偏汇总";
    }
    if (record.kind === "constraint") {
        return {region:"地区", coupon:"券额", min_margin:"利润底线", quantity:"限量"}[d.field] || "活动条件";
    }
    return proofLabel(record);
}

function renderQuestion(view, q) {
    const list = byId("messages");
    const roles = {stock: "inventory", price: "pricing", plan: "planner", clarify: "system"};
    const index = new Map(view.records.map(r => [r.id, r]));
    const details = node("details");
    const links = node("div", "proof-buttons");
    for (const id of q.refs) {
        const r = index.get(id);
        if (!r) continue;
        const label = questionLabel(r, index, view);
        links.append(button(label === id ? id : label + " · " + id, "chip-button", () => openProof(view, id)));
    }
    details.append(node("summary", "", "查看原方案依据 · " + q.refs.length), links);
    list.append(message(q.sku + " · " + q.question, "user"),
        message(q.text, roles[q.role], null, q.role === "clarify" ? "请补充问题" : "归档复算",
            q.refs.length ? details : null));
}

function askQuestion(text, fromInput = false) {
    const view = state.view;
    if (!canAsk(view)) return;
    const sku = byId("review-sku").value.normalize("NFKC").trim().toUpperCase();
    task(async () => {
        const reply = await request("/api/sessions/" + view.id + "/questions",
            {sku, text, last: view.final_id});
        if (state.view !== view || reply.run !== view.id) return;
        const q = {...reply, question: text};
        if (!questions.has(view.id)) questions.set(view.id, []);
        questions.get(view.id).push(q);
        if (fromInput) byId("message").value = "";
        renderQuestion(view, q);
        followEnd = true;
        byId("chat-scroll").scrollTop = byId("chat-scroll").scrollHeight;
    });
}

// Keep long catalogs and thousands of proof links out of the initial DOM.
function searchable(parent, rows, label, key, append) {
    if (rows.length <= 12) {
        for (const row of rows) append(parent, row);
        return;
    }
    const input = node("input", "list-search");
    input.type = "search";
    input.placeholder = label;
    input.setAttribute("aria-label", label);
    const area = node("div", "result-list");
    const bar = node("div", "list-nav");
    let pos = 0;
    function draw() {
        const text = input.value.normalize("NFKC").trim().toUpperCase();
        const matches = rows.filter(row => key(row).toUpperCase().includes(text));
        const end = Math.min(pos + 10, matches.length);
        const prev = button("上一页", "message-link", () => { pos -= 10; draw(); });
        const next = button("下一页", "message-link", () => { pos += 10; draw(); });
        prev.disabled = pos === 0;
        next.disabled = end >= matches.length;
        bar.replaceChildren(prev, node("span", "", matches.length ?
            (pos + 1) + "–" + end + " / " + matches.length : "无匹配项"), next);
        area.replaceChildren();
        for (const item of matches.slice(pos, end)) append(area, item);
    }
    input.addEventListener("input", () => { pos = 0; draw(); });
    parent.append(input, bar, area);
    draw();
}

function catalogSummary(output, view) {
    const rows = Object.entries(output.rows);
    const stock = "region" in output;
    const count = rows.filter(([, v]) => stock ? v.available == null : v.eligible).length;
    const label = stock ? output.region + " · " + count + " 款库存待核实" :
        money(output.coupon) + " 券 · " + count + " 款定价达标";
    const details = node("details");
    details.append(node("summary", "", "查看 " + number(rows.length) + " 款商品明细"));
    searchable(details, rows, "查商品编号", ([sku]) => sku, (box, [sku, row]) => {
        const text = stock ? (row.available == null ? "库存待核实" : "可售 " + row.available + " 件") :
            "利润 " + money(row.margin) + (row.eligible ? " · 达标" : " · 未达标");
        box.append(button(sku + " · " + text, "evidence-link", () => openProof(view, row.fact_id)));
    });
    return {label, details};
}

function updateControls() {
    byId("tab-compare").disabled = !state.meta || !state.view || state.busy;
    const jointStart=byId("joint-start");
    jointStart.disabled=state.busy || (!!state.view?.output?.stock_conflict && !state.view?.hasCombination);
    jointStart.textContent = ({finish:"查看已确认组合", stop:"查看未采纳组合", open:"查看未确认组合"})[state.view?.combination_status] || "组合协作";
    jointStart.hidden=state.view?.kind!=="chat" || (state.view.scenario && state.view.scenario!=="standard") ||
        (!state.view.editable && !state.view.hasCombination);
    if (state.view?.editable) byId("chat-actions").append(jointStart);
    else document.querySelector(".composer-note").append(jointStart);
    const exhausted = state.view?.remaining === 0;
    const editable = state.view?.editable && !state.busy && !exhausted;
    const review = canAsk(state.view);
    const readonly = Boolean(state.view && !state.view.editable && !review);
    byId("conditions").hidden = state.view?.kind !== "chat";
    for (const form of document.querySelectorAll(".recount-form")) form.refreshStatus();
    byId("finish-chat").disabled = !state.view?.editable || !!state.view?.combination_error || state.busy;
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
    byId("question-actions").hidden = !review;
    for (const item of document.querySelectorAll("#question-actions button, #review-sku")) item.disabled = state.busy;
    byId("scenario").disabled = !state.meta || state.busy;
    byId("message").disabled = !editable && (!review || state.busy);
    byId("message").maxLength = review ? 90 : 500;
    byId("message").placeholder = review ? "追问所选商品的库存、利润或券额" :
        editable ? "输入库存、限量或利润信息" : "当前记录仅供查看";
    byId("send").title = review ? "追问" : "发送";
    byId("send").setAttribute("aria-label", byId("send").title);
    byId("send").disabled = byId("message").disabled || !byId("message").value.trim();
    byId("composer-caption").textContent = state.view?.editable
        ? "剩余 " + state.view.remaining + " / " + (state.view.remaining + state.view.metrics.turns) + " 回合"
        : "Enter 发送 · Shift+Enter 换行";
    for (const id of ["new-chat", "open-spot", "open-settings"]) {
        byId(id).disabled = state.busy || !state.meta;
    }
    for (const control of document.querySelectorAll(".agent-shortcut")) control.disabled = state.busy;
    byId("return-chat").disabled = state.busy;
    let status;
    if (state.view?.combination_error) status = state.view.combination_error + "，单品记录仍可查看。";
    else if (state.busy) status = "正在执行，请稍候…";
    else if (review) status = state.view.output?.status === "ready" ?
        "方案已提交。可追问数据依据，原方案不会变更。" : "已保存未通过的结论。追问不会变更原记录。";
    else if (readonly && state.view.kind === "spot") status = "独立抽测已完成。右侧可直接查看产物与证据。";
    else if (readonly && state.view.final_id) status = state.view.output?.status === "ready" ?
        "方案已提交。右侧可继续回查证据，或按顶部导览重新演练。" :
        "结论已保存，当前不可发布。右侧可查看阻塞原因与依据。";
    else if (readonly) status = "历史会话已归档。右侧可查看当前产物与证据。";
    else if (exhausted) status = "回合已用完，请保存当前结果。";
    else if (editable && state.view.scenario) status = "请使用完整商品编号，例如 " + (state.view.output?.sku || "P00005") + "。";
    else status = "发送消息只核查数据。修改活动条件请用上方按钮。";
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
        label.append(node("strong", "", entry.title), node("small", "", detail + (entry.combination_error ? " · " + entry.combination_error : "")));
        item.append(icon(entry.kind === "spot" ? "test" : "chat"), label);
        if (state.view?.id === entry.id) item.setAttribute("aria-current", "true");
        history.append(item);
    }
    if (query && !history.childElementCount) history.append(node("p", "section-note", "没有匹配的会话"));
}

function setView(view, scroll = "end") {
    const input = byId("message");
    if (state.view?.id !== view.id || (state.view?.editable && !view.editable)) {
        if ((state.view?.editable || canAsk(state.view)) && input.value && state.view.id !== view.id) {
            drafts.set(state.view.id, input.value);
        }
        input.value = view.editable || canAsk(view) ? drafts.get(view.id) || "" : "";
        drafts.delete(view.id);
    }
    window.closeJoint?.();
    state.view = view;
    if (canAsk(view)) selectSku(view, selectedSkus.get(view.id));
    byId("return-chat").hidden = !spotParents.has(view.id);
    state.proof = null;
    state.tab = "evidence";
    // Bind reloads to this tab even if a stale storage entry cannot be overwritten.
    try {
        if (history.state?.promoSession !== view.id) {
            history.replaceState({...history.state, promoSession: view.id}, "");
        }
    } catch {
        // Embedded browsers may restrict history access too.
    }
    savePreference("sessionStorage", "promo-current", view.id);
    savePreference("localStorage", "promo-current", view.id);
    byId("view-title").textContent = view.title;
    const live = view.mode !== "offline";
    const scale = state.meta.scenarios[view.scenario] > 5;
    byId("model-label").textContent = scale ? "规模验证 · 离线" : live ? "真实模型" : "离线演示";
    const model = sessionModel(view);
    byId("model-details").textContent = scale ? "库存、定价与策划复算" : live ? (model || "模型名称未记录") : "本地规则与模拟数据";
    const status = byId("view-status");
    status.textContent = view.kind === "spot" ? "独立抽测" :
        view.editable ? strategyNames[view.strategy] : view.status !== "finished" ? (view.hasCombination ? "单品未提交 · 只读" : "未提交 · 只读") :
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
        if (view.role === "pricing") return `核算商品 ${view.skus[0]} 使用 ${money(view.constraints.coupon)} 优惠券后的单件利润，底线为 ${money(view.constraints.min_margin)}。`;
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

function productResults(view, role, output, limits) {
    const stock = role === "inventory";
    const grid = node("div", "product-results");
    for (const [sku, row] of Object.entries(output.rows)) {
        const cap = limits?.[sku];
        const available = cap?.pending ? null : cap?.count ?? row.available;
        const value = stock ? (available == null ? "待核实" : available + " 件") : money(row.margin);
        const cell = button("", "product-result", () => cap ? openCount(view, cap) : openProof(view, row.fact_id));
        cell.title = sku + " · " + productName(sku) + "，查看" + (cap ? "盘点" : stock ? "库存" : "利润") + "依据";
        cell.append(node("span", "result-sku", sku), node("strong", "", value));
        if (stock && available == null) cell.classList.add("unknown");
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
        const note = check.verified == null ? "缺少核实依据" :
            (check.metric === "stock" ? "账面可售 " : reference) + amount(check.verified);
        const current = stockCheckLabel(view, check);
        row.append(node("span", "", check.sku + " " + labels[check.metric] + " " + amount(check.claimed)),
            node("span", "verified-value", note), node("span", "verdict " + (current ? "pending" : check.status),
                current || resolutionStatus(check)), icon("right"));
        list.append(row);
    }
    return list;
}

function resultTable(view, limits, source) {
    const rows = view.output.rows;
    if (!rows) return planCard(view.output, view);
    const table = node("table", "review-table spot-output");
    const header = node("tr");
    const titles = view.role === "inventory" ? ["商品", "仓库", limits ? "盘点后可售上限" : "可售"] : ["商品", "券后价", "单件利润", "达标"];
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
        const cap = limits?.[sku];
        if (cap) line.lastChild.replaceChildren(button(cap.pending ? "待核实" : cap.count + " 件",
            "evidence-link", () => openCount(source, cap)));
        body.append(line);
    }
    table.append(head, body);
    return table;
}

// Keep a reader at the latest result when columns wrap or the composer changes size.
// Do not drag someone reading an older message back to the bottom.
const thread = byId("chat-scroll");
let followEnd = true;
let threadSize = "";
const measureThread = () => [thread.clientHeight, thread.clientWidth, thread.scrollHeight].join("/");
thread.addEventListener("scroll", () => {
    // Browser scroll anchoring can fire before ResizeObserver on a line wrap.
    if (threadSize !== measureThread()) return;
    followEnd = thread.scrollHeight - thread.clientHeight - thread.scrollTop < 3;
}, {passive: true});
const keepPosition = new ResizeObserver(() => {
    threadSize = measureThread();
    if (followEnd && !document.body.classList.contains("joint-on")) thread.scrollTop = thread.scrollHeight;
    updateChatFade();
});
keepPosition.observe(thread);
keepPosition.observe(byId("messages"));

function stockExplanation(row, byRecord) {
    const proof = byRecord.get(row.proof);
    if (proof?.data?.judgment !== "available_stock" || proof.data.value !== row.verified) return "";
    const facts = proof.refs.map(id => byRecord.get(id)).filter(x => x?.kind === "evidence");
    const stock = facts.find(x => x.data.value?.sku === row.sku && x.data.value?.region)?.data.value;
    if (!stock || ![stock.on_hand, stock.reserved, stock.safety].every(Number.isSafeInteger) ||
        Math.max(0, stock.on_hand - stock.reserved - stock.safety) !== row.verified) return "";
    return "商品 " + row.sku + " 在" + stock.region + "仓有 " + stock.on_hand + " 件。扣除已预留的 " +
        stock.reserved + " 件和 " + stock.safety + " 件安全库存后，可售 " + row.verified + " 件。";
}

function reviewText(rows, byRecord) {
    const explained = new Set();
    return rows.map(row => {
        const sku = "商品 " + row.sku;
        const source = row.proof ? "（依据 " + row.proof + "）" : "";
        const margin = row.metric === "margin";
        const label = margin ? "单件利润" : "可售库存";
        const amount = n => margin ? money(n) : n + " 件";
        const input = amount(row.claimed);
        if (row.verified == null || row.status === "pending") {
            return sku + " 缺少核查所需的数据，暂不采纳这条信息。" + source;
        }
        const actual = amount(row.verified);
        const breakdown = margin || explained.has(row.sku) ? "" : stockExplanation(row, byRecord);
        if (breakdown) explained.add(row.sku);
        if (row.metric === "quantity") {
            const basis = breakdown || sku + " 的可售库存为 " + actual + "。";
            if (row.status === "verified") {
                return basis + "建议限售 " + input + "，账面库存充足。实际可售量还需结合盘点结果核查。" + source;
            }
            return basis + "按建议限量销售 " + input + "，还差 " + (row.claimed - row.verified) + " 件。" + source;
        }
        if (row.metric === "stock" && row.status === "rejected") {
            return (breakdown || sku + " 账面可售 " + actual + "。") + "反馈数量为 " + input + "，与账面不符。库存表保持不变。" + source;
        }
        if (row.status === "verified") {
            return sku + " 的" + label + "为 " + actual + "，与消息中的数值一致。" + source;
        }
        return sku + " 的" + label + "为 " + actual + "，与消息中的 " + input + "不符，已拒绝该数值。" + source;
    }).join("\n");
}

function demoHint(view, progress, next) {
    if (next === "tab-compare") {
        return view.output?.status === "ready" ?
            "方案已提交，可对比两种策略的调度回合和用量。" :
            "当前条件无法发布。结论已保存，可继续查看对照。";
    }
    if (view.combination_error) return "组合记录异常，请先核对记录。";
    if (view.output?.stock_conflict && view.editable && !view.remaining) return "回合已用完，请保存暂停记录。";
    if (view.output?.stock_conflict && view.editable && view.remaining) return "可售库存尚未确认。请核对复点结果，再决定能否提交。";
    if (next === "open-spot") return "点击「独立抽测」，选一个智能体验证结果。";
    if (view.editable && view.remaining === 0) return "调度回合已用完，请结束并保存当前结果。";
    if (view.strategy === "reuse" && next === "open-coupon") {
        return progress.couponChanged ? "恢复到初始券额，观察是否复用定价结果。" :
            "将券额改为 35 元再恢复到 20 元，查看定价复用记录。";
    }
    if (next === "open-coupon") return "将优惠券改为 35 元，观察定价和选品如何变化。";
    if (next === "stock-demo") return "点击「库存纠偏演示」，查看智能体如何核实错误消息。";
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
        savePreference("localStorage", "promo-guide-folded", String(aside.classList.contains("collapsed")));
    });
    help.append(icon("down"));
    const folded = readPreference("localStorage", "promo-guide-folded") === "true";
    aside.classList.toggle("collapsed", folded);
    help.setAttribute("aria-expanded", String(!folded));
    help.title = "展开或收起操作提示";
    track.append(help);
    const steps = node("ol", "guide-steps");
    const items = [
        {done: progress.hasSpot, label: "独立抽测", target: "open-spot"},
        {done: progress.changed, label: view.strategy === "reuse" ? "改券试复用" : "改券重调度", target: "open-coupon"},
        {done: progress.correctionCount > 0, label: "库存纠偏", target: "stock-demo"},
        {done: progress.finished, label: view.output?.status === "ready" ? "提交并回查" : "结束并回查", target: "finish-chat"},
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

function updateChatFade() {
    const viewport = byId("chat-scroll");
    viewport.classList.toggle("is-scrolled", viewport.scrollTop > 3);
    const remaining = viewport.scrollHeight - viewport.clientHeight - viewport.scrollTop;
    byId("jump-latest").hidden = remaining < 100;
}

function sessionModel(view) {
    return view.records.find(r => r.kind === "session")?.data.model_name ||
        view.records.find(r => r.kind === "model_call")?.data.model;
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
    const model = sessionModel(view);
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
            const sample = /^[A-Z](?:[0-9]{5})? 有 500 件，活动可以卖 400 件。$/.test(data.text || "");
            list.append(message(eventText(record, view), "user"));
            if (sample) list.append(node("div", "dispatch", "这是一条待核查的说法。库存和限量以核查记录及活动条件为准。"));
            if (data.quantity_basis) {
                const basis = byRecord.get(data.quantity_basis);
                if (basis?.kind === "constraint" && basis.data.field === "quantity") {
                    const info = node("div", "dispatch");
                    const label = "核查时的活动限量为 " + basis.data.value + " 件，群聊建议不会自动修改限量。";
                    info.append(button(label, "message-link", () => openProof(view, basis.id)));
                    list.append(info);
                }
            }
            if (data.retained_margins?.length) {
                const info = node("div", "dispatch");
                info.append(button("券额未变，保留利润金额核查，按新底线重新判断是否达标", "message-link",
                    () => openProof(view, record.id)));
                list.append(info);
            }
            if (data.repeat_of?.length) {
                const info = node("div", "dispatch");
                info.append(button("本条消息合并了 " + data.repeat_of.length + " 项重复信息", "message-link",
                    () => openProof(view, record.id)));
                list.append(info);
            }
            for (const ref of new Set(data.prior_checks || [])) {
                if (!ref) continue;
                const check = byRecord.get(ref).data;
                const value = check.metric === "margin" ? money(check.claimed) : check.claimed + " 件";
                const status = check.status === "pending" ? "仍待核实" :
                    check.status === "rejected" ? (check.metric === "stock" ? "与账面不符" : "仍不采纳") : check.metric === "quantity" ? "库存足够" : "已核实";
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
            const hold = record.refs[0] === view.artifact_id && view.output?.stock_conflict ||
                view.held_candidates?.[record.refs[0]];
            if (hold) {
                const proof = node("details");
                proof.append(node("summary", "", "查看按库存表计算的候选方案"), node("p", "", data.text));
                list.append(message(hold.pending || hold.joint_ref ? conflictText(hold) : "按库存表计算，商品 " + hold.sku + " 符合条件。" + (hold.reports.length > 1 ? "多条反馈中最低库存为 " : "反馈的库存为 ") + Math.min(...hold.reports.map(r => r.count)) + " 件，低于活动限量 " +
                    hold.requested + " 件，需核实库存后才能发布。", data.speaker, record.refs[0], "暂停发布", proof));
                continue;
            }
            const call = view.records[record.seq - 3]; // model_call, artifact, message
            const gaps = call?.kind === "model_call" ? call.data.missing_results : null;
            if (call?.kind === "model_call" && call.data.citation_error) {
                const info = node("div", "dispatch");
                info.append(button("模型引用不完整，查看未采用的说明", "message-link", () => openProof(view, call.id)));
                list.append(info);
            }
            const checks = output?.resolutions?.length ? verificationRows(view, output.resolutions) : null;
            // Apply the count only to the current inventory, never to a past warehouse or an independent test.
            const limits = data.speaker === "inventory" && output?.rows && view.kind === "chat" &&
                record.refs[0] === view.artifact_ids?.inventory ? stockLimits(view) : null;
            if (output?.rows && Object.keys(output.rows).length > 12) {
                const {label, details} = catalogSummary(output, view);
                list.append(message(label, data.speaker, record.refs[0], "逐款核算", details, dispatch));
            } else if (data.origin === "llm" && (view.kind === "chat" || gaps?.length) && output) {
                const details = node("details");
                const label = modelTextLabel(call);
                details.append(node("summary", "", gaps?.length ?
                    label + " · 未完整说明 " + gaps.join("、") : label + " · 不参与决策"), node("p", "", data.text));
                const result = reviewText(output.resolutions || [], byRecord);
                const content = node("div");
                if (result) {
                    content.append(node("p", "", result), checks);
                } else {
                    // Only the current plan includes the latest recount and approval state.
                    if (view.kind === "chat" && output?.status && !output.rows) {
                        const current = view.artifact_id === record.refs[0] && view.output;
                        content.append(current ? planCard(view.output, view) : planCard(output, null, true));
                    } else {
                        content.append(resultTable({role: data.speaker, output}, limits, view));
                    }
                }
                content.append(details);
                list.append(message("", data.speaker, record.refs[0], "结构化结果", content, dispatch));
            } else if (checks) {
                list.append(message(reviewText(output.resolutions, byRecord), data.speaker, record.refs[0], "核验结果", checks, dispatch));
            } else if ((data.origin === "offline" || limits) && view.kind === "chat" && output?.rows) {
                const stock = data.speaker === "inventory";
                const eligible = Object.values(output.rows).filter(row => row.eligible).length;
                const text = limits ? `按${output.region}仓库存和盘点记录核对，各商品可售上限如下。` :
                    stock ? `已核对${output.region}仓，各商品可售库存如下。` :
                    `用券 ${money(output.coupon)} 后，${eligible} 款商品的单件利润不低于 ${money(output.min_margin)}。`;
                list.append(message(text, data.speaker, record.refs[0], data.origin === "fallback" ? "回退说明" : "核验结果",
                    productResults(view, data.speaker, output, limits), dispatch));
            } else if (data.origin === "offline" && view.kind === "chat" && output?.status === "ready" && output.sku) {
                const text = `选择 ${output.sku} · ${productName(output.sku)}，限量 ${output.quantity} 件，单件利润 ${money(output.margin)}。`;
                list.append(message(text, data.speaker, record.refs[0], "核验结果", null, dispatch));
            } else {
                const summary = data.origin !== "llm" && output?.resolutions?.length ?
                    reviewText(output.resolutions, byRecord) : data.text;
                list.append(message(summary, data.speaker, record.refs[0],
                    data.origin === "llm" ? "模型说明" : "核验结果",
                    view.kind === "spot" ? resultTable(view) : null, dispatch));
            }
            dispatch = null;
        } else if (record.kind === "final") {
            const result = data.stock_conflict ? "已暂停发布。" + conflictText(data.stock_conflict) : data.status === "ready" ? `已提交 ${data.sku} · 限量 ${data.quantity} 件` :
                data.reason === "turn_budget_exhausted" ? "调度回合已用完，评估未完成，未提交方案。" : "当前条件下方案无法发布。";
            const count = data.unadopted?.length || 0;
            const note = count ? "。有 " + count + " 条消息内容需要澄清，可在方案中查看原话和原因。" : "";
            list.append(message(note ? result.replace(/。$/, "") + note : result, "system", record.id, "最终结论"));
        }
    }
    for (const q of questions.get(view.id) || []) renderQuestion(view, q);
    const selected = view.output?.sku;
    const cap = stockBound(view, selected);
    if (view.output?.status === "ready" && view.joint_count) {
        const count = view.joint_count;
        list.append(message("组合讨论记录 " + count.ref + " 中，" + count.region + "仓商品 " +
            selected + " 可售 " + count.count + " 件，满足单品限量 " + view.output.quantity + " 件。",
            "system", null, "库存核查通过"));
    }
    if (view.output?.status === "ready" && cap && !cap.pending && !view.joint_count) {
        list.append(message("商品 " + selected + " 账面可售 " + view.output.available + " 件，本次以 " +
            cap.count + " 件为上限，满足活动限量 " + view.output.quantity + " 件。",
            "system", cap.event, "库存核查通过"));
    }
    if (view.editable && view.output?.stock_conflict) {
        const c = view.output.stock_conflict;
        const form = view.remaining === 0 ? null : recountForm(c.region, c.sku, c.snapshot, text => {
            if (state.view === view && view.editable) return sendAction({action: "message", text}, true);
        });
        let text = form ? conflictText(c) : "本次调度回合已用完，库存仍未通过核查。请结束并保存，再新建会话重新核查。";
        if (form && view.joint_recount) {
            text += "组合讨论中，" + c.region + "仓商品 " + c.sku + " 的复点结果为 " +
                view.joint_recount.count + " 件。请核实后在下方确认单品可售量。";
        }
        list.append(message(text, "system", c.reports.at(-1).event, form ? "需要重新盘点" : "回合已用完", form));
    }
    const viewport = byId("chat-scroll");
    followEnd = scroll === "end";
    viewport.scrollTop = scroll === "end" ? viewport.scrollHeight : 0;
    updateChatFade();
    if (scroll === "end") {
        // Scrollbars can change text wrapping after the first layout pass.
        requestAnimationFrame(() => {
            if (!followEnd || document.body.classList.contains("joint-on")) return;
            viewport.scrollTop = viewport.scrollHeight;
            updateChatFade();
        });
    }
}

function decisionNotes(card, output, view) {
    if (!output.unadopted?.length) return;
    const notes = node("details", "section-note");
    notes.open = output.unadopted.length <= 3;
    notes.append(node("summary", "", "讨论中未采纳的信息（" + output.unadopted.length + " 条）"));
    for (const item of output.unadopted) {
        const line = node("p", "section-note", "“" + item.text + "”");
        line.style.overflowWrap = "anywhere";
        line.append(document.createElement("br"), document.createTextNode(item.reason + "。"));
        if (view) {
            const links = node("span", "");
            Object.assign(links.style, { display: "flex", flexWrap: "wrap", columnGap: "16px" });
            links.append(button("查看原话", "message-link", () => openProof(view, item.event)),
                         button("核查记录", "message-link", () => openProof(view, item.resolution)));
            line.append(links);
        }
        notes.append(line);
    }
    card.append(notes);
}

function recountForm(region, sku, snapshot, submit) {
    const form = node("form", "recount-form");
    const row = node("div", "proof-buttons");
    Object.assign(row.style, {display: "flex", alignItems: "center", gap: "8px", flexWrap: "wrap"});
    const title = region + "仓商品 " + sku;
    const input = node("input", "");
    input.inputMode = "numeric";
    input.autocomplete = "off";
    input.placeholder = "可售件数";
    input.setAttribute("aria-label", title + "复点可售件数");
    Object.assign(input.style, {width: "8em", padding: "6px", border: "1px solid #8796b0", borderRadius: "6px"});
    const confirm = node("button", "outline-button", "确认复点");
    confirm.type = "submit";
    const hint = node("div", "section-note");
    hint.setAttribute("aria-live", "polite");
    const read = () => input.value.trim().replace(/[０-９]/g, d => String.fromCharCode(d.charCodeAt(0) - 65248));
    function update() {
        const raw = read();
        const valid = /^[0-9]+$/.test(raw) && Number(raw) <= snapshot;
        confirm.disabled = !valid || state.busy;
        hint.textContent = !raw ? "只填已核实的可售件数，不含预计到货。" :
            !/^[0-9]+$/.test(raw) ? "请输入 0 或正整数。" :
            !valid ? "超过账面可售量 " + snapshot + " 件，请核对仓库和库存记录。" :
            "将按 " + Number(raw) + " 件重新核查，不修改库存记录。";
    }
    form.refreshStatus = update;
    input.addEventListener("input", update);
    form.addEventListener("submit", async event => {
        event.preventDefault();
        update();
        if (confirm.disabled || !form.isConnected) return;
        input.disabled = confirm.disabled = true;
        try {
            await submit(title + " 复点后可售 " + Number(read()) + " 件。");
        } finally {
            input.disabled = false;
            update();
        }
    });
    row.append(node("span", "section-note", title), input, confirm);
    form.append(row, hint);
    update();
    return form;
}

function conflictText(c) {
    if (c.joint_ref) return "组合讨论记录 " + c.joint_ref + " 显示，" + c.region + "仓商品 " + c.sku +
        (c.pending ? " 库存待核实。" : " 可售 " + c.reports[0].count + " 件，低于单品限量 " + c.requested + " 件。") +
        "请核对仓库复点结果。";
    if (c.pending) return `商品 ${c.sku} 在${c.region}仓的库存待核实，暂不能确认可售数量。请提供本仓复点结果。`;
    const lowest = Math.min(...c.reports.map(item => item.count));
    const report = c.reports.length > 1 ? "多条反馈中，最低库存为 " : "本次反馈的库存为 ";
    return "商品 " + c.sku + " 在" + c.region + "仓的可售库存记录为 " + c.snapshot +
        " 件。" + report + lowest + " 件，比活动限量 " + c.requested +
        " 件少 " + (c.requested - lowest) + " 件。原库存记录未变。";
}

function planCard(output, view, historical = false) {
    const card = node("section", "summary-card plan-card");
    const header = node("div", "summary-header");
    const unfinished = output.reason === "turn_budget_exhausted";
    const heading = output.stock_conflict ? "库存不一致，暂停发布" : unfinished ? "评估未完成" : output.sku ? productName(output.sku) : "当前条件无法发布";
    const description = node("div", "product-info");
    const name = node("h3", "", heading);
    if (output.sku && !output.stock_conflict) {
        name.append(node("span", "sku-label", "商品 " + output.sku));
        if (/^[A-E]$/.test(output.sku)) {
            const photo = node("span", "product-photo");
            photo.dataset.sku = output.sku;
            photo.setAttribute("aria-hidden", "true");
            header.append(photo);
        }
    }
    description.append(name);
    if (!output.stock_conflict && output.pay_price != null) {
        const price = node("p", "after-coupon", "券后价 ");
        price.append(node("strong", "", money(output.pay_price)));
        description.append(price);
    }
    header.append(description);
    header.append(node("span", output.status === "ready" ? "status" : "status warn",
        historical ? (output.status === "ready" ? "当时符合条件" : "当时未通过") :
        view?.kind === "spot" ? (output.status === "ready" ? "符合条件 · 独立抽测" : "暂不可发布 · 独立抽测") :
        view?.final_id && output.status !== "ready" ? "已保存，未发布" :
        output.status === "ready" ? (view?.final_id ? "已提交" : view?.editable === false ? "未提交 · 只读" : "可发布") : "待处理"));
    card.append(header);
    decisionNotes(card, output, view);
    if (output.stock_conflict) {
        const c = output.stock_conflict;
        card.append(node("p", "section-note", conflictText(c)));
        if (view) {
            if (c.joint_ref) card.append(countLink(view, {event:c.reports[0].event, joint_ref:c.joint_ref}));
            else for (const report of c.reports) card.append(button(c.pending ? "查看待核实消息 · " + report.event : "盘点消息 · " + report.count + " 件 · " + report.event,
                "evidence-link", () => openProof(view, report.event)));
            card.append(button("查看可售库存的计算依据", "evidence-link", () => openProof(view, output.judgments.stock)));
            if (view.editable) card.append(node("p", "section-note", view.remaining === 0 ?
                "本次调度回合已用完，请保存后新建会话。" :
                "请在讨论区填写实际可售件数并确认复点。复点数达到活动限量且不超过账面可售量时，可解除本次暂停。"));
        }
        return card;
    }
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
        if (view && !historical && view.kind === "chat") {
            const price = view.records.find(r => r.id === view.artifact_ids?.pricing)?.data.output;
            const row = price?.rows?.[output.sku];
            if (row && row.max_coupon != null && price.coupon === output.coupon &&
                price.min_margin === output.constraints?.min_margin && row.margin === output.margin) {
                const delta = row.max_coupon - output.coupon;
                card.append(node("p", "section-note", "按当前利润底线，商品 " + output.sku +
                    " 每件最多可发 " + money(row.max_coupon) + " 的券。" +
                    (delta > 0 ? "当前还可增加 " + money(delta) + "。" : "当前券额已达上限。")));
            }
            if (!view.stock_limits?.[output.sku] && !view.final_id && view.editable) {
                const checks = new Set(view.active_checks || []);
                const rejected = view.records.findLast(r => checks.has(r.id) &&
                    r.kind === "resolution" && r.data.metric === "stock" && r.data.sku === output.sku &&
                    r.data.status === "rejected" && r.data.claimed < output.quantity &&
                    r.data.verified === output.available);
                if (rejected) {
                    card.append(node("p", "section-note", "消息提到的 " + rejected.data.claimed +
                        " 件少于限量，尚未作为盘点结果采纳。当前按账面可售 " + output.available +
                        " 件核算。若已盘点，请在讨论区确认可售件数。"));
                }
            }
        }
    } else if (output.alternative && !historical) {
        card.append(node("p", "section-note", `备选 ${output.alternative.sku}，${output.alternative.quantity} 件，需批准`));
    }
    const target = output.sku || output.alternative?.sku;
    const bound = target && stockBound(view, target);
    if (bound && !bound.pending) {
        card.append(node("p", "section-note", "商品 " + target + " 的账面库存未变。按盘点反馈，本次最多可安排 " + bound.count + " 件。"),
            countLink(view, bound));
    }
    const pending = new Set(output.pending_skus || []);
    for (const [sku, cap] of Object.entries(view?.review?.limits || {})) if (cap.pending) pending.add(sku);
    if (pending.size) {
        const note = node("p", "section-note", `库存尚待核实 · ${pending.size > 8 ? pending.size + " 款，见库存明细" : [...pending].join("、")}`);
        note.style.marginTop = "7px";
        card.append(note);
    }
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
        joint_stock: "组合盘点依据", joint_limits: "组合盘点依据", reuse: "历史复用", judgment: "业务判断", dispatch: "调度依据", constraint: "任务约束",
        message: roleName(data.speaker) + "发言", dispatch_result: "执行结果",
        resolution: "核查结果", event: "会话输入", final: "最终结论", model_call: "模型调用",
    };
    return labels[record.kind] || record.kind;
}

function stockCheckLabel(view, data) {
    if (data.metric !== "stock") return null;
    const conflict = view.output?.stock_conflict;
    if (conflict?.sku === data.sku && conflict.reports.some(r =>
        r.event === data.event && r.count === data.claimed)) return "待盘点";
    const cap = view.stock_limits?.[data.sku];
    if (cap && cap.event === data.event && cap.count === data.claimed) return "当前上限";
    return null;
}

function resolutionStatus(data) {
    if (data.reason === "no_supported_claim") return "未识别到可核查内容";
    if (data.clauses) return "当时未采纳，需澄清";
    if (data.status === "rejected") return data.metric === "stock" ? "与账面不符" : "已拒绝";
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
            if (r.kind === "resolution" && r.data.clauses) link(r, "当时未采纳的内容");
            if (r.kind === "resolution" && r.data.reason === "no_supported_claim") link(r, "未触发核查的消息");
        }
    }
    if (record.kind === "event") {
        for (const r of rows) {
            if (r.refs[0] !== record.id) continue;
            if (r.kind === "resolution") link(r, (r.data.sku || "") + " " + resolutionStatus(r.data));
            if (r.kind === "dispatch") link(r, r.data.action === "independent" ?
                roleName(r.data.role) + " · 独立运行" : "第 " + r.data.turn + " 回合");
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

function modelTextLabel(call) {
    const structured = call?.kind === "model_call" && (call.data.per_price || call.data.per_stock ||
        call.data.numbered_stock || call.data.per_resolution);
    return structured ? "模型说明（按证据整理）" : "模型原文";
}

function recordDetails(record, index, source) {
    const data = record.data;
    const detail = node("div", "proof-stack");
    if (record.kind === "joint_stock") {
        detail.append(node("p", "", data.region + "仓商品 " + data.sku +
            (data.count === null ? " 的库存待核实。" : " 可售 " + data.count + " 件。")),
            node("p", "section-note", "来源为本会话的组合讨论记录 " + data.ref + "，未扣减组合专用预留量。"));
    }
    if (record.kind === "joint_limits") {
        detail.append(node("p", "section-note", data.region + "仓 · 单品采用组合讨论中的盘点结果，不扣除组合专用预留量。"));
        for (const [sku, item] of Object.entries(data.limits)) {
            detail.append(node("p", "", "商品 " + sku + (item.count == null ? " 库存待核实" : " 可售上限 " + item.count + " 件")));
            if (source === state.view && source.hasCombination) detail.append(countLink(source, {joint_ref:item.ref}));
            else detail.append(node("p", "section-note", "组合讨论记录 " + item.ref));
        }
    }
    if (record.kind === "model_call" && data.citation_error) {
        const issue = data.citation_error;
        detail.append(node("p", "", "未采用的模型原文 · " + issue.summary),
            node("p", "section-note", "模型已引用 " + issue.supplied.join("、")),
            node("p", "", "缺少对应依据 " + issue.missing.join("、") + "，已采用规则说明。"));
    }
    if (record.kind === "dispatch" && data.action === "independent") {
        detail.append(node("p", "", "用户指定“" + roleName(data.role) + "”独立执行。"),
            node("p", "section-note", "这次抽测仅调用该角色，不计入群聊回合。"));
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
        const rank = data.check_priority;
        if (rank) {
            const reason = {affected:"优先核查影响当前选品的指标", coverage:"影响相同时先核查不同指标更多的一方", tie:"指标数相同，按默认次序先核库存"}[rank.reason];
            const note = (label, counts) => label + "涉及当前选品 " + counts[0] + " 项，共 " + counts[1] + " 项";
            detail.append(node("p", "", reason + "。上次方案 " + rank.reference + "（" +
                (rank.products.join("、") || "暂无选品") + "）。" + note("库存",rank.inventory) + "，" + note("定价",rank.pricing) + "。"));
        }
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
        const call = source.records[record.seq - 3];
        const origin = {llm: modelTextLabel(call), offline: "离线说明", fallback: "回退说明"};
        detail.append(node("p", "section-note", roleName(data.speaker) + " · " + (origin[data.origin] || data.origin)),
            node("p", "", data.text));
    }
    if (record.kind === "final") {
        detail.append(node("p", "", data.status === "ready" ?
            data.sku + " · 限量 " + data.quantity + " 件 · 单件利润 " + money(data.margin) :
            data.stock_conflict ? "已暂停发布。" + conflictText(data.stock_conflict) : data.finish_reason === "turn_budget_exhausted" ? "回合已用完，未形成完整方案。" : "当前条件下没有已确认可发布的商品。"));
        if (data.alternative?.requires_approval) {
            detail.append(node("p", "section-note", "备选为商品 " + data.alternative.sku + "，限量 " +
                data.alternative.quantity + " 件。需要用户批准，未自动采用。"));
        }
        decisionNotes(detail, data, null);
        if (data.pending_skus?.length) detail.append(node("p", "section-note", "库存未核实 · " + data.pending_skus.join("、")));
        for (const item of data.unverified_claims || []) {
            detail.append(node("p", "section-note", item.sku + " · " + metricNames[item.metric] + "未复核"));
        }
    }
    if (record.kind === "resolution") {
        const status = stockCheckLabel(source, data);
        detail.append(node("p", "", status ? resolutionStatus(data) + " · " + status : resolutionStatus(data)));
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
        const cap = row?.sku && row.region === source.constraints?.region && stockBound(source, row.sku);
        if (row?.sku) detail.append(node("p", "section-note",
            `${row.region} · ${row.sku} · ` + (value == null ? "缺少库存记录，仍待核实" :
                `${row.on_hand} 现货 − ${row.reserved} 已锁定 − ${row.safety} 安全库存，${cap ? "账面" : ""}可售 ${value} 件`)));
        if (cap) detail.append(node("p", "", cap.pending ? "当前库存待核实。" : "本次盘点上限 " + cap.count + " 件。"), countLink(source, cap));
    }
    if (record.kind === "judgment" && data.judgment?.startsWith("supplied_")) {
        const raw = index.get(record.refs[0])?.data;
        if (raw?.snapshot) detail.append(node("p", "section-note",
            `导入行 ${data.value.fact_id} · 已与 ${raw.snapshot} 核对`));
    }
    if (record.kind === "event") {
        detail.append(node("p", "section-note", eventText(record, source)));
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
        const row = data.value;
        if (row?.on_hand != null) {
            const cap = row.region === source.constraints?.region && stockBound(source, row.sku);
            detail.append(node("p", "section-note",
                `${row.on_hand} 现货 − ${row.reserved} 已锁定 − ${row.safety} 安全库存 = ${Math.max(0, row.on_hand - row.reserved - row.safety)} 件${cap ? "账面可售" : "可售"}`));
            if (cap) detail.append(node("p", "", cap.pending ? "当前库存待核实。" : "本次盘点上限 " + cap.count + " 件。"), countLink(source, cap));
        }
    }
    if (record.kind === "resolution" && data.claimed != null) {
        const quantities = data.metric === "margin" ? [money(data.claimed), money(data.verified)] :
            [data.claimed + " 件", data.verified == null ? "待核实" : data.verified + " 件"];
        detail.append(node("p", "section-note", `${metricNames[data.metric]} · ${quantities[0]} ｜核实 ${quantities[1]}`));
    }
    const raw = node("details");
    raw.append(node("summary", "", "查看原始记录"));
    raw.addEventListener("toggle", () => {
        if (raw.open && !raw.querySelector("pre")) raw.append(node("pre", "raw", JSON.stringify(record, null, 2)));
    });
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
    card.append(header, node("code", "", record.id), recordDetails(record, index, source));
    discussionLinks(card, source, record, index);
    if (record.refs.length) {
        card.append(node("h3", "", "直接引用"));
        const refs = node("div", "proof-buttons");
        searchable(refs, record.refs, "查证据编号", ref => ref, (box, ref) =>
            box.append(button(proofLabel(index.get(ref)) + " · " + ref, "chip-button", () => openProof(source, ref))));
        card.append(refs);
    }
    if (record.kind === "resolution") {
        const repeats = source.records.filter(r => r.kind === "event" && r.data.prior_checks?.includes(id));
        if (repeats.length) {
            card.append(node("h3", "", "沿用本次核查的消息"));
            for (const r of repeats) {
                card.append(button(`${r.id} · ${r.data.text || "结构化输入"}`,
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
        searchable(links, origins, "查商品编号或原始记录", item => item.id, (box, item) =>
            box.append(button(item.id, "chip-button", () => openProof(source, item.id))));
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
        const active = view.kind === "chat" && view.editable;
        const fits = v => Number.isInteger(v.turns) && v.turns <= view.remaining;
        if (active) choices.sort((a, b) => Number(fits(b)) - Number(fits(a)) || b.quantity - a.quantity);
        const available = active ? choices.filter(fits) : [];
        const mostItems = available[0];
        const largestCoupon = available.reduce((best, v) => !best || v.coupon > best.coupon ? v : best, null);
        for (const v of choices) {
            const changes = [];
            if (v.cut_quantity) changes.push("限量减 " + v.cut_quantity + " 件");
            if (v.cut_coupon) changes.push("券额减 " + money(v.cut_coupon));
            const label = v.sku + " · " + v.quantity + " 件 · " + money(v.coupon) + " 券";
            const priority = available.length < 2 ? "" : v === mostItems ? "保留件数最多 · " :
                v === largestCoupon ? "保留券额最大 · " : "";
            section.append(node("p", "", priority + label), node("p", "section-note",
                changes.join("、") + "，单件利润 " + money(v.margin)));
            if (active) {
                if (!Number.isInteger(v.turns)) continue;
                if (v.turns > view.remaining) {
                    section.append(node("p", "section-note", `需 ${v.turns} 回合，剩余 ${view.remaining} 回合不足。`));
                    continue;
                }
                if (v.pricing_source) {
                    section.append(button((v.rescreen ? "按当前底线重筛 · 金额来源 " : "沿用定价 ") + v.pricing_source, "evidence-link",
                        () => openProof(view, v.pricing_source)));
                }
                const fill = button(`填入调整表单 · 需 ${v.turns} 回合`, "evidence-link", () => {
                    if (state.busy || state.view !== view) return;
                    fillConditions({...view.constraints, quantity: v.quantity, coupon: v.coupon});
                    byId("conditions-dialog").showModal();
                });
                fill.setAttribute("aria-label", priority + label + "，填入调整表单");
                section.append(fill);
            }
        }
    }
    const details = node("details");
    details.append(node("summary", "", "逐项查看筛选原因和依据"));
    searchable(details, review.details, "查编号或筛选原因", row => row.sku + row.reason, (box, row) => {
        const links = node("div", "proof-buttons");
        for (const [key, title] of [["stock", "库存"], ["pricing", "定价"]]) {
            links.append(button(row.sku + " " + title, "chip-button", () => openProof(view, row[key])));
        }
        const cap = stockBound(view, row.sku);
        if (cap) links.append(countLink(view, cap));
        box.append(node("p", "section-note", row.sku + " · " + row.reason), links);
    });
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
    const decision = (id, sku) => view.held_candidates?.[id] ||
        (id === view.artifact_id && view.output?.stock_conflict) ? sku + " 暂停发布" : outcome(sku);
    const section = node("section", "detail-card");
    section.append(node("h3", "", "最近一次条件调整 · " + decision(x.previous, first) + " → " + decision(x.current, last)));
    section.append(node("p", "section-note", x.changed.map(k =>
        labels[k] + " " + value(k, x.before) + " → " + value(k, x.after)).join("，")));
    const changedSince = view.artifact_id && view.artifact_id !== x.current;
    if (changedSince && view.held_candidates?.[x.current] && view.output?.status === "ready") {
        const sku = view.output.sku;
        const count = view.stock_limits?.[sku]?.count ?? view.output.available;
        section.append(node("p", "section-note",
            `随后复点确认商品 ${sku} 可售 ${count} 件，满足限量 ${view.output.quantity} 件，已解除暂停。`));
    } else if (changedSince && view.output?.stock_conflict) {
        section.append(node("p", "section-note", "当前仍需核实库存。" + conflictText(view.output.stock_conflict)));
    }
    if (!first && !last) {
        const offer = id => {
            const check = x.stock_checks?.[id];
            const alt = id === view.artifact_id ? view.output?.alternative :
                check ? check.alternative : view.records.find(r => r.id === id)?.data.output?.alternative;
            return alt ? alt.sku + " 限量 " + alt.quantity + " 件" : "无可行限量";
        };
        // Older draft records do not include the combination counts in effect at that time.
        const linked = Object.values(stockLimits(view) || {}).some(cap => cap.joint_ref);
        section.append(node("p", "section-note", linked ?
            "按当前券额和组合盘点结果，" + (view.output?.alternative ? "备选为 " + offer(view.artifact_id) : "没有可行的备选限量") + "。" :
            "保持各自券额时的备选 · " + offer(x.previous) + " → " + offer(x.current)));
    } else if (x.changed.length > 1) {
        const causes = x.minimal.map(combination).join(" 或 ");
        section.append(node("p", "section-note", causes ?
            "按账面库存筛选，得到新候选商品的最小调整组合为 " + causes + "。" :
            "调整前后的账面候选商品相同。"));
    }
    const evidence = (label, id) => button(label, "evidence-link", () => openProof(view, id));
    for (const item of x.details) {
        const issues = [];
        const bound = (!changedSince && stockBound(view, item.sku)) || x.stock_checks?.[x.current]?.limits[item.sku];
        if (bound?.pending) issues.push(["库存待核实", bound.event]);
        else if (bound && bound.count < x.after.quantity) issues.push(["盘点上限 " + bound.count + " 件，低于限量", bound.event]);
        else if (item.available == null) issues.push(["库存待核实", item.stock]);
        else if (item.available < x.after.quantity) issues.push(["可售 " + item.available + " 件，低于限量", item.stock]);
        if (item.pay_price <= 0) issues.push(["券后价不大于零", item.price]);
        if (item.margin < x.after.min_margin) issues.push(["单件利润 " + money(item.margin) + "，最低要求为 " + money(x.after.min_margin), item.price]);
        if (!issues.length && item.sku !== last) issues.push(["满足条件，" + last + " 优先", "rules"]);
        for (const [reason, id] of issues) {
            const line = node("div", "proof-buttons");
            const text = item.sku + " · " + reason;
            line.append(!id && bound?.joint_ref ? button(text, "evidence-link", () => openCount(view, bound)) : evidence(text, id));
            section.append(line);
        }
    }
    const details = node("details");
    details.append(node("summary", "", "查看条件对照与依据"));
    const refs = node("div", "proof-buttons");
    refs.append(evidence("调整前方案", x.previous), evidence("调整后方案", x.current));
    details.append(refs);
    if (x.cases.length > 2) {
        details.append(node("p", "section-note", "只改变列出的条件，其余沿用调整前的值。试算按账面库存筛选，发布前还要核对盘点上限。"));
        for (const row of x.cases.slice(1, -1)) {
            details.append(node("p", "section-note", combination(row.fields) + " → " + outcome(row.sku)));
        }
    }
    for (const item of x.comparisons) {
        const amount = n => n == null ? "待核实" : item.metric === "margin" ? money(n) : n + "件";
        const metric = item.metric === "margin" ? "利润" : "账面可售量";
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
    if (view.final_id && !ready) headline = "已保存，未发布";
    else if (output?.stock_conflict) headline = "库存待核实，暂停发布";
    else if (output?.reason === "turn_budget_exhausted") headline = "回合已用完，未完成评估";
    else if (!draft.planner || !output) headline = "等待形成方案";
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
        const counts = new Map();
        for (const record of checks) {
            const label = stockCheckLabel(view, record.data) || resolutionStatus(record.data);
            counts.set(label, (counts.get(label) || 0) + 1);
        }
        const verdicts = Array.from(counts, ([label, n]) => label + " " + n);
        points.push(`核查记录 ${checks.length} 条` + (verdicts.length ? "：" + verdicts.join("、") : ""));
    }
    if (!points.length && view.final_id) points.push(ready ? "已核对业务条件，提交记录可回查。" : "结论已保存，未发布方案。");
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
        if (alt?.requires_approval && view.editable && view.review?.options.some(v =>
            v.coupon === c.coupon && v.quantity === alt.quantity && v.sku === alt.sku && v.turns <= view.remaining)) {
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
            const limit = stockBound(view, review.sku);
            const reason = limit?.pending ? "库存待核实" : limit && limit.count < review.quantity ?
                "盘点上限 " + limit.count + " 件，库存不足" : labels[review.status];
            container.append(button(`${review.sku} 建议 ${review.quantity} 件 · ${reason}`,
                "evidence-link", () => openProof(view, review.resolution)));
        }
    }
    const links = node("div", "proof-list");
    const symbols = {stock: "inventory", margin: "pricing", selection: "planner", correction: "shield"};
    const summaries = {
        stock: output.available == null ? "" : "账面可售 " + output.available + " 件",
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
            cards.append(node("p", "section-note", `${reused ? "沿用初稿的库存核查结果" : "本次库存核查结果"} · ${view.artifact_ids.inventory}`));
        }
        if (["reuse", "dynamic-history", "rotation-history"].includes(view.strategy)) {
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
        const joint = Object.entries(stockLimits(view) || {}).filter(([, cap]) => cap.joint_ref);
        for (const [sku, cap] of joint) {
            const line = node("div", "card-row compare-row");
            line.append(node("span", "", sku + (cap.pending ? " 库存待核实" : " 盘点上限 " + cap.count + " 件")), countLink(view, cap));
            cards.append(line);
        }
        if (!joint.length && !resolutions.length && !view.pending?.length) cards.append(node("p", "section-note", "暂无需要核实的消息。"));
        for (const entry of resolutions) {
            const data = entry.data;
            const known = view.active_checks != null || output.judgments?.selection;
            const historical = data.metric && known && !active.has(entry.id);
            const status = stockCheckLabel(view, data) ||
                (historical ? "旧条件" : data.metric && !known ? "历史记录" : resolutionStatus(data));
            const line = node("div", "card-row compare-row");
            line.append(button(data.metric ? `${data.sku} ${metricNames[data.metric]} ${data.metric === "margin" ? money(data.claimed) : data.claimed + " 件"}` : data.reason === "no_supported_claim" ? "群聊消息" : "群聊消息",
                "evidence-link", () => openProof(view, entry.id)),
            node("span", "status " + (historical || data.reason === "no_supported_claim" ? "neutral" : data.status === "verified" ? "" : "warn"), status));
            cards.append(line);
        }
    }
    container.append(cards);
}

function renderCompare(container) {
    container.append(node("h2", "section-title", "动态调度与固定轮询"));
    if (state.view?.scenario) container.append(node("p", "section-note", "以下为基础 5 款商品的归档对照，独立于当前场景。"));
    if (!state.report) {
        if (state.reportError) {
            container.append(node("p", "section-note", state.reportError),
                button("重新加载当前对照", "evidence-link", () => loadComparison(state.retest)));
            if (state.meta.has_retest) {
                container.append(button(state.retest ? "查看早期记录" : "查看主实验",
                    "evidence-link", () => loadComparison(!state.retest)));
            }
            return;
        }
        container.append(node("p", "section-note", "正在加载归档结果。"));
        return;
    }
    const source = state.retest ? "主实验 · 报告第 4 节" : "早期实验记录";
    const cases = new Set(state.report.map(row => row.case));
    const models = new Set(state.report.map(row => row.model_name || row.model_mode));
    container.append(node("p", "section-note", `${source} · ${[...models].join("、")} · ${cases.size} 个案例`));
    container.append(node("p", "section-note", "按相同标准复核各次发言。模型须完整说明业务结果、引用对应证据并记录用量。漏答和规则回退分开统计。"));
    if (state.meta.has_retest) {
        container.append(button(state.retest ? "查看早期记录" : "查看主实验", "compare-toggle",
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
            "当前是报告第 4 节的主实验。与早期记录相比的 Token 降幅属于跨版本差异，不能算作动态调度相对轮询的收益。" :
            "当前显示早期实验记录。按现行标准复核，部分模型说明不完整。"));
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
                card.append(node("p", "section-note", "早期实验按调用成功和用量记录判定通过。按当前标准，模型说明未通过复核。"));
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

async function sendAction(payload, keepDraft = false) {
    await task(async () => {
        const last = state.view.records.at(-1).id;
        const sessionPath = "/api/sessions/" + state.view.id;
        const offset = state.view.records.length;
        let recovered = false;
        async function write(extra = {}) {
            try {
                return await request(sessionPath + "/events", {...payload, last, ...extra});
            } catch (error) {
                if (error.code !== "reply_missing") throw error;
                // A lost response is not proof that the server rejected the write.
                const latest = await request(sessionPath).catch(() => null);
                if (!latest || latest.records.at(-1).id === last) throw error;
                recovered = true;
                const event = latest.records[offset]?.data;
                if (payload.action === "message" &&
                    (event?.type !== "message" || event.text !== payload.text)) keepDraft = true;
                return latest;
            }
        }
        if (payload.action === "finish" && (!state.view.scenario || state.view.scenario === "standard")) {
            // Another window can start a combination after the single-item page loads.
            const joint = await request("/api/joint", {session: state.view.id});
            payload = {...payload, seen_joint_stock: state.view.joint_count || {}};
            if (joint) {
                const latest = await request(sessionPath);
                if (JSON.stringify(latest.joint_count) !== JSON.stringify(state.view.joint_count)) {
                    setView(latest);
                    showError("组合库存已更新，请核对单品方案后再操作。");
                    return;
                }
            }
            if (joint && !joint.closed) {
                const dialog = byId("archive-dialog");
                byId("archive-continue").textContent = state.view.output?.status === "ready"
                    ? "提交单品并归档" : "结束单品并归档";
                dialog.returnValue = "cancel";
                const closed = new Promise(resolve => dialog.addEventListener("close", resolve, {once: true}));
                dialog.showModal();
                await closed;
                if (dialog.returnValue !== "archive") return;
                payload = {...payload, archive_joint_revision: joint.revision};
            }
        }
        let view;
        try {
            view = await write();
        } catch (error) {
            if (error.code !== "incomplete_plan") throw error;
            const dialog = byId("budget-dialog");
            byId("budget-warning").textContent = error.message;
            dialog.returnValue = "cancel";
            const closed = new Promise(resolve => dialog.addEventListener("close", resolve, {once: true}));
            dialog.showModal();
            await closed;
            if (dialog.returnValue !== "send") return;
            view = await write({accept_incomplete: true});
        }
        if (!keepDraft && payload.action === "message") byId("message").value = "";
        setView(view);
        if (recovered) showError("回复中断，已重新载入最新记录。请核对结果，系统未重复提交。");
        await refreshHistory();
    });
}

async function newChat() {
    const view = await request("/api/sessions", { strategy: state.strategy, max_turns: state.budget, scenario: byId("scenario").value });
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
            savePreference("sessionStorage", "promo-spot-parents", JSON.stringify([...spotParents]));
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
for (const btn of document.querySelectorAll("[data-question]")) {
    btn.addEventListener("click", () => askQuestion(btn.dataset.question));
}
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
    else if (text) askQuestion(text, true);
});
byId("tab-evidence").addEventListener("click", () => {
    state.tab = "evidence";
    state.proof = null;
    renderInsights();
    updateControls();
});
byId("tab-compare").addEventListener("click", async () => {
    if (!state.meta || !state.view || state.busy) return;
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
    byId("turn-budget").value = state.budget;
    byId("settings-dialog").showModal();
    byId("strategy").focus();
});
byId("settings-form").addEventListener("submit", (event) => {
    event.preventDefault();
    state.strategy = byId("strategy").value;
    state.budget = byId("turn-budget").valueAsNumber;
    savePreference("localStorage", "promo-lab-strategy", state.strategy);
    savePreference("localStorage", "promo-lab-budget", String(state.budget));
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
    for (const key of Object.keys(meta.scenarios)) byId("scenario").add(new Option(sceneName(key), key));
    if (meta.unavailable_archives?.length) {
        const warning = node("details", "section-note");
        warning.append(node("summary", "", meta.unavailable_archives.length + " 份记录无法读取，请核对文件"),
            node("p", "", meta.unavailable_archives.join("、")));
        byId("history").before(warning);
    }
    for (const region of meta.regions) byId("area").add(new Option(region, region));
    state.history = history;
    const offline = meta.model.mode === "offline";
    byId("settings-model").textContent = offline ? "服务当前使用离线规则说明。" : `服务当前使用 ${meta.model.name}。`;
    for (const id of roleOrder) {
        const name = meta.roles[id];
        byId("spot-role").add(new Option(name, id));
        const shortcut = button(name, "agent-shortcut", () => openSpot(id));
        shortcut.prepend(roleAvatar(id));
        shortcut.append(icon("right"));
        byId("agent-shortcuts").append(shortcut);
    }
    let currentId;
    try {
        currentId = window.history.state?.promoSession;
    } catch {
        // Use the available preferences below.
    }
    const tabId = readPreference("sessionStorage", "promo-current");
    const localId = readPreference("localStorage", "promo-current");
    const previous = state.history.find((entry) => entry.id === currentId)
        || state.history.find((entry) => entry.id === tabId)
        || state.history.find((entry) => entry.id === localId) || state.history[0];
    if (previous) setView(await request("/api/sessions/" + previous.id));
    else await newChat();
});
