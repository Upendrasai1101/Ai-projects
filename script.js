'use strict';
const guestOnly = document.querySelector('meta[name="panda-guest-only"]')?.content === '1';

// ── State ──
let sessionId        = 'sess_' + Date.now();
let isLoading        = false;
let ttsEnabled       = false;
let isListening      = false;
let recognition      = null;
let chatSessions     = [];
let currentSession   = null;
let currentMessages  = [];
let pendingFiles     = [];
let currentStudioType = 'image';
let accountState = null;
let accountsAvailable = false;
let accountReady = false;
let authMode = "login";
let accountPasswordMin = 15;
let entryPrompt = false;
let authBusy = false;

const $          = id => document.getElementById(id);
const chatBox    = () => $('chat-box');
const userInput  = () => $('user-input');
const sendBtn    = () => $('send-btn');
const statusBar  = () => $('status-bar');
const chatList   = () => $('chat-list');
const topbarTitle= () => $('topbar-title');
const sidebarEl  = () => $('sidebar');

// ── Theme ──
(function(){
    const s = localStorage.getItem('pandaTheme') || 'light';
    document.documentElement.setAttribute('data-theme', s);
    const b = $('theme-toggle'); if(b) b.textContent = s==='dark'?'☀️':'🌙';
})();

// ── Sessions ──
(function(){
    try { chatSessions = guestOnly ? [] : JSON.parse(localStorage.getItem('pandaSessions') || '[]'); }
    catch { chatSessions = []; }
    renderChatList();
})();

const LANG_MAP = {
    en:'Respond in English.',te:'Respond fully in Telugu (తెలుగు లో జవాబు ఇవ్వండి).',
    hi:'Respond fully in Hindi (हिंदी में उत्तर दें).',ta:'Respond fully in Tamil.',
    es:'Respond fully in Spanish.',fr:'Respond fully in French.',de:'Respond fully in German.',
    ja:'Respond fully in Japanese.',zh:'Respond fully in Chinese.',ar:'Respond fully in Arabic.',
};

// Studio configuration per type
const STUDIO_CONFIG = {
    image: {badge:'Unsplash photo search',badgeClass:'engine-badge cf',hint:'Try: bamboo forest, mountains, architecture'},
    video: {badge:'Pexels stock video search',badgeClass:'engine-badge pexels',hint:'Try: waterfall, city skyline, sunset'},
    audio: {badge:'Existing audio library',badgeClass:'engine-badge pixabay',hint:'Choose a mood or category, such as lofi, jazz, or ambient'},
};

// UTILITIES
// ════════════════════════════════════════
function mobileChat(){return window.matchMedia('(max-width: 768px), (pointer: coarse)').matches;}
function focusComposer(){if(!mobileChat())userInput()?.focus();}
function scrollToAnswer(row){
    const box=chatBox();if(!box||!row)return;
    requestAnimationFrame(()=>requestAnimationFrame(()=>{
        if(row.parentNode===box)box.scrollTop+=row.getBoundingClientRect().top-box.getBoundingClientRect().top-12;
    }));
}
function scrollToBottom(){
    const b=chatBox(); if(!b) return;
    requestAnimationFrame(()=>requestAnimationFrame(()=>{ b.scrollTop=b.scrollHeight; }));
}
function setStatus(msg,cls){
    const bar=statusBar(); if(!bar) return;
    bar.textContent=msg||''; bar.className=msg?('show '+(cls||'')):'';
}
function escHtml(s){
    return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}
function renderMd(text){
    const lines=String(text??'').replace(/\r\n?/g,'\n').split('\n');
    const blocks=[];let paragraph=[],items=[],listTag='ul';
    const inline=value=>String(value).split(/(`[^`\n]+`)/g).map((part,i)=>{
        if(i%2)return '<code>'+escHtml(part.slice(1,-1))+'</code>';
        return escHtml(part).replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>').replace(/\*(.+?)\*/g,'<em>$1</em>');
    }).join('');
    const flush=()=>{
        if(paragraph.length){blocks.push('<p>'+paragraph.join('<br>')+'</p>');paragraph=[];}
        if(items.length){blocks.push('<'+listTag+'>'+items.map(x=>'<li>'+x+'</li>').join('')+'</'+listTag+'>');items=[];}
    };
    const cells=line=>{
        let v=line.trim();if(v.startsWith('|'))v=v.slice(1);if(v.endsWith('|')&&!v.endsWith('\\|'))v=v.slice(0,-1);
        return v.split(/(?<!\\)\|/).map(x=>x.trim().replace(/\\\|/g,'|'));
    };
    for(let i=0;i<lines.length;i++){
        const line=lines[i].trim(),fence=line.match(/^```([\w+-]*)\s*$/);
        if(fence){
            flush();let code=[];while(i+1<lines.length&&!/^\s*```\s*$/.test(lines[i+1]))code.push(lines[++i]);
            if(i+1<lines.length)i++;
            blocks.push('<pre><code class="language-'+escHtml(fence[1])+'">'+escHtml(code.join('\n'))+'</code></pre>');continue;
        }
        if(line.includes('|')&&i+1<lines.length&&lines[i+1].includes('|')){
            const header=cells(line),separator=cells(lines[i+1]);
            if(header.length>1&&header.length===separator.length&&separator.every(x=>/^:?-{3,}:?$/.test(x))){
                flush();i++;let rows=[];
                while(i+1<lines.length&&lines[i+1].includes('|')){
                    const row=cells(lines[i+1]);if(row.length!==header.length)break;
                    i++;rows.push('<tr>'+row.map(x=>'<td>'+inline(x)+'</td>').join('')+'</tr>');
                }
                blocks.push('<div class="md-table-wrap"><table><thead><tr>'+header.map(x=>'<th>'+inline(x)+'</th>').join('')+'</tr></thead><tbody>'+rows.join('')+'</tbody></table></div>');continue;
            }
        }
        if(!line){flush();continue;}
        const heading=line.match(/^(#{1,3})\s+(.*)$/);
        if(heading){flush();const n=heading[1].length;blocks.push('<h'+n+'>'+inline(heading[2])+'</h'+n+'>');continue;}
        const item=line.match(/^([-*]|\d+\.)\s+(.*)$/);
        if(item){const tag=/^\d/.test(item[1])?'ol':'ul';if(paragraph.length||items.length&&tag!==listTag)flush();listTag=tag;items.push(inline(item[2]));continue;}
        if(items.length)flush();
        paragraph.push(inline(line).replace(/&lt;br\s*\/?&gt;/gi,'<br>'));
    }
    flush();return blocks.join('');
}

const AUDIO_TRACKS_BY_CATEGORY = {
    happy: ['https://cdn.pixabay.com/download/audio/happy-track-1.mp3', 'https://cdn.pixabay.com/download/audio/happy-track-2.mp3'],
    lofi: ['https://cdn.pixabay.com/download/audio/lofi-track-1.mp3', 'https://cdn.pixabay.com/download/audio/lofi-track-2.mp3'],
    cinematic: ['https://cdn.pixabay.com/download/audio/cinematic-track-1.mp3', 'https://cdn.pixabay.com/download/audio/cinematic-track-2.mp3'],
    nature: ['https://cdn.pixabay.com/download/audio/nature-track-1.mp3', 'https://cdn.pixabay.com/download/audio/nature-track-2.mp3'],
    techno: ['https://cdn.pixabay.com/download/audio/techno-track-1.mp3', 'https://cdn.pixabay.com/download/audio/techno-track-2.mp3'],
    meditation: ['https://cdn.pixabay.com/download/audio/meditation-track-1.mp3', 'https://cdn.pixabay.com/download/audio/meditation-track-2.mp3'],
    epic: ['https://cdn.pixabay.com/download/audio/epic-track-1.mp3', 'https://cdn.pixabay.com/download/audio/epic-track-2.mp3'],
    jazz: ['https://cdn.pixabay.com/download/audio/jazz-track-1.mp3', 'https://cdn.pixabay.com/download/audio/jazz-track-2.mp3'],
    ambient: ['https://cdn.pixabay.com/download/audio/ambient-track-1.mp3', 'https://cdn.pixabay.com/download/audio/ambient-track-2.mp3'],
};

function attachAudioFallback(aud, data, errorMessage, outputEl) {
    const category = String((data.category || 'ambient') || 'ambient').toLowerCase();
    const trackPool = AUDIO_TRACKS_BY_CATEGORY[category] || AUDIO_TRACKS_BY_CATEGORY.ambient;
    const track0 = trackPool[0];
    const track1 = trackPool[1];
    let triedFallback = false;

    aud.onerror = () => {
        const currentSrc = aud.currentSrc || aud.src;
        if (!triedFallback) {
            const fallbackUrl = currentSrc === track0 ? track1 : (currentSrc === track1 ? track0 : track1);
            if (fallbackUrl && fallbackUrl !== currentSrc) {
                triedFallback = true;
                aud.src = fallbackUrl;
                aud.load();
                return;
            }
        }

        if (outputEl) {
            outputEl.innerHTML = `<div class="studio-status">⚠️ ${escHtml(errorMessage)}</div>`;
        } else {
            aud.insertAdjacentHTML('afterend', `<div style="color:var(--muted);font-size:11px;margin-top:4px">⚠️ ${escHtml(errorMessage)}</div>`);
        }
    };

    aud.src = data.url || track0;
}

// ════════════════════════════════════════
// DOWNLOAD HELPERS
// All downloads are local — no external redirect
// ════════════════════════════════════════

/**
 * Download a file from a URL by proxying through fetch.
 * Falls back to opening in new tab if CORS blocks fetch.
 */
async function downloadFromUrl(url, fname){
    try{
        const res  = await fetch(url);
        const blob = await res.blob();
        const burl = URL.createObjectURL(blob);
        const a    = document.createElement('a');
        a.href=burl; a.download=fname;
        document.body.appendChild(a); a.click(); document.body.removeChild(a);
        setTimeout(()=>URL.revokeObjectURL(burl), 10000);
    }catch{
        // CORS fallback — open in new tab
        window.open(url,'_blank');
    }
}

/**
 * Download from base64 (used for CF image — raw PNG bytes).
 */
function downloadFromBase64(b64, mime, fname){
    try{
        const bytes=atob(b64); const buf=new Uint8Array(bytes.length);
        for(let i=0;i<bytes.length;i++) buf[i]=bytes.charCodeAt(i);
        const blob=new Blob([buf],{type:mime});
        const url=URL.createObjectURL(blob);
        const a=document.createElement('a'); a.href=url; a.download=fname;
        document.body.appendChild(a); a.click(); document.body.removeChild(a);
        setTimeout(()=>URL.revokeObjectURL(url),10000);
    }catch(e){
        console.error('Download failed:',e); alert('Download failed. Try again.');
    }
}

// ════════════════════════════════════════
// PROFILE & USER IDENTITY (V8.3)
// ════════════════════════════════════════
async function applyGuestProfile() {
  if(guestOnly){applyUserName('Guest');return;}
  if(accountState)return;
  try {
    const res=await fetch('/profile');const data=await res.json();
    if(!accountState)applyUserName(data.profile?.name||'there');
  } catch {}
}
function applyUserName(name) {
  document.querySelectorAll('[data-user-name]').forEach(el=>el.textContent=name);
}

// ════════════════════════════════════════
// SOURCES RENDERING (V8.3)
// ════════════════════════════════════════
function renderSources(sources, live=false) {
  if (!sources || !sources.length) return '';
  let excerptsLeft = 3;
  const links = sources
    .filter(s => typeof s?.url === 'string' && /^https?:\/\//i.test(s.url))
    .map(s => {
      if (live) {
        try {
          const parsed = new URL(s.url);
          if (!parsed.hostname || parsed.username || parsed.password || /[\s\\]/.test(s.url)) return '';
        } catch { return ''; }
      }
      const url = escHtml(s.url);
      const title = escHtml(s.title || 'Source');
      const source = escHtml(s.source || 'Unknown');
      const date = live && /^\d{4}-\d{2}-\d{2}$/.test(s.published_date)
        ? ` · <time>${escHtml(s.published_date)}</time>` : '';
      let excerpt = '';
      if (live && s.show_excerpt && typeof s.content === 'string' && s.content && excerptsLeft > 0) {
        excerptsLeft--;
        excerpt = `<div class="source-excerpt"><strong>Source excerpt (${source})</strong> ${escHtml(s.content.slice(0,400))}</div>`;
      }
      return `<a href="${url}" target="_blank" rel="noopener" style="display:flex;gap:6px;align-items:center;font-size:0.78rem;color:var(--accent);text-decoration:none;padding:4px 0;margin:2px 0;">
        <span style="opacity:0.5">↗</span>
        <span>${title} — ${source}${date}</span>
      </a>${excerpt}`;
    }).join('');
  if (!links) return '';
  return `<div style="margin-top:10px;padding-top:8px;border-top:0.5px solid var(--border);">
    <div style="font-size:10px;text-transform:uppercase;letter-spacing:0.6px;color:var(--muted);margin-bottom:6px;font-weight:700;">Sources</div>
    <div style="display:flex;flex-direction:column;gap:0;">${links}</div>
  </div>`;
}

// ════════════════════════════════════════
// MESSAGE RENDERING
// ════════════════════════════════════════
function addMsgActions(wrap, text){
    const a=document.createElement('div'); a.className='msg-actions';
    if(!guestOnly && 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window){
    const lb=document.createElement('button'); lb.className='tts-msg-btn'; lb.innerHTML='🔊 Listen';
    lb.onclick=()=>{
        if(window.speechSynthesis.speaking){window.speechSynthesis.cancel();lb.innerHTML='🔊 Listen';lb.classList.remove('speaking');return;}
        const plain=text.replace(/[#*`_\[\]()>~<]/g,'').slice(0,600);
        const utt=new SpeechSynthesisUtterance(plain);
        const lc=$('lang-select')?$('lang-select').value:'en';
        utt.lang=lc==='te'?'te-IN':lc==='hi'?'hi-IN':lc==='ta'?'ta-IN':'en-US'; utt.rate=0.95;
        utt.onstart=()=>{lb.innerHTML='⏹ Stop';lb.classList.add('speaking');};
        utt.onend=()=>{lb.innerHTML='🔊 Listen';lb.classList.remove('speaking');};
        window.speechSynthesis.speak(utt);
    };
    a.appendChild(lb);
    }
    const r=document.createElement('div'); r.className='emoji-reactions';
    ['👍','❤️','😊','🔥','👏'].forEach(e=>{
        const b=document.createElement('button'); b.className='emoji-btn'; b.textContent=e;
        b.onclick=()=>b.classList.toggle('reacted'); r.appendChild(b);
    });
    wrap.appendChild(a); wrap.appendChild(r);
}

