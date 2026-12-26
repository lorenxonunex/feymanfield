// A calibrated portrait. Both inputs are served by the signed-in user's output route.
window.createLivePortrait=async function(canvas){
 const data=async path=>{
   const r=await fetch("/api/outputs/faymanlive-"+path,{cache:"no-store"});
   if(!r.ok)throw Error("Este retrato preparado no está disponible en tu cuenta");
   return r;
 };
 const [clip,depth]=await Promise.all([data("poses-9fb2f4.mp4").then(r=>r.blob()),
   data("depth-9fb2f4.bin").then(r=>r.arrayBuffer()).then(b=>new Uint8Array(b))]);
 if(depth.length!==193*241)throw Error("Falta la profundidad del retrato");
 const video=document.createElement("video");
 video.muted=true;video.playsInline=true;video.preload="auto";
 const src=URL.createObjectURL(clip), frames=[];
 function wait(event){
   return new Promise((resolve,reject)=>{
     const timer=setTimeout(()=>fail(),6000);
     function done(){clearTimeout(timer);video.onerror=null;video["on"+event]=null;resolve()}
     function fail(){clearTimeout(timer);video.onerror=null;video["on"+event]=null;reject(Error("No se pudo leer el video del retrato"))}
     video["on"+event]=done;video.onerror=fail;
   });
 }
 try{
   const loaded=wait("loadeddata");video.src=src;await loaded;
   // Closed lips, vowel groups, teeth, rounded lips and intermediate opening.
   for(const frame of [36,50,16,12,39,38,21,41,46]){
     const ready=wait("seeked");video.currentTime=(frame+.25)/25;await ready;
     frames.push(await createImageBitmap(video));
   }
 }finally{URL.revokeObjectURL(src)}
 // Both renderers project the same depth mesh. Denser samples follow the eyelids.
 const W=768,H=960,cols=97,ys=[];
 for(let y=0;y<=H;y+=y>=264&&y<368?1:8)ys.push(y);
 const rows=ys.length,N=cols*rows;
 const geometry=new Float32Array(N*4),bones=[],moving=[];
 const clamp=x=>Math.min(1,Math.max(0,x));
 const smooth=x=>{x=clamp(x);return x*x*(3-2*x)};
 const bell=(x,y)=>Math.exp(-x*x-y*y);
 for(let j=0;j<rows;j++)for(let i=0;i<cols;i++){
   const k=j*cols+i,x=i*8,y=ys[j],right=x>390;
   geometry[k*4+2]=x/W;geometry[k*4+3]=y/H;
   const d=depth[Math.round(y/4)*193+2*i]/255;
   const edge=smooth(Math.min(x,W-x,y,H-y)/116);
   const weight=smooth((d-.14)/.37)*edge;
   const head=weight*(1-smooth((y-645)/220));
   const dx=x-(right?500:277),u=dx/(right?57:56);
   const dy=y-(right?307:332)-dx*(right?-.21:-.03);
   const curve=Math.min(1,u*u);
   const upper=-18+21*curve,lower=18-12*curve;
   // Move lash line and lower lid toward the same curved seam.
   const end=10-7*curve;
   const lid=dy<upper?(end-upper)*smooth((dy+53)/(upper+53)):
             dy>lower?(end-lower)*(1-smooth((dy-lower)/26)):end-dy;
   const eye=smooth((1.16-Math.abs(u))/.36);
   const iris=eye*smooth((35-Math.hypot(dx,dy))/14);
   const mx=x-423,my=y-569+.125*mx;
   const corner=bell((Math.abs(mx)-77)/42,my/41);
   const brow=bell(dx/75,(dy+61)/25);
   const cheek=bell(dx/87,(dy-72)/69);
   const chin=bell(mx/131,(my-87)/75);
   bones.push({x:x-394,y:y-380,z:(d-.41)*307,head,weight,
     breath:weight*(.38+.62*smooth((y-645)/200))});
   if(x>135&&x<666&&y>=176&&y<775) moving.push({k,
     lid:lid*eye,iris,corner,side:mx<0?-1:1,cheek,chin,brow,
     inner:brow*clamp(.5+dx*(right?-1:1)/88),
     lower:eye*bell(0,(dy-16)/17),right});
 }
 const gl=canvas.getContext("webgl2",{alpha:false,antialias:false,preserveDrawingBuffer:true});
 const scale=gl?1:.625;
 canvas.width=W*scale;canvas.height=H*scale;
 let draw;
 if(gl){
   gl.viewport(0,0,canvas.width,canvas.height);
   const program=gl.createProgram();
   function shader(type,code){
     const s=gl.createShader(type);
     gl.shaderSource(s,"#version 300 es\nprecision highp float;\n"+code);
     gl.compileShader(s);
     if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
     gl.attachShader(program,s);
   }
   shader(gl.VERTEX_SHADER,`
   layout(location=0) in vec4 point;
   out vec2 uv;
   void main(){
      uv=point.zw;
      gl_Position=vec4(point.x/384.-1.,1.-point.y/480.,0.,1.);
   }`);
   shader(gl.FRAGMENT_SHADER,`
   in vec2 uv;
   out vec4 color;
   uniform sampler2D firstPose,secondPose;
   uniform float blend;
   void main(){color=mix(texture(firstPose,uv),texture(secondPose,uv),blend);}`);
   gl.linkProgram(program);
   if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
   gl.useProgram(program);
   const blend=gl.getUniformLocation(program,"blend");
   gl.uniform1i(gl.getUniformLocation(program,"firstPose"),0);
   gl.uniform1i(gl.getUniformLocation(program,"secondPose"),1);
   const indices=[];
   for(let j=0;j<rows-1;j++)for(let i=0;i<cols-1;i++){
     const k=j*cols+i;
     indices.push(k,k+1,k+cols,k+cols,k+1,k+cols+1);
   }
   gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
   gl.bufferData(gl.ARRAY_BUFFER,geometry.byteLength,gl.DYNAMIC_DRAW);
   gl.enableVertexAttribArray(0);gl.vertexAttribPointer(0,4,gl.FLOAT,false,0,0);
   gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,gl.createBuffer());
   gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(indices),gl.STATIC_DRAW);
   const textures=frames.map(image=>{
     const tex=gl.createTexture();gl.bindTexture(gl.TEXTURE_2D,tex);
     gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
     gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE);
     gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE);
     gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,image);
     image.close();return tex;
   });
   draw=(a,b,m)=>{
     gl.bufferSubData(gl.ARRAY_BUFFER,0,geometry);
     gl.uniform1f(blend,m);
     gl.activeTexture(gl.TEXTURE0);gl.bindTexture(gl.TEXTURE_2D,textures[a]);
     gl.activeTexture(gl.TEXTURE1);gl.bindTexture(gl.TEXTURE_2D,textures[b]);
     gl.drawElements(gl.TRIANGLES,indices.length,gl.UNSIGNED_SHORT,0);
   };
 }else{
   // Scan-convert projected strips on browsers with hardware acceleration off.
   const ctx=canvas.getContext("2d",{alpha:false}),w=canvas.width,h=canvas.height;
   const temp=document.createElement("canvas");temp.width=W;temp.height=H;
   const tc=temp.getContext("2d",{willReadFrequently:true});
   const textures=frames.map(f=>{
     tc.drawImage(f,0,0);f.close();
     return tc.getImageData(0,0,W,H).data;
   });
   const output=ctx.createImageData(w,h),pixels=output.data;
   const row=new Uint16Array(cols),xs=new Float32Array(cols),vs=new Float32Array(cols);
   draw=(a,b,m)=>{
     row.fill(0);
     const A=textures[a],B=textures[b],stride=4*cols;
     let n=0;
     for(let y=0;y<h;y++){
       const py=(y+.5)/scale;
       for(let i=0;i<cols;i++){
         let j=row[i],k=(j*cols+i)*4;
         while(j<rows-2&&geometry[k+stride+1]<=py){j++;k+=stride}
         row[i]=j;
         const r=clamp((py-geometry[k+1])/Math.max(.01,geometry[k+stride+1]-geometry[k+1]));
         xs[i]=(geometry[k]+r*(geometry[k+stride]-geometry[k]))*scale;
         vs[i]=ys[j]+r*(ys[j+1]-ys[j]);
       }
       let x=0;
       for(let i=0;i<cols-1;i++){
         const size=1/Math.max(.01,xs[i+1]-xs[i]);
         for(;x<w&&x+.5<xs[i+1];x++){
           const r=(x+.5-xs[i])*size;
           const u=Math.min(W-1,Math.max(0,(i+r)*8|0));
           const v=Math.min(H-1,Math.max(0,vs[i]+r*(vs[i+1]-vs[i])|0));
           const q=4*(v*W+u);
           for(let c=0;c<3;c++)pixels[n++]=A[q+c]+m*(B[q+c]-A[q+c]);
           pixels[n++]=255;
         }
       }
     }
     ctx.putImageData(output,0,0);
   };
 }
 let running=false,last=0,blinkAt=0,closing=-1,lookAt=0,gx=0,gy=0,tx=0,ty=0;
 let phrase="",anchor=0,offset=0,previous=0,current=0,changed=0,raf;
 let state="idle",stateAt=0,until=0,smile=0,brow=0,inner=0,tilt=0,opening=0;
 let gesture=0,nodAt=0,turn=0,turnTarget=0,turnAt=0;
 function pose(ch){
   if(!ch||/[mbp\s.,!¿?¡:;]/i.test(ch))return 0;
   if(/[aá]/i.test(ch))return 1;
   if(/[eé]/i.test(ch))return 2;
   if(/[iyí]/i.test(ch))return 3;
   if(/[oó]/i.test(ch))return 4;
   if(/[uúü]/i.test(ch))return 5;
   if(/[fstzcv]/i.test(ch))return 6;
   return 7;
 }
 function mood(text){
   if(/lo siento|lamento|triste|dolor|difícil|preocup|p[eé]rdida|entiendo (que|cómo)|ánimo/i.test(text))return "care";
   if(/hola|buen[oa]s? (días|tardes|noches)|jaj|jej|gracias|felic|genial|encanta|alegr|excelente|perfecto|me gusta|un gusto|qué bien/i.test(text))return "warm";
   if(/increíble|sorprend|vaya|guau|asombro|¡/.test(text))return "surprise";
   if(/[¿?]/.test(text))return "question";
   return "explain";
 }
 // Coordinates are in portrait pixels. Blend separate muscles rather than switching poses.
 const feelings={
   idle:[.13,1,0,0],listen:[.26,5,1,.035],think:[0,-1,2,-.035],
   warm:[1,8,0,.038],care:[-.24,0,10,-.052],
   question:[.37,10,1,.058],surprise:[.52,13,0,-.016],explain:[.08,3,0,-.012]
 };
 function enter(next){
   state=next;stateAt=performance.now();nodAt=stateAt+180;
   if(state==="think"){tx=-6;ty=-2;lookAt=stateAt+690}
   else{tx=ty=0;lookAt=stateAt+850}
 }
 function project(t,blink){
   const sin=Math.sin;
   const yaw=.044*sin(.78*t)+.017*sin(1.97*t)+turn;
   const pitch=.026*sin(1.23*t)+gesture;
   const roll=.021*sin(.94*t)+tilt;
   const ca=Math.cos(yaw),sa=sin(yaw),cb=Math.cos(pitch),sb=sin(pitch),cc=Math.cos(roll),sc=sin(roll);
   const breath=5.3*sin(t*1.46)+1.1*sin(t*2.95);
   for(let i=0;i<N;i++){
     const p=bones[i],x=p.x*ca+p.z*sa,z=p.z*ca-p.x*sa;
     const y=p.y*cb+z*sb,zoom=1750/(1750+p.z-z*cb+p.y*sb);
     geometry[4*i]=394+p.x+p.head*((x*cc-y*sc)*zoom-p.x);
     geometry[4*i+1]=380+p.y+p.head*((x*sc+y*cc)*zoom-p.y)+breath*p.breath;
   }
   for(const bone of moving){
     const i=4*bone.k;
     const lift=brow*(bone.right?1:.77)*bone.brow+inner*bone.inner;
     geometry[i]+=gx*bone.iris*(1-blink)+smile*bone.corner*bone.side*6;
     geometry[i+1]+=blink*bone.lid+gy*bone.iris*(1-blink)-lift
       +opening*bone.chin-smile*(bone.corner*13+bone.cheek*6+bone.lower*3*(1-blink))
       +blink*bone.brow*2;
   }
 }
 function tick(ms){
   if(!running)return;
   raf=requestAnimationFrame(tick);
   if(ms-last<30||document.hidden)return;
   const dt=Math.min(65,ms-last);last=ms;
   if(ms>=blinkAt&&closing<0)closing=0;
   let blink=0;
   if(closing>=0){
     closing+=dt;
     blink=smooth(closing/97)*(1-smooth((closing-177)/172));
     if(closing>=349){closing=-1;blinkAt=ms+1850+Math.random()*2550}
   }
   if(ms>lookAt){
     lookAt=ms+670+Math.random()*1720;
     tx=Math.random()<.44?0:Math.random()*9-4.5;ty=Math.random()*4-2;
   }
   if(ms>turnAt){turnAt=ms+1200+Math.random()*1800;turnTarget=(Math.random()-.5)*.065}
   turn+=(turnTarget-turn)*(1-Math.exp(-dt/510));
   gx+=(tx-gx)*(1-Math.exp(-dt/68));gy+=(ty-gy)*(1-Math.exp(-dt/68));
   const idx=offset+Math.floor(Math.max(0,ms-anchor)/68);
   const target=phrase?pose(phrase[idx]):0;
   if(target!==current){previous=current;current=target;changed=ms-Math.min(dt*.48,31)}
   const m=smooth((ms-changed+12)/67);
   if(!phrase&&until&&ms>until){until=0;enter("idle")}
   const [s,b,f,r]=feelings[state],rate=1-Math.exp(-dt/245);
   const emphasis=Math.exp(-Math.max(0,ms-stateAt)/930);
   smile+=(s*(.68+.32*emphasis)-smile)*rate;
   brow+=(b*(.47+.53*emphasis)-brow)*rate;
   inner+=(f-inner)*rate;tilt+=(r-tilt)*rate;
   const gap=[0,6,3,2,3,1,1,2,1];
   opening+=((gap[previous]*(1-m)+gap[current]*m)-opening)*(1-Math.exp(-dt/61));
   const since=ms-nodAt;
   gesture=since<0?0:Math.sin(since*.009)*Math.exp(-since/420)*(state==="question"?-.068:.067);
   if(since>1400&&(phrase||state==="listen"))nodAt=ms+Math.random()*1550;
   project(ms/1000,blink);
   draw(previous,current,m);
 }
 return {
   show(){if(!running){running=true;blinkAt=performance.now()+900;raf=requestAnimationFrame(tick)}},
   hide(){running=false;cancelAnimationFrame(raf);phrase="";until=0;enter("idle")},
   listen(){until=0;enter("listen")},
   think(){until=0;enter("think")},
   start(text){phrase=text;offset=0;anchor=performance.now();until=0;enter(mood(text));blinkAt=Math.min(blinkAt,anchor+680)},
   sync(index){
     if(!phrase)return;
     offset=index;anchor=performance.now();
     if(/[.!?]\s+$/.test(phrase.slice(0,index)))enter(mood(phrase.slice(index)));
   },
   end(){const talking=!!phrase;phrase="";until=performance.now()+(talking?970:10)},
   depth:true
 };
};
