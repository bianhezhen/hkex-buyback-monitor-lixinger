"use strict";
const el = id => document.getElementById(id);
const data = JSON.parse(el("data").textContent);
const {companies, stats} = data;
function add(parent, tag, text) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  parent.append(node);
  return node;
}
function link(parent, text, url) {
  const node = add(parent, "a", text);
  node.href = url;
  node.target = "_blank";
  node.rel = "noopener noreferrer";
  return node;
}
const amount = x => (x / 1e8).toLocaleString("zh-CN", {minimumFractionDigits:2,maximumFractionDigits:2});
const pct = n => n == null ? "—" : n < .0001 ? "<0.0001%" : n.toFixed(n < .1 ? 4 : 2) + "%";
const wan = n => n > 0 && n < 100 ? "<0.01" : (n / 1e4).toLocaleString("zh-CN",{maximumFractionDigits:2});
const delta = (n, base) => !base ? "暂无比较基数" : (n >= base ? "增加 " : "减少 ") + Math.abs(100 * n / base - 100).toFixed(1) + "%";
const large = (a,b) => (b.ratio ?? -1) - (a.ratio ?? -1);
const groups = {
 start:["启动与恢复","近 30 天内首次可见，或距上次回购至少 60 天后恢复。日期为新一轮的第一天。",(a,b)=>b.event.localeCompare(a.event)||b.w.hkd-a.w.hkd],
 large:["高比例","年内场内回购股数占参考股本至少 1%，按估算比例降序。",large],
 steady:["持续回购","近 30 天至少 8 个回购日，近 4 个滚动周覆盖至少 3 周，且近 7 天仍有回购。",(a,b)=>b.m.days-a.m.days||b.y.days-a.y.days],
 pause:["回购停顿","最后一次回购前的 30 天（含当日）至少回购 4 天，此后至少 7 个自然日未见场内回购。按停顿时间从短到长排列。",(a,b)=>a.age-b.age||b.y.hkd-a.y.hkd],
 small:["小额低频","象征式回购候选。年内首次回购距今至少 30 天，年内最多 3 个回购日，占比低于 0.01%，合计不超过 100 万港元。",(a,b)=>a.y.hkd-b.y.hkd],
 all:["全部公司","按今年以来港币场内回购金额降序排列，点击公司名称查看披露明细。",(a,b)=>b.y.hkd-a.y.hkd]
};
const members = key => companies.filter(c=>key==="all" || c.signals[key]).sort(groups[key][2]);
el("asof").textContent="统计截至 "+data.date+" · 最近交易日 "+data.latest;
for (const [key,label,prev] of [["y","今年以来",null],["m","近 30 天","prevMonth"],["w","近 7 天","prevWeek"]]) {
 const box=add(el("metrics"),"div");
 box.className="metric";
 add(box,"strong",label);
 const value=add(box,"div");
 add(value,"b",amount(stats[key].hkd));
 value.append("亿港元");
 const comparison=prev ? " · 较前一等长区间"+delta(stats[key].hkd,stats[prev].hkd) : " · "+data.start+" 至 "+data.date;
 add(box,"p",stats[key].companies+" 家"+comparison);
}
const started=members("start").filter(c=>c.event>=data.week);
const stopped=members("pause").filter(c=>c.age>=30);
const leaders=companies.slice().sort((a,b)=>b.w.hkd-a.w.hkd).filter(c=>c.w.hkd>0).slice(0,3);
const names=leaders.map(c=>c.name).join("、");
const concentration=leaders.reduce((s,c)=>s+c.w.hkd,0)/stats.w.hkd;
const lead=leaders.length ? "近 7 天，"+names+"的港币回购额居前，合计占同期总额的 "+pct(concentration*100)+"。" : "近 7 天未见港币场内回购。";
const comparison = stats.w.dates && stats.prevWeek.dates
  ? "近 7 天与此前 7 天分别有 "+stats.w.dates+" 天和 "+stats.prevWeek.dates+" 天录得港币回购。按有记录的日期平均，每天回购 "+amount(stats.w.hkd/stats.w.dates)+" 亿港元，较前期"+delta(stats.w.hkd/stats.w.dates,stats.prevWeek.hkd/stats.prevWeek.dates)+"。"
  : "";