function addFeedbackActions(parent,token){
    if(typeof token!=='string')return;const group=document.createElement('div');group.className='feedback-actions';const status=document.createElement('span');status.className='account-muted';status.setAttribute('role','status');
    const buttons=[];for(const [rating,label] of [['helpful','Helpful'],['not_helpful','Not helpful']]){
        const b=document.createElement('button');b.type='button';b.className='admin-inline-button';b.textContent=label;b.setAttribute('aria-pressed','false');buttons.push(b);
        b.onclick=async()=>{buttons.forEach(x=>x.disabled=true);try{await accountRequest('/account/feedback',{method:'POST',body:JSON.stringify({token,rating})});buttons.forEach(x=>x.setAttribute('aria-pressed',String(x===b)));status.textContent='Feedback saved.';}catch(e){status.textContent=e.message;}finally{buttons.forEach(x=>x.disabled=false);}};group.append(b);
    }group.append(status);parent.append(group);
}
function responseMessage(reply,data,live=false){return {role:'ai',content:reply,live,searched:!!data.searched,sources:data.sources||[],file_type:data.file_type,widget_type:data.widget_type,widget_data:data.widget_data,feedback_token:data.feedback_token};}

function getBotReplyText(data){
    const candidates=[data?.reply,data?.response,data?.answer,data?.text];
    for(const value of candidates){
        if(typeof value === 'string' && value.trim()) return value.trim();
        if(value !== undefined && value !== null && value !== '') return String(value).trim();
    }
    return "I couldn't generate a response based on the search context. Please rephrase or try again.";
}

function appendMessage(role,content,searched,fileBadge,sources,live=false,feedbackToken=null){
    const w=document.getElementById('welcome'); if(w) w.remove();
    const box=chatBox(); if(!box) return null;
    const normalizedContent = (content ?? '').toString().trim();
    if(!normalizedContent && role==='ai'){
        content = "I couldn't generate a response based on the search context. Please rephrase or try again.";
    } else if(!normalizedContent && role==='user'){
        return null;
    }
    const row=document.createElement('div'); row.className=`msg-row ${role}`;
    const av=document.createElement('div');
    av.className=role==='ai'?'avatar panda':'avatar user-av';
    av.textContent=role==='ai'?'🐼':'👤';
    row.appendChild(av);
    const mc=document.createElement('div'); mc.className='msg-content';
    if(role==='ai'&&searched){const b=document.createElement('div');b.className='search-badge';b.textContent=live?'🌐 Live Search':'🌐 Web sources';mc.appendChild(b);}
    if(fileBadge){const b=document.createElement('div');b.className='file-badge';b.textContent=`📁 ${fileBadge}`;mc.appendChild(b);}
    const bub=document.createElement('div'); bub.className=role==='ai'?'bubble ai':'bubble user';
    bub.innerHTML=role==='ai'?renderMd(content):escHtml(content);
    mc.appendChild(bub);
    if(sources?.length) mc.insertAdjacentHTML('beforeend',renderSources(sources,live));
    if(role==='ai'){addMsgActions(mc,content);if(feedbackToken)addFeedbackActions(mc,feedbackToken);}
    row.appendChild(mc); box.appendChild(row);
    if(role==='ai' && mobileChat() && isLoading)scrollToAnswer(row);else scrollToBottom();
    return row;
}

function showLoading(){
    const box=chatBox(); if(!box) return;
    const row=document.createElement('div'); row.id='loading-msg'; row.className='msg-row ai';
    const av=document.createElement('div'); av.className='avatar panda'; av.textContent='🐼'; row.appendChild(av);
    const mc=document.createElement('div'); mc.className='msg-content';
    const bub=document.createElement('div'); bub.className='bubble ai';
    bub.innerHTML='<div class="typing-dots"><span></span><span></span><span></span></div>';
    mc.appendChild(bub); row.appendChild(mc); box.appendChild(row); scrollToBottom();
}
function hideLoading(){const el=$('loading-msg');if(el)el.remove();}

// ════════════════════════════════════════
// FILE UPLOAD
// ════════════════════════════════════════
function updateFilePreview(){
    const p=$('file-preview'); if(!p) return;
    if(!pendingFiles.length){p.innerHTML='';p.classList.remove('show');return;}
    p.classList.add('show');
    p.innerHTML='📎 '+pendingFiles.map((f,i)=>`<span class="file-tag">${escHtml(f.name)} <span class="file-tag-remove" onclick="removeFile(${i})">✕</span></span>`).join('');
}
function removeFile(idx){pendingFiles.splice(idx,1);updateFilePreview();}

// ── V8.2: Cloud-aware status messages per file type ──────────────────────────
// Maps file extension → human-readable cloud processing status.
// Shown in the status bar while the server-side cloud API call runs.
// Replaces the old generic "Analysing file..." message.
const FILE_PROCESSING_STATUS = {
    jpg: 'Analyzing image...', jpeg: 'Analyzing image...', png: 'Analyzing image...',
    bmp: 'Analyzing image...', tiff: 'Analyzing image...',
    pdf: 'Reading PDF...', docx: 'Reading Word document...',
    xlsx: 'Reading Excel spreadsheet...', pptx: 'Reading PowerPoint...',
};
function queueUploadFiles(files){
    if (!files.length) return;
    const valid = files.filter(f => Object.hasOwn(FILE_PROCESSING_STATUS, f.name.split('.').pop().toLowerCase()));
    if (valid.length !== files.length) {
        setStatus('Only PDF, DOCX, XLSX, PPTX and image files are supported.', '');
    }
    if (valid.length) {
        pendingFiles = [...pendingFiles, ...valid];
        updateFilePreview();
        const i = userInput();
        if (i) { i.placeholder = 'Ask about the file...'; focusComposer(); }
    }
}

function getFileStatusMsg(files) {
    // If multiple files, show generic message
    if (files.length > 1) return '📎 Processing files...';
    const ext = files[0].name.split('.').pop().toLowerCase();
    return FILE_PROCESSING_STATUS[ext] || '📁 Analysing file...';
}

