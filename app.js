/* Hivecast — YouTube-студія (клієнтська частина, без залежностей) */
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const nf = new Intl.NumberFormat('uk');
const cf = new Intl.NumberFormat('uk', {notation: 'compact', maximumFractionDigits: 1});
const fmt = n => n >= 10000 ? cf.format(n) : nf.format(n);
const hhmm = t => new Date(t * 1000).toLocaleTimeString('uk', {hour: '2-digit', minute: '2-digit'});
const dayLabel = d => new Date(d * 86400000).toLocaleDateString('uk', {day: 'numeric', month: 'short'});
const ago = t => { const m = Math.round((Date.now() / 1000 - t) / 60); return m < 1 ? 'щойно' : m < 60 ? m + ' хв тому' : m < 1440 ? Math.round(m / 60) + ' год тому' : Math.round(m / 1440) + ' дн тому'; };

let ME = {enabled: false, user: null};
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
const THEME_NAMES = {horror: 'Жахи', story: 'Історії', cartoon: 'Мультики', facts: 'Факти', kids: 'Дітям', motivation: 'Мотивація', tools: 'ШІ-інструменти', music: 'Музика'};
const COLORS = ['#ffd60a', '#ffb800', '#7ee0a0', '#7cc4ff', '#ff9bd0', '#c4a2ff', '#ff8f6b'];
function av(name, thumb, cls = '') {
  if (thumb) return `<div class="avatar ${cls}" style="background-image:url('${esc(thumb)}')"></div>`;
  let h = 0; for (const c of name || '?') h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return `<div class="avatar ${cls}" style="background:${COLORS[h % COLORS.length]}">${esc((name || '?')[0].toUpperCase())}</div>`;
}

