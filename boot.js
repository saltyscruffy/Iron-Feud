// Iron Feud, web edition: the whole game runs in this page. Python (the game engine) runs on Pyodide (WebAssembly).
(function(){
window.IF_WEB=true;
// inside a framed page (such as a hosted link) pop-up questions may be switched off: then the game just goes ahead
try{if(window.self!==window.top){window.confirm=()=>true;window.alert=m=>{try{toast(String(m),true)}catch(e){console.log(m)}}}}catch(e){window.confirm=()=>true}
const IFW=window.IFW={ready:null,req:null};
IFW.ready=new Promise(r=>IFW._go=r);
const _fetch=window.fetch.bind(window);
window.fetch=async function(input,opts){
  const url=typeof input==='string'?input:(input&&input.url)||'';
  if(!url.startsWith('/'))return _fetch(input,opts);
  await IFW.ready;
  const method=(opts&&opts.method)||'GET',body=opts&&typeof opts.body==='string'?opts.body:'';
  let st=500,ct='text/plain',txt='';
  try{const r=IFW.req(method,url,body);const a=r.toJs?r.toJs():r;st=a[0];ct=a[1];txt=a[2];if(r.destroy)r.destroy()}catch(e){console.error(e);txt=String(e)}
  return new Response(txt,{status:st,headers:{'Content-Type':ct}})};
function overlay(){const d=document.createElement('div');d.id='ifboot';d.innerHTML=`<div class="ib"><div class="it">IRON FEUD</div><div class="is">Eight civilizations. One island. No mercy.</div><div class="ibar"><i></i></div><div class="im">Loading the game engine…</div><div class="in">The first time takes 10–30 seconds (about 15 MB). After that it starts quickly, even offline.</div></div>`;
 const st=document.createElement('style');st.textContent=`#ifboot{position:fixed;inset:0;z-index:9999;background:radial-gradient(ellipse at center,#1b222c,#07090c);display:flex;align-items:center;justify-content:center;font-family:Georgia,serif;color:#f3e6c4;transition:opacity .6s}
 #ifboot .ib{text-align:center;max-width:520px;padding:20px}#ifboot .it{font:700 64px Georgia,serif;letter-spacing:.18em;background:linear-gradient(#fff,#c9d1db 40%,#59626e 52%,#e8edf2);-webkit-background-clip:text;background-clip:text;color:transparent;-webkit-text-stroke:1px #d9a845}
 #ifboot .is{color:#e2b65a;letter-spacing:.3em;font-size:13px;margin:6px 0 26px;text-transform:uppercase}#ifboot .ibar{height:6px;background:#222a35;border-radius:4px;overflow:hidden}#ifboot .ibar i{display:block;height:100%;width:5%;background:linear-gradient(90deg,#b07a1e,#f0c45a);transition:width .5s}
 #ifboot .im{margin-top:12px;font:15px system-ui;color:#dfe6ee}#ifboot .in{margin-top:8px;font:12px system-ui;color:#8a96a6}#ifboot.err .im{color:#ff8a7a}`;
 document.head.appendChild(st);document.body.appendChild(d);return d}
const say=(t,p)=>{const d=document.getElementById('ifboot');if(!d)return;d.querySelector('.im').textContent=t;if(p!=null)d.querySelector('.ibar i').style.width=p+'%'};
function src(){const b=atob(document.getElementById('ifsrc').textContent.trim());const u=new Uint8Array(b.length);for(let i=0;i<b.length;i++)u[i]=b.charCodeAt(i);return new TextDecoder().decode(u)}
async function boot(){
  overlay();
  try{
    say('Loading the game engine…',10);
    if(typeof loadPyodide==='undefined')await new Promise((res,rej)=>{const s=document.createElement('script');s.src=window.IF_PYODIDE+'pyodide.js';s.onload=res;s.onerror=()=>rej(new Error('could not download the game engine - are you online?'));document.head.appendChild(s)});
    const py=await loadPyodide({indexURL:window.IF_PYODIDE});
    say('Opening your saved games…',60);
    const dir='/ironfeud';py.FS.mkdirTree(dir);
    try{py.FS.mount(py.FS.filesystems.IDBFS,{},dir);await new Promise(r=>py.FS.syncfs(true,()=>r()))}catch(e){console.warn('saves will not be kept',e)}
    py.FS.writeFile(dir+'/ironfeud.py',src());
    say('Building the world…',80);
    py.runPython("import sys\nsys.path.insert(0,'/ironfeud')\nimport ironfeud");
    const mod=py.pyimport('ironfeud');mod.web_boot();
    IFW.req=(m,u,b)=>mod.web_request(m,u,b);IFW.py=py;IFW.mod=mod;
    let busy=false;setInterval(()=>{if(busy)return;busy=true;try{mod.web_tick()}catch(e){console.error(e)}busy=false},50);
    const sync=()=>{try{py.FS.syncfs(false,()=>{})}catch(e){}};setInterval(sync,4000);addEventListener('pagehide',sync);addEventListener('visibilitychange',()=>{if(document.hidden)sync()});
    say('Ready!',100);IFW._go();
    const d=document.getElementById('ifboot');setTimeout(()=>{d.style.opacity=0;setTimeout(()=>d.remove(),700)},300);
  }catch(e){console.error(e);const d=document.getElementById('ifboot');if(d)d.classList.add('err');say('Sorry - the game could not start: '+(e&&e.message||e))}}
window.IF_PYODIDE=window.IF_PYODIDE||'https://cdn.jsdelivr.net/pyodide/v0.26.4/full/';
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot);else boot();
})();