async function uploadAndAnalyze(){
    if(!accountReady || !pendingFiles.length) return;
    showChat();
    const question=(userInput()?.value.trim())||'Please summarize this file';
    const fileNames=pendingFiles.map(f=>f.name).join(', ');
    isLoading=true; const btn=sendBtn(); if(btn) btn.disabled=true;
    if(userInput()){userInput().value='';userInput().style.height='auto';}
    if(!currentSession) startSession();
    currentMessages.push({role:'user',content:`[File] ${fileNames}: ${question}`}); persistSessions();
    appendMessage('user',`📎 ${fileNames}\n${question}`);

    // V8.2: Show cloud-specific processing status instead of generic message
    const statusMsg = getFileStatusMsg(pendingFiles);
    showLoading(); setStatus(statusMsg, '');

    try{
        const fd=new FormData(); pendingFiles.forEach(f=>fd.append('files',f));
        fd.append('question',question); fd.append('session_id',sessionId);
        const res=await fetch('/upload',{method:'POST',body:fd});
        const data=await res.json(); hideLoading();
        if(accountsAvailable) refreshAccount();
        if(data.history_warning) setStatus(data.history_warning,'');
        if(data.error) appendMessage('ai','⚠️ '+data.error,false,null);
        else{
            const replyText = getBotReplyText(data);
            currentMessages.push(responseMessage(replyText,data));persistSessions();
            appendMessage('ai',replyText,data.searched||false,data.file_type||'File',data.sources,false,data.feedback_token);
            if(ttsEnabled) speakText(replyText);
        }
    }catch{hideLoading();appendMessage('ai','⚠️ Upload failed. Please try again.',false,null);}
    pendingFiles=[];updateFilePreview();const fi=$('file-input');if(fi)fi.value='';
    setStatus('');isLoading=false;if(btn)btn.disabled=false;focusComposer();
}

// ════════════════════════════════════════
// SEND — unchanged core
// ════════════════════════════════════════
async function sendMessage(overrideText){
    if(!accountReady)return;
    if(pendingFiles.length){await uploadAndAnalyze();return;}
    showChat();
    const inp=userInput();
    const msg=(overrideText!==undefined?overrideText:(inp?inp.value:'')).trim();
    if(!msg||isLoading) return;
    isLoading=true; const btn=sendBtn(); if(btn) btn.disabled=true;
    if(inp){inp.value='';inp.style.height='auto';}
    if(!currentSession) startSession();
    currentMessages.push({role:'user',content:msg}); persistSessions();
    appendMessage('user',msg); showLoading(); setStatus('🐼 Thinking...','');
    if(currentMessages.filter(m=>m.role==='user').length===1){
        const t=msg.slice(0,35); if(topbarTitle()) topbarTitle().textContent=t;
        if(currentSession){currentSession.title=t;renderChatList();}
    }
    const ls=$('lang-select'); const langInstr=LANG_MAP[ls?ls.value:'en']||'';
    const live=$('search-mode').value==='live';
    const visual=$('visual-mode')?.value || 'auto';
    if($('visual-mode')) $('visual-mode').value='auto';
    const payload={message:msg,session_id:sessionId,lang_instruction:langInstr,language:ls?.value||'en',visual};
    if(live) Object.assign(payload,{search_mode:'live',answer_mode:$('answer-mode').value});
    try{
        const res=await fetch('/chat',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify(payload)});
        const data=await res.json(); hideLoading();
        if(accountsAvailable) refreshAccount();
        if(data.history_warning) setStatus(data.history_warning,'');
        if(data.error) appendMessage('ai','⚠️ '+data.error,false,null);
        else{
            const replyText = getBotReplyText(data);
            const saved=responseMessage(replyText,data,live);currentMessages.push(saved);persistSessions();
            const row=appendMessage('ai',replyText,data.searched,null,data.sources,live,data.feedback_token);
            if(visual!=='text'){const rendered=await handleWidgetResponse(data,row,live);if(rendered){saved.widget_data=rendered;persistSessions();}}
            if(ttsEnabled) speakText(replyText);}
    }catch{hideLoading();appendMessage('ai','⚠️ Network error.',false,null);}
    setStatus('');isLoading=false;if(btn)btn.disabled=false;focusComposer();
}

function quickSend(el){const t=el.textContent.replace(/[\u{1F300}-\u{1FAFF}]/gu,'').trim();sendMessage(t||el.textContent.trim());}

