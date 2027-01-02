"use strict";
const $ = id => document.getElementById(id);
const form = document.querySelector("form");
const names = {profit:"总利润最高",saving:"券费最低",balance:"分散供货"};
const routes = {offline:"离线关键词匹配",manual:"离线未识别",default:"默认按利润排序",agreement:"模型与关键词一致",explicit:"按明确关键词核对，模型未给出一致标签",suggestion:"模型建议，需人工确认",unavailable:"模型不可用",unclear:"经营偏好不明确",not_preference:"请在表单修改条件，偏好只影响排序",ambiguous:"偏好冲突或涉及条件变更",unique:"三种目标得到同一组合",blocked:"当前条件下没有可行方案"};
let last=null, busy=false;
const price = cents => (cents/100).toFixed(2);
const units = p => Object.entries(p.units).map(([k,n])=>k+" × "+n).join("、");
const describe = p => units(p)+"，券费 "+price(p.spend)+" 元，预计利润 "+price(p.profit)+" 元";
function table(id,headers,rows,active=-1) {
    const t=document.createElement("table");
    [headers,...rows].forEach((values,i)=>{
        const r=t.insertRow();
        if(i>0 && i-1===active)r.className="chosen";
        for(const s of values){
            const cell=document.createElement(i?"td":"th");
            cell.dataset.label=headers[r.cells.length];
            if(s instanceof Node)cell.append(s);else cell.textContent=s;
            r.append(cell);
        }
    });
    $(id).replaceChildren(t);
}
function terms(){
    const v=Object.fromEntries(new FormData(form));
    for(const k of ["quantity","slots","hold"])v[k]=Number(v[k]);
    for(const k of ["coupon","extra","budget","floor"])v[k]=Math.round(Number(v[k])*100);
    v.preference=v.preference.trim();
    return v;
}
function label(v){
    const q=v.request;
    return q.region+" · "+q.quantity+" 件 · 最多 "+q.slots+" 款 · 券费上限 "+price(q.budget)+" 元";
}
function proofButton(v,k,r){
    const b=document.createElement("button");
    b.textContent=r.stock_ref+" / "+r.price_ref;
    b.className="proof";
    b.setAttribute("aria-label","追溯 "+k+" 的库存与单件利润");
    b.onclick=()=>{
        const ids=new Set([r.stock_ref,r.price_ref]);
        for(const item of v.records.slice().reverse()){
            if(ids.has(item.id))item.refs.forEach(id=>ids.add(id));
        }
        const items=v.records.filter(t=>ids.has(t.id));
        const raw=items.find(t=>t.id.startsWith("stock:"))?.data.value;
        const formula=items.find(t=>t.id===r.price_ref).data.value.formula;
        $("arithmetic").textContent=k+" · "+v.request.region+"。"+
            (raw?"可用件数为 "+raw.on_hand+" − "+raw.reserved+" − "+raw.safety+" − "+r.held+"，最低按 0 件计，结果 "+r.free+" 件。":"缺少库存记录，实际可售量待核实。")+
            "单件利润为 "+formula.map(price).join(" − ")+" = "+price(r.margin)+" 元。";
        $("basis").textContent=JSON.stringify(items,null,2);
        $("source").hidden=false;
        $("source").scrollIntoView({block:"nearest"});
    };
    return b;
}
function show(v){
    $("source").hidden=true;
    const q=v.request,d=v.decision,plans=Object.entries(v.options);
    const note=(who,s)=>{
        const el=document.createElement("li"), b=document.createElement("strong");
        b.textContent=who+"　"; el.append(b,s); $("dialog").append(el);
    };
    $("dialog").replaceChildren();
    $("results").hidden=false;
    $("summary").className=v.status==="proposed"?"ok":"warn";
    $("summary").textContent=v.clarify?"仅按表单计算，最多可供 "+v.maximum+" 件":v.status==="blocked"?"当前方案还缺 "+(q.quantity-v.maximum)+" 件":
        d.goal?"建议组合　"+units(v.options[d.goal]):d.explanation?"三种常规分配均受限":"可行组合已核对，请明确经营偏好";
    $("decision").textContent=routes[d.route]+(d.goal?" · "+names[d.goal]:"")+
        (d.reply!==undefined?"。模型返回的分类「"+d.reply+"」，输入 "+d.input_tokens+"、输出 "+d.output_tokens+" Token。":"");
    $("plans").hidden=!plans.length;
    table("plans",["目标","商品及件数","券费 / 元","总利润 / 元","单款最多件数"],plans.map(([k,p])=>[names[k]+(d.excluded?.[k]?"（不符合要求）":""),units(p),price(p.spend),price(p.profit),p.peak+" 件"]),plans.findIndex(([k])=>k===d.goal));
    $("explain").textContent=v.clarify?"附加要求尚未确认，请明确条件后再试算。":d.explanation|| (d.excluded?
        Object.entries(d.excluded).map(([k,why])=>names[k]+"方案受限。"+why).join(" "):v.single?"按当前条件，一款商品就能满足目标。只选一款时，最高预计利润为 "+price(v.single.profit)+" 元。":
        "按当前条件，单款商品无法满足目标件数。"+(plans.length?"表中列出的组合均符合活动条件。":""));
    $("alternatives").hidden=!v.outages.length && plans.length>0;
    $("changes").replaceChildren();
    if(!plans.length){
        $("scenario").textContent="维持 "+q.quantity+" 件目标的调整方案";
        $("premise").textContent=v.clarify?"请先核实附加要求，暂不提供调整方案。":v.adjustments.length?
            "以下方案保持库存、预留件数、单件券额和利润底线不变。每行列出该款数上限下的最低券费。选定后请手动修改条件。":
            "即使增加上架款数和券费预算，仍无法达到目标件数。请检查各款库存、预留与利润底线。";
        if(v.adjustments.length)table("changes",["款数上限","需增加预算","最低券费","可行分配"],
            v.adjustments.map(a=>[a.slots+" 款",price(a.increase)+" 元",price(a.plan.spend)+" 元",units(a.plan)]));
    }else if(v.outages.length){
        $("scenario").textContent="单款断供后的替代方案";
        $("premise").textContent="每次仅移除一种商品，保留原预算和款数限制。优先保住件数，再按利润选组合。";
        table("changes",["断供商品","原分配","可供件数","仍缺","替代分配"],
            v.outages.map(a=>[a.sku,a.loss,a.capacity_without,q.quantity-a.capacity_without,a.backup?units(a.backup):"无可用组合"]));
    }
    if(v.draft){
        note("活动策划","先按快照和单品利润拟定 "+describe(v.draft)+"。尚未计入活动总额和临时预留。");
        note("库存与履约",v.stock_issues.length?v.stock_issues.join("。")+"。请重排。":"扣除额外预留后，各款仍足量。");
        const cap=v.extra_limit===null?"通用券费用已超过预算。":q.extra>0?"通用券需要 "+price(q.quantity*q.coupon)+" 元，剩余额度最多支持 "+v.extra_limit+" 件 B。":"本次未设置追加券。";
        note("定价与利润",(v.price_issues.length?v.price_issues.join("。")+"。":"草案符合券费与单件利润要求。")+cap);
    }else note("活动策划","在现有活动位及利润底线下，即使暂不限制券费和预留，也无法达到目标件数。");
    if(plans.length){
        const delta=v.draft.spend-v.options.profit.spend;
        note("活动策划",d.excluded?"表中列出按库存、利润和券费上限计算的结果，另按经营偏好核对各项限制。":v.stock_issues.length||v.price_issues.length?
            "已按两方反馈重新分配。利润最高的可行组合"+(delta===0?"与草案券费相同。":"比草案"+(delta>0?"少用":"多用")+price(Math.abs(delta))+" 元券费。"):"草案通过复核，同时比较其他经营目标。");
        if(v.stress){
            const s=v.stress;
            note(s.role==="inventory"?"库存压力测试":"券费复核",s.role==="inventory"?
                "若 "+s.sku+" 完全断供，需替换 "+s.loss+" 件。保持原有条件重新分配，最多满足目标中的 "+s.capacity_without+" 件。":
                (s.saving==null?"利润最高的常规分配不符合附加要求。":"比利润最高的组合少用 "+price(s.saving)+" 元券费，")+"剩余预算 "+price(s.budget_left)+" 元。");
        }
    }else note("库存与定价复核",v.clarify?"表单条件已不足以达到目标，附加要求尚待核实。":v.reduced?"若允许下调目标，最多可供 "+v.maximum+" 件。备选为 "+describe(v.reduced)+"。原目标未更改。":"没有符合全部条件的分配。请核对券费、上架款数、预留、利润底线及附加要求。");
    if(v.pending.length)note("待核实",v.pending.join("、")+" 缺少库存记录，未计入可用件数。");
    table("facts",["商品","可售","预留","可用","券额 / 元","单件利润 / 元","利润是否达标","依据"],Object.entries(v.rows).map(([k,r])=>
        [k+" "+r.name,r.available??"未知",r.held,r.free??"未知",price(r.coupon),price(r.margin),r.eligible?"达标":"未达标",proofButton(v,k,r)]));
    $("trace").textContent=JSON.stringify(v.records,null,2);
    if(last && JSON.stringify(last.request)!==JSON.stringify(q)){
        const labels={quantity:"件数",region:"地区",coupon:"通用券",extra:"追加券",budget:"券费上限",floor:"利润底线",hold:"预留件数",held_sku:"预留商品",slots:"款数上限",preference:"经营偏好"};
        const display=(k,x)=>["coupon","extra","budget","floor"].includes(k)?price(x)+" 元":String(x|| (x===0?"0":"默认"));
        const changes=Object.keys(q).filter(k=>last.request[k]!==q[k]).map(k=>labels[k]+" "+display(k,last.request[k])+" → "+display(k,q[k]));
        $("previous").hidden=false;
        $("previous").textContent="与上次相比，"+changes.join("，")+"。上次"+(last.decision.goal?"建议 "+describe(last.options[last.decision.goal]):last.status==="blocked"?"未达到原目标":"未确定偏好")+"。";
    }else $("previous").hidden=true;
    last=v;
    $("status").textContent=label(v);
    $("export").disabled=false;
}
function dirty(){
    if(last){
        $("status").textContent="条件已变化，下方仍是上次计算结果。请重新计算。";
        $("export").disabled=true;
    }
}
async function calculate(){
    if(busy || !form.reportValidity())return;
    const data=terms();
    busy=true;$("error").textContent="";$("export").disabled=true;
    form.querySelectorAll("input, select, textarea, button").forEach(e=>e.disabled=true);
    $("status").textContent="正在核算库存、利润与可行组合…";
    try{
        const response=await fetch("/api/portfolio",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
        const v=await response.json();
        if(!response.ok)throw Error(v.error||"复核失败");
        show(v);
    }catch(e){
        $("error").textContent=e.message;
        $("status").textContent="本次计算未完成。"+(last?"下方保留上次结果。":"");
    }finally{
        busy=false;form.querySelectorAll("input, select, textarea, button").forEach(e=>e.disabled=false);
    }
}
form.onsubmit=e=>{e.preventDefault();calculate()};
form.oninput=dirty;
form.onreset=()=>setTimeout(calculate,0);
$("export").onclick=()=>{
    if(!last || busy)return;
    const a=document.createElement("a");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(last,null,2)],{type:"application/json"}));
    a.download="组合促销-"+Date.now()+".json";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
};
$("back").onclick=e=>{if(document.referrer.startsWith(location.origin+"/") && history.length===1){e.preventDefault();window.close()}};
calculate();