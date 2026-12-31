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
<p>首次试算沿用单品方案的地区、券额和单件利润底线。经营偏好可填写选品目标和附加要求。件数、款数上限和金额请填入对应栏。</p>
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
    $("j-ok").disabled=busy||!!current?.condition_warning||!current?.selected||disputed(current,current?.selected).length>0||current?.route==="suggestion"||!state.view?.editable;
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
function proof(id,openPanel=true){
    if(openPanel)showInsights();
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
    const check=list[0]?.data?.bounds;
    if(check){
        const lines=Object.entries(check.capacity).map(([k,n])=>k+" "+n+" 件");
        panel.append(el("p",lines.length?"满足利润底线且库存已核实的可用量："+lines.join("、")+"。":"暂无满足利润底线且有可用库存的商品。"));
        const terms=list.find(r=>r.kind==="terms")?.data.current || list[0]?.data?.terms;
        if(terms?.preference && !check.restricted){
            panel.append(el("p","下列数值按表单条件试算，尚未计入经营偏好中的额外限制。请以各方案的核对结果为准。"));
        }
        if(check.maximum_profit!==undefined){
            panel.append(el("p","按库存、成本和券费分别复核三种目标。最高预计利润为 "+money(check.maximum_profit)+
                "，最低券费为 "+money(check.minimum_spend)+"，分散供货时单款最少需承担 "+check.minimum_peak+" 件。"));
        }else{
            panel.append(el("p",check.clarify?"仅按表单计算，最多可供 "+check.maximum+" 件。请先核实附加要求。":
                "按现有条件最多可供 "+check.maximum+" 件。"+
                (check.minimum_spend===null?"仅增加预算无法达到目标。":"保持目标件数至少需要 "+money(check.minimum_spend)+" 券费。")));
        }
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
// Compare the same objective before and after a stock review. A draft may
// exceed the budget, so only the planner's reviewed choice is a baseline.
function changes(s) {
    if(s.route!=="stock_review" || !Object.keys(s.options).length)return null;
    for(let i=s.records.length-1;i>=0;i--){
        const r=s.records[i];
        if(r.kind==="terms" || r.kind==="review_limit")break;
        if(r.kind!=="message" || r.data.role!=="planner")continue;
        const v=r.data.value;
        if(!v || !Object.hasOwn(v,"choice"))continue;
        const a=v.choice, b=s.options[v.goal];
        if(!a||!b||a.quantity!==b.quantity)return null;
        const delta=[];
        for(const sku of [...new Set([...Object.keys(a.units),...Object.keys(b.units)])].sort()){
            const x=a.units[sku]||0,y=b.units[sku]||0;
            if(x!==y)delta.push(sku+" 从 "+x+" 件改为 "+y+" 件");
        }
        if(!delta.length)return null;
        const change=n=>n===0?"不变":(n>0?"增加 ":"减少 ")+money(Math.abs(n));
        return "与上次选定的分配相比，按“"+targets[v.goal]+"”重算后，"+delta.join("，")+"。券费"+change(b.spend-a.spend)+"，预计总利润"+change(b.profit-a.profit)+"。";
    }
    return null;
}
function goalSource(s){
    if(!s.goal)return s.route==="unavailable"?"模型未返回可用结果，请手动选择。":null;
    const name=targets[s.goal];
    switch(s.route){
    case "manual": return "已按手动选择的“"+name+"”复核。";
    case "default": return "未指定经营偏好，按预计总利润最高选取。";
    case "agreement": return "模型与填写的经营偏好一致，按“"+name+"”复核。";
    case "explicit": case "offline": return "按填写的经营偏好“"+name+"”复核。";
    case "suggestion": return "模型建议“"+name+"”。请选择分配方案后再确认。";
    default: return null;
    }
}
function show(){
    const s=current, q=s.terms;
    sections.hidden=true;root.hidden=false;panel.hidden=false;
    document.body.classList.add("joint-on");
    $("view-title").textContent="组合促销讨论";
    $("view-status").textContent=s.closed?(s.records.at(-1).data.approved?"组合已确认":"已结束 · 未采纳"):(!state.view.editable?"未确认 · 只读":"第 "+s.revision+" 次操作");
    followEnd=false;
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
        if(terms && at>part.length && s.parent.allocation_check){
            const roles=part.filter(r=>r.kind==="message").map(r=>r.id);
            const reviewed=part.findLast(r=>r.kind==="message" && r.data.role==="planner" && r.data.bounds);
            if(reviewed){
                const notes=Object.entries({inventory:"库存",pricing:"定价"}).map(([role,label])=>{
                    const ref=reviewed.refs.find(id=>s.records.some(r=>r.id===id && r.kind==="message" && r.data.role===role));
                    return ref ? label+(roles.includes(ref)?"重新核算":"沿用")+" "+ref : "";
                }).filter(Boolean);
                if(notes.length)header.append(el("small",notes.join("，")+"。"));
            }
        }
        const actions=part.filter(r=>r.kind==="dispatch");
        const counts=turn.calls.reduce((n,c)=>n+c.inputs+c.outputs,0);
        const usage=turn.calls.some(c=>c.failed&&!c.truncated&&!c.discarded)?"已知用量 "+counts+" Token，失败请求的用量未知":counts+" Token"+(turn.calls.some(c=>c.truncated)?"（含截断回复）":turn.calls.some(c=>c.discarded)?"（含未采纳回复）":"");
        header.append(el("small",actions.length+" 回合 · 等待 "+actions.filter(x=>!x.data.active).length+" 次 · "+turn.calls.length+" 次模型请求 · "+usage));
        if(turn.preference_source){
            header.append(el("small","沿用第 "+turn.preference_source.turn+" 次操作的经营偏好判断（"+turn.preference_source.objective+"），分配按当前条件重算。"));
        }
        if(turn.calls.length){
            const fold=el("details","");fold.append(el("summary","查看模型输入、原始回复和用量（以核验结果为准）"),el("pre",JSON.stringify(turn.calls,null,2)));header.append(fold);
        }
        log.append(header);latest=header;
        for(const r of part){
            if(r.kind==="question_route" && r.data.reviewer && r.data.outage_goal==="profit"){
                log.append(el("p","断供试算先尽量补足件数，件数相同时选预计利润最高的分配。","j-origin"));
            }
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
                    choice((r.kind==="review_limit"?"查看暂停依据 ":"查看重算依据 ")+r.id,()=>{proof(r.id);}));
                log.append(card);
            }
            if(r.kind!=="message")continue;
            const card=el("div","","j-msg");
            card.append(el("strong",names[r.data.role]),el("p",r.data.text),choice("查看依据 "+r.id,()=>{proof(r.id);}));
            log.append(card);
        }
    }
    if(s.preview_sources?.length){
        const card=el("div","","j-turn");
        const update=s.records.at(-1);
        card.append(el("strong","根据单品会话更新组合"),el("p",update.data.text),
            choice("查看更新依据 "+update.id,()=>{proof(update.id);}));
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
            choice("查看库存依据 "+issue.ref,()=>{proof(issue.ref);}));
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
        if(s.condition_warning&&!log.textContent.includes(s.condition_warning))list.append(el("p",s.condition_warning,"j-origin"));
        if(s.stock_limits && s.route!=="stock_review"){
            for(const [sku,c] of Object.entries(s.stock_limits)){
                if(s.stock_disputes?.[sku])continue;
                list.append(el("p","商品 "+sku+" · 盘点反馈 "+c.count+" 件，额外预留 "+c.held+" 件，最多分配 "+c.free+" 件。","j-origin"));
            }
        }
        if(s.route==="stock_review")list.append(el("strong","按盘点结果重新计算的方案"));
        const bounds=s.records.at(-1)?.data?.bounds;
        const difference=changes(s);
        if(difference)list.append(el("p",difference,"j-origin"));
        const source=s.condition_warning||s.route==="unique"?null:goalSource(s);
        if(source&&(s.route!=="suggestion"||state.view.editable))list.append(el("p",source,"j-origin"));
        const left=s.parent.budget-s.turns;
        // A completed selection ends on the planner for either strategy.
        const need=s.parent.strategy==="round-robin"?3:2;
        const full=s.revision>=63;
        if(state.view.editable && Object.keys(s.options).length && (full||left<need)){
            list.append(el("p",(full?"本次讨论已达到记录上限。":
                "重新选择需要 "+need+" 个回合，当前只剩 "+left+" 个。")+
                (s.selected && !s.condition_warning && !disputed(s,s.selected).length && s.route!=="suggestion"?"仍可确认已核查的分配，或结束讨论。":
                 "当前方案不能确认。请结束讨论后新建会话。"),"j-origin"));
        }
        const goals=Object.keys(targets).filter(g=>s.options[g]);
        const first=s.options[goals[0]];
        const same=goals.length===3 && goals.every(g=>{
            const o=s.options[g];
            return s.option_warnings?.[g]===s.option_warnings?.[goals[0]] &&
                units(o)===units(first) && o.spend===first.spend && o.profit===first.profit && o.peak===first.peak;
        });
        for(const group of same?[goals]:goals.map(g=>[g])){
            const o=s.options[group[0]];
            const selected=group.includes(s.goal)&&!s.condition_warning;
            const item=el("div","","j-option"+(selected?" selected":""));
            const title=same?(s.pending_terms?"三种目标的试算结果相同":"三种目标的分配相同"):targets[group[0]];
            item.append(el("strong",title),el("p",units(o)),el("p","券费 "+money(o.spend)),
                el("p","预计利润 "+money(o.profit)),el("p","单款最多 "+o.peak+" 件"));
            if(bounds)item.append(el("p","剩余券费预算 "+money(q.budget-o.spend)));
            const warning=s.option_warnings?.[group[0]];
            if(warning)item.append(el("p",warning,"j-origin"));
            const hold=disputed(s,o);
            if(hold.length)item.append(el("p","商品 "+hold.join("、")+" 库存待核实，暂不能确认。"));
            const actions=same?el("div","","chat-actions"):item;
            for(const goal of group){
                const button=choice("选择"+targets[goal],()=>send({kind:"choose",value:goal}));
                button.dataset.limited=String(!!s.pending_terms||!!warning||full||left<need||hold.length>0);
                actions.append(button);
            }
            if(same)item.append(actions);
            list.append(item);
        }
        if(bounds && !goals.length){
            const n=bounds.maximum;
            const gap=bounds.minimum_spend===null?"仅增加预算无法补足缺口。":
                "保持现有款数上限和目标件数，券费预算至少还需增加 "+money((bounds.minimum_budget??bounds.minimum_spend)-q.budget)+"。";
            list.append(el("p",bounds.clarify?"仅按表单计算，上限为 "+n+" 件。请先核实附加要求，再调整活动条件。":
                "目前最多可供 "+n+" 件，比目标少 "+(q.quantity-n)+" 件。"+gap,"j-origin"));
            if(!full && left>0 && n>0 && !s.pending_terms && !bounds.clarify){
                list.append(choice("试算减至 "+n+" 件",()=>{edit();field("quantity").value=n;}));
            }
        }
        if(!full && left>0 && !s.pending_terms){
            for(const a of s.paths)list.append(choice("试算最多 "+a.slots+" 款 · "+(a.increase?"追加预算 "+money(a.increase):"预算不变"),()=>{edit();field("slots").value=a.slots;field("budget").value=((q.budget+a.increase)/100).toFixed(2);}));
        }
    }else{
        const final=s.records.at(-1).data;
        list.append(el("strong",final.approved?"已确认 "+units(final.plan)+" · 券费 "+money(final.plan.spend)+" · 预计利润 "+money(final.plan.profit):"讨论已结束，未确认分配方案。"));
    }
    log.append(list);

    for(const k of ["j-ok","j-end","j-edit","j-talk"])$(k).hidden=s.closed||!state.view.editable;
    if(!s.closed&&!state.view.editable)list.append(el("p","组合尚未确认。此历史记录仅供查看，继续操作请新建会话。"));
    $("j-hint").textContent="组合讨论已用 "+s.turns+" / "+s.parent.budget+" 回合 · "+
        (s.preview_sources?.length?"组合尚未确认。导出仅含已保存的讨论，最新盘点请见单品记录。":"单品会话单独保存");
    proof(s.conclusion,false);
    requestAnimationFrame(()=>{if(current===s)$("chat-scroll").scrollTop=Math.max(0,latest.offsetTop-log.offsetTop-12);});
}
async function send(event,keepDraft=false,proofId=null){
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
            if(proofId)return showError("未找到关联的组合讨论，请重新载入会话。");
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
        state.view.combination_status=result.closed?result.history.at(-1).event.kind:"open";
        if(modal.open)modal.close();
        show();
        if(proofId){
            if(result.records.some(record=>record.id===proofId))proof(proofId);
            else showError("组合记录已更新，请重新核对盘点依据。");
        }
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
window.openJointProof=id=>send(null,false,id);
$("j-close").onclick=()=>modal.close();
$("j-return").onclick=async()=>{
    const view=state.view;
    if(!view||busy||state.busy)return;
    if(!view.editable)return setView(view);
    try{
        const latest=await request("/api/sessions/"+view.id);
        if(state.view===view&&!busy&&!state.busy)setView(latest);
    }catch(e){showError(e.message);}
};
$("j-end").onclick=()=>{if(window.confirm("结束后将保留讨论记录，不确认任何分配方案。确定结束吗？"))send({kind:"stop"});};
$("j-edit").onclick=edit;
$("j-ok").onclick=()=>send({kind:"finish"});
$("j-download").onclick=async()=>{
    const s=current,view=state.view;
    if(!s||busy||state.busy||view?.id!==s.parent.session)return;
    $("j-download").disabled=true;
    try{
        const {archive}=await request("/api/joint/export",{
            session:view.id,anchor:view.records.at(-1).id,revision:s.revision
        });
        if(s!==current||view!==state.view||busy||state.busy)return;
        const a=el("a","");
        a.href=URL.createObjectURL(new Blob([archive],{type:"application/json"}));
        a.download="组合会话-"+s.parent.session+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
    }catch(e){
        if(s===current&&view===state.view)showError(e.code==="reply_missing"?"导出中断，请检查连接后重试。":e.message);
    }finally{
        if(s===current)$("j-download").disabled=busy;
    }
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