function speakText(text){
    if(guestOnly)return;
    if(!window.speechSynthesis) return; window.speechSynthesis.cancel();
    const plain=text.replace(/[#*`_\[\]()>~]/g,'').slice(0,500);
    const utt=new SpeechSynthesisUtterance(plain);
    const lc=$('lang-select')?$('lang-select').value:'en';
    utt.lang=lc==='te'?'te-IN':lc==='hi'?'hi-IN':lc==='ta'?'ta-IN':'en-US'; utt.rate=0.95;
    const tb=$('tts-btn');
    utt.onstart=()=>tb&&tb.classList.add('speaking');
    utt.onend=()=>tb&&tb.classList.remove('speaking');
    window.speechSynthesis.speak(utt);
}

function toggleVoice(){
    if(guestOnly)return;
    if(!('webkitSpeechRecognition'in window||'SpeechRecognition'in window)){alert('Use Chrome for voice input.');return;}
    const vb=$('voice-btn');
    if(isListening){recognition&&recognition.stop();return;}
    const SR=window.SpeechRecognition||window.webkitSpeechRecognition;
    recognition=new SR();
    const lc=$('lang-select')?$('lang-select').value:'en';
    recognition.lang=lc==='te'?'te-IN':lc==='hi'?'hi-IN':'en-US';
    recognition.interimResults=true; recognition.continuous=false;
    recognition.onstart=()=>{isListening=true;vb&&vb.classList.add('listening');setStatus('🎤 Listening...','');};
    recognition.onresult=e=>{const t=Array.from(e.results).map(r=>r[0].transcript).join('');const i=userInput();if(i)i.value=t;};
    recognition.onend=()=>{isListening=false;vb&&vb.classList.remove('listening');setStatus('');const i=userInput();if(i&&i.value.trim())sendMessage();};
    recognition.onerror=()=>{isListening=false;vb&&vb.classList.remove('listening');setStatus('');};
    recognition.start();
}

// ════════════════════════════════════════
// WEATHER — Robust Error Handling (V8.5)
// ════════════════════════════════════════
async function loadWeather(){
    if(guestOnly)return;
    const emoji=$('w-emoji'),temp=$('w-temp'),desc=$('w-desc'),city=$('w-city'),weatherWidget=$('weather-widget');
    if(temp) temp.textContent='Loading...';
    try{
        let lat='17.3850',lon='78.4867',cityName='Hyderabad';
        if(navigator.geolocation){
            await new Promise(resolve=>{
                navigator.geolocation.getCurrentPosition(
                    pos=>{lat=pos.coords.latitude.toFixed(4);lon=pos.coords.longitude.toFixed(4);cityName='Your Location';resolve();},
                    ()=>resolve(),{timeout:5000}
                );
            });
        }
        const controller=new AbortController();
        const timeoutId=setTimeout(()=>controller.abort(),8000);
        
        const res=await fetch(`/weather?lat=${lat}&lon=${lon}&city=${encodeURIComponent(cityName)}`,{signal:controller.signal});
        clearTimeout(timeoutId);
        
        // Handle 503 or other non-OK status
        if(!res.ok){
            if(res.status===503){
                handleWeatherError('Service temporarily unavailable');
            }else{
                handleWeatherError(`Error ${res.status}`);
            }
            return;
        }
        
        const data=await res.json();
        if(data.error){
            handleWeatherError(data.error);
            return;
        }
        if(emoji)emoji.textContent=data.emoji;
        if(temp){
            if(data.temperature==='--' || data._fallback){
                temp.textContent='--';
                desc.textContent='🌤️ Weather network timeout. Retry later.';
            }else{
                temp.textContent=data.temperature;
                desc.textContent=`${data.description} · 💨 ${data.windspeed}`;
            }
        }
        if(city)city.textContent=`📍 ${data.city} · ${data.time||''}`;
    }catch(e){
        if(e.name==='AbortError'){
            handleWeatherError('Request timeout');
        }else if(e instanceof TypeError){
            handleWeatherError('Network error');
        }else{
            handleWeatherError('Unable to fetch weather');
        }
        console.error('Weather fetch error:',e);
    }
}

/**
 * Graceful fallback UI when weather fetch fails
 * Appends a fallback component without disrupting chat state
 */
function handleWeatherError(message){
    const emoji=$('w-emoji'),temp=$('w-temp'),desc=$('w-desc'),city=$('w-city');
    if(emoji)emoji.textContent='🌤️';
    if(temp)temp.textContent='--';
    if(desc)desc.textContent='🌤️ Weather network timeout. Retry later.';
    if(city)city.textContent='📍 Unable to locate';
    console.warn('Weather fallback activated:',message);
}

// ════════════════════════════════════════
// NEWS
// ════════════════════════════════════════
async function loadNewsDigest(category,tabEl){
    document.querySelectorAll('.digest-tab').forEach(t=>t.classList.remove('active'));
    if(tabEl) tabEl.classList.add('active');
    const grid=$('news-cards-grid'); if(!grid) return;
    grid.innerHTML='<div class="news-cards-wrap">'+
        Array(4).fill(`<div class="news-card skeleton"><div class="skeleton-line" style="width:38%"></div><div class="skeleton-line" style="width:92%"></div><div class="skeleton-line" style="width:74%"></div><div class="skeleton-line" style="width:52%"></div></div>`).join('')+'</div>';
    try{
        const res=await fetch(`/news?category=${category}`);
        const data=await res.json(); const cards=data.cards||[];
        if(!cards.length){grid.innerHTML='<div style="text-align:center;color:var(--muted);padding:24px">No news available.</div>';return;}
        grid.innerHTML='<div class="news-cards-wrap">'+cards.map((c,i)=>`
            <div class="news-card" style="animation-delay:${i*0.06}s"
                 onclick="closeModal('news-modal');sendMessage(${JSON.stringify('Tell me about: '+c.title)})">
                <div class="news-card-cat">${c.category}</div>
                <div class="news-card-title">${escHtml(c.title)}</div>
                <div class="news-card-summary">${escHtml(c.summary||'')}</div>
                <div class="news-card-meta">${escHtml(c.source||'')} · ${c.published||''}</div>
            </div>`).join('')+'</div>';
    }catch{grid.innerHTML='<div style="color:#888;padding:20px">Failed to load.</div>';}
}

function toggleNews(){openModal('news-modal');loadNewsDigest('general',document.querySelector('.digest-tab'));}

// ════════════════════════════════════════
// V8 STUDIO — Media Generation
// ════════════════════════════════════════
function setStudioType(type, tabEl){
    currentStudioType = type;
    document.querySelectorAll('.studio-tab').forEach(t=>t.classList.remove('active'));
    if(tabEl) tabEl.classList.add('active');

    const cfg = STUDIO_CONFIG[type];
    const badge = $('engine-badge');
    if(badge){badge.textContent=cfg.badge; badge.className=cfg.badgeClass;}
    const hint = $('studio-hint'); if(hint) hint.textContent=cfg.hint;
    const out  = $('studio-output');
    if(out) out.innerHTML=`<div class="studio-status">Ready to find ${type} media.</div>`;
}

function openStudio(type='image'){
    openModal('studio-modal');
    const tabs = document.querySelectorAll('.studio-tab');
    const order= ['image','video','audio'];
    const idx  = order.indexOf(type);
    if(tabs[idx]) setStudioType(type, tabs[idx]);
}

async function generateStudioMedia(){
    const promptEl = $('studio-prompt');
    const outputEl = $('studio-output');
    const genBtn = $('studio-gen-btn');
    const prompt = promptEl ? promptEl.value.trim() : '';
    if (!prompt || prompt.length > 500) { alert('Enter a search query between 1 and 500 characters.'); return; }
    const requestedType = currentStudioType;
    const tabs = [...document.querySelectorAll('.studio-tab')];
    if(genBtn){genBtn.disabled=true;genBtn.textContent='Searching...';}
    tabs.forEach(tab=>tab.disabled=true);
    if(outputEl) outputEl.innerHTML='<div class="studio-status" role="status">Searching existing media...</div>';
    try {
        const res = await fetch('/discover-media', {
            method:'POST', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({type:requestedType,prompt}),
        });
        const data = await res.json();
        if (!res.ok || data.error || data.mode!=='discovery' || data.generated!==false) {
            throw new Error(data.error || 'Media discovery failed.');
        }
        renderStudioOutput(data,prompt,outputEl);
        pushMediaToChat(data,prompt);
    } catch(err) {
        if(outputEl) outputEl.innerHTML='<div class="studio-status">'+escHtml(err.message || 'Media discovery failed.')+'</div>';
    } finally {
        if(genBtn){genBtn.disabled=false;genBtn.textContent='Search';}
        tabs.forEach(tab=>tab.disabled=false);
    }
}

function renderStudioOutput(data, prompt, outputEl){
    if(!outputEl) return;
    outputEl.innerHTML = '';

    if(data.type === 'image'){
        // CF: base64 PNG | Unsplash: URL
        const img = document.createElement('img');
        if(data.b64){
            img.src = `data:${data.mime||'image/png'};base64,${data.b64}`;
        }else{
            img.src = data.url;
        }
        img.alt = prompt;
        img.onerror = ()=>{ outputEl.innerHTML='<div class="studio-status">⚠️ Image failed. Try again.</div>'; };

        const src = 'Unsplash photo';
        const info = document.createElement('div');
        info.style.cssText='font-size:10px;color:var(--muted);text-align:center;margin-top:4px';
        info.textContent = `${src} · "${prompt.slice(0,40)}${prompt.length>40?'…':''}"`;

        const dlBtn = document.createElement('button');
        dlBtn.className='studio-dl-btn';
        dlBtn.innerHTML='⬇️ Download Image';
        dlBtn.onclick = ()=>{
            if(data.b64) downloadFromBase64(data.b64, data.mime||'image/png','panda_image.png');
            else downloadFromUrl(data.url,'panda_image.jpg');
        };

        outputEl.appendChild(img); outputEl.appendChild(info); outputEl.appendChild(dlBtn);

    }else if(data.type === 'video'){
        const vid = document.createElement('video');
        vid.src     = data.url;
        vid.controls= true; vid.autoplay=true; vid.muted=true; vid.loop=true;
        vid.style.cssText='width:100%;border-radius:12px;max-height:280px';
        vid.onerror = ()=>{ outputEl.innerHTML='<div class="studio-status">⚠️ Video failed to load.</div>'; };

        const info=document.createElement('div');
        info.style.cssText='font-size:10px;color:var(--muted);text-align:center;margin-top:4px';
        info.textContent=`🎞 Pexels HD · "${prompt.slice(0,40)}${prompt.length>40?'…':''}"`;

        const dlBtn=document.createElement('button');
        dlBtn.className='studio-dl-btn'; dlBtn.innerHTML='⬇️ Download Video';
        dlBtn.onclick=()=>downloadFromUrl(data.url,'panda_video.mp4');

        outputEl.appendChild(vid); outputEl.appendChild(info); outputEl.appendChild(dlBtn);

    }else if(data.type === 'audio'){
        const lbl=document.createElement('div');
        lbl.style.cssText='font-size:12px;font-weight:700;color:var(--accent);margin-bottom:6px;text-align:center';
        lbl.innerHTML=`🎵 "${escHtml(data.title||prompt)}"`;

        const cat=document.createElement('div');
        cat.style.cssText='font-size:10px;color:var(--muted);text-align:center;margin-bottom:8px';
        cat.textContent=`Category: ${(data.category||'ambient').toUpperCase()} · Panda CDN Library`;

        const aud=document.createElement('audio');
        aud.controls=true; aud.autoplay=false;
        aud.style.cssText='width:100%;border-radius:10px';
        attachAudioFallback(aud, data, 'Audio failed to load. Try another prompt.', outputEl);

        const info=document.createElement('div');
        info.style.cssText='font-size:10px;color:var(--muted);text-align:center;margin-top:4px';
        info.textContent='✅ Zero API key · Royalty-Free CDN · Plays instantly';

        const dlBtn=document.createElement('a');
        dlBtn.className='studio-dl-btn'; dlBtn.innerHTML='⬇️ Download Audio';
        dlBtn.href=data.url; dlBtn.target='_blank'; dlBtn.download='panda_audio.mp3';

        outputEl.appendChild(lbl); outputEl.appendChild(cat); outputEl.appendChild(aud);
        outputEl.appendChild(info); outputEl.appendChild(dlBtn);
    }
}

/**
 * Push a media card to the chat bubble after generation.
 * Image → <img>
 * Video → <video> player
 * Audio → <audio> player
 * All have a Download button.
 */
function pushMediaToChat(data, prompt){
    const w=document.getElementById('welcome'); if(w) w.remove();
    const box=chatBox(); if(!box) return;

    const row=document.createElement('div'); row.className='msg-row ai';
    const av=document.createElement('div'); av.className='avatar panda'; av.textContent='🐼';
    row.appendChild(av);

    const mc=document.createElement('div'); mc.className='msg-content';
    const card=document.createElement('div'); card.className='media-bubble-card';

    // Header
    const hdr=document.createElement('div'); hdr.className='media-bubble-header';
    const typeLabels={image:'Found Image',video:'Found Video',audio:'Library Audio'};
    const srcLabels={cloudflare:'⚡ CF Workers AI',unsplash:'📷 Unsplash',pexels:'🎞 Pexels',pixabay:'🎵 Pixabay',cdn:'🎵 CDN Library'};
    hdr.innerHTML=`<span>${typeLabels[data.type]||'🎨 Media'}</span><span style="font-size:9px;opacity:.7">${srcLabels[data.source]||''}</span>`;
    card.appendChild(hdr);

    const body=document.createElement('div'); body.className='media-bubble-body';

    if(data.type==='image'){
        const img=document.createElement('img');
        if(data.b64) img.src=`data:${data.mime||'image/png'};base64,${data.b64}`;
        else img.src=data.url;
        img.alt=prompt; img.loading='lazy';
        const dlBtn=document.createElement('a'); dlBtn.className='media-dl-btn';
        dlBtn.innerHTML='⬇️ Download';
        dlBtn.onclick=e=>{e.preventDefault();data.b64?downloadFromBase64(data.b64,data.mime||'image/png','panda_image.png'):downloadFromUrl(data.url,'panda_image.jpg');};
        body.appendChild(img); body.appendChild(dlBtn);

    }else if(data.type==='video'){
        const vid=document.createElement('video');
        vid.src=data.url; vid.controls=true; vid.muted=true; vid.loop=true;
        if(data.thumb){vid.poster=data.thumb;}
        const dlBtn=document.createElement('a'); dlBtn.className='media-dl-btn';
        dlBtn.innerHTML='⬇️ Download Video';
        dlBtn.onclick=e=>{e.preventDefault();downloadFromUrl(data.url,'panda_video.mp4');};
        body.appendChild(vid); body.appendChild(dlBtn);

    }else if(data.type==='audio'){
        const lbl=document.createElement('div');
        lbl.style.cssText='font-size:11px;font-weight:700;color:var(--accent);margin-bottom:4px';
        lbl.textContent=`🎵 "${data.title||prompt}"`;
        const cat=document.createElement('div');
        cat.style.cssText='font-size:9px;color:var(--muted);margin-bottom:6px';
        cat.textContent=`${(data.category||'ambient').toUpperCase()} · CDN Library`;
        const aud=document.createElement('audio');
        aud.controls=true;
        attachAudioFallback(aud, data, 'Audio playback failed', null);
        const dlBtn=document.createElement('a'); dlBtn.className='media-dl-btn';
        dlBtn.innerHTML='⬇️ Download'; dlBtn.href=data.url;
        dlBtn.target='_blank'; dlBtn.download='panda_audio.mp3';
        body.appendChild(lbl); body.appendChild(cat); body.appendChild(aud); body.appendChild(dlBtn);
    }

    card.appendChild(body); mc.appendChild(card);
    addMsgActions(mc, `Discovered ${data.type}: ${prompt}`);
    row.appendChild(mc); box.appendChild(row); scrollToBottom();
}

// ════════════════════════════════════════
// MODALS
// ════════════════════════════════════════
function openModal(id){const m=$(id);if(m)m.classList.add('show');sidebarEl()&&sidebarEl().classList.remove('open');}
function closeModal(id){const m=$(id);if(m)m.classList.remove('show');}

// ════════════════════════════════════════
// TASKS
// ════════════════════════════════════════
async function saveTask(){
    const nameEl=$('task-name'),timeEl=$('task-time');
    const name=nameEl?nameEl.value.trim():''; if(!name){alert('Enter a task');return;}
    try{const res=await fetch('/tasks',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({task:name,remind_at:timeEl?timeEl.value:''})});if(!res.ok){const data=await res.json();alert(data.error||'Could not save task.');return;}}catch{alert('Could not save task. Please try again.');return;}
    if(nameEl)nameEl.value='';if(timeEl)timeEl.value=''; loadTasksList();
}
async function loadTasksList(){
    const list=$('task-list'); if(!list) return;
    try{
        const res=await fetch('/tasks');if(!res.ok)throw new Error('Tasks unavailable');const data=await res.json();const tasks=data.tasks||[];
        if(!tasks.length){list.innerHTML='<div class="no-tasks">No tasks yet!</div>';return;}
        list.innerHTML=tasks.map(t=>`<div class="task-item ${t.done?'done':''}">
            <div class="task-item-text"><div>${escHtml(t.task)}</div>${t.remind_at?`<div class="task-item-time">⏰ ${new Date(t.remind_at).toLocaleString()}</div>`:''}</div>
            ${!t.done?`<button class="task-done-btn" onclick="markTaskDone(${t.id})">✓</button>`:'<span style="color:#4a9e6b">✓</span>'}
            <button class="task-del-btn" onclick="deleteTask(${t.id})">✕</button></div>`).join('');
    }catch{list.innerHTML='<div class="no-tasks">Error loading.</div>';}
}
async function markTaskDone(id){await fetch(`/tasks/${id}/done`,{method:'POST'});loadTasksList();}
async function deleteTask(id){await fetch(`/tasks/${id}`,{method:'DELETE'});loadTasksList();}

// ════════════════════════════════════════
// SESSIONS
// ════════════════════════════════════════
function setHeroTitle(){const hero=document.getElementById('hero-title'); if(hero) hero.textContent='Panda AI';}
function startSession(){sessionId='sess_'+Date.now()+'_'+Math.random().toString(36).slice(2,7);currentMessages=[];currentSession={id:sessionId,title:'New Chat',messages:[],ts:Date.now()};chatSessions.unshift(currentSession);persistSessions();renderChatList();if(topbarTitle())topbarTitle().textContent='New Chat';setHeroTitle();}
function persistSessions(){if(currentSession){currentSession.messages=[...currentMessages];currentSession.ts=Date.now();}if(guestOnly || accountState || !accountReady)return;try{localStorage.setItem('pandaSessions',JSON.stringify(chatSessions.slice(0,30)));}catch{}}
async function loadSession(id){
    if(isLoading)return;
    const s=chatSessions.find(s=>s.id===id); if(!s)return;
    if(accountState && !s.messages){try{const r=await accountRequest('/account/conversations/'+encodeURIComponent(id));s.messages=r.messages.map(m=>({...m,role:m.role==='assistant'?'ai':m.role}));}catch(e){setStatus(e.message,'');return;}}
    showChat(); currentSession=s;sessionId=s.id;currentMessages=s.messages?[...s.messages]:[];
    const box=chatBox();if(box){box.innerHTML='';for(const m of currentMessages){const row=appendMessage(m.role,m.content,m.searched??m.live,m.file_type,m.sources,m.live,m.feedback_token);if(m.widget_type&&m.widget_data)await handleWidgetResponse(m,row,true);}}
    if(topbarTitle())topbarTitle().textContent=s.title||'Chat';renderChatList();sidebarEl()?.classList.remove('open');
}
async function deleteSession(id){
    if(isLoading||!confirm('Delete this chat?'))return;
    if(accountState){try{await accountRequest('/account/conversations/'+encodeURIComponent(id),{method:'DELETE'});}catch(e){setStatus(e.message,'');return;}}
    chatSessions=chatSessions.filter(s=>s.id!==id);if(currentSession?.id===id){currentSession=null;currentMessages=[];if(chatBox())chatBox().innerHTML=buildWelcomeHTML();setHeroTitle();}persistSessions();renderChatList();
}
async function renameSession(id){
    if(isLoading)return;const s=chatSessions.find(x=>x.id===id);if(!s)return;const title=prompt('Chat title',s.title||'New Chat');if(!title?.trim()||title.length>100)return;
    if(accountState){try{await accountRequest('/account/conversations/'+encodeURIComponent(id),{method:'PATCH',body:JSON.stringify({title})});}catch(e){setStatus(e.message,'');return;}}
    s.title=title.trim();if(currentSession?.id===id&&topbarTitle())topbarTitle().textContent=s.title;persistSessions();renderChatList();
}
function renderChatList(){
    const cl=chatList();if(!cl)return;cl.replaceChildren();const q=($('chat-search')?.value||'').toLowerCase();
    const matches=chatSessions.filter(s=>(s.title||'New Chat').toLowerCase().includes(q));
    if(!matches.length){const el=document.createElement('div');el.className='no-chats';el.textContent=q?'No matching chats':'No chats yet. Start a new chat!';cl.append(el);return;}
    for(const s of matches){const row=document.createElement('div');row.className='chat-item'+(currentSession?.id===s.id?' active':'');const txt=document.createElement('div');txt.className='chat-item-text';const title=document.createElement('div');title.className='chat-item-title';title.textContent=s.title||'New Chat';const time=document.createElement('div');time.className='chat-item-time';time.textContent=new Date(s.ts).toLocaleDateString();txt.append(title,time);row.append(txt);row.onclick=()=>loadSession(s.id);
      for(const [label,fn] of [['Rename',renameSession],['Delete',deleteSession]]){const b=document.createElement('button');b.type='button';b.className='chat-item-del';b.textContent=label==='Rename'?'✎':'×';b.setAttribute('aria-label',label+' chat');b.title=label;b.onclick=e=>{e.stopPropagation();fn(s.id);};row.append(b);}cl.append(row);}
}
async function accountRequest(path,options={}){
    const r=await fetch(path,{...options,credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/json',...(options.headers||{})}});const data=await r.json();if(!r.ok)throw new Error(data.error||'Account request failed');return data;
}
async function refreshAccount(switchChats=false){
    try{
       const data=await accountRequest('/account/status');accountsAvailable=true;
       const notice=$('temporary-storage-notice');
       if(notice&&data.persistent_accounts)notice.textContent='Registered accounts, chats, memory, tasks and notes use database storage. Guest data and uploaded files may be lost on restart.';
       if(guestOnly){
           if(!data.guest_only)throw new Error('Guest-only configuration unavailable.');
           accountState=null;accountReady=true;
           $('account-usage').textContent=`Daily guest requests: ${data.used} / ${data.limit}`;
           applyUserName('Guest');return true;
       }
       switchChats=switchChats||accountState?.id!==data.user?.id;accountState=data.user;
       $('account-btn').hidden=false;$('account-btn').textContent=accountState?'Account: '+accountState.username:'Sign in / Register';
       $('account-usage').textContent=`Daily questions: ${data.used} / ${data.limit}`;
       $('account-entry-limits').textContent=`Guest: ${data.guest_limit??10} questions/day · Account: ${data.user_limit??30} questions/day`;
       accountPasswordMin=Math.max(15,Number(data.password_min)||15);
       $('account-entry').hidden=!!accountState;$('account-controls').hidden=!accountState;
       $('admin-btn').hidden=accountState?.role!=='admin';if(accountState?.role!=='admin'){clearAdmin();if($('admin-container').style.display==='flex')showChat();}
       $('account-memory').checked=!!accountState?.memory_enabled;
       if(switchChats){accountReady=false;applyUserName(accountState?.username||'there');currentSession=null;currentMessages=[];sessionId='sess_'+Date.now();
         if(chatBox())chatBox().innerHTML=buildWelcomeHTML();if(topbarTitle())topbarTitle().textContent='New Chat';
         if(accountState){chatSessions=[];renderChatList();chatSessions=(await accountRequest('/account/conversations')).conversations;}
         else{try{chatSessions=JSON.parse(localStorage.getItem('pandaSessions')||'[]');}catch{chatSessions=[];}}
         renderChatList();}
       accountReady=true;return true;
    }catch(e){if(e.message==='Account database is not configured.' && !accountsAvailable){accountReady=true;return true;}
       accountReady=false;setStatus('Account service unavailable. Reload to retry.','');$('account-message').textContent=e.message;return false;}
}
function setAuthMode(mode){
    authMode=mode==='register'?'register':'login';const reg=authMode==='register';
    $('account-login-mode').setAttribute('aria-pressed',String(!reg));$('account-register-mode').setAttribute('aria-pressed',String(reg));
    $('account-confirm-label').hidden=!reg;$('account-confirm').required=reg;$('account-password').autocomplete=reg?'new-password':'current-password';
    $('account-password').minLength=reg?accountPasswordMin:0;$('account-confirm').minLength=reg?accountPasswordMin:0;
    $('account-register-hint').textContent=`Choose a password of at least ${accountPasswordMin} characters. Account conversations are saved on the server.`;
    $('account-password').value='';$('account-confirm').value='';$('account-submit').textContent=reg?'Create account':'Sign in';$('account-register-hint').hidden=!reg;$('account-message').textContent='';
}
function guestChosen(){try{return sessionStorage.getItem('pandaGuestEntry')==='1';}catch{return false;}}
function enterGuest(){
    try{sessionStorage.setItem('pandaGuestEntry','1');}catch{}
    entryPrompt=false;$('account-dialog').close();applyGuestProfile();focusComposer();
}
function showAccountDialog(startup=false){
    if(isLoading||!accountsAvailable)return;entryPrompt=startup;
    $('account-heading').textContent=accountState?'Your account':'Welcome to Panda AI';
    $('account-subtitle').textContent=accountState?accountState.username:'Choose how you want to get started.';
    const direct=$('account-direct-link');
    if(direct){direct.hidden=window.self===window.top||!window.location.hostname.endsWith('.hf.space');if(!direct.hidden)direct.href=window.location.origin+'/';}
    $('account-entry').hidden=!!accountState;$('account-controls').hidden=!accountState;$('account-close').hidden=startup;
    $('account-message').textContent='';$('account-name').value='';setAuthMode('login');
    if(!$('account-dialog').open)$('account-dialog').showModal();
}
function wireAccounts(){
    $('chat-search').addEventListener('input',renderChatList);
    if(guestOnly){
        refreshAccount();
        setTimeout(()=>location.reload(),86400000);
        return;
    }
    $('admin-btn').addEventListener('click',()=>{if(accountState?.role==='admin'&&!isLoading){switchView('admin-container');sidebarEl()?.classList.remove('open');loadAdmin();}});
    $('admin-refresh').addEventListener('click',loadAdmin);
    $('account-btn').addEventListener('click',()=>showAccountDialog(false));
    $('account-guest').addEventListener('click',()=>{if(!authBusy)enterGuest();});
    $('account-close').addEventListener('click',()=>{if(!authBusy)$('account-dialog').close();});
    $('account-dialog').addEventListener('cancel',e=>{if(entryPrompt||authBusy)e.preventDefault();});
    $('account-login-mode').addEventListener('click',()=>{if(!authBusy)setAuthMode('login');});
    $('account-register-mode').addEventListener('click',()=>{if(!authBusy)setAuthMode('register');});
    $('account-form').addEventListener('submit',async e=>{
       e.preventDefault();if(isLoading||authBusy)return;const p=$('account-password'),confirm=$('account-confirm');
       if(authMode==='register'&&p.value!==confirm.value){$('account-message').textContent='Passwords do not match.';confirm.focus();return;}
       authBusy=true;$('account-submit').disabled=true;
       try{await accountRequest('/account/'+authMode,{method:'POST',body:JSON.stringify({username:$('account-name').value.trim(),password:p.value})});
          if(await refreshAccount(true)){entryPrompt=false;$('account-dialog').close();focusComposer();}}
       catch(err){$('account-message').textContent=err.message;}
       finally{p.value='';confirm.value='';authBusy=false;$('account-submit').disabled=false;}
    });
    $('account-logout').addEventListener('click',async()=>{if(authBusy)return;authBusy=true;try{await accountRequest('/account/logout',{method:'POST'});if(await refreshAccount(true)){$('account-dialog').close();showAccountDialog(true);}}catch(e){$('account-message').textContent=e.message;}finally{authBusy=false;}});
    $('account-memory').addEventListener('change',async()=>{try{await accountRequest('/account/memory',{method:'POST',body:JSON.stringify({enabled:$('account-memory').checked})});await refreshAccount();}catch(e){$('account-message').textContent=e.message;$('account-memory').checked=!!accountState?.memory_enabled;}});
    $('account-clear-memory').addEventListener('click',async()=>{if(confirm('Clear your saved memory?'))try{await accountRequest('/memory/clear',{method:'POST',body:'{}'});$('account-message').textContent='Memory cleared.';}catch(e){$('account-message').textContent=e.message;}});
    refreshAccount(true).then(ok=>{if(!ok)return;if(accountsAvailable&&!accountState&&!guestChosen())showAccountDialog(true);else if(!accountState)applyGuestProfile();});
}

function clearAdmin(){for(const id of ['admin-stats','admin-providers','admin-feedback','admin-users','admin-message'])if($(id))$(id).replaceChildren();}
function adminTable(host,headers,rows){host.replaceChildren();if(!rows.length){host.textContent='No records yet.';return;}
    const table=document.createElement('table');table.className='admin-table';const head=document.createElement('thead'),tr=document.createElement('tr');for(const h of headers){const th=document.createElement('th');th.textContent=h;tr.append(th);}head.append(tr);table.append(head);const body=document.createElement('tbody');for(const row of rows){const line=document.createElement('tr');for(const value of row){const td=document.createElement('td');if(value instanceof Node)td.append(value);else td.textContent=value??'';line.append(td);}body.append(line);}table.append(body);host.append(table);
}
async function loadAdmin(){if(accountState?.role!=='admin')return;const host=$('admin-message');host.textContent='Loading dashboard…';try{const d=await accountRequest('/admin/overview');if(accountState?.role!=='admin')return;clearAdmin();host.textContent='Reporting period: '+d.month+' · IST';
    for(const [label,value] of [['Total accounts',d.total_users],['Enabled accounts',d.active_users],['Guest sessions today',d.guest_sessions_today],['Tracked calls today',d.providers.reduce((n,p)=>n+p.daily,0)]]){const c=document.createElement('div');c.className='admin-card';const caption=document.createElement('span');caption.textContent=label;const v=document.createElement('strong');v.textContent=value;c.append(caption,v);$('admin-stats').append(c);}
    adminTable($('admin-providers'),['Provider','Operation','Slot','Today','Month','2xx (month)','Other/failures (month)'],d.providers.map(p=>[p.provider,p.operation,p.slot,p.daily,p.monthly,p.success,p.failure]));
    adminTable($('admin-feedback'),['Rating','Responses'],d.feedback.map(f=>[f.rating,f.total]));
    adminTable($('admin-users'),['Username','Role','Status','Action'],d.users.map(u=>{const b=document.createElement('button');b.type='button';b.className='admin-inline-button';b.textContent=u.enabled?'Disable':'Enable';b.disabled=u.role==='admin';b.onclick=async()=>{if(!confirm((u.enabled?'Disable ':'Enable ')+u.username+'?'))return;b.disabled=true;try{await accountRequest('/admin/users/'+encodeURIComponent(u.id),{method:'PATCH',body:JSON.stringify({enabled:!u.enabled})});await loadAdmin();}catch(e){host.textContent=e.message;b.disabled=false;}};return [u.username,u.role,u.enabled?'Enabled':'Disabled',b];}));
}catch(e){clearAdmin();host.textContent=e.message;}}

// Single source: the initial HTML welcome markup is reused for all chat states.
if(guestOnly){
    const description=document.querySelector('#welcome .welcome-description');
    if(description)description.textContent='Ask about Panda AI or supply values for a chart.';
}
const initialWelcomeMarkup = document.getElementById('welcome').outerHTML;
function buildWelcomeHTML(){ return initialWelcomeMarkup; }

function newChat(){
    showChat();
    const box=chatBox();if(box){box.innerHTML=buildWelcomeHTML();box.scrollTop=0;}setHeroTitle();startSession();pendingFiles=[];updateFilePreview();focusComposer();sidebarEl()&&sidebarEl().classList.remove('open');setTimeout(loadWeather,600);
}

// ════════════════════════════════════════
// V8.4 MODULES: MAIL, PAD, STUDY
// ════════════════════════════════════════

// ──── CONTAINER VISIBILITY MANAGEMENT ────
/**
 * Switch views cleanly: hide ALL view containers, show only the target, 
 * and manage active state for sidebar tab buttons.
 * @param {string} viewId - The ID of the view container to show (e.g., 'chat-container', 'mail-container')
 */
function switchView(viewId){
    // Hide all view containers
    document.querySelectorAll('.view-container').forEach(container => {
        container.style.display = 'none';
    });
    
    // Show the target view
    const targetView = $(viewId);
    if(targetView){
        targetView.style.display = 'flex';
    }
    const composer=$('chat-footer');if(composer)composer.hidden=viewId!=='chat-container';
    
    // Update active tab button states
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.classList.remove('active');
        if(btn.getAttribute('data-view') === viewId){
            btn.classList.add('active');
        }
    });
    
    // Update topbar title
    const titleEl = $('topbar-title');
    if(titleEl){
        const labelMap = {
            'chat-container': currentSession?.title || 'New Chat',
            'admin-container': 'Admin Dashboard',
            'mail-container': '✉️ Panda Mail',
            'pad-container': '📝 Panda Pad',
            'study-container': '🎓 Study Buddy'
        };
        titleEl.textContent = labelMap[viewId] || 'Panda AI';
    }
}

/**
 * Legacy function for backward compatibility — shows chat
 */
function showChat(){
    switchView('chat-container');
}

// ──── PANDA MAIL ────
function toggleMailMode(){
    currentMailMode = currentMailMode === 'pitch' ? 'draft' : 'pitch';
    const btn = $('mail-mode-toggle');
    const pitchForm = $('mail-pitch-form');
    const draftForm = $('mail-draft-form');
    
    if(currentMailMode === 'pitch'){
        if(btn) btn.textContent = '📧 Pitch Mode';
        if(pitchForm) pitchForm.style.display = 'flex';
        if(draftForm) draftForm.style.display = 'none';
    } else {
        if(btn) btn.textContent = '✍️ Draft Mode';
        if(pitchForm) pitchForm.style.display = 'none';
        if(draftForm) draftForm.style.display = 'flex';
    }
}

async function generateMail(mode){
    const output = $('mail-output');
    const outputText = $('mail-output-text');
    if(!output || !outputText) return;
    
    let payload = {};
    
    if(mode === 'pitch'){
        payload = {
            sender_name: $('mail-sender-name')?.value || '',
            sender_role: $('mail-sender-role')?.value || '',
            sender_skills: $('mail-sender-skills')?.value || '',
            sender_project: $('mail-sender-project')?.value || '',
            target_job: $('mail-target-job')?.value || '',
            recipient: $('mail-recipient')?.value || ''
        };
    } else {
        payload = {
            subject: $('mail-subject')?.value || '',
            context: $('mail-context')?.value || '',
            tone: $('mail-tone')?.value || 'formal'
        };
    }
    
    outputText.textContent = '⏳ Generating email...';
    output.style.display = 'block';
    
    try{
        const res = await fetch('/mail/generate',{
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({mode, ...payload})
        });
        const data = await res.json();
        
        if(data.error){
            outputText.textContent = '⚠️ ' + data.error;
        } else {
            outputText.textContent = data.email || 'No email generated.';
        }
    }catch(e){
        console.error('Mail generation error:', e);
        outputText.textContent = '⚠️ Network error. Please try again.';
    }
}

function copyMailToClipboard(){
    const text = $('mail-output-text');
    if(!text) return;
    const content = text.textContent;
    if(!content || content.startsWith('⏳') || content.startsWith('⚠️')) return;
    
    navigator.clipboard.writeText(content).then(()=>{
        const btn = $('mail-copy-btn');
        if(btn){
            const original = btn.textContent;
            btn.textContent = '✅ Copied!';
            setTimeout(()=>{ btn.textContent = original; }, 2000);
        }
    });
}

// ──── PANDA PAD ────
let padDebounceTimer;
let padSaveTimeout;

async function savePad(){
    clearTimeout(padDebounceTimer);
    padDebounceTimer = setTimeout(async ()=>{
        const textarea = $('pad-textarea');
        const status = $('pad-status');
        
        if(!textarea) return;
        const content = textarea.value;
        
        if(status) status.innerHTML = '<span style="width:6px;height:6px;border-radius:50%;background:var(--accent);animation:blink 2s infinite"></span><span>Saving...</span>';
        
        try{
            await fetch('/pad/save',{
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({content, session_id: sessionId})
            });
            
            if(status){
                status.innerHTML = '<span style="width:6px;height:6px;border-radius:50%;background:#4ade80"></span><span>Saved</span>';
                clearTimeout(padSaveTimeout);
                padSaveTimeout = setTimeout(()=>{
                    if(status) status.innerHTML = '<span style="width:6px;height:6px;border-radius:50%;background:#4ade80;animation:blink 2s infinite"></span><span>Draft</span>';
                }, 2000);
            }
        }catch(e){
            console.error('Pad save error:', e);
            if(status) status.innerHTML = '<span style="width:6px;height:6px;border-radius:50%;background:#ef4444"></span><span>Error</span>';
        }
    }, 1500);
}

async function loadPad(){
    try{
        const res = await fetch('/pad/load?session_id=' + sessionId);
        const data = await res.json();
        const textarea = $('pad-textarea');
        if(textarea && data.content){
            textarea.value = data.content;
        }
    }catch(e){
        console.error('Pad load error:', e);
    }
}

// ──── STUDY BUDDY ────
function switchStudyMode(mode){
    const previous = $('study-results');
    if(previous) previous.style.display = 'none';
    const tutorBtn = $('study-mode-tutor');
    const summaryBtn = $('study-mode-summary');
    const tutorForm = $('study-tutor-form');
    const summaryForm = $('study-summary-form');
    
    if(mode === 'tutor'){
        if(tutorBtn) tutorBtn.style.background = 'rgba(34,197,94,0.15)';
        if(summaryBtn) summaryBtn.style.background = 'rgba(100,116,139,0.15)';
        if(tutorForm) tutorForm.style.display = 'flex';
        if(summaryForm) summaryForm.style.display = 'none';
    } else {
        if(tutorBtn) tutorBtn.style.background = 'rgba(34,197,94,0.07)';
        if(summaryBtn) summaryBtn.style.background = 'rgba(100,116,139,0.15)';
        if(tutorForm) tutorForm.style.display = 'none';
        if(summaryForm) summaryForm.style.display = 'flex';
    }
}

async function askTutor(){
    const question = $('study-question')?.value || '';
    const subject = $('study-subject')?.value || '';
    const level = $('study-level')?.value || 'intermediate';
    
    if(!question.trim()){
        alert('Please ask a question!');
        return;
    }
    
    const results = $('study-results');
    const resultsContent = $('study-results-content');
    
    if(results && resultsContent){
        resultsContent.textContent = '⏳ Getting your answer...';
        results.style.display = 'block';
    }
    
    try{
        const res = await fetch('/study/ask',{
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({question, subject, level})
        });
        const data = await res.json();
        
        if(resultsContent){
            if(data.error){
                resultsContent.textContent = '⚠️ ' + data.error;
            } else {
                resultsContent.innerHTML = renderMd(data.answer || 'No answer generated.');
            }
        }
    }catch(e){
        console.error('Tutor error:', e);
        if(resultsContent) resultsContent.textContent = '⚠️ Network error. Please try again.';
    }
}

async function generateStudySummary(){
    const topic = $('study-topic')?.value || '';
    const subject = $('study-topic-subject')?.value || '';
    const format = $('study-format')?.value || 'bullets';
    
    if(!topic.trim()){
        alert('Please enter a topic!');
        return;
    }
    
    const results = $('study-results');
    const resultsContent = $('study-results-content');
    
    if(results && resultsContent){
        resultsContent.textContent = '⏳ Building summary...';
        results.style.display = 'block';
    }
    
    try{
        const res = await fetch('/study/summarize',{
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({topic, subject, format})
        });
        const data = await res.json();
        
        if(resultsContent){
            if(data.error){
                resultsContent.textContent = '⚠️ ' + data.error;
            } else {
                resultsContent.innerHTML = renderMd(data.summary || 'No summary generated.');
            }
        }
    }catch(e){
        console.error('Summary error:', e);
        if(resultsContent) resultsContent.textContent = '⚠️ Network error. Please try again.';
    }
}

function copyStudyResult(){
    const content = $('study-results-content');
    if(!content) return;
    
    const text = content.innerText;
    if(!text || text.startsWith('⏳') || text.startsWith('⚠️')) return;
    
    navigator.clipboard.writeText(text).then(()=>{
        const btn = $('study-copy-btn');
        if(btn){
            const original = btn.textContent;
            btn.textContent = '✅ Copied!';
            setTimeout(()=>{ btn.textContent = original; }, 2000);
        }
    });
}

// ============================================================
// V8.5 WIDGET ROUTER
// Called after every AI chat response.
// Reads widget_type from /chat response and calls correct renderer.
// ============================================================

async function handleWidgetResponse(data,row,live) {
  const parent=row?.querySelector('.msg-content');
  if (!parent || !data.widget_type || (!data.widget_data && (live || !data.widget_query))) return;
  if (data.widget_type==='map') return await renderMapWidget(data.widget_query,data.widget_data,parent,data.feedback_token);
  if (data.widget_type==='chart') return await renderChartWidget(data.widget_query,data.widget_data,parent,data.feedback_token);
}

// FEATURE 1 - MAP WIDGET using Leaflet.js
// ============================================================

// Track active Leaflet map instances.
// Leaflet throws an error if you try to re-initialize a container
// that already has a map attached. This prevents that.
const _activeMaps = {};
let visualSequence = 0;

async function renderMapWidget(locationQuery,data,parentContainer,feedbackToken=null) {
  try {
    if (!data) {
      const res=await fetch('/maps/resolve', {
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({query:locationQuery,feedback_token:feedbackToken,session_id:sessionId})
      });
      data=await res.json();
      if (!res.ok || data.error) return;
    }
    if (!parentContainer.isConnected) return;
    parentContainer.style.width='100%';
    parentContainer.style.minWidth='0';
    // Step 2: create a unique container div with a timestamp-based ID
    const mapId     = 'map-' + (++visualSequence);
    const container = document.createElement('div');
    container.id    = mapId;
    container.className = 'map-widget-container';
    container.style.height      = 'auto';
    container.style.minHeight   = '300px';
    container.style.width       = '100%';
    container.style.marginTop   = '10px';
    container.style.borderRadius = '8px';
    container.style.boxShadow    = '0 2px 8px rgba(0,0,0,0.1)';

    parentContainer.appendChild(container);

    // Step 4: destroy any existing map on same ID (safety)
    if (_activeMaps[mapId]) {
      _activeMaps[mapId].remove();
    }

    // Step 5: initialize Leaflet map
    const map = L.map(mapId).setView([data.lat, data.lon], data.zoom);

    // OpenStreetMap tile layer - free, no API key needed
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: 'Map data from OpenStreetMap contributors',
      maxZoom: 19,
    }).addTo(map);

    // Add marker with popup
    const popup=document.createElement('div');
    popup.textContent=[data.label,data.description].filter(Boolean).join(' — ');
    L.marker([data.lat, data.lon])
      .addTo(map)
      .bindPopup(popup)
      .openPopup();

    // Step 6: CRITICAL FIX - Call invalidateSize() to fix mobile rendering
    // This ensures the map recalculates dimensions when the container has been resized
    // Delay slightly to ensure DOM has updated
    setTimeout(() => {
      map.invalidateSize();
      console.log('Map invalidateSize() called for responsive sizing');
    }, 100);

    // Store instance reference
    _activeMaps[mapId] = map;
    console.log('Map rendered successfully:', mapId);
    return data;

  } catch (err) {
    console.error('Map render error:', err);
    appendSystemMessage('Could not render map. Please try again.');
  }
}

