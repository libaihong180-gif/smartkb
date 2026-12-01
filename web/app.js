/* SmartKB 前端逻辑 — 原生 JS，零构建依赖 */
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const state = {
  page: 'chat',
  kbs: [],
  kbId: null,
  sessions: [],
  sessionId: null,
  sources: [],
  busy: false,
};

const esc = (s = '') => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const md = (s = '') => esc(s)
  .replace(/^&gt; (.+)$/gm, '<blockquote>$1</blockquote>')
  .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
  .replace(/\[(\d+)\]/g, '<span class="cite" data-cite="$1">[$1]</span>');

function toast(msg) {
  const t = $('#toast'); t.textContent = msg; t.classList.add('show');
  clearTimeout(t._t); t._t = setTimeout(() => t.classList.remove('show'), 2600);
}

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const ct = r.headers.get('content-type') || '';
  if (!r.ok) throw new Error((ct.includes('json') ? (await r.json()).error : await r.text()) || '请求失败');
  return ct.includes('json') ? r.json() : r.text();
}
const post = (path, body) => api(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});

/* ---------- 初始化 ---------- */
async function init() {
  const h = await api('/api/health').catch(() => null);
  if (!h) return toast('服务未连接');
  $('#modeLabel').textContent = h.version ? '服务运行正常' : '本地抽取模式';
  await loadKbs();
  await loadSessions();
  if (state.page === 'stats') await loadStats();
  if (state.page === 'debug') doDebug();
}

async function loadKbs() {
  state.kbs = (await api('/api/kbs')).items;
  const sel = $('#kbSelect');
  const prev = state.kbId;
  sel.innerHTML = '<option value="">全部知识库</option>' + state.kbs.map(k => `<option value="${k.id}">${esc(k.name)}</option>`).join('');
  if (prev && state.kbs.some(k => k.id == prev)) sel.value = String(prev);
  state.kbId = sel.value ? Number(sel.value) : null;
  updateBadge();
  if (state.page === 'kb') renderKbGrid();
}

function updateBadge() {
  const kb = state.kbs.find(k => k.id === state.kbId);
  $('#kbBadge').textContent = kb ? kb.name : '全部知识库';
}

async function loadSessions() {
  state.sessions = (await api('/api/sessions')).items;
  $('#sessionList').innerHTML = state.sessions.length
    ? state.sessions.map(s => `<button class="session-item ${s.id===state.sessionId?'active':''}" data-id="${s.id}">💬 ${esc(s.title)}</button>`).join('')
    : '<div style="padding:8px 12px;font-size:11.5px;color:#475569">暂无会话，开始提问吧</div>';
  $$('.session-item').forEach(b => b.onclick = async () => {
    state.sessionId = Number(b.dataset.id);
    await loadSessions();
    const msgs = (await api(`/api/sessions/${state.sessionId}/messages`)).items;
    $('#messages').innerHTML = '';
    msgs.forEach(m => {
      addMsg(m.role, m.content, false);
      if (m.role === 'assistant' && m.sources?.length) setSources(m.sources);
    });
    switchPage('chat');
  });
}