/* ---------- дані ---------- */
async function loadMe() {
  try { ME = await api('/api/me'); } catch (e) {}
  const u = ME.user, box = $('me');
  if (u) {
    const name = u.email.split('@')[0];
    box.innerHTML = `<div class="who">${av(name)}<div><b>${esc(name)}</b><small>${u.channels.length} кан.</small></div></div><button class="btn sm" id="logout">Вийти</button>`;
    $('logout').onclick = async () => { await fetch('/auth/logout', {method: 'POST'}); STATS = null; CHAT = []; chatLast = 0; await loadMe(); route(); };
    $('top-r').innerHTML = '';
  } else {
    box.innerHTML = ME.enabled
      ? `<a class="btn primary" style="width:100%" href="/auth/login">Увійти через Google</a><p class="hint" style="margin:8px 4px 0;font-size:12px">Потрібно для статистики, чату й завантаження в YouTube. Безкоштовна озвучка працює без входу.</p>`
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
function chart(el, pts, unit) {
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
    <text x="${L}" y="${H - 6}">${dayLabel(pts[0].day)}</text><text x="${W - R}" y="${H - 6}" text-anchor="end">${dayLabel(pts[pts.length - 1].day)}</text>
    <line id="cl" y1="${T}" y2="${H - B}" stroke="#ffd60a" stroke-opacity=".4" style="display:none"/><circle id="cd" r="5" fill="#ffd60a" stroke="#000" stroke-width="2" ${pts.length === 1 ? `cx="${x(0)}" cy="${y(pts[0].v)}"` : 'style="display:none"'}/>
    <rect x="${L}" y="0" width="${W - L - R}" height="${H}" fill="transparent" id="ch-hit"/></svg><div class="tip" id="tip" style="display:none"></div>`;
  const svg = el.querySelector('svg'), tip = el.querySelector('#tip');
  el.querySelector('#ch-hit').onmousemove = e => {
    const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * W;
    let i = pts.length === 1 ? 0 : Math.round((px - L) / (W - L - R) * (pts.length - 1)); i = Math.max(0, Math.min(pts.length - 1, i));
    const cx = x(i), cy = y(pts[i].v);
    const cl = svg.querySelector('#cl'), cd = svg.querySelector('#cd');
    cl.style.display = cd.style.display = ''; cl.setAttribute('x1', cx); cl.setAttribute('x2', cx); cd.setAttribute('cx', cx); cd.setAttribute('cy', cy);
    tip.style.display = ''; tip.innerHTML = `<b>${nf.format(pts[i].v)}</b> ${unit} · ${dayLabel(pts[i].day)}`;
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
      <p>${u ? 'Ваша аналітика, тренди, рейтинг спільноти й чат — усе в одному місці. Озвучка та завантаження відео — в інструментах.' : 'YouTube-студія для творців: аналітика каналу, тренди ШІ-відео в США, Франції, Німеччині та Іспанії, рейтинг спільноти, чат та безкоштовна озвучка. Підключіть канал і побачите, де ви серед інших.'}</p></div>
      <div class="btns">${u ? '<a class="btn primary" href="#/voice">🎙 Нова озвучка</a><a class="btn" href="#/upload">⬆ Завантажити відео</a>' : (ME.enabled ? '<a class="btn primary" href="/auth/login">▶ Підключити YouTube</a>' : '') + '<a class="btn" href="#/voice">🎙 Спробувати озвучку</a>'}</div></section>`;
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

  stats: {title: 'Статистика', async render(v) {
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

  top: {title: 'Топ каналів', async render(v) {
    let sort = 'subs';
    const mineSet = async () => new Set(uniq((await getStats().catch(() => null)) || []).map(c => c.yt_id));
    const mine = await mineSet();
    const draw = async () => {
      const d = await api('/api/top?sort=' + sort), t = d.totals;
      v.innerHTML = `<div class="kpis">${kpi('Каналів у рейтингу', nf.format(t.channels))}${kpi('Підписників разом', fmt(t.subs), undefined, 1)}${kpi('Переглядів разом', fmt(t.views))}${kpi('Відео разом', fmt(t.videos))}</div>
        <section class="card"><div class="pad" style="padding-bottom:10px"><div class="sec-h"><h2>♛ Рейтинг каналів спільноти</h2><div class="tabs" id="st">${[['subs', 'Підписники'], ['views', 'Перегляди'], ['videos', 'Відео']].map(([k, n]) => `<button data-s="${k}" class="${k === sort ? 'on' : ''}">${n}</button>`).join('')}</div></div></div>
        ${d.top.length ? topRows(d.top, mine, sort) : `<div class="empty"><b>Тут поки порожньо</b>Підключіть свій YouTube-канал — і ви будете першим у рейтингу.${ME.user ? '<br><a class="btn primary" href="#/channels">Підключити канал</a>' : (ME.enabled ? '<br><a class="btn primary" href="/auth/login">Увійти через Google</a>' : '')}</div>`}</section>
        <p class="hint">У рейтингу — лише публічні дані каналів, підключених до Hivecast. Свій канал можна сховати в розділі «Статистика».</p>`;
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

  trends: {title: 'Тренди ШІ', async render(v) {
    const FL = {US: '🇺🇸', FR: '🇫🇷', DE: '🇩🇪', ES: '🇪🇸'}, RN = {all: 'Усі 4 країни', US: 'США', FR: 'Франція', DE: 'Німеччина', ES: 'Іспанія'};
    let region = 'all', sort = 'views', theme = '', timer = null;
    const usd = n => n >= 100 ? '$' + nf.format(Math.round(n)) : '$' + n.toFixed(n < 10 ? 2 : 0);
    const draw = async () => {
      const d = await api(`/api/trends?region=${region}&sort=${sort}&theme=${theme}`);
      clearTimeout(timer); if (d.refreshing && curView() === 'trends') timer = setTimeout(() => curView() === 'trends' && draw(), 6000);
      const t = d.totals, maxV = Math.max(1, ...d.themes.map(x => x.views));
      let h = `<div class="sec-h"><div class="tabs" id="rg">${Object.entries(RN).map(([k, n]) => `<button data-r="${k}" class="${k === region ? 'on' : ''}">${FL[k] || '🌍'} ${n}</button>`).join('')}</div>
        <div class="tabs" id="so"><button data-s="views" class="${sort === 'views' ? 'on' : ''}">Найбільше переглядів</button><button data-s="speed" class="${sort === 'speed' ? 'on' : ''}">🔥 Найшвидше набирають</button></div></div>`;
      if (d.err && !d.items.length) h += `<section class="card"><div class="empty"><b>Дані поки недоступні</b>${esc(d.err)}</div></section>`;
      else if (!d.items.length) h += `<section class="card"><div class="empty"><b>${d.refreshing ? 'Збираємо тренди…' : 'Нових відео не знайдено'}</b>${d.refreshing ? 'Це займе кілька секунд, сторінка оновиться сама.' : 'Спробуйте іншу країну або тему.'}</div></section>`;
      else {
        h += `<div class="kpis">${kpi('Відео за 24 год', nf.format(t.videos))}${kpi('Перегляди разом', fmt(t.views), undefined, 1)}${kpi('Орієнт. заробіток', usd(t.est[0]) + '–' + usd(t.est[1]))}${kpi('Лідер за темою', d.themes[0] ? esc(d.themes[0].name) : '—')}</div>
        <section class="card pad"><div class="sec-h"><h2>Теми, що набирають зараз</h2></div>
          <div class="chips"><button class="chip ${theme === '' ? 'on' : ''}" data-t="">Усі теми</button>${d.themes.map(x => `<button class="chip ${theme === x.key ? 'on' : ''}" data-t="${x.key}">${esc(x.name)}<small>${x.count}</small></button>`).join('')}</div>
          ${d.themes.slice(0, 6).map(x => `<div class="tbar"><span>${esc(x.name)}</span><i style="width:${Math.max(3, x.views / maxV * 100)}%"></i><span class="muted" style="text-align:right">${fmt(x.views)}</span></div>`).join('')}</section>
        <section class="card"><div class="list"><div class="lrow head tr"><span>#</span><span>Відео</span><span class="v">Перегляди</span><span class="v">Перегл./год</span><span class="v hide-m">Орієнт. дохід</span></div>
        ${d.items.map((i, n) => `<a class="lrow tr" href="https://www.youtube.com/watch?v=${esc(i.id)}" target="_blank" rel="noopener"><span class="n">${n + 1}</span>
          <span class="vt"><img src="${esc(i.thumb)}" alt="" loading="lazy"><span style="min-width:0"><b>${esc(i.title)}</b><small>${FL[i.region]} ${esc(i.channel)} · ${i.age_h < 1 ? '<1' : Math.round(i.age_h)} год тому</small>
          <span class="tag">${i.kind === 'short' ? 'Shorts' : 'Довге відео'}</span>${i.themes.filter(x => THEME_NAMES[x]).map(x => `<span class="tag t">${THEME_NAMES[x]}</span>`).join('')}</span></span>
          <span class="v act">${fmt(i.views)}</span><span class="v dim">${fmt(i.speed)}</span><span class="v money hide-m">${usd(i.est[0])}–${usd(i.est[1])}</span></a>`).join('')}</div></section>
        <p class="hint">Показано нові відео за останні 24 години з ШІ-тематикою (пошук за ключовими словами локальною мовою). «Орієнт. дохід» — лише приблизна оцінка за переглядами та типовим RPM країни, за умови що відео монетизоване: реальні доходи чужих каналів YouTube не показує. Оновлюється раз на 4 години${d.fetched ? ', востаннє ' + ago(d.fetched) : ''}.</p>`;
      }
      v.innerHTML = h;
      v.querySelectorAll('#rg [data-r]').forEach(b => b.onclick = () => { region = b.dataset.r; draw(); });
      v.querySelectorAll('#so [data-s]').forEach(b => b.onclick = () => { sort = b.dataset.s; draw(); });
      v.querySelectorAll('[data-t]').forEach(b => b.onclick = () => { theme = b.dataset.t; draw(); });
    };
    cleanup = () => clearTimeout(timer);
    await draw();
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
        <div class="btns"><button class="btn sm" data-a="copy">Копіювати ключ</button><button class="btn sm" data-a="reset">Новий ключ</button><button class="btn sm" data-a="ren">Перейменувати</button><a class="btn sm" href="/auth/login?re=${c.id}">Підключити знову</a><button class="btn sm danger" data-a="del">Видалити</button></div></section>`; }).join('') ||
      `<section class="card"><div class="empty"><b>Ще немає каналів</b>Додайте перший канал нижче.</div></section>`) +
      `<section class="card pad"><h2>＋ Додати ще один канал</h2><label>Назва для себе<input id="nl" class="field" placeholder="Наприклад: Little Lantern (EN)"></label>
      <p class="hint">Після натискання відкриється вікно Google. Щоб підключити канал з <b>іншого акаунта</b>, натисніть «Використати інший акаунт» (або виберіть потрібний зі списку). Якщо в акаунта кілька каналів — оберіть потрібний у Google. Ми просимо лише дозвіл завантажувати відео та бачити статистику. <a href="/privacy">Політика конфіденційності</a></p><div class="btns"><button class="btn primary" id="add">Додати канал</button></div></section>`;
    v.querySelectorAll('[data-a]').forEach(b => b.onclick = async () => {
      const id = b.closest('[data-id]').dataset.id, c = ME.user.channels.find(x => x.id === id);
      if (b.dataset.a === 'copy') { navigator.clipboard.writeText(c.key); b.textContent = 'Скопійовано ✓'; }
      if (b.dataset.a === 'reset' && confirm('Старий ключ цього каналу перестане працювати. Продовжити?')) { await api('/api/channel/reset?id=' + id, {method: 'POST'}); await loadMe(); route(); }
      if (b.dataset.a === 'ren') { const nn = prompt('Нова назва каналу', c.label); if (nn && nn.trim()) { await api('/api/channel/rename?id=' + id + '&label=' + encodeURIComponent(nn.trim()), {method: 'POST'}); STATS = null; await loadMe(); route(); } }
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
      if ($('yt-at').value) q.set('publishAt', new Date($('yt-at').value).toISOString());
      const d = await api('/api/publish?' + q, {method: 'POST'});
      for (;;) {
        await new Promise(x => setTimeout(x, 3000));
        const s = await api('/api/job?id=' + d.job);
        if (s.status === 'error') throw new Error(s.error);
        if (s.status === 'done') { $('yt-prog').firstElementChild.style.width = '100%'; $('yt-st').innerHTML = (s.warn ? '⚠ ' + esc(s.warn) + '<br>' : '') + '✅ Завантажено: <a target="_blank" rel="noopener" href="https://studio.youtube.com/video/' + esc(s.video) + '/edit">відкрити в YouTube Studio</a>'; STATS_T = 0; break; }
        $('yt-prog').firstElementChild.style.width = (50 + (s.progress || 0) * 50) + '%';
        $('yt-st').textContent = '⏳ Відправка в YouTube… ' + Math.round((s.progress || 0) * 100) + '%';
      }
    } catch (e) { $('yt-st').textContent = '❌ ' + e.message; }
    finally { $('yt-go').disabled = false; }
  };
}

/* ---------- роутер ---------- */
const curView = () => { const k = (location.hash.match(/^#\/(\w+)/) || [])[1]; return VIEWS[k] ? k : 'overview'; };
async function route() {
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