// ============================================================
// FEATURE 2 - CHART WIDGET using Chart.js
// ============================================================

// Track active Chart.js instances.
// Chart.js throws if canvas already has a registered chart.
const _activeCharts = {};

// Default color palette for datasets (6 colors, cycles if more)
const CHART_COLORS = [
  'rgba(54, 162, 235, 0.7)',
  'rgba(255, 99, 132, 0.7)',
  'rgba(75, 192, 192, 0.7)',
  'rgba(255, 206, 86, 0.7)',
  'rgba(153, 102, 255, 0.7)',
  'rgba(255, 159, 64, 0.7)',
];

async function renderChartWidget(dataQuery,data,parentContainer,feedbackToken=null) {
  try {
    if (guestOnly) {
      if (!data || !Array.isArray(data.labels) || !Array.isArray(data.datasets)) return;
      // Offline representation of the supplied values, without a third-party script.
      const table=document.createElement('table');
      table.style.cssText='width:100%;border-collapse:collapse;margin-top:12px';
      const caption=table.createCaption();caption.textContent=data.title||'Supplied chart values';
      const header=table.createTHead().insertRow();
      for(const label of ['Label',...data.datasets.map(ds=>ds.label||'Value')]){
        const cell=document.createElement('th');cell.textContent=label;header.appendChild(cell);
      }
      const body=table.createTBody();
      data.labels.forEach((label,i)=>{const row=body.insertRow();row.insertCell().textContent=label;
        data.datasets.forEach(ds=>{row.insertCell().textContent=String(ds.data?.[i]??'');});});
      parentContainer.appendChild(table);
      return;
    }
    if (!data) {
      const res=await fetch('/charts/render', {
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({query:dataQuery,feedback_token:feedbackToken,session_id:sessionId})
      });
      data=await res.json();
      if (!res.ok || data.error) return;
    }
    if (!parentContainer.isConnected) return;
    parentContainer.style.width='100%';
    parentContainer.style.minWidth='0';
    // Step 2: create canvas element with unique timestamp ID
    const chartId = 'chart-' + (++visualSequence);
    const canvas  = document.createElement('canvas');
    canvas.id     = chartId;
    canvas.className = 'chart-widget-container';
    canvas.style.maxHeight  = '350px';
    canvas.style.width      = '100%';
    canvas.style.marginTop  = '10px';
    canvas.style.minHeight = '200px';

    parentContainer.appendChild(canvas);

    // Step 4: destroy previous chart on same canvas (safety)
    if (_activeCharts[chartId]) {
      _activeCharts[chartId].destroy();
    }

    // Step 5: map backend datasets to Chart.js format with color palette
    const chartDatasets = data.datasets.map(function(ds, index) {
      return {
        label:           ds.label,
        data:            ds.data,
        backgroundColor: data.chart_type==='pie' ? CHART_COLORS : CHART_COLORS[index % CHART_COLORS.length],
        borderColor:     CHART_COLORS[index % CHART_COLORS.length].replace('0.7', '1'),
        borderWidth:     1,
      };
    });

    // Step 6: initialize Chart.js
    const chart = new Chart(canvas.getContext('2d'), {
      type: data.chart_type,    // bar, line, or pie
      data: {
        labels:   data.labels,
        datasets: chartDatasets,
      },
      options: {
        responsive: true,
        maintainAspectRatio: true,
        plugins: {
          legend: { position: 'top' },
          title:  { display: true, text: data.title },
        },
      },
    });

    // MOBILE FIX: Trigger resize after chart is rendered
    setTimeout(() => {
      chart.resize();
      console.log('Chart resize() called for responsive sizing');
    }, 100);

    _activeCharts[chartId] = chart;
    console.log('Chart rendered successfully:', chartId);
    return data;

  } catch (err) {
    console.error('Chart render error:', err);
    appendSystemMessage('Could not render chart. Please try again.');
  }
}

