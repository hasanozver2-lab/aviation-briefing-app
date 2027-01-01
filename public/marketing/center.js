// Marketing tools run only after the existing owner login. No third-party scripts or posting credentials.
window.marketing = (() => {
  "use strict";
  const home = "https://aviation-briefing-app-drvd.vercel.app/";
  const channels = {linkedin:"LinkedIn", x_twitter:"X", instagram:"Instagram", whatsapp:"WhatsApp",
    telegram:"Telegram", reddit:"Reddit", facebook:"Facebook", newsletter:"E-posta", google:"Google",
    producthunt:"Product Hunt", university:"Üniversite", partner:"İş ortağı", other:"Diğer", direct:"Doğrudan"};
  const statuses = {draft:"Taslak",planned:"Planlandı",done:"Yayınlandı"};
  const val = id => $(id).value;
  const put = (id, v) => { $(id).value = v; };
  const label = (id, text) => { $(id).textContent = text; };
  const click = (id, action) => { $(id).onclick = action; };
  const options = pairs => pairs.map(([key,name]) => `<option value="${esc(key)}">${esc(name)}</option>`).join("");
  const slug = value => value.trim().toLocaleLowerCase("tr").replaceAll("ı","i").normalize("NFKD")
    .replace(/[\u0300-\u036f]/g,"").replace(/[^a-z0-9]+/g,"-").slice(0,40).replace(/^-+|-+$/g,"") || "briefing";
  const stamp = d => new Date(d.valueOf()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
  const today = () => stamp(new Date()).slice(0,10);
  const longDay = (day, weekday) => new Date(day+"T12:00").toLocaleDateString("tr-TR",{day:"numeric",month:"long",...(weekday?{weekday}:{year:"numeric"})});
  let timer;
  function notice(message) {
    clearTimeout(timer);
    label("mc-status",message);
    $("mc-status").hidden = false;
    timer = setTimeout(() => $("mc-status").hidden=true,4500);
  }
  function download(content, type, name) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([content], {type}));
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href),60000);
  }
  function csv(rows,name) {
    const cell = v => {
      const s = String(v ?? "");
      return '"' + (/^\s*[=+@\-\t\r]/.test(s) ? "'" : "") + s.replaceAll('"','""') + '"';
    };
    download("\ufeff"+rows.map(r=>r.map(cell).join(",")).join("\r\n"),"text/csv;charset=utf-8",name+"-"+today()+".csv");
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); notice("Kopyalandı."); }
    catch { window.prompt("Metni seçip kopyala", text); }
  }
  function tracked(channel, campaign, medium, story="", date="") {
    const link = new URL(home);
    const params = new URLSearchParams({utm_source:channel,utm_medium:medium,utm_campaign:slug(campaign)});
    if (story && date && /^\d{4}-\d\d-\d\d$/.test(date)) params.set("archive",date);
    link.search = params;
    if (story) link.hash = story;
    return link.href;
  }

  // Short links keep channel, medium, photo, day and story in the code itself. api/_short_link.py reads the same letters.
  const channelCodes = {linkedin:"l",x_twitter:"x",instagram:"i",whatsapp:"w",telegram:"t",reddit:"r",facebook:"f",
    newsletter:"n",google:"g",producthunt:"p",university:"u",partner:"b",other:"o",direct:"d"};
  const mediumCodes = {social:"s",qr:"q",email:"e"};
  const photoCodes = {wing:"w",gate:"g",engine:"e",runway:"r",sunset:"s",sky:"k"};
  const DAY = 86400000, FIRST_DAY = Date.parse("2026-01-01");
  function shortLink(channel, campaign, medium, photo, story, date) {
    const days = (Date.parse(date)-FIRST_DAY)/DAY;
    const id = /^story-([0-9a-f]{6})[0-9a-f]*$/.exec(story);
    if (!(days>=0) || (story && !id)) return tracked(channel,campaign,medium,story,date);
    const code = channelCodes[channel]+mediumCodes[medium]+photoCodes[photo]+days.toString(36).padStart(3,"0")+(id?id[1]:"");
    const name = slug(campaign);
    return home+"s/"+code+(name==="aviation-"+date?"":"/"+name);
  }

  // Source edition and language-specific editorial templates.
  let stories = [], edition = "", language = "tr", mailLang = "tr", loaded = false;
  let postId = "", mailId = "", restored = null, plannerMode = "", plans = [];
  const generic = {id:"", publisher:"Aviation Briefing", title:"", date:""};
  const current = () => restored || stories.find(s=>s.id === val("mc-story")) || generic;
  const medium = () => val("mc-channel")==="newsletter" ? "email" : "social";
  const url = qr => shortLink(val("mc-channel"), val("mc-campaign"), qr?"qr":medium(), val("mc-photo"), current().id, current().date||edition);
  const fullPost = () => val("mc-text").trim()+"\n\n"+url(false);
  function articles(data) {
    const seen = new Set();
    return (data.stories || []).flatMap(s => {
      if (!s.headline || s.source_verification_status==="unverified" || !s.story_id || seen.has(s.story_id)) return [];
      seen.add(s.story_id);
      const source = s.original_source || {};
      const words = text => String(text).toLowerCase().match(/[\p{L}\d]{4,}/gu) || [];
      const original = words(source.title);
      const hasMatch = original.some(w=>words(s.headline).includes(w));
      const flag = !/^https?:\/\//i.test(source.url) || !!(original.length && !hasMatch);
      const date = data.date;
      return [{id:s.story_id, date, report:!!s.is_strategic_report,title:s.headline,
        publisher:source.source_name || "Aviation Briefing", original:source.title || "",
        source:/^https?:\/\//i.test(source.url) ? source.url : "", flag,
        lead:!flag && s.narrative_status==="done" ? s.lead || "" : "",
        lang:s.language, published:Date.parse(s.published_at_iso)||0}];
    }).sort((a,b)=>Number(a.flag)-Number(b.flag) || b.published-a.published);
  }
  async function getEdition(date) {
    const res = await fetch("/api/briefing"+(date?"?date="+encodeURIComponent(date):""),{cache:"no-store"});
    if (!res.ok) throw Error("edition");
    return res.json();
  }
  async function refresh() {
    $("mc-refresh").disabled = true;
    label("edition-status","Bülten yükleniyor…");
    try {
      const data = await getEdition();
      edition = data.date || today();
      stories = articles(data);
      $("mc-story").innerHTML = options([["","Uygulama tanıtımı"], ...stories.map(s=>[s.id,(s.flag?"⚠ ":"")+(s.report?"Rapor · ":"")+s.title])]);
      put("mc-story", (stories.find(s=>!s.flag && !s.report && s.source)||generic).id);
      label("edition-status",`${longDay(edition)} bülteni, ${stories.length} içerik${data.status==="stale"?". Güncel bülten okunamadı, eskisi gösteriliyor.":""}`);
      put("mc-campaign","aviation-"+edition);
      put("mail-tag","digest-"+edition);
      put("mail-period","1");
      postId=mailId=""; restored=null;
      generate();
      setupMail(stories);
      loaded = true;
    } catch {
      label("edition-status","Bülten yüklenemedi. Yenilemeyi dene.");
      if (!loaded) generate();
    } finally { $("mc-refresh").disabled=false; }
  }

  function generate() {
    const s = current(), tr = language==="tr";
    const topic = s.report ? (tr?"Sektör raporu":"Industry report") : (tr?"Havacılık gündemi":"Aviation news");
    const title = s.title || (tr?"Havacılık gündemi tek bir yerde":"Your daily aviation briefing");
    const quote = s.id ? `${topic} · ${s.publisher}\n\n${title}` : title;
    const intro = tr ? "Yeni rotaları, filo kararlarını ve sektör raporlarını günlük bültende takip et." :
      "Follow new routes, fleet decisions and industry reports in the daily briefing.";
    const question = s.report ? ["Bu veriler tahminlerinizi nasıl etkiliyor?", "How do these figures affect your forecast?"]
      : /route|service|flight|sefer|hatları/i.test(title) ? ["Bu değişiklik hangi bağlantıları etkileyebilir?", "Which connections could be affected?"]
      : /fleet|aircraft|airbus|boeing|filo|uçak/i.test(title) ? ["Bu karar kapasite planlarını nasıl etkiler?", "What could this mean for capacity planning?"]
      : ["Gelişmeyi ve kaynağını bültende inceleyin.", "Read the briefing and check the original source."];
    const prompt = question[tr?0:1];
    let body = [quote, s.id && s.lang===language ? s.lead : "", s.id ? prompt : intro].filter(Boolean);
    if (["linkedin","instagram"].includes(val("mc-channel"))) body.push(tr?"#Havacılık #Aviation":"#Aviation #Airlines");
    if (val("mc-channel")==="x_twitter") body = [Array.from(quote).slice(0,246).join("")+" #Aviation"];
    if (["whatsapp","telegram","newsletter"].includes(val("mc-channel"))) body = [quote,tr?"Bülteni oku ↓":"Read the briefing ↓"];
    put("mc-title",title.slice(0,180));
    put("mc-text",body.join("\n\n").slice(0,4000));
    document.querySelectorAll("[data-lang]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.lang===language));
    $("mc-source").innerHTML = s.id ?
      `${s.flag?"⚠ Başlık ve kaynak uyuşmayabilir. Paylaşmadan önce kontrol et.<br>":""}${esc(s.publisher)} · ${s.source?`<a href="${esc(s.source)}" target="_blank" rel="noopener noreferrer">${esc(s.original||"Kaynağı aç")}</a>`:"Kayıtlı taslak"}<br>Başlık özgün dilinde kalır. Metni düzenleyebilirsin.` :
      "Görsel ve bağlantı uygulamanın ana sayfasını açar.";
    redraw();
  }

  function paintQr(canvas, link) {
    const code = qrcode(0, "M");
    code.addData(link);
    code.make();
    const count = code.getModuleCount(), step = 14;
    canvas.width = canvas.height = (count+8)*step;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle="#fff";
    ctx.fillRect(0,0,canvas.width,canvas.height);
    ctx.fillStyle="#040914";
    for(let y=0;y<count;y++) for(let x=0;x<count;x++) if(code.isDark(y,x)) ctx.fillRect((x+4)*step,(y+4)*step,step,step);
  }
  const pictures = new Map();
  function draw() {
    const canvas=$("mc-canvas");
    const img = pictures.get(val("mc-photo"));
    const wide = val("mc-format")==="wide", tall=val("mc-format")==="story";
    const w=canvas.width=wide?1200:1080, h=canvas.height=tall?1920:wide?630:1080;
    const c=canvas.getContext("2d");
    c.fillStyle="#152538"; c.fillRect(0,0,w,h);
    if(img?.naturalWidth) {
      const scale=Math.max(w/img.naturalWidth,h/img.naturalHeight);
      const iw=img.naturalWidth*scale, ih=img.naturalHeight*scale;
      c.drawImage(img,(w-iw)/2,(h-ih)/2,iw,ih);
    }
    const shade=c.createLinearGradient(0,0,0,h);
    [[0,.68],[.27,.07],[.54,.56],[.85,.94],[1,.99]].forEach(([n,a])=>shade.addColorStop(n,`rgba(4,14,32,${a})`));
    c.fillStyle=shade; c.fillRect(0,0,w,h);
    const withQr=$("mc-card-qr").checked;
    const x=wide?50:62, top=tall?174:52, bottom=h-(tall?185:wide?40:52);
    const qr=!withQr?0:wide?176:218, footer=withQr?qr:110;
    c.fillStyle="#e21e2b";c.beginPath();c.roundRect(x,top,64,64,17);c.fill();
    c.save();c.translate(x+32,top+31);c.rotate(Math.PI/4);c.fillStyle="white";
    c.beginPath();c.moveTo(0,-23);
    for(const p of [[4,-17],[4,-5],[21,6],[21,11],[4,6],[3,15],[10,20],[10,23],[0,20],[-10,23],[-10,20],[-3,15],[-4,6],[-21,11],[-21,6],[-4,-5],[-4,-17]]) c.lineTo(...p);
    c.fill();c.restore();
    c.fillStyle="white";c.font="bold 38px Arial"; c.fillText("Aviation Briefing",x+82,top+46);
    const width=wide&&withQr?w-2*x-qr-32:w-2*x;
    const title=val("mc-title").trim()||"Aviation Briefing";
    let size=wide?56:72, lines;
    for(;size>=24;size-=2) {
      c.font=`bold ${size}px Arial`;
      lines=[""];
      for(const word of title.split(/\s+/)) {
        const test=(lines.at(-1)+" "+word).trim();
        if(c.measureText(test).width>width && lines.at(-1)) lines.push(word);
        else lines[lines.length-1]=test;
      }
      if(lines.length*size*1.13 < (wide?258:tall?690:450)) break;
    }
    const baseline=bottom-(wide?78:footer+55);
    let y=baseline-(lines.length-1)*size*1.13;
    for(const line of lines) {c.fillText(line,x,y,width);y+=size*1.13;}
    c.fillStyle="#ff3646";c.fillRect(x,baseline+30,75,7);
    c.fillStyle="#e7edf7";c.font="bold 27px Arial";
    const s=current();
    const source=[s.publisher, s.date || (s.id?"":edition)].filter(Boolean).join("   /   ");
    c.fillText(source,x,bottom-(wide?0:83),w-x*2-qr-20);
    const where=val("mc-channel")==="instagram"?1:0;
    const pointer=withQr?["Bülteni okumak için okut","Scan to read the briefing"]:
      [["Haberin bağlantısı gönderide","Haberin bağlantısı profilde"][where],["Open the link in the post","Open the link in the profile"][where]];
    if(!wide) {c.font="28px Arial";c.fillText(pointer[language==="tr"?0:1],x,bottom-34);}
    if(!withQr) return;
    c.imageSmoothingEnabled=false;
    c.drawImage($("mc-qr"),w-x-qr,bottom-qr,qr,qr);
  }
  function redraw() {
    const id=val("mc-photo");
    if(!pictures.has(id)) {
      const img=new Image();
      pictures.set(id,img);
      img.onload=draw;
      img.src="/aviation/"+id+".jpg";
    }
    const s=current();
    label("mc-url",url(false).replace("https://",""));
    $("mc-open").href=url(false);
    $("link-photo").src="/aviation/"+id+".jpg";
    label("link-title",s.id?stories.find(row=>row.id===s.id)?.title||s.title:"Aviation Briefing");
    label("link-goal",s.id?"bu habere":"uygulamaya");
    $("link-note").hidden=val("mc-channel")!=="instagram";
    label("mc-count",Array.from(fullPost()).length+" karakter · link dahil");
    paintQr($("mc-qr"),url(true));
    draw();
  }
  function saveImage(id, suffix) {
    $(id).toBlob(blob=>blob?download(blob,"image/png",slug(val("mc-campaign"))+"-"+suffix+".png"):notice("Görsel oluşturulamadı."));
  }
  click("mc-image",()=>saveImage("mc-canvas","card"));
  click("mc-code",()=>saveImage("mc-qr","qr"));
  click("mc-copy",()=>copy(fullPost()));
  click("mc-link",()=>copy(url(false)));
  click("mc-share",async()=>{
    if(!navigator.share) return copy(fullPost());
    try {await navigator.share({text:val("mc-text"),url:url(false)});}
    catch(e) {if(e.name!=="AbortError") copy(fullPost());}
  });
  $("mc-channel").innerHTML=options(Object.entries(channels));
  $("mc-channel").onchange=generate;
  $("mc-story").onchange=()=>{restored=null;postId="";generate();};
  $("mc-title").oninput=draw;
  $("mc-text").oninput=()=>label("mc-count",Array.from(fullPost()).length+" karakter · link dahil");
  $("mc-campaign").oninput=redraw;
  $("mc-campaign").onchange=()=>put("mc-campaign",slug(val("mc-campaign")));
  $("mc-format").onchange=$("mc-photo").onchange=$("mc-card-qr").onchange=redraw;
  click("mc-generate",generate);
  document.querySelectorAll("[data-lang]").forEach(b=>b.onclick=()=>{language=b.dataset.lang;generate();});

  // Planner keeps a snapshot, so changing the news feed won't change scheduled copy.
  const localKey="aviation.owner.calendar.v1";
  const WEEK_ITEMS=2;
  let week=new Date(), dayFilter="", editingKind="post";
  const dayKey = d=>stamp(d).slice(0,10);
  const localDay = item=>dayKey(new Date(item.when));
  const trTime = d=>new Date(d).toLocaleString("tr-TR",{day:"numeric",month:"short",year:"numeric",hour:"2-digit",minute:"2-digit"});
  async function syncPlans(operation="list",item) {
    const result=await callAdmin("admin_plan",getSavedKey(),{operation,item});
    plannerMode=result.mode;
    if(plannerMode==="device") {
      let local=JSON.parse(localStorage.getItem(localKey)||"[]");
      if(item) local=local.filter(row=>row.id!==item.id);
      if(operation==="save") local.push(item);
      if(item) localStorage.setItem(localKey,JSON.stringify(local));
      plans=local;
    } else plans=result.items;
    label("plan-storage",plannerMode==="device"?"Yalnızca bu tarayıcıda saklanır.":"Ortak takvim · Upstash");
    renderPlans();
  }
  function renderPlans() {
    const start=new Date(week);
    start.setDate(start.getDate()-(start.getDay()+6)%7);
    const days=Array.from({length:7},(_,i)=>{const d=new Date(start);d.setDate(d.getDate()+i);return d;});
    label("week-name",days.map(d=>d.toLocaleDateString("tr-TR",{day:"numeric",month:"short"})).filter((_,i)=>i===0||i===6).join(" – "));
    $("mc-week").innerHTML=days.map(d=>{
      const day=dayKey(d);
      const items=plans.filter(row=>localDay(row)===day).sort((a,b)=>a.when.localeCompare(b.when));
      const shown=items.slice(0,WEEK_ITEMS).map(row=>`<span class="mc-day-items">${esc(row.title)}</span>`).join("");
      const more=items.length>WEEK_ITEMS?`<small class="mc-day-more">+${items.length-WEEK_ITEMS} içerik</small>`:"";
      return `<button data-day="${day}" aria-pressed="${day===dayFilter}" ${day===today()?'aria-current="date"':""} aria-label="${longDay(day,"long")}, ${items.length} içerik">
        ${d.toLocaleDateString("tr-TR",{weekday:"short"})}<strong>${d.getDate()}</strong>${items.length?`<i>${items.length}</i>`:""}${shown}${more}</button>`;
    }).join("");
    label("plan-title",dayFilter?longDay(dayFilter,"long"):"Tüm içerikler");
    $("plan-all").hidden=!dayFilter;
    const rows=plans.filter(row=>!dayFilter||localDay(row)===dayFilter).sort((a,b)=>a.when.localeCompare(b.when));
    $("mc-plans").innerHTML=rows.map(row=>`<article>
      <div><small>${trTime(row.when)} · ${esc(channels[row.channel])} · ${esc(statuses[row.status])}</small>
      <strong>${esc(row.title)}</strong><small>${esc(row.campaign)}</small></div>
      <div class="mc-buttons"><button class="btn" data-edit="${esc(row.id)}">Düzenle</button>
      <button class="btn" data-done="${esc(row.id)}">${row.status==="done"?"Geri al":"Yayınlandı işaretle"}</button>
      <button class="mc-link" data-remove="${esc(row.id)}">Sil</button></div>
    </article>`).join("")||(dayFilter?"<p>Bu gün için plan yok.</p>":"<p>Henüz içerik yok. Stüdyoda bir gönderi hazırla veya bülten planla.</p>");
    $("mc-ics").disabled=!plans.length;
  }
  function beginPlan(kind) {
    editingKind=kind;
    const found=plans.find(row=>row.id===(kind==="post"?postId:mailId));
    put("plan-time",found?stamp(new Date(found.when)):(dayFilter||today())+"T"+(kind==="post"?"12:00":"08:00"));
    put("plan-state",found?.status||"planned");
    $("plan-dialog").showModal();
  }
  function buildPlan() {
    const mail=editingKind==="mail";
    const s=current();
    const id=(mail?mailId:postId)||crypto.randomUUID();
    const item={id,kind:editingKind,when:new Date(val("plan-time")).toISOString(),status:val("plan-state")};
    if(mail) return {...item,channel:"newsletter",language:mailLang,campaign:slug(val("mail-tag")),
      title:val("mail-subject"), text:val("mail-intro"),story:JSON.stringify(selectedMail().map(s=>({
        id:s.id,title:s.title,date:s.date,publisher:s.publisher})))};
    return {...item,channel:val("mc-channel"),language,campaign:slug(val("mc-campaign")),
      title:val("mc-title"),text:val("mc-text"),story:s.id,publisher:s.publisher, date:s.date || "",
      photo:val("mc-photo"),format:val("mc-format")};
  }
  $("plan-form").onsubmit=async e=>{
    e.preventDefault();
    if(editingKind==="mail" && selectedMail().length>20) {
      alert("Takvim taslağı için en fazla 20 başlık seç. İndirme için bu sınır uygulanmaz.");return;
    }
    const item=buildPlan();
    if(new TextEncoder().encode(JSON.stringify(item)).length>30000){alert("Kayıt için metni veya seçilen başlıkları kısalt.");return;}
    if(!item.title.trim()) {alert("Önce başlık gir.");return;}
    $("plan-save").disabled=true;
    try {
      await syncPlans("save",item);
      if(item.kind==="post") postId=""; else mailId="";
      $("plan-dialog").close();
      week=new Date(item.when);dayFilter=localDay(item);
      tab("calendar"); notice("Plan kaydedildi.");
    } catch {alert("Kaydedilemedi. Bağlantını ve depolama ayarlarını kontrol et.");}
    finally {$("plan-save").disabled=false;}
  };
  click("mc-plan",()=>beginPlan("post"));
  click("mail-plan",()=>beginPlan("mail"));
  click("plan-cancel",()=>$("plan-dialog").close());
  click("plan-all",()=>{dayFilter="";renderPlans();});
  click("plan-add",()=>{postId="";restored=null;generate();tab("studio");});
  for(const dir of [-1,1]) click(dir<0?"week-prev":"week-next",()=>{
    week.setDate(week.getDate()+7*dir);dayFilter="";renderPlans();
  });
  $("mc-week").onclick=e=>{
    const day=e.target.closest("[data-day]")?.dataset.day;
    if(day){dayFilter=dayFilter===day?"":day;renderPlans();}
  };
  $("mc-plans").onclick=async e=>{
    const {edit,done,remove}=e.target.dataset;
    const item=plans.find(row=>row.id===(edit||done||remove));
    if(!item)return;
    if(remove||done) {
      if(remove&&!confirm("Bu planı silmek istiyor musun?"))return;
      try {await syncPlans(remove?"delete":"save",{...item,status:item.status==="done"?"planned":"done"});}
      catch {notice("Takvim güncellenemedi.");}
      return;
    }
    if(item.kind==="mail") {
      mailRequest++;mailId=item.id;mailLang=item.language;
      const selected=JSON.parse(item.story);
      setupMail([...selected,...stories.filter(s=>!selected.some(t=>t.id===s.id))],selected.length);
      put("mail-intro",item.text);put("mail-subject",item.title);put("mail-tag",item.campaign);
      previewMail();tab("mail");
    } else {
      postId=item.id;language=item.language;
      restored={...stories.find(s=>s.id===item.story),id:item.story,publisher:item.publisher,date:item.date,title:item.title};
      if(!Array.from($("mc-story").options).some(o=>o.value===item.story)) $("mc-story").add(new Option(item.title,item.story));
      put("mc-story",item.story);put("mc-channel",item.channel);put("mc-campaign",item.campaign);
      put("mc-photo",item.photo);put("mc-format",item.format);
      generate();put("mc-text",item.text);put("mc-title",item.title);redraw();tab("studio");
    }
    notice("Düzenleme açık. Planı yeniden kaydettiğinde güncellenecek.");
  };
  click("mc-ics",()=>{
    const fmt=d=>new Date(d).toISOString().replace(/[-:]/g,"").split(".")[0]+"Z";
    const escapeIcs=v=>v.replace(/[\\;,]/g,"\\$&").replace(/\r?\n|\r/g,"\\n");
    const lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Aviation Briefing//Content Calendar//TR"];
    for(const item of plans) lines.push("BEGIN:VEVENT","UID:"+item.id+"@aviation-briefing","DTSTAMP:"+fmt(Date.now()),
      "DTSTART:"+fmt(item.when),"DURATION:PT15M","SUMMARY:"+channels[item.channel]+" · "+escapeIcs(item.title),
      "DESCRIPTION:"+escapeIcs(item.text),"END:VEVENT");
    lines.push("END:VCALENDAR");
    download(lines.join("\r\n")+"\r\n","text/calendar;charset=utf-8","aviation.ics");
  });

  // Reporting windows use UTC, matching the aggregate counters.
  const media={social:"sosyal medya",qr:"QR",email:"e-posta",referral:"bağlantı",organic:"arama",direct:"doğrudan"};
  const campaignName=name=>name==="untracked"?"Etiketsiz":name;
  const linkKind=row=>{
    const kind=media[row.medium]||row.medium;
    return row.channel.toLocaleLowerCase("tr")===kind?row.channel:`${row.channel}, ${kind}`;
  };
  let reportRows=[], period=14;
  function results() {
    const days=new Set(latestData.timeline_14d.slice(-period).map(d=>d.date));
    const groups=new Map(), sum={};
    const names=["views","qr","story_open","signups","pwa_install","standalone_open","offline_download","qr_share"];
    for(const r of latestData.campaigns||[]) {
      if(!days.has(r.day))continue;
      const id=[r.source,r.campaign,r.medium].join("|");
      const row=groups.get(id)||{channel:channels[r.source]||r.source, campaign:r.campaign, medium:r.medium};
      for(const k of names) {
        const n=k==="qr"?(r.medium==="qr"?r.views||0:0):r[k]||0;
        row[k]=(row[k]||0)+n; sum[k]=(sum[k]||0)+n;
      }
      groups.set(id,row);
    }
    const cols=["Görüntüleme","QR ile gelen","Haber açma","Yeni abone","Kurulum","Uygulama açılışı","Çevrimdışı indirme","QR paylaşımı"];
    $("mc-summary").innerHTML=names.map((k,i)=>`<div class="kpi"><span class="kpi-lbl">${cols[i]}</span><span class="kpi-val">${(sum[k]||0).toLocaleString("tr-TR")}</span></div>`).join("");
    document.querySelectorAll("[data-period]").forEach(b=>b.setAttribute("aria-pressed",Number(b.dataset.period)===period));
    const ranked=Array.from(groups.values()).sort((a,b)=>b.views-a.views);
    reportRows=[["Platform","Kampanya","Tür",...cols], ...ranked.map(row=>[row.channel,row.campaign,row.medium,...names.map(k=>row[k])])];
    // The kind of link is written under the campaign, so the QR column would repeat it.
    const shown=names.filter(k=>k!=="qr" && (sum[k] || k==="views"));
    $("mc-table").innerHTML=ranked.length?`<table><thead><tr><th>Kampanya</th>${shown.map(k=>`<th class="num">${cols[names.indexOf(k)]}</th>`).join("")}</tr></thead><tbody>${
      ranked.map(row=>`<tr><td><strong>${esc(campaignName(row.campaign))}</strong><small>${esc(linkKind(row))}</small></td>${
        shown.map(k=>`<td class="num">${row[k].toLocaleString("tr-TR")}</td>`).join("")}</tr>`).join("")}</tbody></table>`:
      "<p>Bu dönemde ölçülen görüntüleme yok. Etiketli bağlantı ilk kez açıldığında sonuçlar burada görünür.</p>";
    const reach=Object.entries(latestData.channel_readers||{}).filter(([,n])=>n).sort((a,b)=>b[1]-a[1]);
    $("mc-bars").innerHTML=reach.map(([key,n])=>`<div>${esc(channels[key]||key)}<i style="width:${100*n/reach[0][1]}%"></i>${Number(n)}</div>`).join("")||"<p>Henüz platform verisi yok.</p>";
    $("mc-report").disabled=!groups.size;
  }
  $("mc-period").onclick=e=>{
    const days=e.target.closest("[data-period]")?.dataset.period;
    if(days){period=Number(days);results();}
  };
  click("mc-report",()=>csv(reportRows,"kampanya"));

  let mailItems=[], eligible=[], mailRequest=0;
  const selectedMail=()=>Array.from($("mail-options").querySelectorAll("input:checked"),el=>mailItems[Number(el.value)]);
  function audience() {
    eligible=(latestData.subscribers||[]).filter(s=>s.morning_digest===true && s.email);
    const roles=new Set(eligible.map(s=>s.role_label||s.role||"Diğer"));
    $("mail-role").innerHTML=options([["","Tüm roller"],...Array.from(roles,r=>[r,r])]);
    filterAudience();
  }
  function filterAudience() {
    const rows=eligible.filter(s=>!val("mail-role")||(s.role_label||s.role||"Diğer")===val("mail-role"));
    label("mail-count",rows.length+" uygun adres · "+latestData.kpis.subscribers_total+" kayıt");
    $("mail-csv").disabled=!rows.length;
    return rows;
  }
  $("mail-role").onchange=filterAudience;
  click("mail-csv",()=>csv([["email","role","subscribed_at"],...filterAudience().map(s=>[s.email,s.role_label||s.role,s.subscribed_at])],"bulten"));
  function mailDefaults() {
    const weekly=val("mail-period")==="7";
    const title=mailLang==="tr"?(weekly?"Haftalık havacılık raporu":"Günün havacılık bülteni"):(weekly?"Weekly aviation report":"Daily aviation briefing");
    put("mail-subject",title+" · "+edition);
    put("mail-intro",mailLang==="tr"?"Havacılık dünyasından seçtiğimiz gelişmeleri ve sektör raporlarını aşağıda bulabilirsin.":
      "Here are our selected aviation stories and industry reports. Open any headline to read the full briefing.");
    document.querySelectorAll("[data-mail-lang]").forEach(b=>b.setAttribute("aria-pressed",b.dataset.mailLang===mailLang));
  }
  function setupMail(items, count) {
    mailItems=items;
    mailDefaults();
    $("mail-options").innerHTML=items.map((s,i)=>`<label><input type="checkbox" value="${i}" ${i<(count??4)&&(!s.flag||count!==undefined)?"checked":""}><span>${esc(s.title)}<br><small>${s.flag?"⚠ Kontrol et · ":""}${esc(s.publisher)} ${esc(s.date)}</small></span></label>`).join("")||"<p>Bülten için içerik bulunamadı.</p>";
    previewMail();
  }
  $("mail-period").onchange=async()=>{
    const seq=++mailRequest;
    mailId="";
    if(val("mail-period")==="1") {setupMail(stories);return;}
    label("mail-options","Son 7 gün taranıyor…");
    previewMail();
    const days=Array.from({length:6},(_,i)=>new Date(Date.parse(edition+"T12:00Z")-86400000*(i+1)).toISOString().slice(0,10));
    const loadedDays=await Promise.allSettled(days.map(day=>getEdition(day)));
    if(seq!==mailRequest)return;
    const all=new Map();
    const valid=loadedDays.filter(r=>r.status==="fulfilled");
    for(const day of [stories,...valid.map(r=>articles(r.value))]) {
      for(const story of day) if(!all.has(story.id)) all.set(story.id,story);
    }
    const recent=Array.from(all.values()).sort((a,b)=>Number(a.flag)-Number(b.flag)||b.published-a.published);
    setupMail(recent,7);
    if(valid.length<6)notice(`${valid.length+1} günlük içerik bulundu. Eksik günler atlandı.`);
  };
  function mailBody() {
    const tr=mailLang==="tr";
    const path=s=>tracked("newsletter",val("mail-tag"),"email",s?.id,s?.date);
    return `<div style="background:white;color:#152238;font:16px/1.5 Arial,sans-serif;max-width:640px;margin:auto;padding:24px">
      <div style="border-top:4px solid #c70a0c;padding:14px 0;font-weight:bold;color:#bf1121">Aviation Briefing</div>
      <h2 style="line-height:1.16;margin:5px 0">${esc(val("mail-subject"))}</h2>
      <p style="margin:16px 0">${esc(val("mail-intro")).replace(/\n/g,"<br>")}</p>
      ${selectedMail().map(s=>`<section style="padding:15px 0;border-top:1px solid #dde2ec"><div style="color:#546278;font-size:13px">${esc(s.publisher)} ${esc(s.date)}</div>
        <a target="_blank" rel="noopener noreferrer" style="color:#17243e;font-weight:bold" href="${esc(path(s))}">${esc(s.title)}</a></section>`).join("")}
      <a style="display:inline-block;background:#c70a0c;color:white;padding:9px 16px;border-radius:10px;text-decoration:none" target="_blank" rel="noopener noreferrer" href="${esc(path())}">${tr?"Bülteni aç":"Read more"}</a>
      <div style="font-size:12px;color:#526074;margin-top:20px">${tr?"Sabah bülteninden ayrılmak için uygulamadaki Desk & Pro Access bölümünde sabah bülteni seçimini kaldır ve kaydet.":"To unsubscribe, disable the morning briefing in Desk & Pro Access and save."}</div></div>`;
  }
  function previewMail() {
    $("mail-preview").innerHTML=mailBody();
    label("mail-selected",`${selectedMail().length} / ${mailItems.length} seçili`);
    for(const id of ["mail-eml","mail-print","mail-html","mail-plan"]) $(id).disabled=!selectedMail().length||!val("mail-subject").trim();
  }
  document.querySelectorAll("[data-mail-lang]").forEach(b=>b.onclick=()=>{mailLang=b.dataset.mailLang;mailDefaults();previewMail();});
  for(const id of ["mail-tag","mail-subject","mail-intro","mail-options"]) $(id).oninput=previewMail;
  click("mail-clear",()=>{$("mail-options").querySelectorAll("input").forEach(c=>c.checked=false);previewMail();});
  const htmlMail=()=>`<!doctype html><html lang="${mailLang}"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${esc(val("mail-subject"))}</title><body>${mailBody()}</body></html>`;
  click("mail-html",()=>download(htmlMail(),"text/html;charset=utf-8",slug(val("mail-tag"))+".html"));
  click("mail-print",()=>window.print());
  click("mail-eml",()=>{
    const base64=v=>btoa(Array.from(new TextEncoder().encode(v),c=>String.fromCharCode(c)).join(""));
    const subject=Array.from(val("mail-subject")).join("").match(/.{1,10}/gu).map(s=>"=?UTF-8?B?"+base64(s)+"?=").join("\r\n ");
    const body=base64(htmlMail()).match(/.{1,76}/g).join("\r\n");
    download(["X-Unsent: 1","Subject: "+subject,"MIME-Version: 1.0","Content-Type: text/html; charset=UTF-8",
      "Content-Transfer-Encoding: base64","",body,""].join("\r\n"),"message/rfc822",slug(val("mail-tag"))+".eml");
  });

  function tab(name) {
    for(const b of document.querySelectorAll("[data-tab]")) {
      b.setAttribute("aria-pressed",b.dataset.tab===name);
      $("mc-"+b.dataset.tab).hidden=b.dataset.tab!==name;
    }
    if(name==="insights")results();
    if(name==="calendar")renderPlans();
  }
  function activate(open) {
    $("dash").hidden=open;
    $("mc").hidden=!open;
    $("nav-marketing").setAttribute("aria-pressed",open);
    $("nav-stats").setAttribute("aria-pressed",!open);
    if(open && !loaded && !$("mc-refresh").disabled) {
      tab("studio");
      refresh();
      syncPlans().catch(()=>label("plan-storage","Takvime bağlanılamadı. Tekrar dene."));
    }
  }
  click("nav-stats",()=>{history.replaceState(null,"",location.pathname);activate(false);});
  click("nav-marketing",()=>{history.replaceState(null,"","#marketing");activate(true);});
  click("mc-refresh",()=>{if(confirm("Kaydedilmemiş stüdyo ve bülten düzenlemeleri sıfırlansın mı?")){mailRequest++;refresh();}});
  document.querySelectorAll("[data-tab]").forEach(b=>b.onclick=()=>tab(b.dataset.tab));
  return {csv,update() {
    $("workspace-nav").hidden=false;
    $("mc-ephemeral").hidden=!!latestData.storage?.persistent;
    activate(location.hash==="#marketing");
    results(); audience();
  }};
})();
