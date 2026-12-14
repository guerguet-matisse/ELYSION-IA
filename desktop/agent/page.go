package agent

// page : réglages de l'agent, servis uniquement sur 127.0.0.1. Le jeton {{TOKEN}} protège les actions.
const page = `<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Agent ELYSION</title><meta name="elysion-token" content="{{TOKEN}}">
<style>
:root{--bg:#f6f6f9;--card:#fff;--t:#18181b;--m:#71717a;--b:#e4e4e7;--v:#7c3aed;--ok:#059669;--err:#dc2626}
@media (prefers-color-scheme:dark){:root{--bg:#0b0b10;--card:#141419;--t:#f4f4f5;--m:#a1a1aa;--b:#27272a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--t);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:760px;margin:0 auto;padding:28px 18px}h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:0 0 10px}
.sub{color:var(--m);margin:0 0 20px}.card{background:var(--card);border:1px solid var(--b);border-radius:14px;padding:18px;margin-bottom:16px}
input{width:100%;padding:9px 11px;border:1px solid var(--b);border-radius:9px;background:transparent;color:var(--t);font:inherit}
button{padding:9px 14px;border:0;border-radius:9px;background:var(--t);color:var(--bg);font:inherit;font-weight:600;cursor:pointer}
button.g{background:transparent;color:var(--t);border:1px solid var(--b)}button:disabled{opacity:.5}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.row>input{flex:1;min-width:180px}
.pill{display:inline-block;padding:2px 10px;border-radius:99px;font-size:13px;font-weight:600}
.on{background:#d1fae5;color:#065f46}.off{background:#fee2e2;color:#991b1b}.wait{background:#fef3c7;color:#92400e}
.f{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:9px 0;border-top:1px solid var(--b)}
.f:first-child{border-top:0}.path{font-family:ui-monospace,Consolas,monospace;font-size:12px;color:var(--m);word-break:break-all}
.err{color:var(--err);font-size:14px;margin-top:8px}.m{color:var(--m);font-size:13px}.hit{border-top:1px solid var(--b);padding:8px 0}
.logo{display:inline-flex;width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,#8b5cf6,#4338ca);color:#fff;align-items:center;justify-content:center;font-weight:800;margin-right:10px;vertical-align:middle}
</style></head><body><main>
<h1><span class="logo">E</span>Agent ELYSION</h1>
<p class="sub">Recherche dans vos fichiers personnels, sur ce PC uniquement. Vos fichiers ne quittent jamais ce poste : seuls les passages utiles à <b>vos</b> questions sont transmis à ELYSION, puis oubliés.</p>
<div class="card"><h2>Connexion</h2><div id="conn"></div></div>
<div class="card"><h2>Dossiers lus</h2><p class="m">Documents, Bureau et Téléchargements, plus les dossiers que vous ajoutez. Les dossiers système et d'applications ne sont jamais lus.</p>
<div id="folders"></div>
<div class="row" style="margin-top:10px"><input id="np" placeholder="Ajouter un dossier (ex. C:\Users\vous\Projets ou ~/Projets)"><button class="g" id="add">Ajouter</button></div>
<div id="ferr" class="err"></div></div>
<div class="card"><h2>Index de ce PC</h2><div id="stats" class="m"></div>
<div class="row" style="margin-top:10px"><input id="q" placeholder="Tester une recherche locale"><button class="g" id="sb">Rechercher</button><button class="g" id="ri">Réindexer</button></div>
<div id="hits"></div></div>
<p class="m">Version <span id="ver"></span> · page accessible uniquement depuis ce PC (127.0.0.1).</p>
</main><script>
const T=document.querySelector('meta[name=elysion-token]').content
const $=id=>document.getElementById(id)
let last=null
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
async function api(p,b){const r=await fetch('/api/'+p,{method:b?'POST':'GET',headers:{'X-Elysion-Token':T,'Content-Type':'application/json'},body:b?JSON.stringify(b):undefined});const j=await r.json();if(!r.ok)throw new Error(j.error||'erreur');return j}
function render(s){
 $('ver').textContent=s.version
 let h=''
 if(s.paired){h='<div class="row"><span class="pill '+(s.online?'on">En ligne':'wait">Connexion en cours…')+'</span><span>'+esc(s.user)+' · '+esc(s.tenant)+'</span></div><p class="m">Serveur : '+esc(s.server)+'</p><button class="g" id="unpair">Dissocier ce PC</button>'}
 else{h='<p class="m">Dans ELYSION : <b>Paramètres → Mes PC → Associer un PC</b>, puis saisissez le code ci-dessous.</p><div class="row"><input id="srv" placeholder="Adresse du serveur (https://elysion…)" value="'+esc(s.server)+'"></div><div class="row" style="margin-top:8px"><input id="code" placeholder="Code (ex. ABCD-2345)" autocomplete="off" value="'+esc(last?last.code:'')+'"><input id="nm" placeholder="Nom de ce PC (facultatif)" value="'+esc(last?last.name:'')+'"><button id="pair">Associer</button></div>'}
 if(s.error)h+='<div class="err">'+esc(s.error)+'</div>'
 if(s.cert&&!s.pinned)h+='<div class="card" style="margin-top:12px"><b>Certificat du serveur à confirmer</b><p class="m">Empreinte SHA-256 présentée :<br><span class="path">'+esc(s.cert)+'</span></p><p class="m">Dans ELYSION, <b>Paramètres → Mes PC</b> affiche l’empreinte attendue sous le code d’association. Si elle est identique, collez-la ici (l’association reprend automatiquement) :</p><div class="row"><input id="sha" placeholder="Empreinte SHA-256"><button class="g" id="trust">Approuver</button></div></div>'
 $('conn').innerHTML=h
 $('folders').innerHTML=s.folders.map(f=>'<div class="f"><div><b>'+esc(f.label)+'</b><div class="path">'+esc(f.path)+'</div></div>'+(f.default?'<button class="g" data-t="'+esc(f.path)+'">'+(f.enabled?'Désactiver':'Activer')+'</button>':'<button class="g" data-r="'+esc(f.path)+'">Retirer</button>')+'</div>').join('')||'<p class="m">Aucun dossier.</p>'
 const st=s.stats;$('stats').textContent=st.files+' fichier(s), '+st.chunks+' passage(s) indexé(s)'+(st.unreadable?' · '+st.unreadable+' illisible(s) (PDF scanné, protégé…)':'')+(st.scanning?' · indexation en cours…':(st.last_scan&&!st.last_scan.startsWith('0001')?' · mis à jour '+new Date(st.last_scan).toLocaleString('fr-FR'):''))
 bind()}
function bind(){
 const on=(id,f)=>{const e=$(id);if(e)e.onclick=f}
 on('pair',()=>{last={server:$('srv').value,code:$('code').value,name:$('nm').value};run(api('pair',last),'conn')})
 on('unpair',()=>run(api('unpair',{}),'conn'))
 on('trust',()=>run(api('trust',{sha:$('sha').value}).then(s=>last&&last.code?api('pair',last):s),'conn'))
 document.querySelectorAll('[data-t]').forEach(b=>b.onclick=()=>run(api('folders',{action:'toggle',path:b.dataset.t}),'ferr'))
 document.querySelectorAll('[data-r]').forEach(b=>b.onclick=()=>run(api('folders',{action:'remove',path:b.dataset.r}),'ferr'))}
async function run(p,errEl){try{render(await p);if(errEl==='ferr')$('ferr').textContent=''}catch(e){if(errEl==='ferr')$('ferr').textContent=e.message;else{const s=await api('state');render(s);$('conn').insertAdjacentHTML('beforeend','<div class="err">'+esc(e.message)+'</div>')}}}
$('add').onclick=()=>run(api('folders',{action:'add',path:$('np').value}).then(s=>{$('np').value='';return s}),'ferr')
$('ri').onclick=()=>run(api('reindex',{}),'ferr')
$('sb').onclick=async()=>{const r=await api('search',{q:$('q').value});$('hits').innerHTML=(r.hits||[]).map(h=>'<div class="hit"><b>'+esc(h.title)+'</b> <span class="m">'+esc(h.path)+'</span><div class="m">'+esc(h.excerpt.slice(0,240))+'…</div></div>').join('')||'<p class="m">Aucun résultat.</p>'}
api('state').then(render);setInterval(()=>{if(!document.activeElement||document.activeElement.tagName!=='INPUT')api('state').then(render)},4000)
</script></body></html>`
