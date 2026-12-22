const root = parentElement.querySelector("#steel");
const $ = id => root.querySelector("#" + id);
const dates = Object.keys(archive.days);
const kwh = (v, n=2) => v == null ? "—" : v.toLocaleString("en-US", {minimumFractionDigits:n, maximumFractionDigits:n});
const two = n => String(n).padStart(2,"0");
const time = i => two(Math.floor(i/4)) + ":" + two((i%4)*15);
const interval = i => time(i) + "–" + time(i+1);
const hour = h => time(h*4) + "–" + time((h+1)*4);
const total = data => data.reduce((a,b) => a+b,0);
const label = key => new Date(key + "T00:00:00Z").toLocaleDateString("en-GB",
  {weekday:"short", day:"numeric", month:"short", year:"numeric", timeZone:"UTC"});
let limit = archive.threshold, flaggedOnly = false, d, selected = 0;
let geometry;
dates.forEach((key,i) => $("day").add(new Option(label(key) + (archive.days[key].error ? " · incomplete" : ""),i)));
const slots = Array.from({length:96},(_,i)=>i);

function choose(i) {
  selected = Math.min(Math.max(0,i),dates.length-1);
  d = archive.days[dates[selected]];
  $("day").value = selected;
  $("prev").disabled = selected === 0;
  $("next").disabled = selected === dates.length-1;
  $("content").hidden = Boolean(d.error);
  $("notice").hidden = !d.error;
  $("notice").textContent = d.error + " Choose another date.";
  if (d.error) return;
  const sum = total(d.forecast), base = total(d.baseline);
  const hours = Array.from({length:24},(_,j)=>Number(total(d.forecast.slice(4*j,4*j+4)).toFixed(6)));
  const high = Math.max(...hours);
  const peaks = hours.flatMap((value,h) => value===high ? [h] : []);
  $("total").textContent = kwh(sum);
  $("change").textContent = base ? (sum>base ? "+" : "") + kwh((sum/base-1)*100,1) + "% vs last week" : "Prior week total: 0 kWh";
  $("peak").textContent = hour(peaks[0]);
  $("peakkwh").textContent = kwh(high)+" kWh" + (peaks.length>1 ? " · Also " + peaks.slice(1).map(hour).join(", ") : " in this hour");
  $("stamp").textContent = "Issued " + d.issued + " KST   /   Measurements through " + d.cutoff + " KST";
  $("version").textContent = "Model " + archive.version + " · Forecasts fixed at issue time.";
  $("observed").disabled = !d.actual.some(v=>v!=null);
  update();
}
function showActual(){ return $("observed").checked && !$("observed").disabled; }

