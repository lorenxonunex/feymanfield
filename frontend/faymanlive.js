(() => {
const root = document.querySelector("#view-faymanlive");
if (!root) return;
root.innerHTML = `<style>
#view-faymanlive .fl-grid{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(275px,1fr);gap:18px}
#view-faymanlive .panel{padding:18px;display:grid;gap:12px;align-content:start;min-width:0}
#view-faymanlive label{display:grid;gap:5px;font-size:13px}
#view-faymanlive :is(input,textarea,select){width:100%;min-width:0;padding:10px;background:#141824;color:#fff;border:1px solid #ffffff32;border-radius:9px}
#view-faymanlive button{padding:10px 14px;border-radius:10px;border:0;background:#33405a;color:white;cursor:pointer}
#view-faymanlive button.primary{background:#7153dc}
#view-faymanlive button:disabled{opacity:.5}
#view-faymanlive .stage{background:radial-gradient(ellipse,#24334c,#10111d);border-radius:14px;height:clamp(180px,35vh,460px);display:grid;place-items:center;overflow:hidden}
#view-faymanlive .stage>*{grid-area:1/1;max-height:100%;width:100%;height:100%;object-fit:contain;min-height:0}
#view-faymanlive .stage span{display:grid;place-items:center;color:#c0cbea}
#view-faymanlive [hidden]{display:none!important}
#fl-log{max-height:220px;overflow:auto;white-space:pre-wrap;overflow-wrap:anywhere}
#fl-log p{margin:8px 0}
#fl-status{color:#9ccaff;overflow-wrap:anywhere}
@media(max-width:900px){#view-faymanlive .fl-grid{grid-template-columns:1fr}}
#view-faymanlive .fl-actions{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
#view-faymanlive .fl-actions a{color:#a5d9ff}
#view-faymanlive .fl-actions small{width:100%;line-height:1.5;color:#c3cee2}
</style>
<div class="fl-grid"><div class="panel">
<div class="stage"><canvas id="fl-canvas" hidden></canvas><span>Elige una foto o un video de reposo</span><img hidden alt="Avatar"><video hidden muted loop playsinline></video><video hidden playsinline controls></video></div>
<button type="button" class="primary" id="fl-quick" hidden>Conversación en vivo · retrato preparado</button>
<div id="fl-conversation" hidden>
<button type="button" id="fl-hands">Iniciar manos libres</button>
<small>Reconocimiento de voz del navegador. Puede enviar audio a su proveedor. También puedes escribir o usar Grabar con Whisper.</small>
</div>
<label id="fl-file">Rostro · archivo local<input id="fl-face" type="file" accept="image/jpeg,image/png,video/mp4,video/webm"></label>
<div class="fl-actions">
<small id="fl-hint"></small>
<button type="button" class="primary" id="fl-activate">Activar foto animada</button>
<button type="button" id="fl-animate" hidden>Animar última respuesta · 1 Foton</button>
<button type="button" id="fl-replay" hidden>Repetir video</button>
<a id="fl-download" hidden download="FaymanLive.mp4">Descargar MP4</a>
</div>
<div id="fl-status" role="status">Listo para configurar</div>
<div id="fl-log" role="log"></div>
<textarea id="fl-text" placeholder="Escribe un mensaje…" rows="2"></textarea>
<div><button id="fl-mic">Grabar</button> <button class="primary" id="fl-send">Enviar</button> <button id="fl-stop">Interrumpir</button> <button id="fl-reset">Nueva charla</button></div>
<audio hidden controls></audio></div>
<div class="panel"><p class="eyebrow">FAYMANLIVE · CONEXIÓN</p>
<label>URL base de Strata<input id="fl-base" placeholder="http://localhost:8080/v1"></label>
<label>Clave de chat · solo en memoria<input id="fl-key" type="password" autocomplete="off"></label>
<label>Modelo<input id="fl-model" list="fl-models" placeholder="ID del modelo"></label><datalist id="fl-models"></datalist>
<div><button id="fl-list">Buscar modelos</button> <button id="fl-test">Probar chat</button></div>
<label>Personalidad<textarea id="fl-prompt">Habla en español de forma natural y breve.</textarea></label>
<label>Transcripción<select id="fl-local"><option value="local">Whisper de FeymanField · guarda el audio como referencia</option><option value="remote">Whisper por API</option></select></label>
<div id="fl-remote"><label>Whisper · URL completa de transcripción<input id="fl-stt" placeholder="http://localhost:8000/v1/audio/transcriptions"></label>
<label>Modelo de transcripción<input id="fl-whisper" value="whisper-1"></label></div>
<label>Salida<select id="fl-mode"><option value="quick" hidden>Conversación en vivo · retrato preparado</option><option value="browser">Voz del navegador</option><option value="native">Foto + MuseTalk + OmniVoice · 1 Foton por respuesta</option><option value="portrait">Foto + MuseTalk + TTS por API</option><option value="tts">TTS por API</option><option value="video">TTS y sincronización facial por API</option><option value="silent">Solo texto</option></select></label>
<div id="fl-photo" hidden><small>Usa una foto frontal JPG o PNG. MuseTalk genera clips de hasta 30 segundos después de cada respuesta. El modo OmniVoice guarda la voz en el historial de audio.</small>
<label id="fl-design">Voz en español<select id="fl-tone">
<option value="female, young adult, moderate pitch">Femenina · adulta joven</option>
<option value="female, middle-aged, low pitch">Femenina · grave</option>
<option value="male, young adult, moderate pitch">Masculina · adulto joven</option>
<option value="male, middle-aged, low pitch">Masculina · grave</option></select></label></div>
<div id="fl-extra" hidden>
<label>TTS · URL completa<input id="fl-tts" placeholder="http://localhost:8000/v1/audio/speech"></label>
<label>Modelo de voz<input id="fl-engine" value="tts-1"></label>
<label>Voz<input id="fl-voice" value="alloy"></label>
<label id="fl-render">Sincronización · URL completa para enviar rostro y audio<input id="fl-lip" placeholder="http://localhost:8010/render"></label></div>
<button id="fl-save">Guardar ajustes sin clave</button>
<small>El chat se envía a Strata. Grabar y terminar envía el audio a Whisper para revisarlo antes de enviar el texto. Los servicios de voz usan sus propias URLs. Solo la sincronización facial envía el rostro.</small>
</div></div>`;
const el = id => root.querySelector("#fl-"+id);
const status = s => el("status").textContent=s;
const fields="base model prompt local stt whisper mode tone tts engine voice lip".split(" ");
const storage="faymanlive.v1";
try {
 const saved=JSON.parse(localStorage.getItem(storage)||"{}");
 for(const k of fields) if(typeof saved[k]==="string") el(k).value=saved[k];
} catch {}
let strataBase=""; fetch("/api/settings",{credentials:"same-origin"}).then(r=>r.ok?r.json():{}).then(x=>{strataBase=String(x.strata_url||"").replace(/\/$/,"");if(strataBase&&!strataBase.endsWith("/v1"))strataBase+="/v1";const i=document.getElementById("fl-base");if(i)i.value=strataBase}).catch(()=>{});
const strataModel="qwen4-35b-a3b-ud-q4_k_xl";
function normalizeBase(raw){
 const base=raw.trim().replace(/\/+$/,"").replace(/\/(chat\/completions|models)$/,"");
 if(!base)return "";
 const full=/^https?:\/\//i.test(base)?base:"http://"+base;
 return full || strataBase;
}
function fillStrata(){
 el("base").value=normalizeBase(el("base").value);
 if(el("base").value===strataBase&&!el("model").value.trim())el("model").value=strataModel;
}
if(!el("base").value.trim())el("base").value=strataBase;
fillStrata();
el("base").onchange=fillStrata;
el("local").onchange=()=>{el("remote").hidden=valueLocal()};
function valueLocal(){return el("local").value==="local"}
el("local").onchange();
el("save").onclick=()=>{
 try {
 localStorage.setItem(storage,JSON.stringify(Object.fromEntries(fields.map(k=>[k,el(k).value]))));
 status("Ajustes guardados en este navegador");
 } catch {status("No se pudo guardar en este navegador")}
};
let avatar=null,liveMic=null,hands=false,listenTimer;
function endHands(){
 hands=false;clearTimeout(listenTimer);
 if(liveMic){liveMic.onend=null;liveMic.onerror=null;liveMic.abort();liveMic=null}
 el("hands").textContent="Iniciar manos libres";
}
function listen(){
 if(!hands||active||liveMic||document.hidden||!root.classList.contains("active"))return;
 const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;
 if(!Recognition){endHands();status("Este navegador no admite manos libres. Usa Grabar.");return}
 const mic=liveMic=new Recognition();
 mic.lang="es-MX";mic.interimResults=true;mic.continuous=false;
 mic.onresult=e=>{
 let text="";
 for(const result of e.results)text+=result[0].transcript;
 el("text").value=text.trim();
 if(e.results[e.results.length-1].isFinal&&text.trim()){
 mic.onend=null;mic.onerror=null;mic.onresult=null;mic.stop();liveMic=null;
 el("send").click();
 }
 };
 mic.onerror=e=>{
 if(e.error==="no-speech")return;
 endHands();status("Micrófono del navegador no disponible ("+e.error+"). Usa Grabar con Whisper.");
 };
 mic.onend=()=>{liveMic=null;if(hands)listenTimer=setTimeout(listen,280)};
 try{mic.start();avatar?.listen();status("Escuchando…")}catch{endHands();status("No se pudo abrir el micrófono")}
}
el("hands").onclick=()=>{
 if(hands){endHands();stop();rest();return}
 hands=true;el("hands").textContent="Terminar manos libres";listen();
};
document.addEventListener("visibilitychange",()=>{if(document.hidden)endHands()});
el("quick").onclick=()=>{el("mode").value="quick";el("mode").onchange();status("Conversación en vivo · escribe o inicia manos libres")};
function animationControls(){
 const mode=el("mode").value;
 const quick=mode==="quick";
 el("quick").hidden=quick||!avatar;
 el("conversation").hidden=!quick;
 el("file").hidden=quick;
 if(quick){
 el("hint").textContent="Retrato preparado · voz del navegador y labios aproximados. Sin render por turno ni coste de OmniVoice.";
 el("activate").hidden=true;el("animate").hidden=true;return;
 }
 const automatic=["portrait","native","video"].includes(mode);
 const ready=["image/jpeg","image/png"].includes(el("face").files[0]?.type);
 el("hint").textContent=automatic?(mode==="native"?"Foto animada activa · OmniVoice genera la voz y MuseTalk sincroniza los labios. Cada respuesta cuesta 1 Foton.":"Animación activa · Se genera un video por respuesta."):"La foto está fija. Activa MuseTalk para animar los labios en cada respuesta con OmniVoice (1 Foton por respuesta).";
 el("activate").hidden=automatic;
 el("animate").hidden=!ready||!history.length||["portrait","video"].includes(mode);
}
el("activate").onclick=()=>{
 el("mode").value="native";
 el("mode").onchange();
 status("Selecciona una foto frontal y envía un mensaje. Puedes guardar este modo en los ajustes.");
};
el("mode").onchange=()=>{
 endHands();animationControls();rest();
 el("photo").hidden=!["portrait","native"].includes(el("mode").value);
 el("design").hidden=el("mode").value!=="native";
 el("extra").hidden=!["video","tts","portrait"].includes(el("mode").value);
 el("render").hidden=el("mode").value!=="video";
};
const [idle, movie]=root.querySelectorAll("video"), photo=root.querySelector("img"), audio=root.querySelector("audio");
let active,stream,rec,history=[],faceURL,outputURL;
function clearClip(){
 el("download").removeAttribute("href");
 el("download").hidden=el("replay").hidden=true;
 if(outputURL)URL.revokeObjectURL(outputURL);
 outputURL=null;
}
el("replay").onclick=()=>{
 if(!outputURL)return;
 idle.pause();idle.hidden=photo.hidden=true;movie.hidden=false;
 movie.currentTime=0;
 movie.onended=rest;
 movie.play().catch(()=>status("Pulsa reproducir en el video"));
};
const value=k=>el(k).value.trim();
function url(k){
 let u;
 try {u=new URL(k==="base"?normalizeBase(value(k)):value(k))} catch {throw Error("Revisa la URL de "+({base:"Strata",stt:"Whisper",tts:"TTS",lip:"sincronización"})[k])}
 if(!["http:","https:"].includes(u.protocol)||u.username||u.password||u.search||u.hash) throw Error("Usa una URL HTTP o HTTPS sin credenciales ni parámetros");
 return u.href;
}
function api(path){
 return url("base").replace(/\/+$/,"").replace(/\/chat\/completions$/,"")+"/"+path;
}
function stop(){
 avatar?.end();
 active?.abort(); active=null;
 if(rec?.state==="recording")rec.stop();
 stream?.getTracks().forEach(t=>t.stop());
 window.speechSynthesis?.cancel();
 for(const media of [movie,audio]){media.pause();media.hidden=true;media.removeAttribute("src");media.load()}
 clearClip();
 root.querySelectorAll("input,select,textarea,button").forEach(n=>n.disabled=false);
 el("mic").textContent="Grabar";
 status("Listo");
}
async function run(task){
 if(active)return;
 if(liveMic)endHands();
 stop();
 const c=active=new AbortController();
 root.querySelectorAll("input,select,textarea,button").forEach(n=>n.disabled=n!==el("stop")&&n!==el("reset")&&!(hands&&n===el("hands")));
 try {await task(c.signal)}
 catch(e){if(!c.signal.aborted){endHands();avatar?.end()}if(!c.signal.aborted)status(e.message==="Failed to fetch"?"Sin conexión. Revisa la URL, la red y CORS.":e.message)}
 finally {if(active===c){active=null;if(hands)listenTimer=setTimeout(listen,300);root.querySelectorAll("input,select,textarea,button").forEach(n=>n.disabled=false);el("mic").textContent="Grabar"}}
}
async function request(target,signal,body,chat=false){
 const headers={};
 if(chat&&value("key"))headers.Authorization="Bearer "+value("key");
 if(body&&!(body instanceof FormData)){headers["Content-Type"]="application/json";body=JSON.stringify(body)}
 if(chat&&[strataBase+"/models",strataBase+"/chat/completions"].includes(target)){
 headers["X-FaymanLive"]="1";
 headers["X-FaymanLive-Action"]=body?"chat":"models";
 const result=await fetch("/api/faymanlive/render",{method:"POST",signal,headers,body,credentials:"same-origin",redirect:"error"});
 if(!result.ok)throw Error((await result.json().catch(()=>({}))).detail||"FeymanField · HTTP "+result.status);
 return result;
 }
 const r=await fetch(target,{signal,headers,body,method:body?"POST":"GET",redirect:"error",credentials:"omit"});
 if(!r.ok)throw Error(new URL(target).host+" · HTTP "+r.status);
 return r;
}
async function reply(messages,s){
 if(!value("model"))throw Error("Indica el modelo de chat");
 const r=await request(api("chat/completions"),s,{model:value("model"),messages,stream:false},true);
 const t=(await r.json()).choices?.[0]?.message?.content;
 if(typeof t!=="string"||!t.trim())throw Error("Respuesta sin texto");
 return t.trim();
}
el("list").onclick=()=>run(async s=>{
 status("Consultando modelos…");
 const data=(await (await request(api("models"),s,null,true)).json()).data;
 el("models").replaceChildren(...data.map(m=>new Option(m.id,m.id)));
 if(data.length===1){el("model").value=data[0].id;status("Modelo encontrado · "+data[0].id)}
 else status(data.length?data.length+" modelos. Elige uno en el campo Modelo":"Strata no anunció modelos");
});
el("test").onclick=()=>run(async s=>{
 status("Probando el modelo…");
 status("Conectado · "+(await reply([{role:"user",content:"Responde solo OK"}],s)).slice(0,80));
});
function line(name,t){
 const p=document.createElement("p");p.textContent=name+" · "+t;el("log").append(p);p.scrollIntoView({block:"nearest"});
}
function rest(){
 movie.hidden=true;
 const quick=value("mode")==="quick"&&avatar;
 el("canvas").hidden=!quick;
 if(quick){
 photo.hidden=idle.hidden=root.querySelector(".stage span").hidden=true;idle.pause();
 if(root.classList.contains("active"))avatar.show();return;
 }
 avatar?.hide();
 idle.hidden=!faceURL||!el("face").files[0]?.type.startsWith("video/");
 photo.hidden=!faceURL||!idle.hidden;
 root.querySelector(".stage span").hidden=!!faceURL;
 if(!idle.hidden&&root.classList.contains("active"))idle.play().catch(()=>{});
}
el("face").onchange=()=>{
 stop();animationControls();
 if(faceURL)URL.revokeObjectURL(faceURL);
 const f=el("face").files[0];
 faceURL=f&&URL.createObjectURL(f);
 idle.pause();
 if(f)(f.type.startsWith("video/")?idle:photo).src=faceURL;
 rest();
};
async function internal(path,signal,body){
 const form=body instanceof FormData;
 const headers=form?{"X-FaymanLive":"1"}:{"Content-Type":"application/json"};
 const r=await fetch(path,{method:body?"POST":"GET",signal,headers,body:form?body:JSON.stringify(body),cache:"no-store",redirect:"error"});
 if(r.status===404&&path.includes("/faymanlive/"))throw Error("Reinicia FeymanField para activar MuseTalk.");
 if(!r.ok)throw Error((await r.json().catch(()=>({}))).detail||"FeymanField · HTTP "+r.status);
 return r;
}
async function omni(t,s){
 const job=await (await internal("/api/audio/synthesize",s,{text:t,voice_type:"design",model_id:"omnivoice",design_prompt:value("tone"),language:"Spanish"})).json();
 const path="/api/audio/jobs/"+encodeURIComponent(job.id);
 const cancel=()=>fetch(path+"/cancel",{method:"POST"}).catch(()=>{});
 s.addEventListener("abort",cancel,{once:true});
 try{
 for(let i=0;i<600;i++){
 await new Promise(resolve=>setTimeout(resolve,1500));
 const data=await (await internal(path,s)).json();
 if(data.status==="completed"){
 if(!data.output_url?.startsWith("/api/outputs/"))throw Error("No se encontró la voz");
 return await (await internal(data.output_url,s)).blob();
 }
 if(["failed","cancelled"].includes(data.status))throw Error(data.error||"Voz cancelada");
 status(data.message||"OmniVoice está generando la voz…");
 }
 cancel();throw Error("Se agotó el tiempo para OmniVoice");
 }finally{s.removeEventListener("abort",cancel)}
}
async function speak(t,s,mode=value("mode")){
 if(mode==="silent")return;
 if(mode==="browser"||mode==="quick"){
 if(!window.speechSynthesis)throw Error("No hay síntesis de voz en este navegador");
 const spoken=t.replace(/[*_#`]/g,"").replace(/\p{Extended_Pictographic}/gu,"").trim()||t;
 const u=new SpeechSynthesisUtterance(spoken);u.lang="es-MX";
 if(mode==="quick"&&avatar){
 const voices=speechSynthesis.getVoices().filter(v=>v.lang.startsWith("es"));
 const voice=voices.find(v=>v.localService&&v.lang==="es-MX")||voices.find(v=>v.localService)||voices.find(v=>v.lang==="es-MX");
 if(voice)u.voice=voice;
 u.onstart=()=>{if(!s.aborted)avatar.start(spoken)};
 u.onboundary=e=>{if(!s.aborted&&e.name!=="sentence")avatar.sync(e.charIndex)};
 }
 status("Hablando…");
 return new Promise((resolve,reject)=>{
 u.onend=()=>{if(!s.aborted)avatar?.end();resolve()};
 u.onerror=()=>{if(!s.aborted)avatar?.end();reject(Error("Voz no disponible. Prueba TTS por API"))};
 s.addEventListener("abort",resolve,{once:true});speechSynthesis.speak(u);
 });
 }
 status("Generando voz…");
 const portrait=["native","portrait"].includes(mode);
 let b=mode==="native"?await omni(t,s):await (await request(url("tts"),s,{model:value("engine"),input:t,voice:value("voice"),response_format:"wav"})).blob();
 const media=portrait||mode==="video"?movie:audio;
 if(media===movie){
 const file=el("face").files[0];
 if(!file)throw Error("Selecciona un rostro para sincronizar");
 status("Sincronizando labios…");
 const form=new FormData();form.append("face",file);form.append("audio",b,"voice.wav");
 b=await (portrait?await internal("/api/faymanlive/render",s,form):await request(url("lip"),s,form)).blob();
 }
 s.throwIfAborted();
 media.src=outputURL=URL.createObjectURL(b);media.hidden=false;
 if(media===movie){
 idle.pause();idle.hidden=photo.hidden=true;
 el("download").href=outputURL;
 el("download").hidden=el("replay").hidden=false;
 }
 status("Reproduciendo…");
 await new Promise((resolve,reject)=>{
 media.onended=resolve;media.onerror=()=>reject(Error("Formato multimedia incompatible"));
 s.addEventListener("abort",resolve,{once:true});
 media.play().catch(()=>{if(!s.aborted)status("Pulsa reproducir en el control multimedia")});
 });
}
async function checkPhoto(mode,s){
 if(["native","portrait"].includes(mode)){
 if(!["image/jpeg","image/png"].includes(el("face").files[0]?.type))throw Error("Selecciona una foto frontal JPG o PNG");
 status("Comprobando la foto…");
 const probe=new FormData();probe.append("face",el("face").files[0]);
 const check=await fetch("/api/faymanlive/render",{method:"POST",signal:s,body:probe,headers:{"X-FaymanLive":"1","X-FaymanLive-Probe":"1"}});
 if(check.status===404)throw Error("Reinicia FeymanField para activar MuseTalk.");
 if(!check.ok)throw Error((await check.json()).detail||"No se pudo consultar MuseTalk");
 const state=await check.json();

 if(!state.ready)throw Error("MuseTalk aún no está disponible");
 if(mode==="native"&&(await (await internal("/api/audio/omnivoice/status",s)).json()).status!=="ready")throw Error("OmniVoice no está disponible");
 }
}
el("animate").onclick=()=>run(async s=>{
 const answer=history.at(-1)?.content;
 if(!answer)throw Error("Primero envía un mensaje");
 await checkPhoto("native",s);
 await speak(answer,s,"native");
 if(!s.aborted){rest();status("Video listo. Puedes repetirlo o descargarlo.")}
});
el("send").onclick=()=>run(async s=>{
 const t=value("text");if(!t)throw Error("Escribe un mensaje");
 const mode=value("mode");
 await checkPhoto(mode,s);
 if(["portrait","tts","video"].includes(mode))url("tts");
 if(mode==="video")url("lip");
 if(mode==="quick")avatar?.think();
 status("Esperando al modelo…");
 const user={role:"user",content:t};
 const answer=await reply([{role:"system",content:value("prompt")+(mode==="quick"?" Contesta de forma conversacional en una o dos frases cortas, sin formato ni emojis.":"")+(["native","portrait"].includes(mode)?" Responde en un máximo de 40 palabras para un clip de voz.":"")},...history.slice(-16),user],s);
 s.throwIfAborted();
 history.push(user,{role:"assistant",content:answer});animationControls();
 line("Tú",t);line("FaymanLive",answer);el("text").value="";
 await speak(answer,s);if(!s.aborted){rest();status("Listo")}
});
el("mic").onclick=()=>{
 if(rec?.state==="recording"){rec.stop();el("mic").disabled=true;return}
 run(async s=>{
 const endpoint=valueLocal()?null:url("stt");
 if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw Error("El micrófono requiere localhost o HTTPS y un navegador compatible");
 const mic=await navigator.mediaDevices.getUserMedia({audio:true});
 try{
 s.throwIfAborted();stream=mic;
 const recorder=rec=new MediaRecorder(mic),chunks=[];
 await new Promise((resolve,reject)=>{
 recorder.ondataavailable=e=>chunks.push(e.data);recorder.onstop=resolve;
 recorder.onerror=()=>reject(Error("Error de grabación"));recorder.start();
 el("mic").disabled=false;el("mic").textContent="Terminar y transcribir";status("Grabando…");
 });
 s.throwIfAborted();
 mic.getTracks().forEach(t=>t.stop());
 const form=new FormData(),type=recorder.mimeType;
 form.append("file",new Blob(chunks,{type}),"mic."+(type.includes("mp4")?"m4a":type.includes("ogg")?"ogg":"webm"));
 form.append("model",value("whisper"));form.append("language","es");
 status("Transcribiendo…");
 let result;
 if(endpoint) result=await (await request(endpoint,s,form)).json();
 else {
 const local=async (path,body)=>{
 const response=await fetch("/api/audio/"+path,{signal:s,method:body?"POST":"GET",body,headers:typeof body==="string"?{"Content-Type":"application/json"}:{},cache:"no-store"});
 if(!response.ok)throw Error("Whisper local · HTTP "+response.status);
 return response.json();
 };
 const ref=await local("references",form);
 if(!ref.reference_id)throw Error("No se pudo guardar la grabación");
 const job=await local("transcriptions",JSON.stringify({reference_id:ref.reference_id}));
 if(!job.id)throw Error("No se pudo iniciar Whisper");
 for(let count=0;count<180;count++){
 await new Promise(resolve=>setTimeout(resolve,1000));
 result=await local("transcriptions/"+encodeURIComponent(job.id));
 if(result.status==="completed")break;
 if(result.status==="failed")throw Error(result.error||"No se pudo transcribir");
 }
 if(result?.status!=="completed")throw Error("Whisper tardó más de tres minutos");
 }
 if(!result.text)throw Error("Sin transcripción");
 el("text").value=result.text;status("Revisa el texto y pulsa Enviar");
 }finally{mic.getTracks().forEach(t=>t.stop())}
 });
};
el("stop").onclick=()=>{endHands();stop();rest()};
function reset(){endHands();stop();rest();history=[];animationControls();el("log").replaceChildren();el("text").value=""}
el("reset").onclick=reset;
el("base").oninput=()=>{if(value("model")===strataModel)el("model").value="";el("key").value="";el("models").replaceChildren();reset()};
el("model").onchange=reset;
el("text").addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey&&!e.isComposing){e.preventDefault();el("send").click()}});
let preparing=false;
async function prepare(){
 if(avatar||preparing||!window.createLivePortrait)return;
 preparing=true;
 try{
 const first=value("mode");
 avatar=await window.createLivePortrait(el("canvas"));
 root.querySelector('option[value="quick"]').hidden=false;
 const preference=(()=>{try{return JSON.parse(localStorage.getItem(storage)||"{}").mode}catch{return null}})();
 if(!active&&first===value("mode")&&!faceURL&&!history.length&&(!preference||preference==="quick")){
 el("mode").value="quick";el("mode").onchange();
 status("Conversación en vivo lista");
 }else animationControls();
 }catch(e){console.debug("Retrato en vivo",e.message)}
 finally{preparing=false}
}
if(value("mode")==="quick")el("mode").value="browser";
el("mode").onchange();
if(root.classList.contains("active"))prepare();
new MutationObserver(()=>{
 if(root.classList.contains("active")){document.querySelector("#title").textContent="FaymanLive";rest();prepare()}
 else {endHands();avatar?.hide();stop();idle.pause()}
}).observe(root,{attributes:true,attributeFilter:["class"]});
window.addEventListener("pagehide",()=>{endHands();avatar?.hide();stop();idle.pause()});
})();