/* ---------- 页面切换 ---------- */
$$('.nav-item').forEach(b => b.onclick = () => switchPage(b.dataset.page));
function switchPage(p) {
  state.page = p;
  $$('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.page === p));
  $$('.page').forEach(el => el.classList.toggle('active', el.id === `page-${p}`));
  const titles = {chat:'智能问答', kb:'知识库管理', debug:'检索调试', stats:'数据看板'};
  $('#pageTitle').textContent = titles[p];
  if (p === 'kb') renderKbGrid();
  if (p === 'stats') loadStats();
  if (p === 'debug' && !$('#debugResults').children.length) doDebug();
}

/* ---------- 问答 ---------- */
$('#kbSelect').onchange = e => { state.kbId = e.target.value ? Number(e.target.value) : null; updateBadge(); };
$('#llmToggle').onchange = () => toast($('#llmToggle').checked ? '已启用大模型增强（需配置 API Key）' : '已切回本地抽取模式');

function addMsg(role, content, typing = false) {
  const wrap = document.createElement('div');
  wrap.className = `msg ${role}`;
  const avatar = role === 'user' ? '我' : '✦';
  wrap.innerHTML = `<div class="avatar">${avatar}</div><div><div class="bubble ${typing?'typing':''}">${md(content)}</div>${typing?'':'<div class="msg-meta">'+(role==='assistant'?'SmartKB · 基于知识库生成':'你')+'</div>'}</div>`;
  $('#messages').appendChild(wrap);
  $('#messages').scrollTop = $('#messages').scrollHeight;
  return wrap;
}

function setSources(sources) {
  state.sources = sources;
  $('#sourceCount').textContent = `${sources.length} 条`;
  $('#sourceList').innerHTML = sources.length ? sources.map(s => `
    <div class="source-card" data-idx="${s.index}">
      <div class="sc-top"><span><span class="sc-idx">${s.index}</span><span class="sc-file">${esc(s.filename)} · 第${s.seq+1}片</span></span><span class="sc-score">${Number(s.score||0).toFixed(4)}</span></div>
      <div class="sc-text">${esc(s.content)}</div>
    </div>`).join('') : '<div class="sp-empty">暂无召回结果</div>';
}

$$('.sug').forEach(b => b.onclick = () => { $('#input').value = b.dataset.q; send(); });
$('#sendBtn').onclick = send;
$('#input').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } };
$('#newChat').onclick = async () => {
  state.sessionId = null;
  $('#messages').innerHTML = `<div class="welcome"><div class="welcome-icon">✦</div><h2>你好，有什么可以帮你？</h2><p>基于知识库内容回答，每个结论都可溯源到原文片段</p><div class="suggestions">${['产品支持哪些部署方式？','P0 故障的响应时效是多久？','计费标准是怎样的？','网关需要剥离哪些请求头？'].map(q=>`<button class="sug" data-q="${q}">${q}</button>`).join('')}</div></div>`;
  $$('.sug').forEach(b => b.onclick = () => { $('#input').value = b.dataset.q; send(); });
  setSources([]);
  await loadSessions();
};

async function send() {
  const q = $('#input').value.trim();
  if (!q || state.busy) return;
  state.busy = true;
  $('#input').value = '';
  $('#sendBtn').disabled = true;
  $('.welcome')?.remove();
  addMsg('user', q);
  const bot = addMsg('assistant', '', true);
  const bubble = bot.querySelector('.bubble');
  let full = '';

  try {
    const resp = await fetch('/api/chat', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({kb_id: state.kbId, query: q, session_id: state.sessionId, use_llm: $('#llmToggle').checked})
    });
    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buf = '';
    while (true) {
      const {done, value} = await reader.read();
      if (done) break;
      buf += decoder.decode(value, {stream:true});
      let idx;
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const raw = buf.slice(0, idx); buf = buf.slice(idx + 2);
        if (!raw.trim()) continue;
        const ev = raw.split('\n').find(l => l.startsWith('event:'))?.slice(6).trim() || 'message';
        const dataLine = raw.split('\n').find(l => l.startsWith('data:'))?.slice(5).trim();
        if (!dataLine) continue;
        const data = JSON.parse(dataLine);
        if (ev === 'meta') { state.sessionId = data.session_id; loadSessions(); }
        if (ev === 'sources') setSources(data);
        if (ev === 'delta') { full += data; bubble.classList.remove('typing'); bubble.innerHTML = md(full); $('#messages').scrollTop = $('#messages').scrollHeight; }
        if (ev === 'done') {
          bubble.insertAdjacentHTML('afterend', `<div class="msg-meta">SmartKB · ${data.mode==='llm'?'大模型生成':'本地抽取'} · ${data.latency_ms}ms · 命中 ${data.hit_count} 条</div>`);
        }
      }
    }
  } catch (e) {
    bubble.classList.remove('typing');
    bubble.textContent = '请求失败：' + e.message;
  } finally {
    state.busy = false; $('#sendBtn').disabled = false;
  }
}