// ============================================================
// HELPER - append a system or error message to chat
// Adjust the appendMessage call signature to match your existing function
// ============================================================

function appendSystemMessage(text) {
  appendMessage('ai', 'Warning: ' + text, false, null);
}

// ════════════════════════════════════════
// EVENT LISTENERS
// ════════════════════════════════════════
document.addEventListener('DOMContentLoaded',()=>{
    if(guestOnly){
        $('guest-only-notice').hidden=false;
        $('search-mode').value='normal';$('search-mode').disabled=true;
        $('visual-mode')?.querySelector('option[value="map"]')?.remove();
        $('mode-description').textContent='Local project information and supplied chart values only.';
        userInput().placeholder='Ask about Panda AI or supply chart values.';
    }
    wireAccounts();
    sendBtn()&&sendBtn().addEventListener('click',()=>sendMessage());
    const inp=userInput();
    if(inp){inp.addEventListener('input',function(){this.style.height='auto';this.style.height=Math.min(this.scrollHeight,130)+'px';});inp.addEventListener('keydown',function(e){if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();sendMessage();}});focusComposer();}
    $('theme-toggle')&&$('theme-toggle').addEventListener('click',()=>{const cur=document.documentElement.getAttribute('data-theme');const nxt=cur==='dark'?'light':'dark';document.documentElement.setAttribute('data-theme',nxt);localStorage.setItem('pandaTheme',nxt);$('theme-toggle').textContent=nxt==='dark'?'☀️':'🌙';});
    const st=$('sidebar-toggle'),sd=sidebarEl();
    if(st&&sd){
        const syncSidebar=()=>st.setAttribute('aria-expanded',String(sd.classList.contains('open')));
        const closeSidebar=(returnFocus=false)=>{sd.classList.remove('open');syncSidebar();if(returnFocus)st.focus();};
        st.addEventListener('click',e=>{e.stopPropagation();sd.classList.toggle('open');syncSidebar();if(sd.classList.contains('open'))$('sidebar-close')?.focus();});
        $('sidebar-close')?.addEventListener('click',()=>closeSidebar(true));
        document.addEventListener('click',e=>{if(sd.classList.contains('open')&&!sd.contains(e.target)&&!st.contains(e.target))closeSidebar();});
        document.addEventListener('keydown',e=>{if(e.key==='Escape'&&sd.classList.contains('open'))closeSidebar(true);});
        new MutationObserver(syncSidebar).observe(sd,{attributes:true,attributeFilter:['class']});syncSidebar();
    }
    $('new-chat-btn')&&$('new-chat-btn').addEventListener('click',()=>{newChat();switchView('chat-container');});
    $('tasks-btn')&&$('tasks-btn').addEventListener('click',()=>{openModal('tasks-modal');loadTasksList();});
    $('studio-btn')&&$('studio-btn').addEventListener('click',()=>openStudio('image'));
    $('news-btn')&&$('news-btn').addEventListener('click',()=>toggleNews());
    
    // V8.4: New module tab buttons — clean view switching with active state
    $('mail-btn')&&$('mail-btn').addEventListener('click',()=>{switchView('mail-container');sidebarEl()&&sidebarEl().classList.remove('open');});
    $('pad-btn')&&$('pad-btn').addEventListener('click',()=>{switchView('pad-container');loadPad();sidebarEl()&&sidebarEl().classList.remove('open');});
    $('study-btn')&&$('study-btn').addEventListener('click',()=>{switchView('study-container');sidebarEl()&&sidebarEl().classList.remove('open');});
    
    // Mail mode toggle
    $('mail-mode-toggle')&&$('mail-mode-toggle').addEventListener('click',toggleMailMode);
    
    // Pad auto-save
    const padTextarea = $('pad-textarea');
    if(padTextarea){
        padTextarea.addEventListener('input', savePad);
    }
    
    // Chat button from containers (implicit — clicking new-chat-btn or other chat actions)
    // Back to chat by clicking "New Chat" button
    
    ['tasks-modal','studio-modal','news-modal','about-modal'].forEach(id=>{const m=$(id);if(m)m.addEventListener('click',e=>{if(e.target===m)closeModal(id);});});
    $('tts-btn')&&$('tts-btn').addEventListener('click',()=>{ttsEnabled=!ttsEnabled;const tb=$('tts-btn');if(tb){tb.style.background=ttsEnabled?'rgba(74,158,107,0.15)':'';tb.style.borderColor=ttsEnabled?'var(--accent)':'';}if(!ttsEnabled&&window.speechSynthesis)window.speechSynthesis.cancel();});
    $('voice-btn')&&$('voice-btn').addEventListener('click',toggleVoice);
    const ub=$('upload-btn'),fi=$('file-input');
    if(ub&&fi){
        ub.addEventListener('click',()=>fi.click());
        fi.addEventListener('change',e=>{queueUploadFiles(Array.from(e.target.files));fi.value='';});
        const box=chatBox();
        if(box){box.addEventListener('dragover',e=>{e.preventDefault();box.style.outline='2px dashed var(--accent)';});box.addEventListener('dragleave',()=>{box.style.outline='';});box.addEventListener('drop',e=>{e.preventDefault();box.style.outline='';queueUploadFiles(Array.from(e.dataTransfer.files));});}
    }
    setTimeout(loadWeather,800);
    if(!guestOnly)setInterval(async()=>{try{const res=await fetch('/tasks/due');const data=await res.json();if(data.tasks&&data.tasks.length&&'Notification'in window){data.tasks.forEach(t=>{if(Notification.permission==='granted')new Notification('🐼 Panda AI Reminder',{body:t.task});});}}catch{}},60000);
    if('Notification'in window&&Notification.permission==='default')Notification.requestPermission();
});

