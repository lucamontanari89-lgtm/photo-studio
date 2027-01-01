/* folder.js - the pages work inside the user's own folder.
   Chrome / Edge File System Access: the user allows the Photo Studio folder once (it contains 9 Studio files); the
   pages save choices there as they are made and move photos between the step folders (1 Inbox -> 2 Selected /
   7 Archive, ...). Never deletes: a move is copy, verify the size, then remove the original. Every move is logged
   and can be undone. Shared by every page (inlined at build time); the self-check drives it on a private test folder. */
const FS={h:null,name:''};
/* where things live (studio.py paths), relative to the allowed folder */
const psJoin=(a,b)=>a?a+'/'+b:b, psFlat=(P,r)=>P.flat?r.split('/').join('_'):r, psName=p=>(p||'').split('/')[0];
const FS_MEDIA=/\.(jpe?g|heic|heif|png|tiff?|cr2|cr3|nef|arw|dng|raf|orf|rw2|mov|mp4)$/i;
const FS_SKIP=new Set(['9 Studio files','$RECYCLE.BIN','System Volume Information']);
const FS_MARK=['9 Studio files'];
async function fsMarked(h){for(const m of FS_MARK){try{await h.getDirectoryHandle(m);return true}catch(e){}}return false}
const fsIdb=(mode,fn)=>new Promise((ok,ko)=>{const r=indexedDB.open('photo-studio',1);r.onupgradeneeded=()=>r.result.createObjectStore('h');
 r.onerror=()=>ko(r.error);r.onsuccess=()=>{const t=r.result.transaction('h',mode),q=fn(t.objectStore('h'));t.oncomplete=()=>ok(q&&q.result);t.onerror=()=>ko(t.error)}});
async function fsRemembered(){try{const h=await fsIdb('readonly',s=>s.get('root'));if(h&&await h.queryPermission({mode:'readwrite'})==='granted'){FS.h=h;FS.name=h.name}return h||null}catch(e){return null}}
async function fsConnect(){            // call from a click
 let h=null;try{h=await fsIdb('readonly',s=>s.get('root'))}catch(e){}
 if(h&&await h.requestPermission({mode:'readwrite'})!=='granted')h=null;
 if(h&&!(await fsMarked(h)))h=null;
 if(!h)h=await window.showDirectoryPicker({mode:'readwrite',id:'photo-studio'});
 if(!(await fsMarked(h)))throw new Error('Pick the Photo Studio folder (it contains 9 Studio files).');
 try{await fsIdb('readwrite',s=>s.put(h,'root'))}catch(e){}
 FS.h=h;FS.name=h.name;return h}
async function fsDir(path,create){let d=FS.h;for(const p of path.split('/').filter(Boolean))d=await d.getDirectoryHandle(p,{create:!!create});return d}
const fsSplit=p=>{const a=p.split('/');const f=a.pop();return [a.join('/'),f]};
async function fsWrite(path,text){const [dp,f]=fsSplit(path);const fh=await (await fsDir(dp,true)).getFileHandle(f,{create:true});
 const w=await fh.createWritable();await w.write(text);await w.close()}
async function fsRead(path){const [dp,f]=fsSplit(path);return await (await (await (await fsDir(dp)).getFileHandle(f)).getFile()).text()}
async function fsExists(path){try{const [dp,f]=fsSplit(path);const d=await fsDir(dp);try{await d.getFileHandle(f)}catch(e){await d.getDirectoryHandle(f)}return true}catch(e){return false}}
async function fsCount(dir,top){let n=0;for await(const [k,v] of dir.entries()){if(top&&FS_SKIP.has(k))continue;
 if(v.kind==='directory')n+=await fsCount(v,false);else if(FS_MEDIA.test(k))n++}return n}
async function fsTotal(){return await fsCount(FS.h,true)}
async function fsFree(dir,name){const m=name.match(/^(.*?)(\.[^.]*)?$/);let k=0,n=name;
 for(;;){try{await dir.getFileHandle(n);k++;n=m[1]+'__e2_'+k+(m[2]||'')}catch(e){return n}}}
async function fsMove(src,dst){        // -> the destination path actually used; on any problem the original stays and the copy goes
 const [sd,sf]=fsSplit(src),[dd,df]=fsSplit(dst);const sdir=await fsDir(sd),fh=await sdir.getFileHandle(sf),file=await fh.getFile();
 const ddir=await fsDir(dd,true),name=await fsFree(ddir,df),out=await ddir.getFileHandle(name,{create:true});
 try{const w=await out.createWritable();await w.write(file);await w.close();
  if((await out.getFile()).size!==file.size)throw new Error('copy of '+src+' came out incomplete: original left in place');
  await sdir.removeEntry(sf)}catch(e){if(await fsExists(src))try{await ddir.removeEntry(name)}catch(x){}throw e}
 return (dd?dd+'/':'')+name}
