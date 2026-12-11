/* Hivecast — YouTube-студія (клієнтська частина, без залежностей) */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const nf = new Intl.NumberFormat('uk');
const cf = new Intl.NumberFormat('uk', {notation: 'compact', maximumFractionDigits: 1});
const fmt = n => n >= 10000 ? cf.format(n) : nf.format(Math.round(n));
const hhmm = t => new Date(t * 1000).toLocaleTimeString('uk', {hour: '2-digit', minute: '2-digit'});
const dayLabel = d => new Date(d * 86400000).toLocaleDateString('uk', {day: 'numeric', month: 'short'});
const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? 'щойно' : m < 60 ? m + ' хв тому' : m < 1440 ? Math.round(m / 60) + ' год тому' : Math.round(m / 1440) + ' дн тому'; };

let ME = {enabled: false, user: null};
const isOK = () => !!(ME.user && ME.user.status === 'approved');
function setPend() { const b = $('pend'); if (!b) return; const n = (ME.user && ME.user.pending) || 0; b.hidden = !n; b.textContent = n; }
let gatePoll = null;
function renderGate() {
  clearInterval(gatePoll);
  const u = ME.user;
  let box;
  if (!u) box = ME.enabled
    ? `<a class="btn primary big" href="/auth/login">🔑 Отримати доступ</a><p class="hint">Увійдіть через Google — заявку отримає власник студії. Після схвалення відкриються всі функції.</p>`
    : `<p class="hint">Вхід через Google ще не налаштовано на сервері.</p>`;
  else if (u.status === 'blocked') box = `<div class="gstate bad">⛔ Доступ закрито</div><p class="hint">Власник студії закрив доступ для <b>${esc(u.email)}</b>.</p><button class="btn" id="gout">Вийти</button>`;
  else box = `<div class="gstate">⏳ Заявку надіслано</div><p class="hint">Ви увійшли як <b>${esc(u.email)}</b>. Власник студії скоро її розгляне — ця сторінка відкриється сама, щойно доступ буде надано.</p>
    <textarea class="field" id="gnote" maxlength="300" rows="2" placeholder="Напишіть кілька слів: хто ви і навіщо вам доступ (необов'язково)"></textarea>
    <div class="btns" style="justify-content:center"><button class="btn primary" id="gsend">Надіслати повідомлення</button><button class="btn" id="gout">Вийти</button></div>`;
  $('gate').innerHTML = `<div class="gwrap"><div class="gcard"><div class="glogo">${document.querySelector('.logo svg').outerHTML}<span>Hive<em>cast</em></span></div>
    <h1>Закрита <span>YouTube-студія</span> для творців</h1>
    <p class="gsub">Аналітика будь-якого каналу, рейтинг спільноти, чат авторів, озвучка тексту й завантаження відео — усе в одному місці. Доступ лише за запрошенням.</p>
    <div class="gfeat">${['🔍 Аналітика каналів', '♛ Топ каналів', '✉ Чат творців', '🎙 Озвучка', '⬆ Завантаження в YouTube'].map(f => `<span>${f}</span>`).join('')}</div>
    <div class="gbox">${box}</div><div class="gfoot"><a href="/privacy">Політика конфіденційності</a></div></div></div>`;
  if ($('gout')) $('gout').onclick = async () => { await fetch('/auth/logout', {method: 'POST'}); await loadMe(); };
  if ($('gsend')) $('gsend').onclick = async () => { try { await api('/api/access/note', {method: 'POST', body: JSON.stringify({text: $('gnote').value})}); toast('Повідомлення надіслано'); } catch (e) { toast(e.message); } };
  if (u && u.status === 'pending') gatePoll = setInterval(async () => { try { const d = await api('/api/me'); if (d.user && d.user.status === 'approved') location.reload(); } catch (e) {} }, 15000);
}
let STATS = null, STATS_T = 0, STATS_BUSY = false, busyTries = 0;
let cleanup = null;
let toastT;
function toast(t) { const e = $('toast'); e.textContent = t; e.classList.add('show'); clearTimeout(toastT); toastT = setTimeout(() => e.classList.remove('show'), 2800); }
async function api(url, opt) {
  const r = await fetch(url, opt);
  let d = {}; try { d = await r.json(); } catch (e) {}
  if (!r.ok) throw Object.assign(new Error(d.error || 'Помилка ' + r.status), {status: r.status});
  return d;
}
const COLORS = ['#ffd60a', '#ffb800', '#7ee0a0', '#7cc4ff', '#ff9bd0', '#c4a2ff', '#ff8f6b'];
function av(name, thumb, cls = '') {
  if (thumb) return `<div class="avatar ${cls}" style="background-image:url('${esc(thumb)}')"></div>`;
  let h = 0; for (const c of name || '?') h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return `<div class="avatar ${cls}" style="background:${COLORS[h % COLORS.length]}">${esc((name || '?')[0].toUpperCase())}</div>`;
}

/* ---------- дані ---------- */
async function loadMe() {
  try { ME = await api('/api/me'); } catch (e) {}
  const ok = isOK();
  document.querySelector('.shell').hidden = !ok; $('gate').hidden = ok;
  if (!ok) { renderGate(); return; }
  $('nav-admin').hidden = !ME.user.admin; setPend();
  const u = ME.user, box = $('me');
  if (u) {
    const name = u.email.split('@')[0];
    box.innerHTML = `<div class="who">${av(name)}<div><b>${esc(name)}</b><small>${u.channels.length} кан.</small></div></div><button class="btn sm" id="logout">Вийти</button>`;
    $('logout').onclick = async () => { await fetch('/auth/logout', {method: 'POST'}); STATS = null; CHAT = []; chatLast = 0; await loadMe(); route(); };
    $('top-r').innerHTML = '';
  } else {
    box.innerHTML = ME.enabled
      ? `<a class="btn primary" style="width:100%" href="/auth/login">Увійти через Google</a><p class="hint" style="margin:8px 4px 0;font-size:12px">Потрібно для статистики, чату й завантаження в YouTube. </p>`
      : `<p class="hint" style="font-size:12px">Вхід через Google ще не налаштовано на сервері.</p>`;
    $('top-r').innerHTML = '';
  }
  startChatLoop();
}
async function getStats(force) {
  if (!ME.user) return null;
  if (!force && STATS && Date.now() - STATS_T < 60000) return STATS;
  const d = await api('/api/stats'); STATS = d.channels; STATS_T = Date.now(); STATS_BUSY = !!d.refreshing;
  return STATS;
}
const uniq = chs => { const s = new Set(); return chs.filter(c => c.yt_id && !s.has(c.yt_id) && s.add(c.yt_id)); };
function aggHistory(chs, key) {
  const days = [...new Set(chs.flatMap(c => c.history.map(h => h.day)))].sort((a, b) => a - b);
  const last = {};
  return days.map(d => {
    chs.forEach(c => { const h = c.history.find(x => x.day === d); if (h) last[c.id] = h[key]; });
    return {day: d, v: chs.reduce((s, c) => s + (last[c.id] || 0), 0)};
  });
}
function delta7(pts) {
  if (pts.length < 2) return null;
  const l = pts[pts.length - 1], b = pts.find(p => p.day >= l.day - 7) || pts[0];
  return b.day === l.day ? null : l.v - b.v;
}
const dHtml = d => d === null ? '<span class="d">накопичуємо дані…</span>' : `<span class="d ${d > 0 ? 'up' : d < 0 ? 'down' : ''}">${d > 0 ? '▲ +' : d < 0 ? '▼ ' : ''}${nf.format(d)} за 7 днів</span>`;
function kpi(label, val, d, hot) { return `<div class="kpi ${hot ? 'hot' : ''}"><small>${label}</small><b>${val}</b>${d === undefined ? '' : dHtml(d)}</div>`; }

/* ---------- графік ---------- */
function chart(el, pts, unit, lab = dayLabel) {
  if (!pts.length) { el.innerHTML = '<div class="empty" style="padding:30px"><b>Поки немає даних</b>Графік зʼявиться після першого оновлення статистики.</div>'; return; }
  const W = 640, H = 220, L = 46, R = 14, T = 14, B = 26;
  let min = Math.min(...pts.map(p => p.v)), max = Math.max(...pts.map(p => p.v));
  if (min === max) { min = Math.max(0, min - 1); max = max + 1; }
  const pad = (max - min) * .12; min = Math.max(0, min - pad); max += pad;
  const x = i => L + (pts.length === 1 ? (W - L - R) / 2 : i * (W - L - R) / (pts.length - 1));
  const y = v => T + (1 - (v - min) / (max - min)) * (H - T - B);
  const line = pts.map((p, i) => (i ? 'L' : 'M') + x(i).toFixed(1) + ' ' + y(p.v).toFixed(1)).join(' ');
  const area = `${line} L${x(pts.length - 1)} ${H - B} L${x(0)} ${H - B}Z`;
  let g = '';
  for (let i = 0; i <= 3; i++) { const v = min + (max - min) * i / 3, yy = y(v); g += `<line class="grid" x1="${L}" x2="${W - R}" y1="${yy}" y2="${yy}"/><text x="${L - 8}" y="${yy + 4}" text-anchor="end">${cf.format(Math.round(v))}</text>`; }
  const gid = 'g' + Math.random().toString(36).slice(2, 7);
  el.innerHTML = `<svg class="ch" viewBox="0 0 ${W} ${H}"><defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffd60a" stop-opacity=".35"/><stop offset="1" stop-color="#ffd60a" stop-opacity="0"/></linearGradient></defs>${g}
    <path d="${area}" fill="url(#${gid})"/><path d="${line}" fill="none" stroke="#ffd60a" stroke-width="2.6" stroke-linejoin="round" stroke-linecap="round"/>
    <text x="${L}" y="${H - 6}">${lab(pts[0].day)}</text><text x="${W - R}" y="${H - 6}" text-anchor="end">${lab(pts[pts.length - 1].day)}</text>
    <line id="cl" y1="${T}" y2="${H - B}" stroke="#ffd60a" stroke-opacity=".4" style="display:none"/><circle id="cd" r="5" fill="#ffd60a" stroke="#000" stroke-width="2" ${pts.length === 1 ? `cx="${x(0)}" cy="${y(pts[0].v)}"` : 'style="display:none"'}/>
    <rect x="${L}" y="0" width="${W - L - R}" height="${H}" fill="transparent" id="ch-hit"/></svg><div class="tip" id="tip" style="display:none"></div>`;
  const svg = el.querySelector('svg'), tip = el.querySelector('#tip');
  el.querySelector('#ch-hit').onmousemove = e => {
    const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * W;
    let i = pts.length === 1 ? 0 : Math.round((px - L) / (W - L - R) * (pts.length - 1)); i = Math.max(0, Math.min(pts.length - 1, i));
    const cx = x(i), cy = y(pts[i].v);
    const cl = svg.querySelector('#cl'), cd = svg.querySelector('#cd');
    cl.style.display = cd.style.display = ''; cl.setAttribute('x1', cx); cl.setAttribute('x2', cx); cd.setAttribute('cx', cx); cd.setAttribute('cy', cy);
    tip.style.display = ''; tip.innerHTML = `<b>${nf.format(pts[i].v)}</b> ${unit} · ${lab(pts[i].day)}`;
    tip.style.left = (r.left - el.getBoundingClientRect().left + cx / W * r.width) + 'px'; tip.style.top = (r.top - el.getBoundingClientRect().top + cy / H * r.height) + 'px';
  };
  el.querySelector('#ch-hit').onmouseleave = () => { tip.style.display = 'none'; if (pts.length > 1) svg.querySelector('#cl').style.display = svg.querySelector('#cd').style.display = 'none'; };
}

