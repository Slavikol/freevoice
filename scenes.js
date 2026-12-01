// Схеми перехресть: малюнок + правильний порядок проїзду обчислюється за правилами
(()=>{
const DIR={S:[0,-1],N:[0,1],W:[1,0],E:[-1,0]},OPP={S:'N',N:'S',W:'E',E:'W'};
const right=d=>[-d[1],d[0]],left=d=>[d[1],-d[0]],add=(a,b,k=1)=>[a[0]+b[0]*k,a[1]+b[1]*k];
const posOf=s=>[-DIR[s][0],-DIR[s][1]];
const rightSide=s=>{const r=right(DIR[s]);return Object.keys(DIR).find(x=>{const p=posOf(x);return p[0]===r[0]&&p[1]===r[1]})};
const COL={red:['#e11d2e','Червоний'],blue:['#2563eb','Синій'],yellow:['#f5b800','Жовтий'],green:['#16a34a','Зелений']};
function yields(a,b,sc){ // чи має a дати дорогу b
 if(a.from===OPP[b.from]){return a.turn==='L'&&b.turn!=='L'}
 const ra=sc.main?(sc.main.includes(a.from)?1:0):0,rb=sc.main?(sc.main.includes(b.from)?1:0):0;
 if(ra!==rb)return ra<rb;
 return b.from===rightSide(a.from)}
function solve(sc){let rem=[...sc.cars],ord=[];
 while(rem.length){const can=rem.filter(a=>!rem.some(b=>b!==a&&yields(a,b,sc)));if(can.length!==1)return null;ord.push(can[0]);rem=rem.filter(x=>x!==can[0])}
 return ord}
function reasons(sc,ord){const r=new Set();
 for(const a of sc.cars)for(const b of sc.cars){if(a===b||!yields(a,b,sc))continue;
  if(a.from===OPP[b.from])r.add('Повертаючи ліворуч, дайте дорогу зустрічному транспорту, що їде прямо чи праворуч.');
  else if(sc.main&&(sc.main.includes(a.from)!==sc.main.includes(b.from)))r.add('Водій на другорядній дорозі дає дорогу транспорту на головній.');
  else r.add('На рівнозначному перехресті дайте дорогу транспорту, що наближається праворуч («перешкода справа»).')}
 return[...r].join(' ')}
const SGN=k=>window.SIGNS[k][3];
function draw(sc){const C=[100,100],f=n=>n.toFixed(1);let g=`<rect width="200" height="200" fill="#7bb662"/><rect y="68" width="200" height="64" fill="#4b5563"/><rect x="68" width="64" height="200" fill="#4b5563"/>`;
 const dash=`stroke="#fff" stroke-width="2" stroke-dasharray="10 8"`;
 g+=`<line x1="100" y1="0" x2="100" y2="66" ${dash}/><line x1="100" y1="134" x2="100" y2="200" ${dash}/><line x1="0" y1="100" x2="66" y2="100" ${dash}/><line x1="134" y1="100" x2="200" y2="100" ${dash}/>`;
 // знаки
 for(const [s,k] of Object.entries(sc.signs||{})){const d=DIR[s],r=right(d),p=add(add(C,d,-86),r,48);
  g+=`<g><rect x="${f(p[0]-1)}" y="${f(p[1])}" width="2" height="12" fill="#ddd" transform="translate(0 ${12})"/><svg x="${f(p[0]-15)}" y="${f(p[1]-15)}" width="30" height="30" viewBox="0 0 100 100">${SGN(k)}</svg></g>`}
 // шляхи й машини
 for(const c of sc.cars){const d=DIR[c.from],r=right(d),st=add(add(C,d,-64),r,16);let end,ctl=null,fd;
  if(c.turn==='F'){end=add(add(C,d,64),r,16);fd=d}
  else if(c.turn==='R'){const d2=r;end=add(add(C,d2,64),right(d2),16);ctl=add(add(C,r,16),d,-16);fd=d2}
  else{const d2=left(d);end=add(add(C,d2,64),right(d2),16);ctl=add(add(C,d,16),r,16);fd=d2}
  const front=add(st,d,20),col=COL[c.color][0];
  g+=ctl?`<path d="M${f(front[0])} ${f(front[1])} Q${f(ctl[0])} ${f(ctl[1])} ${f(end[0])} ${f(end[1])}" fill="none" stroke="#fff" stroke-width="3" stroke-dasharray="6 4"/>`:`<line x1="${f(front[0])}" y1="${f(front[1])}" x2="${f(end[0])}" y2="${f(end[1])}" stroke="#fff" stroke-width="3" stroke-dasharray="6 4"/>`;
  const rf=right(fd),tip=add(end,fd,8),b1=add(add(end,fd,-4),rf,6),b2=add(add(end,fd,-4),rf,-6);
  g+=`<polygon points="${f(tip[0])},${f(tip[1])} ${f(b1[0])},${f(b1[1])} ${f(b2[0])},${f(b2[1])}" fill="#fff"/>`;
  const ang=Math.atan2(d[0],-d[1])*180/Math.PI;
  g+=`<g transform="translate(${f(st[0])} ${f(st[1])}) rotate(${f(ang)})"><rect x="-8" y="-15" width="16" height="30" rx="5" fill="${col}" stroke="#0004" stroke-width="1"/><rect x="-5.5" y="-9" width="11" height="7" rx="1.5" fill="#dbeafe"/><rect x="-5.5" y="6" width="11" height="5" rx="1.5" fill="#0003"/></g>`}
 return`<div class="scene"><svg viewBox="0 0 200 200" aria-hidden="true">${g}</svg></div>`}
// детермінований генератор
let seed=20260;const rnd=()=>{seed=(seed*1664525+1013904223)>>>0;return seed/4294967296};
const pick=a=>a[(rnd()*a.length)|0],shuf=a=>{a=[...a];for(let i=a.length-1;i>0;i--){const j=(rnd()*(i+1))|0;[a[i],a[j]]=[a[j],a[i]]}return a};
const sides=['S','W','N','E'],turns=['F','F','L','R'],colors=Object.keys(COL);
const seen=new Set(),out=[];
function make(nc,mode){for(let tries=0;tries<400;tries++){
  const ss=shuf(sides).slice(0,nc),cs=shuf(colors);
  const cars=ss.map((s,i)=>({from:s,turn:pick(turns),color:cs[i]}));
  const sc={cars,signs:{}};
  if(mode==='main'){const ax=pick([['S','N'],['W','E']]);sc.main=ax;const sec=sides.filter(s=>!ax.includes(s));
   ax.forEach(s=>sc.signs[s]='main');sec.forEach(s=>sc.signs[s]=pick(['yield','yield','stop']));
   if(!cars.some(c=>sc.main.includes(c.from))||!cars.some(c=>!sc.main.includes(c.from)))continue}
  const ord=solve(sc);if(!ord)continue;
  const key=mode+cars.map(c=>c.from+c.turn).sort().join('')+JSON.stringify(sc.main||'')+Object.values(sc.signs).join('');
  if(seen.has(key))continue;seen.add(key);return{sc,ord}}
 return null}
const plan=[[2,'equal',20],[3,'equal',24],[4,'equal',6],[2,'main',20],[3,'main',22],[4,'main',6]];
let idx=0;
plan.forEach(([nc,mode,cnt])=>{for(let i=0;i<cnt;i++){const r=make(nc,mode);if(!r)break;const {sc,ord}=r,names=ord.map(c=>COL[c.color][1]);
 let q,o;
 if(nc===2){q=mode==='main'?'Позначено головну та другорядну дороги. Який автомобіль проїде перехрестя першим?':'Який автомобіль проїде перехрестя першим?';
  o=[names[0],names[1],'Обидва одночасно','Той, що їде швидше']}
 else{q=mode==='main'?'Позначено головну та другорядну дороги. Вкажіть правильну послідовність проїзду перехрестя.':'Вкажіть правильну послідовність проїзду перехрестя.';
  const all=[];const perm=(a,p=[])=>{if(!a.length)all.push(p);else a.forEach((x,k)=>perm(a.filter((_,j)=>j!==k),[...p,x]))};perm(sc.cars.map(c=>COL[c.color][1]));
  const corr=names.join(' → '),wr=shuf(all.map(p=>p.join(' → ')).filter(x=>x!==corr)).slice(0,3);o=[corr,...wr]}
 const img=draw(sc),why=reasons(sc,ord);window.QUESTIONS.push({t:'Перехрестя: схеми',q,o,e:why,img,k:'sc'+idx});
  const ci=idx%nc,car=sc.cars[ci],pos=ord.indexOf(car),W=['Першим','Другим','Третім','Четвертим'];
  const o2=nc===2?[W[pos],W[1-pos],'Одночасно з іншим автомобілем','Порядок не визначений правилами']:[W[pos],...W.slice(0,nc).filter((_,j)=>j!==pos),'Одночасно з іншим автомобілем'].slice(0,4);
  window.QUESTIONS.push({t:'Перехрестя: схеми',q:`Ви керуєте ${({red:'червоним',blue:'синім',yellow:'жовтим',green:'зеленим'})[car.color]} автомобілем. Яким за чергою ви проїдете перехрестя?`,o:o2,e:why,img,k:'scq'+idx});
  {const nm=c=>COL[c.color][1].toLowerCase(),adj=({red:'червоним',blue:'синім',yellow:'жовтим',green:'зеленим'})[car.color];
   const before=ord.slice(0,pos).map(nm),after=ord.slice(pos+1).map(nm);let ro,rq=`Ви керуєте ${adj} автомобілем. Ваші дії на цьому перехресті?`;
   if(pos===0)ro=['Проїхати перехрестя першим','Пропустити всіх і проїхати останнім','Зупинитись і чекати, поки всі проїдуть','Проїхати одночасно з іншими'];
   else{const c=`Пропустити ${before.join(' і ')}, потім проїхати`;ro=[c,'Проїхати першим, подавши сигнал',after.length?`Пропустити лише ${after[0]} автомобіль`:(before.length>1?`Пропустити лише ${before[0]} автомобіль`:'Зупинитись і чекати, поки всі проїдуть'),'Проїхати без зупинки, якщо ви швидший']}
   (window.ROUTE_POOL=window.ROUTE_POOL||[]).push({g:'scene',grave:true,q:rq,o:ro,e:why,img})}
  idx++}});
})();