async function fsApply(pairs,tag,work){  // pairs [[from,to,may be absent],...] relative to the allowed folder; log + result in work
 const logf=work+'/page_moves_'+tag+'.json',before=await fsTotal(),todo=[],missing=[],moves=[];
 let prev=null;try{prev=JSON.parse(await fsRead(logf))}catch(e){}
 if(prev&&!prev.undone)for(const m of prev.moves)if(!(await fsExists(m[0]))||await fsExists(m[1]))moves.push(m);   // an earlier Apply, also one cut short: still undoable
 const old=new Set(moves.map(m=>m[0]));
 for(const [p,q,opt] of pairs){if(await fsExists(p))todo.push([p,q]);else if(!old.has(p)&&!opt)missing.push(p)}
 const write=(list,complete,extra)=>fsWrite(logf,JSON.stringify(Object.assign({when:new Date().toISOString(),by:'page',stage:tag,complete,requested:pairs.length,
  moved:list.length,missing,sidecars:prev&&!prev.undone&&prev.sidecars||[],moves:list},extra),null,1));
 await write(moves.concat(todo),false);     // the plan goes on disk first: if the page is closed half-way, Undo and Apply still know every photo
 try{for(const [p,q] of todo)moves.push([p,await fsMove(p,q)])}catch(e){try{await write(moves,false)}catch(x){}throw e}
 const after=await fsTotal(),ok=before===after&&!missing.length;
 await write(moves,true,{photos_before:before,photos_after:after,conserved:ok});
 await fsWrite(work+'/APPLY_RESULT.txt','requested='+pairs.length+' moved='+moves.length+' missing='+missing.length+' | photos '+before+' -> '+after+' | '+(ok?'CONSERVED':'CHECK')+'\n');
 return {moved:moves.length,missing,conserved:ok,moves}}
/* optional (settings.json "sidecars"): a small photo.jpg.xmp next to each discarded photo, read by darktable and
   digiKam: rejected, with the reason as its description. Never replaces a sidecar that is already there. */
const fsX=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const fsXmp=why=>'<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n<x:xmpmeta xmlns:x="adobe:ns:meta/">\n <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'+
 '  <rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:digiKam="http://www.digikam.org/ns/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/" xmp:Rating="-1" digiKam:PickLabel="1">'+
 (why?'\n   <dc:description><rdf:Alt><rdf:li xml:lang="x-default">'+fsX(why)+'</rdf:li></rdf:Alt></dc:description>':'')+'\n  </rdf:Description>\n </rdf:RDF>\n</x:xmpmeta>\n<?xpacket end="w"?>\n';
async function fsSidecars(list,tag,work){  // list [[photo path, why]]; what was written is logged so Undo can take it back
 const done=[];for(const [p,why] of list){const q=p+'.xmp';if(await fsExists(q))continue;const t=fsXmp(why);await fsWrite(q,t);done.push([q,new Blob([t]).size])}
 if(done.length){const f=work+'/page_moves_'+tag+'.json',log=JSON.parse(await fsRead(f));log.sidecars=(log.sidecars||[]).concat(done);await fsWrite(f,JSON.stringify(log,null,1))}
 return done.length}
async function fsUndo(tag,work){         // -> {back, left}: left = files that could not go back; they stay in the log
 const log=JSON.parse(await fsRead(work+'/page_moves_'+tag+'.json')),left=[];let back=0;if(log.undone)return {back,left};
 for(const [q,size] of log.sidecars||[]){try{const [d,f]=fsSplit(q),dir=await fsDir(d),file=await (await dir.getFileHandle(f)).getFile();
  if(file.size===size)await dir.removeEntry(f);         // our own file, untouched since Apply: taken back
  else{const m=log.moves.find(x=>x[1]+'.xmp'===q);if(m)await fsMove(q,m[0]+'.xmp')}}catch(e){}}   // changed by another app: it travels back with the photo
 for(const [src,dst] of log.moves.slice().reverse()){const there=await fsExists(dst),home=await fsExists(src);
  if(there&&!home){await fsMove(dst,src);back++}else if(there||!home)left.unshift([src,dst])}   // home and not there: it never moved
 if(left.length)log.moves=left;else log.undone=new Date().toISOString();
 log.sidecars=[];await fsWrite(work+'/page_moves_'+tag+'.json',JSON.stringify(log,null,1));return {back,left}}
const fsUndone=r=>'Put back '+r.back+' files. '+(r.left.length?r.left.length+' could not go back, because they were moved since or another file has their place: '+r.left.slice(0,3).map(m=>fsX(m[1])).join(', ')+(r.left.length>3?'…':''):'Everything is where it was before Apply.');
/* the folder pill in a page's top bar: Connect / saved / problem */
function fsPill(el,onReady){const set=(t,cls)=>{el.textContent=t;el.className='fspill '+(cls||'')};
 if(!window.showDirectoryPicker){set('Chrome or Edge can save here','off');el.title='This browser cannot work inside a folder: Save choices downloads a small file to send to Claude.';return {saved(){},set}}
 set('Connect folder','go');
 el.onclick=async()=>{try{await fsConnect();set('Saved in '+FS.name,'ok');onReady&&onReady()}catch(e){if(e.name!=='AbortError'){set('Not connected','err');el.title=e.message}}};
 fsRemembered().then(h=>{if(FS.h){set('Saved in '+FS.name,'ok');onReady&&onReady()}else if(h)set('Reconnect '+h.name,'go')});
 return {saved(){if(FS.h)set('Saved in '+FS.name,'ok')},set}}
let fsT=null;
function fsAutosave(path,getText,pill){if(!FS.h)return;clearTimeout(fsT);fsT=setTimeout(async()=>{try{await fsWrite(path,getText());pill&&pill.saved()}
 catch(e){pill&&pill.set('Not saved: '+e.message,'err')}},350)}
/* the guide line under the top bar. base(): the advice for the page's state now; say(): a result that stays
   (say(null) goes back to the advice) */
function fsGuide(el,step,base){let msg=null,cls='';
 const draw=()=>{el.className='guide'+(msg?' '+cls:'');el.innerHTML='<b class="st">'+step+'</b><span>'+(msg||base())+'</span>'};
 draw();return {say(h,c){msg=h;cls=c||'';draw()},refresh:draw}}