/* ---------- спільні шматки UI ---------- */
function loginCard(what) {
  return `<section class="card"><div class="empty"><b>Увійдіть, щоб ${what}</b>${ME.enabled ? 'Вхід через Google — ми просимо лише доступ до завантаження відео та перегляду статистики вашого каналу.' : 'Вхід через Google ще не налаштовано на сервері.'}
    ${ME.enabled ? '<br><a class="btn primary" href="/auth/login">▶ Увійти через Google</a>' : ''}</div></section>`;
}
function topRows(top, mine, sort) {
  const val = {subs: 'Підписники', views: 'Перегляди', videos: 'Відео'};
  return `<div class="list"><div class="lrow head"><span>#</span><span>Канал</span><span class="v">${val[sort]}</span><span class="v hide-m">${sort === 'views' ? 'Підписники' : 'Перегляди'}</span><span class="v hide-m">${sort === 'videos' ? 'Підписники' : 'Відео'}</span></div>` +
    top.map((c, i) => {
      const f = (k) => k === 'subs' && c.hidden_subs ? '—' : nf.format(c[k]);
      const k2 = sort === 'views' ? 'subs' : 'views', k3 = sort === 'videos' ? 'subs' : 'videos';
      const vids = (c.top || []).length ? c.top.map(v => `<a class="vrow" href="https://www.youtube.com/watch?v=${esc(v.id)}" target="_blank" rel="noopener"><img src="${esc(v.thumb)}" alt="" loading="lazy"><span class="vt2"><b>${esc(v.title)}</b><small>${esc(v.at)}</small></span><span class="vv"><b>${nf.format(v.views)}</b><small>переглядів</small></span><span class="play">▶ Дивитись</span></a>`).join('')
        : '<p class="hint" style="padding:6px 4px">Найпопулярніші відео зʼявляться після наступного оновлення статистики каналу.</p>';
      return `<div class="citem ${mine.has(c.yt_id) ? 'mine' : ''}"><div class="lrow clk" tabindex="0">
        <span class="n ${i < 3 ? 'm' + (i + 1) : ''}">${i < 3 ? ['🥇', '🥈', '🥉'][i] : i + 1}</span>
        <span class="nm">${av(c.title, c.thumb)}<span style="min-width:0"><b>${esc(c.title)}</b><small>${esc(c.handle || '')}${mine.has(c.yt_id) ? ' · це ви' : ''} · <span class="chev">▸ топ-відео</span></small></span></span>
        <span class="v act">${f(sort)}</span><span class="v dim hide-m">${f(k2)}</span><span class="v dim hide-m">${f(k3)}</span></div>
        <div class="cvids" hidden><div class="cv-h"><b>🔥 Найпопулярніші відео каналу</b><a class="btn sm" href="https://www.youtube.com/channel/${esc(c.yt_id)}" target="_blank" rel="noopener">Відкрити канал ↗</a></div>${vids}</div></div>`;
    }).join('') + '</div>';
}
const videoRows = vs => `<div class="list"><div class="lrow head vid"><span></span><span>Відео</span><span class="v">Перегляди</span><span class="v hide-m">Лайки</span><span class="v hide-m">Коменти</span></div>` +
  vs.map(v => `<a class="lrow vid" href="https://www.youtube.com/watch?v=${esc(v.id)}" target="_blank" rel="noopener"><img src="${esc(v.thumb)}" alt="" loading="lazy"><span style="min-width:0"><b>${esc(v.title)}</b><small class="muted">${esc(v.at)}</small></span><span class="v act">${nf.format(v.views)}</span><span class="v dim hide-m">${nf.format(v.likes)}</span><span class="v dim hide-m">${nf.format(v.comments)}</span></a>`).join('') + '</div>';

