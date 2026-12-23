"use strict";
(() => {
const $=id=>document.getElementById(id), names={inventory:"库存与履约",pricing:"定价与利润",planner:"活动策划"};
const targets={profit:"利润最高",saving:"券费最低",balance:"分散供货"};
const sections=document.querySelector(".composer-area"),log=$("messages"),start=$("joint-start");
const root=document.createElement("section");
root.id="joint-controls";
root.hidden=true;
root.innerHTML=`<div class="chat-actions">
<button id="j-return" type="button" class="chip-button">返回单品</button>
<button id="j-edit" type="button" class="chip-button">调整组合条件</button>
<button id="j-download" type="button" class="chip-button">导出记录</button>
<button id="j-end" type="button" class="chip-button">结束讨论</button>
<button id="j-ok" type="button" class="chip-button submit-plan">确认组合</button></div>
<form id="j-talk" class="composer"><textarea aria-label="组合群聊消息" id="j-input" rows="2" placeholder="输入要核对的信息，例如“华东仓反馈，商品 B 只剩 40 件。”" maxlength="300" required></textarea>
<button type="submit" class="primary-button">发送并核对</button></form>
<div id="j-hint" role="status"></div>`;
sections.after(root);
const modal=document.createElement("dialog");
modal.id="j-modal";
modal.innerHTML=`<form id="j-form"><header><h2>组合促销条件</h2><button type="button" id="j-close" class="chip-button">取消</button></header>
<p>首次试算沿用单品方案的地区、券额和单件利润底线。这里的调整只影响组合方案。</p>
<div class="j-grid">
<label>地区<select name="region"><option>华东</option><option>华南</option></select></label>
<label>目标件数<input type="number" name="quantity" min="1" max="100000" required></label>
<label>通用券（元）<input type="number" name="coupon" min="0" max="10000" step="0.01" required></label>
<label>商品 B 追加券（元）<input type="number" name="extra" min="0" max="10000" step="0.01" required></label>
<label>券费预算（元）<input type="number" name="budget" min="0" max="1000000000" step="0.01" required></label>
<label>最低单件利润（元）<input type="number" name="floor" min="0" max="10000" step="0.01" required></label>
<label>最多上架款数<input type="number" name="slots" min="1" max="5" required></label>
<label>预留商品<select name="held_sku"><option>A</option><option>B</option><option>C</option><option>D</option><option>E</option></select></label>
<label>额外预留件数<input type="number" name="hold" min="0" max="100000" required></label>
<label>调度策略<select name="strategy"><option value="dynamic">动态调度</option><option value="round-robin">固定轮询</option></select></label>
<label>组合回合上限<input type="number" name="limit" min="3" max="120" required></label>
<label>经营偏好（可选）<input type="text" name="preference" maxlength="100" placeholder="留空时优先考虑总利润"></label></div>
<p id="j-info"></p><button class="primary-button" type="submit">开始复核</button></form>`;
document.body.append(modal);
const form=$("j-form"),field=k=>form.elements.namedItem(k);
let current=null, busy=false, rev=0;
const jointDrafts=new Map();
modal.addEventListener("cancel",event=>{if(busy)event.preventDefault();});
const money=n=>(n/100).toFixed(2)+" 元";
const units=o=>Object.entries(o.units).sort(([a],[b])=>a.localeCompare(b)).map(([k,v])=>k+" "+v+" 件").join("、");
const el=(tag,text,cls="")=>{const e=document.createElement(tag);e.textContent=text;e.className=cls;return e;};
const panel=document.createElement("div");
panel.id="joint-proof";panel.hidden=true;
document.querySelector(".insights").append(panel);
function close(){
    if(current && !current.closed && state.view?.editable){
        const id=current.parent.session;
        if($("j-input").value)jointDrafts.set(id,$("j-input").value);
        else jointDrafts.delete(id);
    }
    rev++; current=null;root.hidden=true;sections.hidden=false;panel.hidden=true;
    document.body.classList.remove("joint-on");
    if(modal.open)modal.close();
    $("j-input").value="";
}
window.closeJoint=close;
function disputed(s,plan){
    return Object.keys(s?.stock_disputes||{}).filter(k=>plan?.units[k]>0);
}
function sync(){
    start.disabled=state.busy||busy||!state.view||(!!state.view.output?.stock_conflict&&!state.view.hasCombination);
    for(const e of root.querySelectorAll("button,input,textarea"))e.disabled=busy;
    if(!busy)for(const form of log.querySelectorAll(".recount-form"))form.refreshStatus();
    $("j-download").disabled=busy||!current;
    $("j-ok").disabled=busy||!current?.selected||disputed(current,current?.selected).length>0||current?.route==="suggestion"||!state.view?.editable;
    for(const e of log.querySelectorAll(".j-choice"))e.disabled=busy||e.dataset.limited==="true"||(!state.view?.editable&&!!e.closest(".j-options"));
}
function edit(){
    const q=state.view.constraints;
    const d=current?.terms||{region:q.region,quantity:q.quantity,coupon:q.coupon,floor:q.min_margin,extra:1000,budget:900000,slots:3,held_sku:"A",hold:0,preference:""};
    for(const [k,v] of Object.entries(d))field(k).value=["floor","budget","coupon","extra"].includes(k)?(v/100).toFixed(2):v;
    field("strategy").value=current?.parent.strategy||(state.view.strategy.includes("rotat")||state.view.strategy==="round-robin"?"round-robin":"dynamic");
    field("limit").value=current?.parent.budget||48;
    field("limit").disabled=field("strategy").disabled=!!current;
    $("j-info").textContent=current?"只需修改有变化的条件。本次讨论的调度策略和回合上限已固定。":"每件使用一张通用券，商品 B 另用一张追加券。额外预留的件数不计入可供数量。";
    form.querySelector('[type=submit]').textContent=current?"按新条件复核":"开始复核";
    modal.showModal();
}
function proof(id){
    const wanted=new Set([id]), list=[];
    for(const r of [...current.records].reverse())if(wanted.has(r.id)){
        list.push(r);for(const ref of r.refs)wanted.add(ref);
    }
    panel.replaceChildren(el("h3","组合依据 · "+id),el("p","来源单品会话 "+current.parent.session+" · "+current.parent.anchor));
    const parent=el("details","");parent.append(el("summary","查看单品会话中三个角色的核查结果"));
    for(const ref of Object.values(current.parent.artifacts)){
        const item=state.view.records.find(r=>r.id===ref);
        parent.append(el("pre",JSON.stringify(item,null,2)));
    }
    panel.append(parent);
    for(const rec of list.filter(row=>row.kind==="source_stock")){
        for(const x of rec.data.updates){
            const item=state.view.records.find(row=>row.id===x.event);
            if(item)panel.append(el("p","单品会话 "+x.event+" · "+item.data.text));
        }
    }
    const skipped=list.filter(r=>r.kind==="message"&&r.data.value?.status==="not_applied");
    if(skipped.length){
        const group=el("details","");
        group.append(el("summary","未采纳的消息与处理依据（"+skipped.length+"）"));
        for(const rec of skipped){
            const memo=list.find(x=>x.kind==="extraction"&&rec.refs.includes(x.id));
            const src=list.find(x=>x.kind==="input"&&memo?.refs.includes(x.id));
            if(src)group.append(el("p",src.id+" · "+src.data.value));
            group.append(el("p",rec.id+" · "+rec.data.text));
        }
        panel.append(group);
    }
    for(const r of list){
        const d=el("details","");d.open=r.id===id;
        d.append(el("summary",r.id+" · "+(names[r.data?.role]||r.kind)),el("pre",JSON.stringify(r,null,2)));panel.append(d);
    }
    panel.scrollTop=0;
}
function choice(text,callback){
    const b=el("button",text,"chip-button j-choice");b.type="button";b.onclick=callback;return b;
}
function show(previous=0){
    const s=current, q=s.terms;
    sections.hidden=true;root.hidden=false;panel.hidden=false;
    document.body.classList.add("joint-on");
    $("view-title").textContent="组合促销讨论";
    $("view-status").textContent=s.closed?(s.records.at(-1).data.approved?"组合已确认":"已结束 · 未采纳"):(!state.view.editable?"未确认 · 只读":"第 "+s.revision+" 次操作");
    $("chat-scroll").scrollTop=0;
    log.replaceChildren();
    const origin=el("div","","j-origin");
    origin.append(el("strong","沿用单品会话的条件 · "+(s.parent.strategy==="dynamic"?"动态调度":"固定轮询")),
        el("p","原会话 "+s.parent.session+" · 引用记录 "+Object.values(s.parent.artifacts).join(" / ")));
    log.append(origin);
    let latest=origin,at=0;
    for(const turn of s.history){
        const part=s.records.slice(at,turn.upto);at=turn.upto;
        const m=turn.event;
        const header=el("div","","j-turn");
        const terms=part.find(r=>r.kind==="terms")?.data.current;
        header.append(el("strong",terms?terms.region+" · "+terms.quantity+" 件 · 最多 "+terms.slots+" 款 · 券费上限 "+money(terms.budget):
            m.kind==="message"?"用户　"+m.value:m.kind==="choose"?"已选择　"+targets[m.value]:m.kind==="finish"?"确认本次组合":"结束本次讨论，未采纳方案"));
        if(terms)header.append(el("p","通用券 "+money(terms.coupon)+"，商品 B 追加券 "+money(terms.extra)+"，最低单件利润 "+money(terms.floor)+"，商品 "+terms.held_sku+" 额外预留 "+terms.hold+" 件。"+(terms.preference?"偏好："+terms.preference:"")));
        const actions=part.filter(r=>r.kind==="dispatch");
        const counts=turn.calls.reduce((n,c)=>n+c.inputs+c.outputs,0);
        const usage=turn.calls.some(c=>c.failed)?"已知用量 "+counts+" Token，失败请求的用量未知":counts+" Token";
        header.append(el("small",actions.length+" 回合 · 等待 "+actions.filter(x=>!x.data.active).length+" 次 · "+turn.calls.length+" 次模型请求 · "+usage));
        if(turn.calls.length){
            const fold=el("details","");fold.append(el("summary","查看模型输入、原始回复和用量"),el("pre",JSON.stringify(turn.calls,null,2)));header.append(fold);
        }
        log.append(header);latest=header;
        for(const r of part){
            if(r.kind==="stock_import" && r.data.text){
                log.append(el("p",r.data.text,"j-origin"));
            }
            if(r.kind==="source_stock"){
                for(const x of r.data.updates){
                    const src=state.view.records.find(v=>v.id===x.event);
                    log.append(el("p","单品会话 "+x.event+" · "+(src?.data?.text||"盘点记录"),"j-origin"));
                }
            }
            if(r.kind==="extraction"&&r.data.check_priority){
                const p=r.data.check_priority;
                const detail="库存 "+p.inventory[0]+"/"+p.inventory[1]+"，定价 "+p.pricing[0]+"/"+p.pricing[1];
                if(p.reason==="shortfall"){
                    const gaps=Object.entries(p.excess).map(([sku,n])=>sku+" 缺 "+n+" 件").join("、");
                    log.append(el("p","原分配出现缺口（"+gaps+"）。先由库存核查，再由定价复核替代方案。","j-origin"));
                }else log.append(el("p","先核对"+(p.first==="pricing"?"利润":"库存")+"。各类核查项中，涉及上次选品的比例为"+detail+"。同一商品的相同指标只计一次。","j-origin"));
            }
            if(r.kind==="extraction"&&r.data.model&&turn.mode==="local-llm"){
                const missing=r.data.model.reply.some(x=>x===null);
                log.append(el("p",missing?"模型未返回可用的件数，按原文核对。":r.data.model.agrees?"模型提取的件数逐项符合原文。":"模型提取和原文不一致，改用原文明确写出的件数。","j-origin"));
            }
            if(r.kind==="review_limit"||r.kind==="review_deferred"){
                const card=el("div","","j-msg");
                card.append(el("strong",r.kind==="review_limit"?"库存冲突，未确认方案":"已更新库存上限，角色复核未完成"),el("p",r.data.text),
                    choice((r.kind==="review_limit"?"查看暂停依据 ":"查看重算依据 ")+r.id,()=>{proof(r.id);document.body.dataset.insights="true";}));
                log.append(card);
            }
            if(r.kind!=="message")continue;
            const card=el("div","","j-msg");
            card.append(el("strong",names[r.data.role]),el("p",r.data.text),choice("查看依据 "+r.id,()=>{proof(r.id);if(getComputedStyle(panel.parentElement).display==="none")document.body.dataset.insights="true";}));
            log.append(card);
        }
    }
    if(s.preview_sources?.length){
        const card=el("div","","j-turn");
        const update=s.records.at(-1);
        card.append(el("strong","根据单品会话更新组合"),el("p",update.data.text),
            choice("查看更新依据 "+update.id,()=>{proof(update.id);document.body.dataset.insights="true";}));
        log.append(card);latest=card;
    }
    const list=el("div","","j-options");
    for(const [sku,issue] of Object.entries(s.stock_disputes||{})){
        const note=el("div","","j-origin");
        const exhausted=s.turns>=s.parent.budget || s.revision>=63;
        const stateText=s.closed?"该商品未计入最终分配。":
            !state.view.editable?"单品会话为只读，组合讨论仅供查看。":
            exhausted?"本次讨论已达上限，无法继续复点。":
            s.parent.confirmed_only ? "本轮试算已排除该商品。请补充仓库、商品和复点后的可售件数。" :
            "请说明仓库、商品和重新盘点后的件数，或选择不含该商品的方案。";
        note.append(el("p",issue.region+"仓商品 "+sku+" 的库存仍待核实。"+stateText),
            choice("查看库存依据 "+issue.ref,()=>{proof(issue.ref);document.body.dataset.insights="true";}));
        const inventory=s.records.find(r=>r.id===s.active.inventory);
        const snapshot=inventory?.data.value?.[sku]?.available;
        if(!s.closed && !exhausted && state.view.editable && Number.isInteger(snapshot)){
            note.append(recountForm(issue.region,sku,snapshot,text=>{
                if(current===s && !busy && state.view.editable)return send({kind:"message",value:text},true);
            }));
        }
        log.append(note);
    }
    if(!s.closed){
        if(s.stock_limits && s.route!=="stock_review"){
            for(const [sku,c] of Object.entries(s.stock_limits)){
                if(s.stock_disputes?.[sku])continue;
                list.append(el("p","商品 "+sku+" · 盘点反馈 "+c.count+" 件，额外预留 "+c.held+" 件，最多分配 "+c.free+" 件。","j-origin"));
            }
        }
        if(s.route==="stock_review")list.append(el("strong","按盘点结果重新计算的方案"));
        if(state.view.editable&&s.route==="suggestion")list.append(el("p","模型已提出建议，请选择一种分配方案后再确认。"));
        const left=s.parent.budget-s.turns;
        // A completed selection ends on the planner for either strategy.
        const need=s.parent.strategy==="round-robin"?3:2;
        const full=s.revision>=63;
        if(state.view.editable && Object.keys(s.options).length && (full||left<need)){
            list.append(el("p",(full?"本次讨论已达到记录上限。":
                "重新选择需要 "+need+" 个回合，当前只剩 "+left+" 个。")+
                (s.selected && !disputed(s,s.selected).length && s.route!=="suggestion"?"仍可确认已核查的分配，或结束讨论。":
                 "当前方案不能确认。请结束讨论后新建会话。"),"j-origin"));
        }
        for(const goal of Object.keys(targets)){
            const o=s.options[goal];if(!o)continue;
            const item=el("div","","j-option"+(s.goal===goal?" selected":""));
            item.append(el("strong",targets[goal]),el("p",units(o)),el("p","券费 "+money(o.spend)),el("p","预计利润 "+money(o.profit)),el("p","单款最多 "+o.peak+" 件"),
                choice("选择"+targets[goal],()=>send({kind:"choose",value:goal})));
            const hold=disputed(s,o);
            if(hold.length)item.insertBefore(el("p","商品 "+hold.join("、")+" 库存待核实，暂不能确认。"),item.lastChild);
            item.querySelector("button").dataset.limited=String(full||left<need||hold.length>0);
            list.append(item);
        }
        for(const a of s.paths)list.append(choice("试算最多 "+a.slots+" 款 · "+(a.increase?"追加预算 "+money(a.increase):"预算不变"),()=>{edit();field("slots").value=a.slots;field("budget").value=((q.budget+a.increase)/100).toFixed(2);}));
    }else{
        const final=s.records.at(-1).data;
        list.append(el("strong",final.approved?"已确认 "+units(final.plan)+" · 券费 "+money(final.plan.spend)+" · 预计利润 "+money(final.plan.profit):"讨论已结束，未确认分配方案。"));
    }
    log.append(list);
    for(const k of ["j-ok","j-end","j-edit","j-talk"])$(k).hidden=s.closed||!state.view.editable;
    if(!s.closed&&!state.view.editable)list.append(el("p","组合尚未确认。此历史记录仅供查看，继续操作请新建会话。"));
    $("j-hint").textContent="组合讨论已用 "+s.turns+" / "+s.parent.budget+" 回合 · 单品会话单独保存";
    proof(s.conclusion);
    requestAnimationFrame(()=>{if(current===s)$("chat-scroll").scrollTop=Math.max(0,latest.offsetTop-log.offsetTop-12);});
}
async function send(event,keepDraft=false){
    if(busy||state.busy)return;
    const view=state.view;
    if(!view||view.kind!=="chat"||(view.scenario&&view.scenario!=="standard"))return showError("组合讨论适用于基础五款会话。");
    const token=rev;
    busy=true;
    state.busy=true;
    updateControls();
    sync();
    const locked=modal.open?[...form.elements].filter(e=>!e.disabled):[];
    for(const field of locked)field.disabled=true;
    const payload={session:view.id,anchor:view.records.at(-1).id,revision:current?.revision||0};
    if(event)Object.assign(payload,{event,budget:Number(field("limit").value),strategy:field("strategy").value});
    $("j-hint").textContent="正在复核条件和原始依据…";
    try{
        let result;
        try {
            result=await request("/api/joint",payload);
        } catch (error) {
            if (!event || error.code!=="reply_missing" || token!==rev || state.view!==view) throw error;
            result=await request("/api/joint",{session:view.id}).catch(()=>null);
            if (!result || result.revision<=payload.revision) throw error;
            if (token!==rev || state.view!==view) return;
            const saved=result.history[payload.revision]?.event;
            if (saved?.kind!==event.kind || saved.value!==event.value) keepDraft=true;
            showError("回复中断，已重新载入组合记录。请核对结果，系统未重复提交。");
        }
        if(token!==rev||state.view!==view)return;
        if(!result){
            if(!view.editable)return showError("此归档没有组合讨论，请新建单品会话。");
            edit();return;
        }
        if(!keepDraft&&event?.kind==="message")$("j-input").value="";
        if(!current){
            $("j-input").value=result.closed||!view.editable?"":jointDrafts.get(view.id)||"";
            jointDrafts.delete(view.id);
        }
        if(result.closed)$("j-input").value="";
        current=result;
        state.view.hasCombination=true;
        if(modal.open)modal.close();
        show();
    }catch(e){
        if(token===rev){
            if(modal.open)$("j-info").textContent=e.message;
            else showError(e.message);
            $("j-hint").textContent=e.message;
        }
    }finally{
        for(const field of locked)field.disabled=false;
        busy=false;
        state.busy=false;
        updateControls();
        sync();
    }
}
start.onclick=()=>send();
$("j-close").onclick=()=>modal.close();
$("j-return").onclick=()=>setView(state.view);
$("j-end").onclick=()=>{if(window.confirm("结束后将保留讨论记录，不确认任何分配方案。确定结束吗？"))send({kind:"stop"});};
$("j-edit").onclick=edit;
$("j-ok").onclick=()=>send({kind:"finish"});
$("j-download").onclick=()=>{
    const a=el("a","");a.href=URL.createObjectURL(new Blob([JSON.stringify(current,null,2)],{type:"application/json"}));
    a.download="组合会话-"+current.parent.session+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
};
form.onsubmit=e=>{
    e.preventDefault();
    const value={};
    for(const k of ["quantity","slots","hold"])value[k]=Number(field(k).value);
    for(const k of ["coupon","extra","budget","floor"])value[k]=Math.round(Number(field(k).value)*100);
    for(const k of ["preference","region","held_sku"])value[k]=field(k).value.trim();
    if(busy||state.busy)return;
    $("j-info").textContent="正在复核本次条件…";
    send({kind:"conditions",value});
};
$("j-talk").onsubmit=e=>{
    e.preventDefault();
    const value=$("j-input").value.trim();
    if(value)send({kind:"message",value});
};
$("j-input").onkeydown=e=>{
    if(!e.isComposing&&!e.shiftKey&&e.key==="Enter"){e.preventDefault();$("j-talk").requestSubmit();}
};
})();