// ============================================================
// PANDA ORATOR — generateOration()
// V8.6 Enhanced: Reads topic and length, calls POST /orator/generate,
// appends response directly to main chat window AND displays in output area.
// ============================================================

async function generateOration() {
  const topicInput = document.getElementById('orator-topic');
  const genBtn     = document.getElementById('orator-gen-btn');
  const outputWrap = document.getElementById('orator-output-wrap');
  const outputEl   = document.getElementById('orator-output');
  const metaEl     = document.getElementById('orator-output-meta');

  const topic = topicInput ? topicInput.value.trim() : '';

  // Validate topic
  if (!topic) {
    alert('Please enter a topic or title before generating.');
    if (topicInput) topicInput.focus();
    return;
  }

  // Read selected length radio button (default: intermediate)
  const lengthRadio = document.querySelector('input[name="orator-length"]:checked');
  const length      = lengthRadio ? lengthRadio.value : 'intermediate';

  // Update button state
  if (genBtn) {
    genBtn.disabled    = true;
    genBtn.textContent = 'Generating...';
  }

  // Clear previous output
  if (outputEl)   outputEl.textContent   = '';
  if (outputWrap) outputWrap.style.display = 'none';

  try {
    const res  = await fetch('/orator/generate', {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify({ topic: topic, length: length }),
    });

    const data = await res.json();

    if (data.error) {
      alert('Generation failed: ' + data.error);
      return;
    }

    const generatedText = data.text;

    // ──── V8.6: Append to main chat window ────
    // This ensures the orator output appears in the conversation history
    const userPrompt = `🎤 Orator: ${topic} (${data.length_label})`;
    appendMessage('user', userPrompt, false, null);
    appendMessage('ai', generatedText, false, null);

    // Also render in the orator output display for reference
    if (outputEl) {
      outputEl.textContent = generatedText;
    }

    // Show meta info: length label + word hint
    if (metaEl) {
      metaEl.textContent = data.length_label + '  \u2014  ' + data.word_hint;
    }

    // Show output container and scroll
    if (outputWrap) {
      outputWrap.style.display = 'block';
      outputWrap.scrollIntoView({ behavior: 'smooth' });
    }

    // Scroll chat to bottom to show new messages
    scrollToBottom();

  } catch (err) {
    console.error('Orator generate error:', err);
    appendMessage('ai', '⚠️ Orator request failed. Please try again.', false, null);
  } finally {
    if (genBtn) {
      genBtn.disabled    = false;
      genBtn.textContent = '🎤 Generate';
    }
  }
}