el("lead").textContent=comparison+lead+"其间有 "+started.length+" 家启动或恢复回购。此前活跃的公司中，"+stopped.length+" 家已有至少 30 天未见场内回购。";
el("windows").textContent="以 "+data.date+" 为截止日。近 30 天从 "+data.month+" 起，近 7 天从 "+data.week+" 起，均含首尾两天。按股票代码计数，金额比较未按交易日数量调整。今年有 "+stats.y.other+" 笔非港币或金额不明的交易不计入港币金额，股数及天数仍保留。";
const eligible=companies.filter(c=>c.ratio!=null).length;
const capitalNote="年内回购占比按今年场内购回股数除以首笔回购前最近一次股本计算。优先使用理杏仁 H 股股本，未单列时使用总股本。共 "+eligible+" 家可估算，"+companies.filter(c=>c.unstable).length+" 家股本最大值较最小值高逾 25%，另有 "+companies.filter(c=>!c.base).length+" 家缺少分母。";
el("capital").textContent=capitalNote;
let current="start";
function select(key) {
 current=key;
 el("q").value="";
 render();
}
for(const [key,[label]] of Object.entries(groups)) {
 const list=members(key);
 if(key!=="all"){
  const row=add(el("signals"),"a");
  row.href="#companies";
  row.onclick=()=>select(key);
  add(row,"strong",label);
  add(row,"span",list.length+" 家");
  add(row,"p",list.slice(0,3).map(c=>{
   const desc={start:c.signals.start, large:pct(c.ratio), steady:"30 天内回购 "+c.m.days+" 天",pause:c.age+" 天未见",small:c.y.hkd.toLocaleString("zh-CN")+" 港元"};
   return c.name+" "+desc[key];
  }).join("　·　")||"暂无符合条件的公司");
 }
 const button=add(el("filters"),"button",label);
 button.dataset.key=key;
 button.onclick=()=>select(key);
}
function render(){
 const term=el("q").value.trim().toLowerCase();
 const key=term?"all":current;
 const list=members(key).filter(c=>!term||c.code.includes(term)||c.name.toLowerCase().includes(term));
 for(const b of el("filters").children) b.setAttribute("aria-pressed",String(b.dataset.key===key));
 el("title").textContent=groups[key][0];
 el("rule").textContent=groups[key][1];
 el("count").textContent=list.length+" 家公司 · 绿色短线表示回购日";
 const fragment=document.createDocumentFragment();
 for (const c of list) {
  const tr=add(fragment,"tr");
  const cell=(value,sub)=>{const td=add(tr,"td",value);if(sub)add(td,"small",sub);return td;};
  const issuer=cell();
  link(issuer,c.name,"details.html?period=ytd&q="+encodeURIComponent(c.code));
  add(issuer,"small",c.code+" · "+c.security);
  const signal=cell(key==="all" ? Object.keys(c.signals).map(k=>groups[k][0]).join(" · ")||"—" : c.signals[key]);
  const ticks=add(signal,"div");ticks.className="ticks";
  for(let i=29;i>=0;i--) if(c.ticks.includes(i))add(ticks,"i").className="on";else add(ticks,"i");
  const rate=cell();
  if(c.ratio!=null){
   const check=add(rate,"a",pct(c.ratio));
   check.href="#capital";
   check.onclick=()=>{
    el("capital").closest("details").open=true;
    el("capital").textContent=c.name+" · "+c.y.shares.toLocaleString("zh-CN")+" 股 ÷ "+c.base.toLocaleString("zh-CN")+" 股（"+c.baseDay+"）= "+pct(c.ratio)+"。"+capitalNote;
   };
  }else rate.textContent=c.unstable?"股本波动":"—";
  cell(c.y.shares.toLocaleString("zh-CN"),c.y.days+" 天");
  const money=w=>wan(w.hkd)+(w.other?" *":"");
  cell(money(c.y));
  for (const p of [c.m,c.w]) cell(money(p),p.days+" 天");
  cell(c.first||"—",c.months+" 个月");
  link(cell(),c.last,"details.html?from="+c.last+"&to="+c.last+"&q="+encodeURIComponent(c.code));
  cell(c.base?c.base.toLocaleString("zh-CN"):"—",c.baseDay?"股本日期 "+c.baseDay:"");
 }
 el("rows").replaceChildren(fragment);
 document.querySelector(".frame").scrollTop=0;
}
el("q").oninput=render;
render();