/* ---------- розділи ---------- */
const VIEWS = {
  overview: {title: 'Огляд', async render(v) {
    v.innerHTML = '<div class="skel"></div><div class="kpis"><div class="skel"></div><div class="skel"></div><div class="skel"></div></div>';
    const [topD, st] = await Promise.all([api('/api/top?sort=subs'), getStats().catch(() => null)]);
    const chs = st ? uniq(st) : [], u = ME.user, t = topD.totals;
    const name = u ? u.email.split('@')[0] : '';
    let h = `<section class="hero"><div><h2>${u ? `Привіт, <span>${esc(name)}</span> 👋` : 'Твій канал. <span>Твій рій.</span>'}</h2>
      <p>${u ? 'Ваша аналітика, пошук чужих каналів, рейтинг спільноти й чат — усе в одному місці. Озвучка та завантаження відео — в інструментах.' : 'YouTube-студія для творців: аналітика каналу, аналітика будь-якого YouTube-каналу (перегляди по годинах, топ-відео, орієнтовний заробіток), рейтинг спільноти, чат та безкоштовна озвучка. Підключіть канал і побачите, де ви серед інших.'}</p></div>
      <div class="btns">${u ? '<a class="btn primary" href="#/tasks">📝 Дати план Claude</a><a class="btn" href="#/voice">🎙 Нова озвучка</a><a class="btn" href="#/upload">⬆ Завантажити відео</a>' : (ME.enabled ? '<a class="btn primary" href="/auth/login">▶ Підключити YouTube</a>' : '') + '<a class="btn" href="#/voice">🎙 Спробувати озвучку</a>'}</div></section>`;
    if (chs.length) {
      const S = chs.reduce((a, c) => ({subs: a.subs + c.subs, views: a.views + c.views, videos: a.videos + c.videos}), {subs: 0, views: 0, videos: 0});
      h += `<div class="kpis">${kpi('Підписники', fmt(S.subs), delta7(aggHistory(chs, 'subs')), 1)}${kpi('Перегляди', fmt(S.views), delta7(aggHistory(chs, 'views')))}${kpi('Відео', fmt(S.videos), delta7(aggHistory(chs, 'videos')))}${kpi('Каналів у вас', chs.length)}</div>
      <section class="card chart"><div class="sec-h"><h2>Ріст підписників</h2><a href="#/stats" class="btn sm">Уся статистика →</a></div><div id="c1"></div></section>`;
    } else {
      h += `<div class="kpis">${kpi('Каналів у спільноті', nf.format(t.channels))}${kpi('Авторів', nf.format(t.users))}${kpi('Підписників разом', fmt(t.subs), undefined, 1)}${kpi('Переглядів разом', fmt(t.views))}</div>`;
    }
    const mine = new Set(chs.map(c => c.yt_id));
    h += `<section class="card"><div class="pad" style="padding-bottom:6px"><div class="sec-h"><h2>♛ Топ каналів спільноти</h2><a href="#/top" class="btn sm">Весь рейтинг →</a></div></div>${topD.top.length ? topRows(topD.top.slice(0, 5), mine, 'subs') : '<div class="empty"><b>Рейтинг ще порожній</b>Станьте першим — підключіть свій канал YouTube.</div>'}</section>`;
    if (u && !chs.length) h += `<section class="card"><div class="empty"><b>Підключіть канал, щоб бачити статистику</b>Це займе кілька секунд.<br><a class="btn primary" href="#/channels">Мої канали →</a></div></section>`;
    v.innerHTML = h;
    if (chs.length) chart($('c1'), aggHistory(chs, 'subs'), 'підписників');
  }},

  stats: {title: 'Статистика YouTube', async render(v) {
    if (!ME.user) return v.innerHTML = loginCard('бачити статистику свого каналу');
    v.innerHTML = '<div class="skel"></div>';
    let st = await getStats();
    if (!st.length) return v.innerHTML = `<section class="card"><div class="empty"><b>Каналів ще немає</b>Підключіть канал YouTube, щоб побачити підписників, перегляди та останні відео.<br><a class="btn primary" href="#/channels">Підключити канал</a></div></section>`;
    let sel = 'all', metric = 'subs';
    const MET = {subs: ['Підписники', 'підписників'], views: ['Перегляди', 'переглядів'], videos: ['Відео', 'відео']};
    const draw = () => {
      const one = sel === 'all' ? null : st.find(c => c.id === sel);
      const list = one ? [one] : st;
      const ok = uniq(list);
      let h = `<div class="sec-h"><div class="tabs" id="chtabs">${st.length > 1 ? `<button data-c="all" class="${sel === 'all' ? 'on' : ''}">Усі канали</button>` : ''}${st.map(c => `<button data-c="${c.id}" class="${sel === c.id || st.length === 1 ? 'on' : ''}">${esc(c.title || c.label)}</button>`).join('')}</div></div>`;
      list.filter(c => c.err).forEach(c => {
        h += `<section class="card pad"><div class="sec-h"><b>${esc(c.title || c.label)}</b><span class="pill bad">статистика недоступна</span></div><p class="hint">${c.err === 'noscope'
          ? 'Цей канал підключено до додавання статистики. Підключіть його знову й дозвольте перегляд — і дані зʼявляться.' : esc(c.err)}</p><div class="btns"><a class="btn primary sm" href="/auth/login?re=${c.id}">Підключити знову</a></div></section>`;
      });
      if (!ok.length) { $('view').innerHTML = h; bind(); return; }
      const S = ok.reduce((a, c) => ({subs: a.subs + c.subs, views: a.views + c.views, videos: a.videos + c.videos}), {subs: 0, views: 0, videos: 0});
      h += `<div class="kpis">${['subs', 'views', 'videos'].map(k => kpi(MET[k][0], one && k === 'subs' && one.hidden_subs ? 'приховано' : fmt(S[k]), delta7(aggHistory(ok, k)), k === metric)).join('')}</div>
        <section class="card chart"><div class="sec-h"><h2>Динаміка</h2><div class="tabs" id="mtabs">${Object.entries(MET).map(([k, m]) => `<button data-m="${k}" class="${k === metric ? 'on' : ''}">${m[0]}</button>`).join('')}</div></div><div id="c2"></div>
        <p class="hint" style="margin-top:6px;font-size:12.5px">Історія накопичується з моменту підключення — YouTube не віддає минулі дні, тому ми робимо щоденний знімок.</p></section>`;
      if (one && !one.err) h += `<section class="card pad"><div class="sec-h"><div style="display:flex;gap:12px;align-items:center">${av(one.title, one.thumb, 'lg')}<div><b style="font-size:17px">${esc(one.title)}</b><div class="muted" style="font-size:13px">${esc(one.handle)} · оновлено ${ago(one.stats_t)}</div></div></div>
        <div class="btns"><button class="btn sm" id="rf">↻ Оновити</button><button class="btn sm" id="pub">${one.public ? '👁 Видно в рейтингу' : '🚫 Приховано з рейтингу'}</button></div></div></section>`;
      const vids = ok.flatMap(c => c.recent.map(r => ({...r}))).sort((a, b) => b.at.localeCompare(a.at)).slice(0, 12);
      if (vids.length) h += `<section class="card"><div class="pad" style="padding-bottom:6px"><h2>Останні відео</h2></div>${videoRows(vids)}</section>`;
      $('view').innerHTML = h; bind();
      if ($('c2')) chart($('c2'), aggHistory(ok, metric), MET[metric][1]);
    };
    const bind = () => {
      document.querySelectorAll('#chtabs [data-c]').forEach(b => b.onclick = () => { sel = b.dataset.c; draw(); });
      document.querySelectorAll('#mtabs [data-m]').forEach(b => b.onclick = () => { metric = b.dataset.m; draw(); });
      if ($('rf')) $('rf').onclick = async () => {
        $('rf').disabled = true;
        try { const r = await api('/api/stats/refresh?id=' + sel, {method: 'POST'}); if (r.error) toast(r.error); st = await getStats(true); toast('Оновлено'); } catch (e) { toast(e.message); }
        draw();
      };
      if ($('pub')) $('pub').onclick = async () => {
        const one = st.find(c => c.id === sel); one.public = !one.public;
        await api(`/api/channel/public?id=${sel}&v=${one.public ? 1 : 0}`, {method: 'POST'}); toast(one.public ? 'Канал показується в рейтингу' : 'Канал приховано з рейтингу'); draw();
      };
    };
    if (st.length === 1) sel = st[0].id;
    draw();
    if (STATS_BUSY && busyTries++ < 4) { const t = setTimeout(() => { if (curView() === 'stats') { STATS_T = 0; route(); } }, 6000); cleanup = () => clearTimeout(t); } else busyTries = 0;
  }},

  xstats: {title: 'Статистика X', async render(v) {
    if (!ME.user) return v.innerHTML = loginCard('бачити статистику свого акаунта X');
    v.innerHTML = '<div class="skel"></div>';
    let st = ((await api('/api/xstats')).channels) || [];
    if (!ME.xEnabled || !st.length) return v.innerHTML = `<section class="card"><div class="empty"><b>X ще не підключено</b>Підключіть акаунт X до каналу: «Мої канали» → «𝕏 Підключити X». Після цього тут зʼявляться підписники, покази, лайки й останні дописи.<br><a class="btn primary" href="#/channels">Мої канали</a></div></section>`;
    let sel = st.length === 1 ? st[0].id : 'all', metric = 'followers';
    const MET = {followers: ['Підписники', 'підписників'], impr: ['Покази (останні 20 дописів)', 'показів'], likes: ['Лайки (останні 20 дописів)', 'лайків'], posts: ['Дописи', 'дописів']};
    const sum = (list, k) => list.reduce((a, c) => a + (k === 'impr' || k === 'likes' ? c.recent.reduce((s, r) => s + r[k === 'impr' ? 'impr' : 'likes'], 0) : c[k] || 0), 0);
    const draw = () => {
      const one = sel === 'all' ? null : st.find(c => c.id === sel), list = one ? [one] : st;
      const ok = list.filter(c => !c.err || c.stats_t && (c.followers || c.history.length));
      let h = `<div class="sec-h"><div class="tabs" id="chtabs">${st.length > 1 ? `<button data-c="all" class="${sel === 'all' ? 'on' : ''}">Усі акаунти</button>` : ''}${st.map(c => `<button data-c="${c.id}" class="${sel === c.id ? 'on' : ''}">${esc(c.username ? '@' + c.username : c.label)}</button>`).join('')}</div></div>`;
      list.filter(c => c.err).forEach(c => { h += `<section class="card pad"><div class="sec-h"><b>${esc(c.label)}</b><span class="pill bad">помилка X</span></div><p class="hint">${esc(c.err)}</p><div class="btns"><a class="btn primary sm" href="/auth/x/login?id=${c.id}">Підключити X знову</a></div></section>`; });
      if (!ok.length) { $('view').innerHTML = h + (STATS_BUSY ? '<div class="skel"></div>' : ''); bind(); return; }
      h += `<div class="kpis">${Object.keys(MET).map(k => kpi(MET[k][0], fmt(sum(ok, k)), delta7(aggHistory(ok, k)), k === metric)).join('')}</div>
        <section class="card chart"><div class="sec-h"><h2>Динаміка</h2><div class="tabs" id="mtabs">${Object.entries(MET).map(([k, m]) => `<button data-m="${k}" class="${k === metric ? 'on' : ''}">${m[0].replace(/ \(.*/, '')}</button>`).join('')}</div></div><div id="c2"></div>
        <p class="hint" style="margin-top:6px;font-size:12.5px">Історія накопичується зі щоденних знімків від моменту підключення. Покази й лайки рахуються по останніх 20 дописах.</p></section>`;
      if (one && !one.err) h += `<section class="card pad"><div class="sec-h"><div style="display:flex;gap:12px;align-items:center">${av(one.title || one.username, one.thumb, 'lg')}<div><b style="font-size:17px">${esc(one.title)}</b><div class="muted" style="font-size:13px">@${esc(one.username)} · підписок ${nf.format(one.following)} · оновлено ${ago(one.stats_t)}</div></div></div>
        <div class="btns"><button class="btn sm" id="rf">↻ Оновити</button></div></div></section>`;
      const posts = ok.flatMap(c => c.recent.map(r => ({...r, u: c.username}))).sort((a, b) => b.at.localeCompare(a.at)).slice(0, 20);
      if (posts.length) h += `<section class="card"><div class="pad" style="padding-bottom:6px"><h2>Останні дописи</h2></div><div class="list"><div class="lrow head vid"><span></span><span>Допис</span><span class="v">Покази</span><span class="v hide-m">Лайки</span><span class="v hide-m">Репости</span></div>` +
        posts.map(r => `<a class="lrow vid" href="https://x.com/${esc(r.u || 'i')}/status/${esc(r.id)}" target="_blank" rel="noopener"><span>𝕏</span><span style="min-width:0"><b>${esc(r.text)}</b><small class="muted">${esc(r.at)}</small></span><span class="v act">${nf.format(r.impr)}</span><span class="v dim hide-m">${nf.format(r.likes)}</span><span class="v dim hide-m">${nf.format(r.reposts)}</span></a>`).join('') + '</div></section>';
      $('view').innerHTML = h; bind();
      if ($('c2')) chart($('c2'), aggHistory(ok, metric), MET[metric][1]);
    };
    const bind = () => {
      document.querySelectorAll('#chtabs [data-c]').forEach(b => b.onclick = () => { sel = b.dataset.c; draw(); });
      document.querySelectorAll('#mtabs [data-m]').forEach(b => b.onclick = () => { metric = b.dataset.m; draw(); });
      if ($('rf')) $('rf').onclick = async () => {
        $('rf').disabled = true;
        try { const r = await api('/api/xstats/refresh?id=' + sel, {method: 'POST'}); if (r.error) toast(r.error); else toast('Оновлено'); st = (await api('/api/xstats')).channels; } catch (e) { toast(e.message); }
        draw();
      };
    };
    draw();
    const wait = (await api('/api/xstats')).refreshing;
    if (wait && busyTries++ < 4) { const t = setTimeout(() => { if (curView() === 'xstats') route(); }, 6000); cleanup = () => clearTimeout(t); } else busyTries = 0;
  }},

  top: {title: 'Топ каналів', async render(v) {
    let sort = 'subs', plat = 'yt', xsort = 'followers';
    const mineSet = async () => new Set(uniq((await getStats().catch(() => null)) || []).map(c => c.yt_id));
    const mine = await mineSet();
    const mineX = new Set(ME.user ? ME.user.channels.filter(c => c.x).map(c => c.x.toLowerCase()) : []);
    const switcher = () => `<div class="sec-h"><div class="tabs" id="plat"><button data-p="yt" class="${plat === 'yt' ? 'on' : ''}">▶ YouTube</button><button data-p="x" class="${plat === 'x' ? 'on' : ''}">𝕏 X</button></div></div>`;
    const bindPlat = () => document.querySelectorAll('#plat [data-p]').forEach(b => b.onclick = () => { plat = b.dataset.p; draw(); });
    const drawX = async () => {
      const d = await api('/api/xtop?sort=' + xsort), t = d.totals;
      const SORTS = [['followers', 'Підписники'], ['impr', 'Покази'], ['likes', 'Лайки'], ['posts', 'Дописи']];
      v.innerHTML = switcher() + `<div class="kpis">${kpi('Акаунтів у рейтингу', nf.format(t.accounts))}${kpi('Підписників разом', fmt(t.followers), undefined, 1)}${kpi('Показів разом', fmt(t.impr))}${kpi('Лайків разом', fmt(t.likes))}</div>
        <section class="card"><div class="pad" style="padding-bottom:10px"><div class="sec-h"><h2>♛ Рейтинг акаунтів X</h2><div class="tabs" id="st">${SORTS.map(([k, n]) => `<button data-s="${k}" class="${k === xsort ? 'on' : ''}">${n}</button>`).join('')}</div></div></div>
        ${d.top.length ? `<div class="list"><div class="lrow head"><span class="n">#</span><span>Акаунт</span><span class="v">${SORTS.find(x => x[0] === xsort)[1]}</span><span class="v hide-m">Підписники</span><span class="v hide-m">Дописи</span></div>` +
          d.top.map((c, i) => `<a class="lrow ${mineX.has((c.username || '').toLowerCase()) ? 'me' : ''}" href="https://x.com/${esc(c.username)}" target="_blank" rel="noopener"><span class="n ${i < 3 ? 'm' + (i + 1) : ''}">${i + 1}</span><span class="nm">${av(c.name || c.username, c.thumb)}<span style="min-width:0"><b>${esc(c.name || c.username)}</b><small>@${esc(c.username)}</small></span></span><span class="v act">${nf.format(c[xsort] || 0)}</span><span class="v dim hide-m">${nf.format(c.followers)}</span><span class="v dim hide-m">${nf.format(c.posts)}</span></a>`).join('') + '</div>'
          : `<div class="empty"><b>Тут поки порожньо</b>Підключіть свій X до каналу в «Мої канали» — і ви будете в рейтингу.${ME.user ? '<br><a class="btn primary" href="#/channels">Мої канали</a>' : ''}</div>`}</section>
        <p class="hint">У рейтингу лише публічні дані акаунтів X, підключених до Hivecast. Покази й лайки рахуються по останніх 20 дописах. Приховати канал із рейтингу можна на вкладці «Статистика YouTube» («Видно в рейтингу»): це працює для обох платформ.</p>`;
      bindPlat();
      document.querySelectorAll('#st [data-s]').forEach(b => b.onclick = () => { xsort = b.dataset.s; draw(); });
    };
    const draw = async () => {
      if (plat === 'x') return drawX();
      const d = await api('/api/top?sort=' + sort), t = d.totals;
      v.innerHTML = switcher() + `<div class="kpis">${kpi('Каналів у рейтингу', nf.format(t.channels))}${kpi('Підписників разом', fmt(t.subs), undefined, 1)}${kpi('Переглядів разом', fmt(t.views))}${kpi('Відео разом', fmt(t.videos))}</div>
        <section class="card"><div class="pad" style="padding-bottom:10px"><div class="sec-h"><h2>♛ Рейтинг каналів спільноти</h2><div class="tabs" id="st">${[['subs', 'Підписники'], ['views', 'Перегляди'], ['videos', 'Відео']].map(([k, n]) => `<button data-s="${k}" class="${k === sort ? 'on' : ''}">${n}</button>`).join('')}</div></div></div>
        ${d.top.length ? topRows(d.top, mine, sort) : `<div class="empty"><b>Тут поки порожньо</b>Підключіть свій YouTube-канал — і ви будете першим у рейтингу.${ME.user ? '<br><a class="btn primary" href="#/channels">Підключити канал</a>' : (ME.enabled ? '<br><a class="btn primary" href="/auth/login">Увійти через Google</a>' : '')}</div>`}</section>
        <p class="hint">У рейтингу — лише публічні дані каналів, підключених до Hivecast. Свій канал можна сховати в розділі «Статистика YouTube».</p>`;
      bindPlat();
      document.querySelectorAll('#st [data-s]').forEach(b => b.onclick = () => { sort = b.dataset.s; draw(); });
    };
    await draw();
  }},

  chat: {title: 'Чат спільноти', async render(v) {
    if (!ME.user) return v.innerHTML = loginCard('писати в чат спільноти');
    $('view').classList.add('chatmode');
    v.innerHTML = `<section class="card chat"><div class="msgs" id="msgs"></div><form class="cform" id="cf"><input class="field" id="ci" maxlength="500" autocomplete="off" placeholder="Напишіть повідомлення авторам…"><button class="btn primary" id="cs">Надіслати</button></form></section>`;
    unread = 0; renderBadge(); drawMsgs(true);
    $('cf').onsubmit = async e => {
      e.preventDefault(); const t = $('ci').value.trim(); if (!t) return;
      $('ci').value = '';
      try { await api('/api/chat', {method: 'POST', body: JSON.stringify({text: t})}); await pollChat(); } catch (er) { toast(er.message); $('ci').value = t; }
    };
    $('ci').focus();
    cleanup = () => $('view').classList.remove('chatmode');
    pollChat();
  }},

  analytics: {title: 'Аналітика каналів', render: v => mountAnalytics(v)},

  admin: {title: 'Доступ до сайту', async render(v) {
    if (!ME.user.admin) return v.innerHTML = '<section class="card"><div class="empty"><b>Лише для власника</b></div></section>';
    const draw = async () => {
      const us = (await api('/api/admin/users')).users;
      const grp = (st, title, hint) => { const a = us.filter(u => (u.admin ? 'approved' : u.status) === st); return `<section class="card"><div class="pad" style="padding-bottom:6px"><div class="sec-h"><h2>${title} <span class="muted">${a.length}</span></h2></div>${hint && !a.length ? `<p class="hint">${hint}</p>` : ''}</div>${a.map(u => `<div class="urow" data-id="${esc(u.id)}">${av(u.email)}<div class="ut"><b>${esc(u.email)}${u.admin ? ' <span class="pill ok">власник</span>' : ''}</b><small>${new Date(u.at * 1000).toLocaleDateString('uk')} · каналів: ${u.channels}</small>${u.note ? `<p class="note">«${esc(u.note)}»</p>` : ''}</div>
        <div class="btns">${u.admin ? '' : (st === 'pending' ? '<button class="btn primary sm" data-a="approve">✅ Дозволити</button><button class="btn sm danger" data-a="block">✖ Відхилити</button>' : st === 'approved' ? '<button class="btn sm danger" data-a="block">Закрити доступ</button>' : '<button class="btn sm" data-a="approve">Відновити</button>') + '<button class="btn sm danger" data-a="delete" title="Видалити назавжди">🗑</button>'}</div></div>`).join('')}</section>`; };
      v.innerHTML = `<p class="hint">Люди натискають «Отримати доступ», входять через Google, і їхня заявка зʼявляється тут. Доки ви не натиснете «Дозволити», вони нічого на сайті не бачать.</p>` +
        grp('pending', '⏳ Нові заявки', 'Нових заявок немає.') + grp('approved', '✅ Мають доступ') + grp('blocked', '⛔ Доступ закрито');
      v.querySelectorAll('[data-a]').forEach(b => b.onclick = async () => {
        const id = b.closest('[data-id]').dataset.id, a = b.dataset.a;
        if (a === 'delete' && !confirm('Видалити користувача, його канали та ключі назавжди?')) return;
        try { await api(`/api/admin/user?id=${encodeURIComponent(id)}&action=${a}`, {method: 'POST'}); const d = await api('/api/me'); ME.user.pending = d.user.pending; setPend(); toast('Готово'); draw(); } catch (e) { toast(e.message); }
      });
    };
    await draw();
  }},

  tasks: {title: 'Графік задач', async render(v) {
    if (!ME.user) return v.innerHTML = loginCard('вести графік задач');
    await mountTasks(v);
  }},

  voice: {title: 'Озвучка тексту', render: v => mountVoice(v)},
  upload: {title: 'Завантаження в YouTube', render: v => mountUpload(v)},

  channels: {title: 'Мої канали', async render(v) {
    if (!ME.user) return v.innerHTML = loginCard('підключати канали YouTube');
    const st = (await getStats().catch(() => [])) || [];
    const by = Object.fromEntries(st.map(c => [c.id, c]));
    const n = ME.user.channels.length;
    v.innerHTML = `<section class="card pad"><div class="sec-h"><h2>Як це працює</h2></div><ol class="steps"><li>Додайте канал — можна з <b>будь-якого</b> Google-акаунта, скільки завгодно каналів.</li><li>Кожен канал отримує <b>власний ключ</b>.</li><li>Скрипт (наприклад, Cloud Voicer) з ключем каналу завантажує відео <b>саме на цей канал</b> — нічого не переплутається.</li></ol></section>` +
      (ME.user.channels.map((c, i) => { const s = by[c.id] || {}; return `<section class="card ch-card" data-id="${c.id}">
        <div class="ch-head">${av(s.title || c.label, s.thumb, 'lg')}<div class="t"><b>${esc(c.label)}</b><div class="muted" style="font-size:13px">${esc(s.title || 'канал ще не визначено')} ${s.handle ? '· ' + esc(s.handle) : ''}</div>
          ${c.google ? `<span class="gtag">🔗 ${esc(c.google)}</span>` : ''}</div>
        <span class="pill ${c.connected ? 'ok' : 'bad'}">${c.connected ? '✓ підключено' : '⚠ не підключено'}</span></div>
        <div class="keybox"><small>🔑 Ключ каналу «${esc(c.label)}» — завантажує відео лише на цей канал</small><div class="keyrow"><input class="field" readonly value="${esc(c.key)}" onclick="this.select()"></div></div>
        <div class="btns"><button class="btn sm" data-a="copy">Копіювати ключ</button><button class="btn sm" data-a="reset">Новий ключ</button><button class="btn sm" data-a="ren">Перейменувати</button><a class="btn sm" href="/auth/login?re=${c.id}">Підключити знову</a>${ME.xEnabled ? (c.x ? `<button class="btn sm" data-a="xoff" title="Відключити X">𝕏 @${esc(c.x)} ✓ відключити</button>` : `<a class="btn sm" href="/auth/x/login?id=${c.id}">𝕏 Підключити X</a>`) : ''}<button class="btn sm danger" data-a="del">Видалити</button></div></section>`; }).join('') ||
      `<section class="card"><div class="empty"><b>Ще немає каналів</b>Додайте перший канал нижче.</div></section>`) +
      `<section class="card pad"><h2>＋ Додати ще один канал</h2><label>Назва для себе<input id="nl" class="field" placeholder="Наприклад: Little Lantern (EN)"></label>
      <p class="hint">Після натискання відкриється вікно Google. Щоб підключити канал з <b>іншого акаунта</b>, натисніть «Використати інший акаунт» (або виберіть потрібний зі списку). Якщо в акаунта кілька каналів — оберіть потрібний у Google. Ми просимо лише дозвіл завантажувати відео та бачити статистику. <a href="/privacy">Політика конфіденційності</a></p><div class="btns"><button class="btn primary" id="add">Додати канал</button></div></section>`;
    v.querySelectorAll('[data-a]').forEach(b => b.onclick = async () => {
      const id = b.closest('[data-id]').dataset.id, c = ME.user.channels.find(x => x.id === id);
      if (b.dataset.a === 'copy') { navigator.clipboard.writeText(c.key); b.textContent = 'Скопійовано ✓'; }
      if (b.dataset.a === 'reset' && confirm('Старий ключ цього каналу перестане працювати. Продовжити?')) { await api('/api/channel/reset?id=' + id, {method: 'POST'}); await loadMe(); route(); }
      if (b.dataset.a === 'ren') { const nn = prompt('Нова назва каналу', c.label); if (nn && nn.trim()) { await api('/api/channel/rename?id=' + id + '&label=' + encodeURIComponent(nn.trim()), {method: 'POST'}); STATS = null; await loadMe(); route(); } }
      if (b.dataset.a === 'xoff' && confirm('Відключити X від каналу «' + c.label + '»?')) { await api('/api/channel/x/disconnect?id=' + id, {method: 'POST'}); await loadMe(); route(); }
      if (b.dataset.a === 'del' && confirm('Видалити канал «' + c.label + '» і його ключ?')) { await api('/api/channel/delete?id=' + id, {method: 'POST'}); STATS = null; await loadMe(); route(); }
    });
    $('add').onclick = () => { const l = $('nl').value.trim(); if (!l) { $('nl').focus(); return; } location.href = '/auth/login?add=1&label=' + encodeURIComponent(l); };
  }}
};

/* ---------- чат: опитування ---------- */
let CHAT = [], chatLast = 0, unread = 0, chatTimer = null, chatBusy = false;
function renderBadge() { const b = $('unread'); b.hidden = !unread; b.textContent = unread > 99 ? '99+' : unread; }
function drawMsgs(scroll) {
  const box = $('msgs'); if (!box) return;
  const near = box.scrollHeight - box.scrollTop - box.clientHeight < 120;
  let prev = -1, h = '';
  CHAT.forEach(m => {
    const d = Math.floor(m.at / 86400);
    if (d !== prev) { h += `<div class="daysep">${dayLabel(d)}</div>`; prev = d; }
    h += `<div class="msg ${m.me ? 'mine' : ''}">${m.me ? '' : av(m.nick)}<div class="bub"><div class="nk">${m.me ? 'Ви' : esc(m.nick)}<small>${hhmm(m.at)}</small></div><div class="tx">${esc(m.text)}</div></div></div>`;
  });
  box.innerHTML = h || '<div class="empty"><b>Тут ще тихо</b>Напишіть перше повідомлення 👋</div>';
  if (scroll || near) box.scrollTop = box.scrollHeight;
}
async function pollChat() {
  if (!ME.user || chatBusy) return; chatBusy = true;
  try {
    const d = await api('/api/chat?after=' + chatLast);
    if (d.messages.length) {
      const first = !chatLast;
      CHAT.push(...d.messages); CHAT = CHAT.slice(-300); chatLast = CHAT[CHAT.length - 1].id;
      if (curView() === 'chat') drawMsgs(false);
      else if (!first) { unread += d.messages.filter(m => !m.me).length; renderBadge(); }
    }
  } catch (e) {} finally { chatBusy = false; }
}
function startChatLoop() {
  clearTimeout(chatTimer);
  if (!ME.user) return;
  const tick = async () => { await pollChat(); chatTimer = setTimeout(tick, document.hidden ? 60000 : curView() === 'chat' ? 4000 : 25000); };
  tick();
}

/* ---------- озвучка ---------- */
let allVoices = [], audio = null, lastUrl = null, lastBlob = null, lastKey = '', baseName = '';
const LANGS = {'en-US': 'English (US)', 'de-DE': 'Deutsch', 'fr-FR': 'Français', 'es-ES': 'Español'};
const SILENT = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQAAAAA=';
async function mountVoice(v) {
  v.appendChild($('t-voice').content.cloneNode(true));
  const fillVoices = () => { const l = $('lang').value; $('voice').innerHTML = allVoices.filter(x => x.lang === l).map(x => `<option value="${esc(x.id)}">${esc(x.name)} (${x.gender === 'Female' ? 'жін.' : 'чол.'})</option>`).join(''); };
  $('lang').innerHTML = Object.entries(LANGS).map(([k, n]) => `<option value="${k}">${n}</option>`).join('');
  $('lang').onchange = fillVoices;
  (async () => { try { if (!allVoices.length) allVoices = await (await fetch('/api/voices')).json(); fillVoices(); } catch (e) { $('voice').innerHTML = '<option>Не вдалося завантажити голоси</option>'; } })();
  [['rate', 'rv'], ['pitch', 'pv'], ['vol', 'vv']].forEach(([a, b]) => $(a).oninput = () => { $(b).textContent = (+$(a).value).toFixed(1); if (audio) audio.volume = +$('vol').value; });
  $('text').oninput = () => { $('cnt').textContent = $('text').value.length; baseName = ''; }; $('text').oninput();
  async function generate() {
    const text = $('text').value.trim(); if (!text) return null;
    const params = {text, voice: $('voice').value, rate: Math.round(($('rate').value - 1) * 100), pitch: Math.round(($('pitch').value - 1) * 50)};
    const key = JSON.stringify(params);
    if (lastBlob && lastKey === key) return lastBlob;
    $('play').disabled = $('dl').disabled = true; $('play').textContent = 'Генерація…';
    try {
      const r = await fetch('/api/tts', {method: 'POST', body: JSON.stringify(params)});
      if (!r.ok) throw new Error(await r.text());
      lastBlob = await r.blob(); lastKey = key; return lastBlob;
    } catch (e) { toast('Помилка: ' + e.message); return null; }
    finally { if ($('play')) { $('play').disabled = $('dl').disabled = false; $('play').textContent = '▶ Озвучити'; } }
  }
  $('play').onclick = async () => {
    if (audio) audio.pause();
    audio = new Audio(SILENT); audio.play().catch(() => {});  // Safari: розблокувати відтворення в кліку
    const b = await generate(); if (!b) return;
    if (lastUrl) URL.revokeObjectURL(lastUrl);
    lastUrl = URL.createObjectURL(b); audio.src = lastUrl; audio.volume = +$('vol').value;
    audio.onplay = () => $('wave') && $('wave').classList.add('on');
    audio.onpause = audio.onended = () => $('wave') && $('wave').classList.remove('on');
    audio.play().catch(e => toast('Не вдалося відтворити: ' + e.message));
  };
  $('dl').onclick = async () => { const b = await generate(); if (!b) return; const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = (baseName ? baseName + ' ' : '') + 'озвучка.mp3'; a.click(); };
  $('pause').onclick = () => { if (!audio) return; if (audio.paused) { audio.play(); $('pause').textContent = 'Пауза'; } else { audio.pause(); $('pause').textContent = 'Продовжити'; } };
  $('stop').onclick = () => { if (audio) { audio.pause(); audio.currentTime = 0; } $('pause').textContent = 'Пауза'; };
  $('clear').onclick = () => { if (audio) { audio.pause(); audio.currentTime = 0; } $('text').value = ''; $('text').oninput(); $('pause').textContent = 'Пауза'; $('text').focus(); };
  const loadScript = src => new Promise((ok, err) => { const e = document.createElement('script'); e.src = src; e.onload = ok; e.onerror = () => err(new Error('Не вдалося завантажити модуль читання файлу')); document.head.appendChild(e); });
  async function readFileText(f) {
    const ext = (f.name.split('.').pop() || '').toLowerCase();
    if (ext === 'docx') { if (!window.mammoth) await loadScript('https://cdn.jsdelivr.net/npm/mammoth@1.8.0/mammoth.browser.min.js'); return (await mammoth.extractRawText({arrayBuffer: await f.arrayBuffer()})).value; }
    if (ext === 'pdf') {
      if (!window.pdfjsLib) await loadScript('https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.min.js');
      pdfjsLib.GlobalWorkerOptions.workerSrc = 'https://cdn.jsdelivr.net/npm/pdfjs-dist@3.11.174/build/pdf.worker.min.js';
      const pdf = await pdfjsLib.getDocument({data: await f.arrayBuffer()}).promise; let out = '';
      for (let i = 1; i <= pdf.numPages; i++) { const c = await (await pdf.getPage(i)).getTextContent(); out += c.items.map(x => x.str).join(' ') + '\n'; }
      return out;
    }
    return (await f.text()).replace(/^﻿/, '');
  }
  async function loadFile(f) {
    if (!f) return;
    try {
      const t = (await readFileText(f)).trim(); if (!t) { toast('У файлі не знайдено тексту'); return; }
      $('text').value = t; $('text').oninput(); baseName = f.name.replace(/\.[^.]+$/, ''); $('play').click();
    } catch (e) { toast('Не вдалося прочитати файл: ' + e.message); }
  }
  $('file').onclick = () => $('fin').click();
  $('fin').onchange = e => { loadFile(e.target.files[0]); e.target.value = ''; };
  const dov = e => e.preventDefault(), dd = e => { e.preventDefault(); loadFile(e.dataTransfer.files[0]); };
  document.addEventListener('dragover', dov); document.addEventListener('drop', dd);
  cleanup = () => { document.removeEventListener('dragover', dov); document.removeEventListener('drop', dd); if (audio) audio.pause(); };
}

/* ---------- завантаження в YouTube ---------- */
function mountUpload(v) {
  if (!ME.user) return v.innerHTML = loginCard('завантажувати відео на свій канал');
  const chs = ME.user.channels.filter(c => c.connected);
  if (!chs.length) return v.innerHTML = `<section class="card"><div class="empty"><b>Немає підключених каналів</b>Підключіть канал YouTube, щоб завантажувати відео.<br><a class="btn primary" href="#/channels">Мої канали</a></div></section>`;
  v.appendChild($('t-upload').content.cloneNode(true));
  $('yt-ch').innerHTML = chs.map(c => `<option value="${c.id}">${esc(c.label)}${c.google ? ' — ' + esc(c.google) : ''}</option>`).join('');
  const xSync = () => { const c = chs.find(x => x.id === $('yt-ch').value); const on = !!(c && c.x && ME.xEnabled);
    $('x-box').hidden = !on; $('x-go').hidden = !on; if (on) $('x-who').textContent = '(@' + c.x + ')'; else $('x-on').checked = false; };
  $('yt-ch').onchange = xSync; $('x-on').onchange = xSync; xSync();
  $('yt-thumb').onchange = e => { const f = e.target.files[0], p = $('yt-tp');
    if (!f) { p.style.backgroundImage = ''; p.innerHTML = '<span>Превʼю<br><small>16:9</small></span>'; return; }
    if (f.size > 2 * 1024 * 1024) { toast('Превʼю більше 2 МБ'); e.target.value = ''; return; }
    p.innerHTML = ''; p.style.backgroundImage = `url(${URL.createObjectURL(f)})`; };
  async function ytUpload(f) {
    const id = Array.from(crypto.getRandomValues(new Uint8Array(16))).map(b => b.toString(16).padStart(2, '0')).join('');
    const CH = 8 * 1024 * 1024, total = Math.ceil(f.size / CH) || 1;
    for (let i = 0; i < total; i++) {
      $('yt-st').textContent = '⬆ Завантаження на сервер… ' + Math.round(i / total * 100) + '%'; $('yt-prog').firstElementChild.style.width = (i / total * 50) + '%';
      let ok = false, err = '';
      for (let a = 0; a < 3 && !ok; a++) {
        try {
          const r = await fetch('/api/up?id=' + id + '&i=' + i, {method: 'POST', body: f.slice(i * CH, (i + 1) * CH), headers: {'Content-Type': 'application/octet-stream'}});
          if (r.ok) ok = true; else { const t = await r.text(); err = t.trim().startsWith('<') ? 'Збій сервера' : t.slice(0, 200); }
        } catch (e) { err = e.message; }
        if (!ok) await new Promise(x => setTimeout(x, 1500));
      }
      if (!ok) throw new Error('Не вдалося завантажити файл: ' + err);
    }
    return id;
  }
  $('yt-go').onclick = async () => {
    const f = $('yt-file').files[0], title = $('yt-title').value.trim();
    if (!f) { $('yt-st').textContent = 'Оберіть відеофайл'; return; }
    if (!title) { $('yt-st').textContent = 'Вкажіть заголовок'; return; }
    $('yt-go').disabled = true; $('yt-prog').hidden = false;
    try {
      const up = await ytUpload(f), tf = $('yt-thumb').files[0];
      const thumb = tf ? await ytUpload(tf) : '';
      const q = new URLSearchParams({up, title, channel: $('yt-ch').value, description: $('yt-desc').value, privacy: $('yt-priv').value});
      if (thumb) q.set('thumb', thumb);
      if ($('x-on').checked) { q.set('x', '1'); if ($('x-text').value.trim()) q.set('xtext', $('x-text').value.trim()); }
      if ($('yt-at').value) q.set('publishAt', new Date($('yt-at').value).toISOString());
      const d = await api('/api/publish?' + q, {method: 'POST'});
      for (;;) {
        await new Promise(x => setTimeout(x, 3000));
        const s = await api('/api/job?id=' + d.job);
        if (s.status === 'error') throw new Error(s.error);
        if (s.status === 'done') { $('yt-prog').firstElementChild.style.width = '100%'; $('yt-st').innerHTML = (s.warn ? '⚠ ' + esc(s.warn) + '<br>' : '') + (s.xwarn ? '⚠ ' + esc(s.xwarn) + '<br>' : '') + '✅ Завантажено: <a target="_blank" rel="noopener" href="https://studio.youtube.com/video/' + esc(s.video) + '/edit">відкрити в YouTube Studio</a>' + (s.x ? ' · <a target="_blank" rel="noopener" href="' + esc(s.x) + '">допис у X</a>' : ''); STATS_T = 0; break; }
        $('yt-prog').firstElementChild.style.width = (50 + (s.progress || 0) * 50) + '%';
        $('yt-st').textContent = '⏳ Відправка в YouTube… ' + Math.round((s.progress || 0) * 100) + '%';
      }
    } catch (e) { $('yt-st').textContent = '❌ ' + e.message; }
    finally { $('yt-go').disabled = false; }
  };
  $('x-go').onclick = async () => {
    const f = $('yt-file').files[0], text = $('x-text').value.trim();
    if (!f) { $('yt-st').textContent = 'Оберіть відеофайл'; return; }
    if (!text) { $('yt-st').textContent = 'Напишіть текст допису в X'; $('x-text').focus(); return; }
    $('x-go').disabled = $('yt-go').disabled = true; $('yt-prog').hidden = false;
    try {
      const up = await ytUpload(f);
      const q = new URLSearchParams({up, channel: $('yt-ch').value, xtext: text});
      if ($('x-link').value.trim()) q.set('link', $('x-link').value.trim());
      const d = await api('/api/xpost?' + q, {method: 'POST'});
      for (;;) {
        await new Promise(x => setTimeout(x, 3000));
        const s = await api('/api/job?id=' + d.job);
        if (s.status === 'error') throw new Error(s.error);
        if (s.status === 'done') { $('yt-prog').firstElementChild.style.width = '100%'; $('yt-st').innerHTML = '✅ Опубліковано в X' + (s.x ? ': <a target="_blank" rel="noopener" href="' + esc(s.x) + '">відкрити допис</a>' : ''); break; }
        $('yt-prog').firstElementChild.style.width = (50 + (s.progress || 0) * 50) + '%';
        $('yt-st').textContent = '⏳ Відправка в X… ' + Math.round((s.progress || 0) * 100) + '%';
      }
    } catch (e) { $('yt-st').textContent = '❌ ' + e.message; }
    finally { $('x-go').disabled = $('yt-go').disabled = false; }
  };
}

/* ---------- графік задач ---------- */
const TASK_STATUS_LABEL = {plan: 'план', done: 'готово', failed: 'не вийшло', skipped: 'пропущено'};
const fmtLocalDate = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
async function mountTasks(v) {
  const todayStr = fmtLocalDate(new Date());
  let selected = todayStr;
  v.innerHTML = `<section class="card"><form class="planbox" id="pl-form"><h2>📝 План для Claude</h2>
      <textarea class="field" id="pl-text" maxlength="2000" required placeholder="Напишіть своїми словами, що зробити і коли. Наприклад: о 18:00 зроби відео Rulemo FR і виклади"></textarea>
      <button class="btn primary" type="submit">Надіслати</button>
      <p class="hint">Claude прочитає план, коли ваш компʼютер увімкнений і Claude на ньому запущений. Відповідь зʼявиться під задачею.</p></form></section>
    <section class="card" style="margin-top:16px"><div class="daystrip" id="ts-days"></div></section>
    <section class="card" style="margin-top:16px"><div class="sec-h pad" style="padding-bottom:6px"><h2 id="ts-daytitle"></h2><span class="muted" id="ts-prog" style="font-size:13px"></span></div><div id="ts-list"></div></section>
    <section class="card" style="margin-top:16px"><div class="pad" style="padding-bottom:0"><h2>Додати задачу</h2></div>
      <form class="taskform" id="ts-form">
        <input class="full" id="tf-title" placeholder="Назва задачі (напр. Рендер + публікація: curveL, FR)" required>
        <input id="tf-date" type="date" required>
        <input id="tf-time" type="time" placeholder="Година">
        <div class="full" id="tf-project-chips" style="display:flex;gap:6px;flex-wrap:wrap"></div>
        <input class="full" id="tf-project" list="ts-projects" placeholder="Проєкт">
        <datalist id="ts-projects"></datalist>
        <textarea id="tf-action" placeholder="Деталі / що саме зробити"></textarea>
        <button class="btn primary full" type="submit">Додати</button>
      </form></section>`;

  async function loadProjects() {
    try {
      const projects = (await api('/api/tasks/projects')).projects || [];
      $('ts-projects').innerHTML = projects.map(p => `<option value="${esc(p)}">`).join('');
      $('tf-project-chips').innerHTML = projects.slice(0, 4).map(p => `<button type="button" class="btn sm" data-p="${esc(p)}">${esc(p)}</button>`).join('');
      $('tf-project-chips').querySelectorAll('[data-p]').forEach(b => b.onclick = () => { $('tf-project').value = b.dataset.p; });
    } catch (e) {}
  }
  loadProjects();

  const dayList = () => { const s = new Date(todayStr + 'T00:00:00'); s.setDate(s.getDate() - 2);
    return Array.from({length: 14}, (_, i) => { const d = new Date(s); d.setDate(d.getDate() + i); return d; }); };
  const fmtD = fmtLocalDate;
  const dow = d => ['нд', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'][d.getDay()];

  async function drawDays() {
    const days = dayList(), from = fmtD(days[0]), to = fmtD(days[days.length - 1]);
    const all = (await api(`/api/tasks?from=${from}&to=${to}`)).tasks;
    $('ts-days').innerHTML = days.map(d => {
      const ds = fmtD(d), dt = all.filter(t => t.date === ds), done = dt.filter(t => t.status === 'done').length;
      const pct = dt.length ? Math.round(done / dt.length * 100) : 0;
      return `<div class="dcard${ds === selected ? ' on' : ''}" data-d="${ds}"><div class="dow">${dow(d)}${ds === todayStr ? ' •' : ''}</div><div class="dnum">${d.getDate()}</div><div class="dbar"><i style="width:${pct}%"></i></div><div class="dcnt">${dt.length ? done + '/' + dt.length : '—'}</div></div>`;
    }).join('');
    $('ts-days').querySelectorAll('[data-d]').forEach(e => e.onclick = () => { selected = e.dataset.d; drawDays(); drawList(); });
  }

  async function drawList() {
    $('tf-date').value = selected;
    $('ts-daytitle').textContent = new Date(selected + 'T00:00:00').toLocaleDateString('uk-UA', {weekday: 'long', day: 'numeric', month: 'long'});
    const tasks = (await api('/api/tasks?date=' + selected)).tasks;
    const done = tasks.filter(t => t.status === 'done').length;
    $('ts-prog').textContent = tasks.length ? `${done}/${tasks.length} виконано` : '';
    if (!tasks.length) { $('ts-list').innerHTML = '<div class="empty">Задач на цей день немає</div>'; return; }
    $('ts-list').innerHTML = tasks.map(t => `<div class="task-row">
        <div class="tdot ${t.status}"></div>
        <div class="tb"><b>${t.time ? `<span class="muted" style="font-weight:800">${esc(t.time)}</span> · ` : ''}${esc(t.title)}</b><div class="muted" style="font-size:12.5px;margin-top:2px">${t.project ? esc(t.project) + ' · ' : ''}${TASK_STATUS_LABEL[t.status]}</div>
          ${t.action ? `<div class="tact">${esc(t.action)}</div>` : ''}
          ${t.note ? `<div class="tnote">💬 ${esc(t.note)}</div>` : ''}
          <div class="tctrl">${['plan', 'done', 'failed', 'skipped'].map(s => `<button class="${t.status === s ? 'on' : ''}" data-s="${s}">${TASK_STATUS_LABEL[s]}</button>`).join('')}<button class="tdel" data-del>видалити</button></div>
        </div></div>`).join('');
    $('ts-list').querySelectorAll('[data-s]').forEach(b => b.onclick = async () => {
      const row = b.closest('.task-row'); const id = tasks[[...$('ts-list').children].indexOf(row)].id;
      await api('/api/tasks/update?id=' + id, {method: 'POST', body: JSON.stringify({status: b.dataset.s})});
      drawDays(); drawList();
    });
    $('ts-list').querySelectorAll('[data-del]').forEach(b => b.onclick = async () => {
      if (!confirm('Видалити задачу?')) return;
      const row = b.closest('.task-row'); const id = tasks[[...$('ts-list').children].indexOf(row)].id;
      await api('/api/tasks/delete?id=' + id, {method: 'POST'});
      drawDays(); drawList();
    });
  }

  $('pl-form').onsubmit = async e => {
    e.preventDefault();
    const text = $('pl-text').value.trim(), btn = e.target.querySelector('button');
    if (!text) return;
    btn.disabled = true;
    try {
      const date = fmtLocalDate(new Date());
      await api('/api/tasks', {method: 'POST', body: JSON.stringify({title: text.split('\n')[0].slice(0, 80), date, time: '', project: 'План з телефону', action: text})});
      $('pl-text').value = ''; selected = date; toast('✅ План надіслано');
      drawDays(); drawList(); loadProjects();
    } catch (er) { toast(er.message); }
    finally { btn.disabled = false; }
  };

  $('ts-form').onsubmit = async e => {
    e.preventDefault();
    const title = $('tf-title').value.trim(), date = $('tf-date').value;
    if (!title || !date) return;
    try {
      await api('/api/tasks', {method: 'POST', body: JSON.stringify({title, date, time: $('tf-time').value, project: $('tf-project').value.trim(), action: $('tf-action').value.trim()})});
      $('tf-title').value = ''; $('tf-action').value = ''; $('tf-time').value = ''; $('tf-project').value = ''; selected = date;
      drawDays(); drawList(); loadProjects();
    } catch (er) { toast(er.message); }
  };
  await drawDays(); await drawList();
}

/* ---------- роутер ---------- */
const curView = () => { const k = (location.hash.match(/^#\/(\w+)/) || [])[1]; return VIEWS[k] ? k : 'overview'; };
async function route() {
  if (!isOK()) return;
  if (cleanup) { try { cleanup(); } catch (e) {} cleanup = null; }
  const k = curView(), view = $('view');
  view.classList.remove('chatmode'); view.innerHTML = '';
  $('title').textContent = VIEWS[k].title; document.title = VIEWS[k].title + ' — Hivecast';
  document.querySelectorAll('#nav a').forEach(a => a.classList.toggle('on', a.dataset.v === k));
  $('side').classList.remove('open'); $('scrim').classList.remove('show');
  document.querySelector('.scroll').scrollTop = 0;
  try { await VIEWS[k].render(view); }
  catch (e) { if (curView() === k) view.innerHTML = `<section class="card"><div class="empty"><b>Щось пішло не так</b>${esc(e.message)}<br><button class="btn" onclick="route()">Спробувати ще раз</button></div></section>`; }
  if (k === 'chat') { startChatLoop(); }
}
addEventListener('hashchange', route);
setInterval(async () => { if (isOK() && ME.user.admin) { try { const d = await api('/api/me'); ME.user.pending = d.user.pending; setPend(); } catch (e) {} } }, 60000);
$('view').addEventListener('click', e => {
  const r = e.target.closest('.clk'); if (!r || e.target.closest('a')) return;
  const box = r.nextElementSibling, open = box.hidden;
  box.hidden = !open; r.classList.toggle('open', open);
});
$('view').addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.classList.contains('clk')) e.target.click(); });
$('burger').onclick = () => { $('side').classList.add('open'); $('scrim').classList.add('show'); };
$('scrim').onclick = () => { $('side').classList.remove('open'); $('scrim').classList.remove('show'); };

(async () => {
  await loadMe();
  const m = location.search.match(/yt=(\w+)/);
  if (m) {
    history.replaceState(null, '', '/' + '#/channels'); STATS = null;
    setTimeout(() => toast(m[1] === 'ok' ? '✅ Канал підключено' : '❌ Вхід не вдався або дозвіл не надано. Спробуйте ще раз.'), 400);
  }
  route();
})();

/* ---------- Аналітика будь-якого каналу ---------- */
const usd = n => n >= 100 ? '$' + nf.format(Math.round(n)) : '$' + n.toFixed(n < 10 ? 2 : 0);
const range = e => usd(e[0]) + '–' + usd(e[1]);
const MKT = {US: '🇺🇸 США', DE: '🇩🇪 Німеччина', FR: '🇫🇷 Франція', ES: '🇪🇸 Іспанія', OTHER: '🌍 Інше'};
const CMAP = {US: 'US', DE: 'DE', AT: 'DE', CH: 'DE', FR: 'FR', BE: 'FR', ES: 'ES'};
const WD = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Нд'];
const STOP = new Set('this that with from your have what when they will about into just more than then them been were their there which would could should video videos part official full'.split(' '));
const hlab = d => new Date(d * 86400000).toLocaleString('uk', {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
const medianOf = a => { const s = [...a].sort((x, y) => x - y); return s.length ? (s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2) : 0; };

function barChart(el, items, unit) {
  if (!items.length) { el.innerHTML = '<div class="empty" style="padding:24px">Немає даних</div>'; return; }
  const W = 640, H = 190, L = 40, B = 22, max = Math.max(1, ...items.map(i => i.v)), bw = (W - L) / items.length;
  el.innerHTML = `<svg class="ch" viewBox="0 0 ${W} ${H}">` + [0, 1, 2, 3].map(i => { const yy = 8 + (1 - i / 3) * (H - B - 8); return `<line class="grid" x1="${L}" x2="${W}" y1="${yy}" y2="${yy}"/><text x="${L - 6}" y="${yy + 4}" text-anchor="end">${cf.format(Math.round(max * i / 3))}</text>`; }).join('') +
    items.map((it, i) => { const h = it.v / max * (H - B - 8), x = L + i * bw + bw * .12; return `<rect x="${x}" y="${H - B - h}" width="${bw * .76}" height="${Math.max(1, h)}" rx="3" fill="${it.hot ? '#ffd60a' : '#a88700'}"><title>${esc(it.tip || '')}: ${nf.format(it.v)} ${unit}</title></rect>`; }).join('') +
    `<text x="${L}" y="${H - 5}">${esc(items[0].label)}</text><text x="${W}" y="${H - 5}" text-anchor="end">${esc(items[items.length - 1].label)}</text></svg>`;
}

async function mountAnalytics(v) {
  if (!ME.user) return v.innerHTML = loginCard('аналізувати будь-який канал YouTube');
  const id = (location.hash.match(/^#\/analytics\/(UC[\w-]{22})/) || [])[1];
  return id ? showChannel(v, id, false) : showSearch(v);
}

async function showSearch(v) {
  v.innerHTML = `<section class="card pad"><div class="sec-h"><h2>🔍 Знайти будь-який канал YouTube</h2></div>
    <form class="searchbar" id="sf"><input class="field" id="sq" placeholder="Назва каналу, @handle, посилання або ID (UC…)" autocomplete="off" autofocus><button class="btn primary" id="sb">Знайти</button></form>
    <p class="hint">Покажемо перегляди, швидкість набору, найпопулярніші відео, орієнтовний заробіток і корисні інсайти. Пошук за <b>@handle</b> чи посиланням точніший за пошук за назвою.</p><div id="sres"></div></section>
    <section id="wl"></section>`;
  $('sf').onsubmit = async e => {
    e.preventDefault(); const q = $('sq').value.trim(); if (!q) return;
    $('sb').disabled = true; $('sres').innerHTML = '<div class="skel" style="height:70px"></div>';
    try {
      const r = (await api('/api/ch/search?q=' + encodeURIComponent(q))).results;
      if (r.length === 1) { location.hash = '#/analytics/' + r[0].id; return; }
      $('sres').innerHTML = r.length ? '<div class="reslist">' + r.map(c => chanCard(c)).join('') + '</div>' : '<div class="empty" style="padding:24px"><b>Нічого не знайдено</b>Спробуйте @handle або посилання на канал.</div>';
    } catch (er) { $('sres').innerHTML = `<div class="empty" style="padding:24px"><b>Не вдалося</b>${esc(er.message)}</div>`; }
    finally { $('sb').disabled = false; }
  };
  try {
    const wl = (await api('/api/ch/watchlist')).items;
    $('wl').innerHTML = wl.length ? `<section class="card pad"><div class="sec-h"><h2>👁 У стеженні</h2><span class="muted" style="font-size:13px">знімки статистики щогодини</span></div><div class="reslist">${wl.map(c => `<a class="rescard" href="#/analytics/${esc(c.id)}">${av(c.title, c.thumb)}<span class="rc-t"><b>${esc(c.title)}</b><small>${c.subs ? fmt(c.subs) + ' підписників' : 'очікує знімка'}</small></span><span class="rc-r">${c.d_views === null ? '<small>накопичуємо…</small>' : `<b class="up">+${fmt(c.d_views)}</b><small>переглядів за ${Math.round(c.d_hours)} год</small>`}</span></a>`).join('')}</div></section>` : '';
  } catch (e) {}
}
const chanCard = c => `<a class="rescard" href="#/analytics/${esc(c.id)}">${av(c.title, c.thumb)}<span class="rc-t"><b>${esc(c.title)}</b><small>${esc(c.handle || '')}${c.country ? ' · ' + esc(c.country) : ''}</small></span><span class="rc-r"><b>${c.hidden_subs ? '—' : fmt(c.subs)}</b><small>підписників · ${fmt(c.views)} переглядів</small></span></a>`;

async function showChannel(v, id, force) {
  v.innerHTML = '<div class="skel" style="height:140px"></div><div class="kpis"><div class="skel"></div><div class="skel"></div><div class="skel"></div></div><p class="hint">Збираємо дані каналу… це може зайняти кілька секунд.</p>';
  let d;
  try { d = await api('/api/ch/analyze?id=' + id + (force ? '&force=1' : '')); }
  catch (er) { v.innerHTML = `<section class="card"><div class="empty"><b>Не вдалося завантажити канал</b>${esc(er.message)}<br><a class="btn" href="#/analytics">← Назад до пошуку</a></div></section>`; return; }
  const ch = d.channel, now = Date.now();
  const vids = d.videos.map(x => { const age = Math.max(.5, (now - Date.parse(x.at)) / 36e5); return {...x, age, short: x.dur > 0 && x.dur <= 180, vph: x.views / age, er: x.views ? (x.likes + x.comments) / x.views * 100 : 0}; });
  const sum = a => a.reduce((s, x) => s + x.views, 0);
  let mkt = CMAP[ch.country] || (ch.country ? 'OTHER' : 'US');
  const est = (views, short) => { const r = d.rpm[mkt][short ? 'short' : 'long']; return [views * r[0] / 1000, views * r[1] / 1000]; };
  const estList = a => a.reduce((s, x) => { const e = est(x.views, x.short); return [s[0] + e[0], s[1] + e[1]]; }, [0, 0]);
  const recent30 = vids.slice(0, 30), shortShare = recent30.length ? sum(recent30.filter(x => x.short)) / Math.max(1, sum(recent30)) : 0;
  const estBlend = views => { const a = est(views, true), b = est(views, false); return [a[0] * shortShare + b[0] * (1 - shortShare), a[1] * shortShare + b[1] * (1 - shortShare)]; };
  const w24 = vids.filter(x => x.age <= 24), w7 = vids.filter(x => x.age <= 168), w30 = vids.filter(x => x.age <= 720);
  const med = medianOf(vids.map(x => x.views)), avg = vids.length ? sum(vids) / vids.length : 0;
  const viral = vids.filter(x => x.views > Math.max(3 * med, 1000)).sort((a, b) => b.views - a.views).slice(0, 5);
  const top = [...vids].sort((a, b) => b.views - a.views).slice(0, 6);
  const hot = vids.filter(x => x.age <= 168).sort((a, b) => b.vph - a.vph).slice(0, 6);
  const erAvg = vids.length ? vids.reduce((s, x) => s + x.er, 0) / vids.length : 0;
  const per30 = w30.length / (30 / 7);
  const old = vids.filter(x => x.age >= 48);
  const wd = WD.map((n, i) => { const a = old.filter(x => (new Date(x.at).getDay() + 6) % 7 === i); return {label: n, v: a.length ? sum(a) / a.length : 0, n: a.length, tip: n + ' (' + a.length + ' відео, середнє)'}; });
  const bestWd = [...wd].filter(x => x.n >= 2).sort((a, b) => b.v - a.v)[0];
  const hrs = {}; old.forEach(x => { const hh = new Date(x.at).getHours(); (hrs[hh] = hrs[hh] || []).push(x.views); });
  const bestH = Object.entries(hrs).filter(([, a]) => a.length >= 2).map(([k, a]) => [+k, a.reduce((s, x) => s + x, 0) / a.length]).sort((a, b) => b[1] - a[1])[0];
  const sh = vids.filter(x => x.short), lg = vids.filter(x => !x.short);
  const words = {}; top.concat([...vids].sort((a, b) => b.views - a.views).slice(6, 12)).forEach(x => (x.title.toLowerCase().match(/[\p{L}\p{N}]{4,}/gu) || []).forEach(w => { if (!STOP.has(w)) words[w] = (words[w] || 0) + 1; }));
  const kw = Object.entries(words).filter(([, n]) => n >= 2).sort((a, b) => b[1] - a[1]).slice(0, 10);
  const H = d.history, D = d.deltas, G = d.gainers;
  let eta = '';
  if (H.length >= 2 && (H[H.length - 1].t - H[0].t) >= 6 * 3600) {
    const span = (H[H.length - 1].t - H[0].t) / 86400, perDay = (H[H.length - 1].subs - H[0].subs) / span;
    const ms = [100, 500, 1e3, 5e3, 1e4, 5e4, 1e5, 5e5, 1e6, 5e6, 1e7].find(m => m > ch.subs);
    if (perDay > 0 && ms) eta = `Зараз ≈ <b>+${nf.format(Math.round(perDay))}</b> підписників на добу → <b>${fmt(ms)}</b> приблизно через <b>${Math.ceil((ms - ch.subs) / perDay)}</b> дн.`;
  }
  const dK = (o, k) => o ? '+' + fmt(Math.max(0, o[k])) : '—';
  const dNote = o => o ? `за ${o.hours < 1.5 ? Math.round(o.hours * 60) + ' хв' : Math.round(o.hours) + ' год'}` : 'накопичуємо…';

  const money = () => {
    const rows = [['За 24 год', w24], ['За 7 днів', w7], ['За 30 днів', w30], ['Усі ' + vids.length + ' відео', vids]];
    $('money').innerHTML = `<div class="tabs" id="mk">${Object.entries(MKT).map(([k, n]) => `<button data-m="${k}" class="${k === mkt ? 'on' : ''}">${n}</button>`).join('')}</div>
      <div class="kpis wide" style="margin-top:14px">${rows.map(([n, a]) => `<div class="kpi"><small>${n === 'За 24 год' ? 'Відео за 24 год' : n === 'За 7 днів' ? 'Відео за 7 днів' : n === 'За 30 днів' ? 'Відео за 30 днів' : n}</small><b>${range(estList(a))}</b><span class="d">${fmt(sum(a))} переглядів · ${a.length} відео</span></div>`).join('')}</div>
      ${D.h24 ? `<div class="kpis wide"><div class="kpi hot"><small>Реальний приріст за ${Math.round(D.h24.hours)} год</small><b>${range(estBlend(Math.max(0, D.h24.views)))}</b><span class="d">+${fmt(Math.max(0, D.h24.views))} переглядів за нашими знімками</span></div>${D.h1 ? `<div class="kpi"><small>За останню годину</small><b>${range(estBlend(Math.max(0, D.h1.views)))}</b><span class="d">+${fmt(Math.max(0, D.h1.views))} переглядів</span></div>` : ''}</div>` : ''}
      <p class="hint" style="font-size:12.5px">Це <b>орієнтовна оцінка</b> для відео, на яких увімкнено монетизацію: перегляди × типовий RPM ринку (${range([d.rpm[mkt].long[0], d.rpm[mkt].long[1]])} за 1000 переглядів для довгих відео і ${range(d.rpm[mkt].short)} для Shorts). YouTube не показує реальний дохід чужих каналів і чи ввімкнена монетизація, тож фактична сума може відрізнятись у рази.</p>`;
    $('mk').querySelectorAll('[data-m]').forEach(b => b.onclick = () => { mkt = b.dataset.m; money(); });
  };
  const vrow = x => `<a class="vrow" href="https://www.youtube.com/watch?v=${esc(x.id)}" target="_blank" rel="noopener"><img src="${esc(x.thumb)}" alt="" loading="lazy"><span class="vt2"><b>${esc(x.title)}</b><small>${esc(x.at.slice(0, 10))} · ${x.short ? 'Shorts' : 'Довге відео'} · ${range(est(x.views, x.short))}</small></span><span class="vv"><b>${nf.format(x.views)}</b><small>переглядів</small></span><span class="play">▶ Дивитись</span></a>`;

  v.innerHTML = `<a class="muted" href="#/analytics" style="font-size:13px;text-decoration:none">← Інший канал</a>
  <section class="card chhead"><div class="ch-id">${av(ch.title, ch.thumb, 'xl')}<div class="t"><h2>${esc(ch.title)}</h2><div class="muted">${esc(ch.handle)}${ch.country ? ' · ' + esc(ch.country) : ''}${ch.created ? ' · на YouTube з ' + esc(ch.created) : ''}</div><p class="desc">${esc(ch.desc)}</p></div></div>
    <div class="btns"><button class="btn ${d.watching ? '' : 'primary'}" id="wb">${d.watching ? '👁 У стеженні ✓' : '＋ Стежити щогодини'}</button><a class="btn" target="_blank" rel="noopener" href="https://www.youtube.com/channel/${esc(ch.id)}">Відкрити канал ↗</a><button class="btn" id="rfb">↻ Оновити</button></div></section>
  <div class="kpis"><div class="kpi hot"><small>Підписники</small><b>${ch.hidden_subs ? 'приховано' : fmt(ch.subs)}</b>${D.h24 ? `<span class="d up">+${nf.format(D.h24.subs)} ${dNote(D.h24)}</span>` : '<span class="d">приріст — після 2-го знімка</span>'}</div>${kpi('Перегляди всього', fmt(ch.views))}${kpi('Відео', nf.format(ch.videos))}${kpi('Сер. перегляди / відео', fmt(avg), undefined)}</div>
  <section class="card pad"><div class="sec-h"><h2>⚡ Перегляди зараз</h2><span class="muted" style="font-size:13px">знімків статистики: ${d.snapshots}</span></div>
    <div class="kpis"><div class="kpi hot"><small>Остання година</small><b>${dK(D.h1, 'views')}</b><span class="d">${dNote(D.h1)}</span></div><div class="kpi hot"><small>Останні 24 години</small><b>${dK(D.h24, 'views')}</b><span class="d">${dNote(D.h24)}</span></div><div class="kpi"><small>Останні 7 днів</small><b>${dK(D.d7, 'views')}</b><span class="d">${dNote(D.d7)}</span></div><div class="kpi"><small>Відео за 24 год / 7 дн.</small><b>${w24.length} / ${w7.length}</b><span class="d">${fmt(sum(w24))} / ${fmt(sum(w7))} переглядів</span></div></div>
    ${D.h1 || D.h24 ? '' : `<p class="hint">YouTube не віддає перегляди по годинах, тому ми самі робимо знімки статистики й рахуємо різницю. Це перший знімок — натисніть «Оновити» через годину або додайте канал у <b>стеження</b>, і ми знімаємо дані щогодини.</p>`}
    ${eta ? `<p class="hint">${eta}</p>` : ''}
    <div id="c-live"></div></section>
  ${G.items.length ? `<section class="card"><div class="pad" style="padding-bottom:6px"><h2>📈 Найбільше набрали за останні ${Math.round(G.hours)} год</h2></div><div class="gl">${G.items.map(x => `<a class="vrow" href="https://www.youtube.com/watch?v=${esc(x.id)}" target="_blank" rel="noopener"><img src="${esc(x.thumb)}" alt="" loading="lazy"><span class="vt2"><b>${esc(x.title)}</b><small>≈ ${fmt(x.per_hour)} переглядів/год</small></span><span class="vv"><b class="up">+${nf.format(x.gain)}</b><small>переглядів</small></span><span class="play">▶ Дивитись</span></a>`).join('')}</div></section>` : ''}
  ${hot.length ? `<section class="card"><div class="pad" style="padding-bottom:6px"><h2>🔥 Швидше за всіх набирають (відео за 7 днів)</h2><p class="hint">Перегляди ÷ годин від публікації.</p></div><div class="gl">${hot.map(x => `<a class="vrow" href="https://www.youtube.com/watch?v=${esc(x.id)}" target="_blank" rel="noopener"><img src="${esc(x.thumb)}" alt="" loading="lazy"><span class="vt2"><b>${esc(x.title)}</b><small>${x.age < 48 ? Math.round(x.age) + ' год тому' : Math.round(x.age / 24) + ' дн тому'} · ${x.short ? 'Shorts' : 'Довге відео'}</small></span><span class="vv"><b>${fmt(x.vph)}</b><small>перегл./год</small></span><span class="play">▶ Дивитись</span></a>`).join('')}</div></section>` : ''}
  <section class="card pad"><div class="sec-h"><h2>💰 Орієнтовна монетизація</h2></div><div id="money"></div></section>
  <section class="card"><div class="pad" style="padding-bottom:6px"><h2>🏆 Найпопулярніші відео</h2><p class="hint">Серед ${vids.length} останніх відео каналу.</p></div><div class="gl">${top.map(vrow).join('')}</div></section>
  <section class="card pad"><div class="sec-h"><h2>✨ Цікаві штуки</h2></div><div class="insights">
    <div class="ins"><small>Залученість (лайки+коменти ÷ перегляди)</small><b>${erAvg.toFixed(2)}%</b><span>${erAvg >= 4 ? 'висока' : erAvg >= 1.5 ? 'нормальна' : 'низька'} для YouTube</span></div>
    <div class="ins"><small>Частота публікацій</small><b>${per30.toFixed(1)} / тиж.</b><span>${w30.length} відео за 30 днів</span></div>
    <div class="ins"><small>Типове відео (медіана)</small><b>${fmt(med)}</b><span>середнє ${fmt(avg)}${avg > med * 1.8 ? ' — є вірусні хіти' : ''}</span></div>
    <div class="ins"><small>Shorts проти довгих</small><b>${sh.length} / ${lg.length}</b><span>сер. перегляди: ${sh.length ? fmt(sum(sh) / sh.length) : '—'} / ${lg.length ? fmt(sum(lg) / lg.length) : '—'}</span></div>
    ${bestWd ? `<div class="ins"><small>Найкращий день публікації</small><b>${bestWd.label}</b><span>середнє ${fmt(bestWd.v)} переглядів${bestH ? ' · найкраща година ' + String(bestH[0]).padStart(2, '0') + ':00' : ''}</span></div>` : ''}
    <div class="ins"><small>Перегляди на підписника</small><b>${ch.subs ? (ch.views / ch.subs).toFixed(1) : '—'}</b><span>усього переглядів ÷ підписників</span></div></div>
    ${viral.length ? `<h3 class="sub">🚀 Вірусні відео (понад 3× від типового)</h3><div class="chips">${viral.map(x => `<a class="chip" target="_blank" rel="noopener" href="https://www.youtube.com/watch?v=${esc(x.id)}">${esc(x.title.slice(0, 38))}<small>${fmt(x.views)}</small></a>`).join('')}</div>` : ''}
    ${kw.length ? `<h3 class="sub">🔑 Слова, що повторюються в найпопулярніших назвах</h3><div class="chips">${kw.map(([w, n]) => `<span class="chip on">${esc(w)}<small>×${n}</small></span>`).join('')}</div>` : ''}
    <h3 class="sub">Перегляди за днем тижня публікації</h3><div id="c-wd"></div></section>
  <section class="card chart"><div class="sec-h"><h2>Перегляди останніх відео</h2></div><div id="c-vids"></div></section>
  <section class="card"><div class="pad" style="padding-bottom:6px"><h2>Останні відео</h2></div><div class="list"><div class="lrow head an"><span></span><span>Відео</span><span class="v">Перегляди</span><span class="v">Перегл./год</span><span class="v hide-m">Орієнт. дохід</span></div>
    ${vids.slice(0, 15).map(x => `<a class="lrow an" href="https://www.youtube.com/watch?v=${esc(x.id)}" target="_blank" rel="noopener"><img src="${esc(x.thumb)}" alt="" loading="lazy"><span style="min-width:0"><b>${esc(x.title)}</b><small class="muted">${esc(x.at.slice(0, 10))} · ${x.short ? 'Shorts' : 'Довге'} · ER ${x.er.toFixed(1)}%</small></span><span class="v act">${nf.format(x.views)}</span><span class="v dim">${fmt(x.vph)}</span><span class="v money hide-m">${range(est(x.views, x.short))}</span></a>`).join('')}</div></section>
  <p class="hint">Дані — публічна статистика YouTube Data API. Оновлено ${ago(d.fetched)}.</p>`;

  money();
  const hist = H.map(p => ({day: p.t / 86400, v: p.views - H[0].views}));
  if (hist.length >= 2) chart($('c-live'), hist, 'переглядів приросту', hlab); else $('c-live').innerHTML = '';
  barChart($('c-wd'), wd, 'переглядів (середнє)');
  barChart($('c-vids'), [...vids.slice(0, 30)].reverse().map(x => ({label: x.at.slice(5, 10), v: x.views, tip: x.title.slice(0, 40), hot: x.views > 3 * med})), 'переглядів');
  $('wb').onclick = async () => {
    try { d.watching = !d.watching; await api(`/api/ch/watch?id=${ch.id}&v=${d.watching ? 1 : 0}`, {method: 'POST'}); $('wb').textContent = d.watching ? '👁 У стеженні ✓' : '＋ Стежити щогодини'; $('wb').classList.toggle('primary', !d.watching); toast(d.watching ? 'Канал у стеженні: знімки щогодини' : 'Стеження вимкнено'); }
    catch (er) { d.watching = !d.watching; toast(er.message); }
  };
  $('rfb').onclick = () => showChannel(v, id, true);
}