// 点击引用标记 → 高亮并滚动到对应来源卡片
$('#messages').addEventListener('click', e => {
  const cite = e.target.closest('.cite');
  if (!cite) return;
  const card = $(`.source-card[data-idx="${cite.dataset.cite}"]`);
  if (!card) return;
  $$('.source-card').forEach(c => c.style.outline = '');
  card.style.outline = '2px solid var(--brand)';
  card.scrollIntoView({behavior:'smooth', block:'center'});
  setTimeout(() => card.style.outline = '', 2200);
});

/* ---------- 知识库 ---------- */
async function renderKbGrid() {
  const grid = $('#kbGrid');
  grid.innerHTML = state.kbs.map(k => `
    <div class="kb-card">
      <div class="kb-card-head"><div class="kb-icon">${k.icon||'📚'}</div><div style="flex:1"><h3>${esc(k.name)}</h3><p>${esc(k.description||'暂无描述')}</p></div></div>
      <div class="kb-meta"><span><b>${k.doc_count}</b>篇文档</span><span><b>${k.chunk_count}</b>个切片</span><span>${esc(k.created_at||'')}</span></div>
      <div class="doc-list">${k.docs?.length ? k.docs.map(d=>`<div class="doc-row"><span>📄</span><span class="f">${esc(d.filename)}</span><span class="c">${d.chunk_count}片</span></div>`).join('') : '<div class="doc-row" style="color:var(--muted)">加载文档中…</div>'}</div>
      <div class="kb-card-foot"><button class="btn primary" data-upload="${k.id}">上传文档</button><button class="btn ghost" data-ask="${k.id}">去问答</button><button class="btn danger" data-del="${k.id}">删除</button></div>
    </div>`).join('') || '<div style="color:var(--muted);padding:30px">还没有知识库，点击右上角新建</div>';

  // 异步补全每个库的文档列表
  for (const k of state.kbs) {
    const docs = (await api(`/api/kbs/${k.id}/docs`)).items;
    const card = grid.querySelector(`[data-upload="${k.id}"]`)?.closest('.kb-card');
    if (card) card.querySelector('.doc-list').innerHTML = docs.length
      ? docs.map(d=>`<div class="doc-row"><span>📄</span><span class="f">${esc(d.filename)}</span><span class="c">${d.chunk_count}片</span><button class="icon-btn" data-deldoc="${d.id}" title="删除">✕</button></div>`).join('')
      : '<div class="doc-row" style="color:var(--muted)">暂无文档，点击上传</div>';
    $$('[data-deldoc]').forEach(b => b.onclick = async () => {
      await api(`/api/docs/${b.dataset.deldoc}`, {method:'DELETE'});
      toast('文档已删除'); renderKbGrid();
    });
  }

  $$('[data-upload]').forEach(b => b.onclick = () => openUpload(Number(b.dataset.upload)));
  $$('[data-ask]').forEach(b => b.onclick = () => { state.kbId = Number(b.dataset.ask); $('#kbSelect').value = String(state.kbId); updateBadge(); switchPage('chat'); });
  $$('[data-del]').forEach(b => b.onclick = async () => {
    if (!confirm('确定删除该知识库及其全部文档？')) return;
    await api(`/api/kbs/${b.dataset.del}`, {method:'DELETE'});
    toast('知识库已删除'); await loadKbs(); renderKbGrid();
  });
}

$('#createKb').onclick = () => modal('新建知识库', `
  <label>名称</label><input id="fName" placeholder="例如：产品文档库">
  <label>描述</label><input id="fDesc" placeholder="一句话说明用途">
`, async () => {
  const name = $('#fName').value.trim();
  if (!name) return toast('请填写名称');
  await post('/api/kbs', {name, description: $('#fDesc').value, icon:'🗂️'});
  toast('创建成功'); closeModal(); await loadKbs(); renderKbGrid();
});