function chart() {
  if (!d || d.error) return;
  const W=$("plot").clientWidth,H=$("plot").clientHeight;
  if (W<60 || H<60) return;
  const top=18,bottom=H-28,left=35,right=W-18;
  const max=Math.max(...d.forecast,...(showActual()?d.actual:[]),...($("weekly").checked?d.baseline:[]));
  const ceiling=Math.max(20,Math.ceil(Math.max(max, Math.min(160,limit))/20)*20);
  const x=i=>left+(right-left)*i/96, y=v=>bottom-(bottom-top)*v/ceiling;
  geometry={x,y,left,right,top,bottom};
  let svg='<defs><linearGradient id="steel-fill" x2="0" y2="1"><stop stop-color="#38ae97" stop-opacity=".23"/><stop offset="1" stop-color="#38ae97" stop-opacity=".02"/></linearGradient></defs>';
  for (let j=0;j<=4;j++) {
    const v=j*ceiling/4;
    svg+='<path d="M'+left+' '+y(v)+'H'+right+'" stroke="#e1e8eb"/><text x="'+(left-8)+'" y="'+(y(v)+4)+'" text-anchor="end">'+v+'</text>';
  }
  for (let i=0;i<=96;i+=W<580 ? 24 : 12)
    svg+='<text x="'+x(i)+'" y="'+(H-5)+'" text-anchor="middle">'+time(i)+'</text>';
  // Each horizontal segment covers exactly one observed or predicted interval.
  const path = values => values.map((v,i) => v==null ? "" :
    (i===0 || values[i-1]==null ? "M"+x(i)+" "+y(v) : "V"+y(v))+"H"+x(i+1)).join("");
  svg+='<path d="'+path(d.forecast)+'V'+bottom+'H'+left+'Z" fill="url(#steel-fill)"/>';
  const stroke=(values,color,width,dash)=>'<path d="'+path(values)+'" fill="none" stroke="'+color+'" stroke-linejoin="round" stroke-width="'+width+'" stroke-dasharray="'+dash+'"/>';
  if ($("weekly").checked) svg+=stroke(d.baseline,"#9068b1",2,"2 4");
  if (showActual()) svg+=stroke(d.actual,"#324c7b",1.8,"6 3");
  svg+=stroke(d.forecast,"#007a6c",2.6,"none");
  if (limit<=ceiling) svg+='<path d="M'+left+' '+y(limit)+'H'+right+'" stroke="#ba531a" stroke-dasharray="4 4" stroke-width="1.4"/>';
  svg+='<text x="'+(right-1)+'" y="'+Math.max(12,y(limit)-6)+'" text-anchor="end" fill="#a14212" style="paint-order:stroke;stroke:white;stroke-width:4px">'+(limit>ceiling?"↑ ":"")+kwh(limit,3)+'</text>';
  d.forecast.forEach((v,i)=>{
    if (v>limit) svg+='<circle class="alertPoint" cx="'+x(i+.5)+'" cy="'+y(v)+'" r="3.4" stroke="white" fill="#c34d0e"/>';
  });
  $("curve").innerHTML='<g font-size="11" fill="#526879">'+svg+'</g><path id="cross" stroke="#375165" stroke-dasharray="2 3"/>';
  $("tip").hidden=true;
}
function review() {
  const obs=showActual(),week=$("weekly").checked;
  const n=d.actual.filter(v=>v!=null).length;
  const info=$("actualInfo");
  info.hidden=!$("observed").checked && n>0;
  if (n===96) {
    const mae=total(d.actual.map((v,i)=>Math.abs(v-d.forecast[i])))/96;
    const missed=slots.filter(i=>d.actual[i]>limit && d.forecast[i]<=limit).length;
    const falseAlarms=slots.filter(i=>d.actual[i]<=limit && d.forecast[i]>limit).length;
    info.textContent="Actual total "+kwh(total(d.actual))+" kWh   ·   Mean absolute error "+kwh(mae)+" kWh / interval   ·   "+missed+" missed   ·   "+falseAlarms+" false alerts";
  } else {
    info.textContent=(d.actualError || n+" of 96 observations available.")+" Daily comparison unavailable.";
  }
  $("all").setAttribute("aria-pressed",String(!flaggedOnly));
  $("above").setAttribute("aria-pressed",String(flaggedOnly));
  $("columns").innerHTML="<tr><th>Time (KST)</th><th>Forecast (kWh)</th>"+(obs?"<th>Actual (kWh)</th>":"")+(week?"<th>Last week (kWh)</th>":"")+"<th>Threshold</th></tr>";
  const items=slots.filter(i=>!flaggedOnly || d.forecast[i]>limit);
  $("readings").innerHTML=items.map(i=>{
    const hot=d.forecast[i]>limit;
    return '<tr class="'+(hot?"hot":"")+'"><td>'+interval(i)+'</td><td>'+kwh(d.forecast[i],6)+'</td>'+
      (obs?'<td>'+kwh(d.actual[i])+'</td>':'')+(week?'<td>'+kwh(d.baseline[i])+'</td>':'')+
      '<td>'+(hot?"Above":"Within")+'</td></tr>';
  }).join("") || '<tr><td colspan="5">No forecasts above this threshold.</td></tr>';
  root.querySelector(".scroll").scrollTop=0;
}
function update(){
  if(d.error) return;
  $("count").textContent=d.forecast.filter(v=>v>limit).length;
  $("level").max=Math.max(160,limit);
  $("level").value=limit;
  chart(); review();
}
function setLimit(value){
  if(Number.isFinite(value)&&value>=0&&value<=1000000){
    limit=value;
    $("limit").value=limit;
    update();
  } else $("limit").value=limit;
}
$("limit").value=limit;
$("limit").max="1000000";
$("limit").onchange=e=>setLimit(e.target.valueAsNumber);
$("level").oninput=e=>setLimit(e.target.valueAsNumber);
$("reset").onclick=()=>setLimit(archive.threshold);
$("observed").onchange=$("weekly").onchange=update;
$("day").onchange=e=>choose(Number(e.target.value));
$("prev").onclick=()=>choose(selected-1);
$("next").onclick=()=>choose(selected+1);
$("all").onclick=()=>{flaggedOnly=false; review();};
$("above").onclick=()=>{flaggedOnly=true; review();};
$("jump").onclick=()=>{$("above").click(); $("above").focus(); root.querySelector(".review").scrollIntoView({block:"start"});};
$("curve").onpointermove=e=>{
  if (!geometry || d.error) return;
  const {left,right,top,bottom,x}=geometry;
  const pos=e.clientX-$("curve").getBoundingClientRect().left;
  const i=Math.min(95,Math.max(0,Math.floor((pos-left)*96/(right-left))));
  const tip=$("tip");
  $("cross").setAttribute("d","M"+x(i+.5)+" "+top+"V"+bottom);
  tip.textContent=interval(i)+" KST\nForecast   "+kwh(d.forecast[i])+" kWh"+
    (showActual()?"\nActual       "+kwh(d.actual[i])+" kWh":"")+
    ($("weekly").checked?"\nLast week  "+kwh(d.baseline[i])+" kWh":"");
  tip.hidden=false;
  tip.style.left=Math.max(0,Math.min(x(i)+12,right-tip.offsetWidth-4))+"px";
  tip.style.top="16px";
};
$("curve").onpointerleave=()=>{$("tip").hidden=true;$("cross").removeAttribute("d");};
$("save").onclick=()=>{
  const rows=slots.map(i=>[dates[selected],time(i),time(i+1),d.forecast[i],d.baseline[i],d.actual[i],limit,d.forecast[i]>limit]);
  const data=["date_kst,start,end,forecast_kwh,last_week_kwh,actual_kwh,threshold_kwh,above_threshold",...rows.map(row=>row.join(","))].join("\n");
  const link=document.createElement("a");
  link.href=URL.createObjectURL(new Blob([data],{type:"text/csv"}));
  link.download="steel-"+dates[selected]+".csv";
  link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),2000);
};
choose(Math.max(0,dates.indexOf("2018-11-05")));
const observer = new ResizeObserver(chart);
observer.observe($("plot"));
