const V='pdr-v6',F=['./','index.html','style.css','app.js','q-core.js','signs.js','marks.js','scenes.js','route.js','q-1.js','q-2.js','q-3.js','q-4.js','q-5.js','q-6.js','q-7.js','q-8.js','config.js','icon.svg'];
self.addEventListener('install',e=>e.waitUntil(caches.open(V).then(c=>c.addAll(F))));
self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==V).map(x=>caches.delete(x))))));
self.addEventListener('fetch',e=>e.respondWith(fetch(e.request).then(r=>{const c=r.clone();caches.open(V).then(x=>x.put(e.request,c));return r}).catch(()=>caches.match(e.request))));