function openUpload(kid) {
  modal('上传文档', `
    <label>文件名</label><input id="fFile" placeholder="例如：使用说明.md" value="示例文档.md">
    <label>文档内容（可直接粘贴文本）</label><textarea id="fContent" placeholder="粘贴或输入文档正文…"></textarea>
  `, async () => {
    const content = $('#fContent').value.trim();
    if (!content) return toast('请输入文档内容');
    const r = await post(`/api/kbs/${kid}/docs`, {filename: $('#fFile').value || '未命名.md', content});
    toast(`已切片 ${r.chunk_count} 块`); closeModal(); renderKbGrid();
  });
}

/* ---------- 检索调试 ---------- */
$('#debugBtn').onclick = doDebug;
$('#debugQuery').onkeydown = e => { if (e.key==='Enter') doDebug(); };
async function doDebug() {
  if (state.page !== 'debug') return;
  const q = $('#debugQuery').value.trim() || '私有化部署';
  const r = await post('/api/search', {kb_id: state.kbId, query: q, top_k: 5});
  $('#debugTokens').innerHTML = '<span style="font-size:11px;color:var(--muted);margin-right:4px">分词结果：</span>' + (r.tokens.length ? r.tokens.map(t=>`<span class="token">${esc(t)}</span>`).join('') : '<span class="token">无有效词</span>');
  $('#debugResults').innerHTML = r.results.map((h, i) => `
    <div class="dbg-row">
      <div class="dbg-top"><span><strong>#${i+1}</strong> ${esc(h.filename)} · 第${h.seq+1}片 · RRF ${h.rrf}</span><span>chunk_id: ${h.chunk_id}</span></div>
      <div class="dbg-text">${esc(h.content)}</div>
      <div class="bars">
        <div class="bar-item">BM25<div class="bar-track"><div class="bar-fill" style="width:${h.bm25*100}%"></div></div>${h.bm25.toFixed(3)}</div>
        <div class="bar-item">向量<div class="bar-track"><div class="bar-fill v" style="width:${h.vector*100}%"></div></div>${h.vector.toFixed(3)}</div>
      </div>
    </div>`).join('') || '<div style="color:var(--muted);padding:20px;text-align:center">没有召回结果</div>';
}

/* ---------- 看板 ---------- */
async function loadStats() {
  const s = await api('/api/stats');
  const cards = [
    ['知识库', s.kb_count, '个知识库'], ['文档', s.doc_count, '篇文档'],
    ['切片', s.chunk_count, '个索引块'], ['会话', s.session_count, '个会话'],
    ['查询', s.query_count, '次问答'], ['平均耗时', s.avg_latency_ms, '毫秒'],
  ];
  $('#statGrid').innerHTML = cards.map(c=>`<div class="stat-card"><div class="lbl">${c[0]}</div><div class="num">${c[1]}</div><div class="sub">${c[2]}</div></div>`).join('');
  $('#queryRows').innerHTML = s.recent_queries.map(q=>`<tr><td>${esc(q.query)}</td><td>${q.hit_count}</td><td>${Number(q.top_score).toFixed(4)}</td><td>${q.latency_ms}ms</td><td>${esc(q.created_at)}</td></tr>`).join('') || '<tr><td colspan="5" style="color:var(--muted)">暂无查询记录</td></tr>';
}

/* ---------- 弹窗 ---------- */
function modal(title, body, onOk) {
  $('#modalTitle').textContent = title;
  $('#modalBody').innerHTML = body;
  $('#modalFoot').innerHTML = '<button class="btn ghost" id="mCancel">取消</button><button class="btn primary" id="mOk">确定</button>';
  $('#mCancel').onclick = closeModal;
  $('#mOk').onclick = onOk;
  $('#modalMask').classList.add('show');
}
function closeModal() { $('#modalMask').classList.remove('show'); }
$('#modalClose').onclick = closeModal;
$('#modalMask').onclick = e => { if (e.target.id === 'modalMask') closeModal(); };

init();