// ============================================================
// PANDA ORATOR — copyOration()
// Copies the generated text to clipboard.
// Button label gives 1.8s feedback then resets.
// ============================================================

function copyOration() {
  const outputEl = document.getElementById('orator-output');
  const copyBtn  = document.getElementById('orator-copy-btn');

  const text = outputEl ? outputEl.textContent : '';

  if (!text.trim()) return;

  navigator.clipboard.writeText(text).then(function() {
    if (copyBtn) {
      copyBtn.textContent = 'Copied!';
      setTimeout(function() { copyBtn.textContent = '📋 Copy'; }, 1800);
    }
  }).catch(function() {
    alert('Copy failed. Please select the text manually.');
  });
}


// ============================================================
// PANDA ORATOR MODAL — generateOratorFromModal()
// V8.6: Alternative modal-based UI for Orator
// Reads from modal inputs, generates via /orator/generate,
// appends to main chat, and closes modal.
// ============================================================

async function generateOratorFromModal() {
  const topicInput = document.getElementById('orator-modal-topic');
  const topic = topicInput ? topicInput.value.trim() : '';

  if (!topic) {
    alert('Please enter a topic before generating.');
    if (topicInput) topicInput.focus();
    return;
  }

  const lengthRadio = document.querySelector('input[name="orator-modal-length"]:checked');
  const length = lengthRadio ? lengthRadio.value : 'intermediate';

  try {
    const res = await fetch('/orator/generate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ topic: topic, length: length }),
    });

    const data = await res.json();

    if (data.error) {
      alert('Generation failed: ' + data.error);
      return;
    }

    // Append to main chat window
    const userPrompt = `🎤 Orator: ${topic} (${data.length_label})`;
    appendMessage('user', userPrompt, false, null);
    appendMessage('ai', data.text, false, null);

    // Scroll to bottom
    scrollToBottom();

    // Close modal and reset inputs
    closeModal('orator-modal');
    if (topicInput) topicInput.value = '';

  } catch (err) {
    console.error('Orator modal error:', err);
    appendMessage('ai', '⚠️ Orator request failed. Please try again.', false, null);
  }
}

// ════════════════════════════════════════════════════════════════
// END OF SCRIPT
// ════════════════════════════════════════════════════════════════
