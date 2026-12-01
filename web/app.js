/* SmartKB 前端逻辑 v1.1 — 原生 JS，零构建依赖 */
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
  models: [],
  llm: {
    enabled: false,
    provider: 'deepseek',
    base_url: 'https://api.deepseek.com/v1',
    model: 'deepseek-chat',
    api_key: '',
    temperature: 0.2,
  },
  docFilter: {},
  docsCache: {},
};

try {
  const saved = JSON.parse(localStorage.getItem('smartkb_llm') || 'null');
  if (saved) state.llm = {...state.llm, ...saved};
} catch (e) { /* ignore */ }
const saveLlm = () => localStorage.setItem('smartkb_llm', JSON.stringify(state.llm));

const esc = (s = '') => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const md = (s = '') => esc(s)
  .replace(/^&gt; (.+)$/gm, '<blockquote>$1</blockquote>')
  .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
  .replace(/\[(\d+)\]/g, '<span class="cite" data-cite="$1">[$1]</span>');

function toast(msg, type = '') {
  const t = $('#toast');
  t.textContent = msg;
  t.className = 'toast show ' + type;
  clearTimeout(t._t);
  t._t = setTimeout(() => t.classList.remove('show'), 3000);
}

async function api(path, opts = {}) {
  let r;
  try {
    r = await fetch(path, opts);
  } catch (e) {
    throw new Error('无法连接服务，请确认已运行 python run.py');
  }
  const ct = r.headers.get('content-type') || '';
  const text = await r.text();
  let data;
  try { data = JSON.parse(text); } catch { data = text; }
  if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
  return data;
}
const post = (path, body) => api(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});

/* ---------- 初始化 ---------- */
async function init() {
  let h;
  try {
    h = await api('/api/health');
  } catch (e) {
    setOffline(e.message);
    return;
  }
  setOnline(h);
  try {
    const m = await api('/api/models');
    state.models = m.items;
  } catch (e) { console.warn('models load failed', e); }
  updateModelBtn();
  await loadKbs();
  await loadSessions();
  if (state.page === 'stats') await loadStats();
  if (state.page === 'debug') doDebug();
}

function setOffline(msg) {
  $('#statusDot').style.background = '#ef4444';
  $('#statusDot').style.boxShadow = '0 0 0 4px rgba(239,68,68,.15)';
  $('#modeLabel').textContent = '服务未连接';
  $('#modeHint').textContent = msg;
  $('#sendBtn').disabled = true;
  toast(msg, 'error');
}

function setOnline(h) {
  $('#statusDot').style.background = '';
  $('#statusDot').style.boxShadow = '';
  $('#modeLabel').textContent = 'SmartKB v' + (h.version || '1.1');
  $('#modeHint').textContent = '服务运行正常';
  $('#sendBtn').disabled = false;
}

async function loadKbs() {
  state.kbs = (await api('/api/kbs')).items;
  const sel = $('#kbSelect');
  const prev = state.kbId;
  sel.innerHTML = '<option value="">全部知识库</option>' + state.kbs.map(k => `<option value="${k.id}">${esc(k.icon||'📚')} ${esc(k.name)}</option>`).join('');
  if (prev && state.kbs.some(k => k.id == prev)) sel.value = String(prev);
  state.kbId = sel.value ? Number(sel.value) : null;
  updateBadge();
  updateFilterBar();
  if (state.page === 'kb') renderKbGrid();
}

function updateBadge() {
  const kb = state.kbs.find(k => k.id === state.kbId);
  $('#kbBadge').textContent = kb ? kb.name : '全部知识库';
}

async function loadSessions() {
  state.sessions = (await api('/api/sessions')).items;
  $('#sessionList').innerHTML = state.sessions.length
    ? state.sessions.map(s => `<div class="session-row"><button class="session-item ${s.id===state.sessionId?'active':''}" data-id="${s.id}">💬 ${esc(s.title)}</button><button class="session-del" data-del="${s.id}" title="删除">✕</button></div>`).join('')
    : '<div class="empty-hint">暂无会话，开始提问吧</div>';
  $$('.session-item').forEach(b => b.onclick = () => openSession(Number(b.dataset.id)));
  $$('.session-del').forEach(b => b.onclick = async (e) => {
    e.stopPropagation();
    await api(`/api/sessions/${b.dataset.del}`, {method:'DELETE'});
    if (state.sessionId === Number(b.dataset.del)) state.sessionId = null;
    toast('会话已删除');
    await loadSessions();
  });
}

async function openSession(sid) {
  state.sessionId = sid;
  await loadSessions();
  const msgs = (await api(`/api/sessions/${sid}/messages`)).items;
  $('#messages').innerHTML = '';
  if (!msgs.length) return showWelcome();
  msgs.forEach(m => {
    addMsg(m.role, m.content, false, m.created_at);
    if (m.role === 'assistant' && m.sources?.length) setSources(m.sources);
  });
  switchPage('chat');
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
  if (p === 'chat') updateFilterBar();
}

/* ---------- 问答 ---------- */
function showWelcome() {
  $('#messages').innerHTML = `<div class="welcome">
    <div class="welcome-icon">✦</div>
    <h2>你好，有什么可以帮你？</h2>
    <p>基于知识库内容回答，每个结论都可溯源到原文片段</p>
    <div class="suggestions">
      ${['产品支持哪些部署方式？','P0 故障的响应时效是多久？','计费标准是怎样的？','网关需要剥离哪些请求头？']
        .map(q=>`<button class="sug" data-q="${esc(q)}">${esc(q)}</button>`).join('')}
    </div></div>`;
  $$('.sug').forEach(b => b.onclick = () => { $('#input').value = b.dataset.q; send(); });
}

function nowTime() {
  return new Date().toLocaleTimeString('zh-CN', {hour:'2-digit',minute:'2-digit'});
}

function addMsg(role, content, typing = false, time = '') {
  const wrap = document.createElement('div');
  wrap.className = `msg ${role}`;
  const avatar = role === 'user' ? '我' : '✦';
  wrap.innerHTML = `<div class="avatar">${avatar}</div><div><div class="bubble ${typing?'typing':''}">${md(content)}</div>${typing?'':`<div class="msg-meta">${role==='assistant'?'SmartKB':'你'}${time?' · '+esc(time):''}</div>`}</div>`;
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

$('#sendBtn').onclick = send;
$('#input').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); } };
$('#newChat').onclick = async () => {
  state.sessionId = null;
  showWelcome();
  setSources([]);
  await loadSessions();
};

$('#messages').addEventListener('click', e => {
  const cite = e.target.closest('.cite');
  if (!cite) return;
  const card = $(`.source-card[data-idx="${cite.dataset.cite}"]`);
  if (!card) return;
  $$('.source-card').forEach(c => c.classList.remove('focus'));
  card.classList.add('focus');
  card.scrollIntoView({behavior:'smooth', block:'center'});
  setTimeout(() => card.classList.remove('focus'), 2500);
});

async function send() {
  const q = $('#input').value.trim();
  if (!q || state.busy) return;
  state.busy = true;
  $('#input').value = '';
  $('#sendBtn').disabled = true;
  $('#sendBtn').innerHTML = '生成中 <span class="spinner"></span>';
  $('.welcome')?.remove();
  addMsg('user', q, false, nowTime());
  const bot = addMsg('assistant', '', true);
  const bubble = bot.querySelector('.bubble');
  let full = '';

  const payload = {kb_id: state.kbId, query: q, session_id: state.sessionId};
  if (state.llm.enabled && state.llm.api_key) payload.llm = state.llm;
  const selected = selectedDocs();
  if (selected.length) payload.doc_ids = selected;

  try {
    const resp = await fetch('/api/chat', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify(payload)
    });
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err.error || `HTTP ${resp.status}`);
    }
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
        let data;
        try { data = JSON.parse(dataLine); } catch { continue; }
        if (ev === 'meta') { state.sessionId = data.session_id; loadSessions(); }
        if (ev === 'sources') setSources(data);
        if (ev === 'delta') {
          full += data;
          bubble.classList.remove('typing');
          bubble.innerHTML = md(full);
          $('#messages').scrollTop = $('#messages').scrollHeight;
        }
        if (ev === 'warning') toast(data, 'error');
        if (ev === 'done') {
          const label = data.mode === 'llm' ? `大模型 · ${esc(data.model||'')}` : '本地抽取';
          bubble.insertAdjacentHTML('afterend', `<div class="msg-meta">${label} · ${data.latency_ms}ms · 命中 ${data.hit_count} 条 · ${nowTime()}</div>`);
        }
      }
    }
  } catch (e) {
    bubble.classList.remove('typing');
    bubble.textContent = '请求失败：' + e.message;
    toast(e.message, 'error');
  } finally {
    state.busy = false;
    $('#sendBtn').disabled = false;
    $('#sendBtn').innerHTML = '发送 <span>➤</span>';
  }
}

/* ---------- 模型配置 ---------- */
function updateModelBtn() {
  const dot = $('#modelDot');
  const text = $('#modelBtnText');
  if (state.llm.enabled && state.llm.api_key) {
    dot.classList.add('on');
    const name = state.models.find(m=>m.id===state.llm.provider)?.name || '大模型';
    text.textContent = `${state.llm.provider === 'custom' ? '自定义' : name} · ${state.llm.model}`;
  } else {
    dot.classList.remove('on');
    text.textContent = '本地抽取模式';
  }
}

$('#modelBtn').onclick = openModelModal;
function openModelModal() {
  const opts = state.models.map(m => `<option value="${m.id}" ${m.id===state.llm.provider?'selected':''}>${esc(m.name)}</option>`).join('');
  const p = state.models.find(m => m.id === state.llm.provider) || state.models[0] || {};
  modal('大模型配置', `
    <div class="modal-intro">选择服务商并填入 API Key。密钥仅保存在本机浏览器，不会上传到服务器数据库。</div>
    <label>服务商</label>
    <select id="mProvider" class="form-input">${opts}</select>
    <div class="form-note" id="mNote">${esc(p.note||'')}</div>
    <label>Base URL</label>
    <input id="mBase" class="form-input" value="${esc(state.llm.base_url)}" placeholder="https://api.deepseek.com/v1">
    <label>模型名</label>
    <input id="mModel" class="form-input" value="${esc(state.llm.model)}" placeholder="deepseek-chat">
    <label>API Key</label>
    <input id="mKey" class="form-input" type="password" value="${esc(state.llm.api_key)}" placeholder="sk-...">
    <div class="form-note"><a href="${esc(p.key_url||'#')}" id="mKeyLink" target="_blank" ${p.key_url?'':'style="display:none"'}>去服务商控制台获取 Key ↗</a></div>
    <label>温度 <span class="muted">(越低越严谨)</span></label>
    <input id="mTemp" class="form-input" type="number" min="0" max="1" step="0.1" value="${state.llm.temperature}">
    <div class="modal-actions">
      <label class="inline-check"><input type="checkbox" id="mEnabled" ${state.llm.enabled?'checked':''}> 启用大模型</label>
      <button class="btn ghost" id="mTest" type="button">测试连接</button>
    </div>
    <div id="mTestResult" class="test-result"></div>
  `, () => {
    state.llm = {
      enabled: $('#mEnabled').checked,
      provider: $('#mProvider').value,
      base_url: $('#mBase').value.trim(),
      model: $('#mModel').value.trim(),
      api_key: $('#mKey').value.trim(),
      temperature: parseFloat($('#mTemp').value) || 0.2,
    };
    saveLlm();
    updateModelBtn();
    closeModal();
    toast(state.llm.enabled && state.llm.api_key ? '大模型已启用' : '已切回本地抽取模式');
  });

  $('#mProvider').onchange = () => {
    const p2 = state.models.find(m => m.id === $('#mProvider').value);
    if (!p2) return;
    $('#mBase').value = p2.base_url;
    $('#mModel').value = p2.default_model;
    $('#mNote').textContent = p2.note || '';
    const link = $('#mKeyLink');
    link.href = p2.key_url || '#';
    link.style.display = p2.key_url ? '' : 'none';
  };

  $('#mTest').onclick = async () => {
    const btn = $('#mTest');
    const box = $('#mTestResult');
    btn.disabled = true; btn.textContent = '测试中…';
    box.className = 'test-result';
    box.textContent = '';
    try {
      const r = await post('/api/models/test', {
        api_key: $('#mKey').value.trim(),
        base_url: $('#mBase').value.trim(),
        model: $('#mModel').value.trim(),
      });
      box.className = 'test-result ' + (r.ok ? 'ok' : 'err');
      box.innerHTML = `${r.ok?'✅':'❌'} ${esc(r.message)}${r.reply?' · 模型回复：'+esc(r.reply):''}${r.detail?'<br><span class="detail">'+esc(r.detail)+'</span>':''}`;
    } catch (e) {
      box.className = 'test-result err';
      box.textContent = '❌ ' + e.message;
    } finally {
      btn.disabled = false; btn.textContent = '测试连接';
    }
  };
}

/* ---------- 文档过滤 ---------- */
function selectedDocs() {
  return state.docFilter[state.kbId ?? 'all'] || [];
}
function updateFilterBar() {
  const n = selectedDocs().length;
  $('#filterValue').textContent = n ? `已选 ${n} 篇文档` : '全部文档';
  $('#filterValue').classList.toggle('active', n > 0);
}

$('#filterEdit').onclick = async () => {
  const key = state.kbId ?? 'all';
  let docs = state.docsCache[key];
  if (!docs) {
    const url = state.kbId ? `/api/kbs/${state.kbId}/docs` : '/api/docs';
    const r = await api(url).catch(() => ({items: []}));
    docs = r.items || [];
    state.docsCache[key] = docs;
  }
  const selected = selectedDocs();
  if (!docs.length) {
    modal('选择检索文档', '<div class="empty-state" style="padding:30px;text-align:center">当前没有可选择的文档，请先在「知识库管理」上传。</div>', () => closeModal());
    return;
  }
  modal('选择检索文档', `
    <div class="modal-intro">勾选本次问答参与检索的文档；不勾选表示使用该知识库的全部文档。</div>
    <div class="doc-check-list">
      ${docs.map(d => `<label class="doc-check"><input type="checkbox" value="${d.id}" ${selected.includes(d.id)?'checked':''}><span>📄 ${esc(d.filename)}</span><span class="muted">${d.chunk_count} 片</span></label>`).join('')}
    </div>
  `, () => {
    const ids = $$('.doc-check input:checked').map(el => Number(el.value));
    state.docFilter[key] = ids;
    saveDocFilter();
    updateFilterBar();
    closeModal();
    toast(ids.length ? `已限定 ${ids.length} 篇文档` : '已恢复全部文档');
  });
  const foot = $('#modalFoot');
  const clear = document.createElement('button');
  clear.className = 'btn ghost';
  clear.textContent = '清空选择';
  clear.onclick = () => { $$('.doc-check input').forEach(el => el.checked = false); };
  foot.prepend(clear);
};

function saveDocFilter() {
  try { localStorage.setItem('smartkb_docfilter', JSON.stringify(state.docFilter)); } catch (e) {}
}
try { state.docFilter = JSON.parse(localStorage.getItem('smartkb_docfilter') || '{}'); } catch (e) {}

/* ---------- 知识库 ---------- */
async function renderKbGrid() {
  const grid = $('#kbGrid');
  grid.innerHTML = state.kbs.map(k => `
    <div class="kb-card">
      <div class="kb-card-head"><div class="kb-icon">${k.icon||'📚'}</div><div style="flex:1"><h3>${esc(k.name)}</h3><p>${esc(k.description||'暂无描述')}</p></div></div>
      <div class="kb-meta"><span><b>${k.doc_count}</b>篇文档</span><span><b>${k.chunk_count}</b>个切片</span><span>${esc((k.created_at||'').slice(0,10))}</span></div>
      <div class="doc-list" data-doclist="${k.id}"><div class="doc-row muted">加载文档中…</div></div>
      <div class="kb-card-foot"><button class="btn primary" data-upload="${k.id}">上传文档</button><button class="btn ghost" data-ask="${k.id}">去问答</button><button class="btn danger" data-del="${k.id}">删除</button></div>
    </div>`).join('') || '<div class="empty-state">还没有知识库，点击右上角新建，或点「重置示例数据」</div>';

  await Promise.all(state.kbs.map(async k => {
    const docs = (await api(`/api/kbs/${k.id}/docs`)).items;
    const el = grid.querySelector(`[data-doclist="${k.id}"]`);
    if (!el) return;
    el.innerHTML = docs.length
      ? docs.map(d=>`<div class="doc-row"><span>📄</span><span class="f">${esc(d.filename)}</span><span class="c">${d.chunk_count}片</span><button class="icon-btn doc-del" data-deldoc="${d.id}" title="删除">✕</button></div>`).join('')
      : '<div class="doc-row muted">暂无文档，点击上传</div>';
  }));
  $$('[data-deldoc]').forEach(b => b.onclick = async () => {
    await api(`/api/docs/${b.dataset.deldoc}`, {method:'DELETE'});
    toast('文档已删除'); state.docsCache = {}; renderKbGrid();
  });
  $$('[data-upload]').forEach(b => b.onclick = () => openUpload(Number(b.dataset.upload)));
  $$('[data-ask]').forEach(b => b.onclick = () => {
    state.kbId = Number(b.dataset.ask);
    $('#kbSelect').value = String(state.kbId);
    updateBadge(); updateFilterBar(); switchPage('chat');
  });
  $$('[data-del]').forEach(b => b.onclick = async () => {
    if (!confirm('确定删除该知识库及其全部文档？')) return;
    await api(`/api/kbs/${b.dataset.del}`, {method:'DELETE'});
    toast('知识库已删除'); state.docsCache = {}; await loadKbs(); renderKbGrid();
  });
}

$('#createKb').onclick = () => modal('新建知识库', `
  <label>名称</label><input id="fName" class="form-input" placeholder="例如：产品文档库">
  <label>描述</label><input id="fDesc" class="form-input" placeholder="一句话说明用途">
`, () => {
  const name = $('#fName').value.trim();
  if (!name) return toast('请填写名称', 'error');
  post('/api/kbs', {name, description: $('#fDesc').value, icon:'🗂️'})
    .then(() => { toast('创建成功'); closeModal(); loadKbs().then(renderKbGrid); })
    .catch(e => toast(e.message, 'error'));
});

$('#seedBtn').onclick = () => {
  if (!confirm('这会重新生成示例知识库（不影响已有知识库），继续？')) return;
  post('/api/seed', {}).then(() => {
    toast('示例数据已重置'); state.docsCache = {}; loadKbs().then(renderKbGrid);
  }).catch(e => toast(e.message, 'error'));
};

function openUpload(kid) {
  modal('上传文档', `
    <label>文件名</label><input id="fFile" class="form-input" placeholder="例如：使用说明.md" value="示例文档.md">
    <label>文档内容（可直接粘贴文本）</label><textarea id="fContent" class="form-input" placeholder="粘贴或输入文档正文…"></textarea>
  `, () => {
    const content = $('#fContent').value.trim();
    if (!content) return toast('请输入文档内容', 'error');
    post(`/api/kbs/${kid}/docs`, {filename: $('#fFile').value || '未命名.md', content})
      .then(r => { toast(`已切片 ${r.chunk_count} 块`); closeModal(); state.docsCache = {}; renderKbGrid(); })
      .catch(e => toast(e.message, 'error'));
  });
}

/* ---------- 检索调试 ---------- */
$('#debugBtn').onclick = doDebug;
$('#debugQuery').onkeydown = e => { if (e.key==='Enter') doDebug(); };
async function doDebug() {
  if (state.page !== 'debug') return;
  const q = $('#debugQuery').value.trim() || '私有化部署';
  const payload = {kb_id: state.kbId, query: q, top_k: 5};
  const selected = selectedDocs();
  if (selected.length) payload.doc_ids = selected;
  try {
    const r = await post('/api/search', payload);
    $('#debugTokens').innerHTML = '<span class="token-label">分词结果：</span>' + (r.tokens.length ? r.tokens.map(t=>`<span class="token">${esc(t)}</span>`).join('') : '<span class="token">无有效词</span>');
    $('#debugResults').innerHTML = r.results.map((h, i) => `
      <div class="dbg-row">
        <div class="dbg-top"><span><strong>#${i+1}</strong> ${esc(h.filename)} · 第${h.seq+1}片 · RRF ${h.rrf}</span><span>chunk_id: ${h.chunk_id}</span></div>
        <div class="dbg-text">${esc(h.content)}</div>
        <div class="bars">
          <div class="bar-item">BM25<div class="bar-track"><div class="bar-fill" style="width:${h.bm25*100}%"></div></div>${h.bm25.toFixed(3)}</div>
          <div class="bar-item">向量<div class="bar-track"><div class="bar-fill v" style="width:${h.vector*100}%"></div></div>${h.vector.toFixed(3)}</div>
        </div>
      </div>`).join('') || '<div class="empty-state">没有召回结果，换个说法试试</div>';
  } catch (e) {
    $('#debugResults').innerHTML = `<div class="empty-state error">检索失败：${esc(e.message)}</div>`;
  }
}

/* ---------- 看板 ---------- */
$('#refreshStats').onclick = loadStats;
async function loadStats() {
  try {
    const s = await api('/api/stats');
    const cards = [
      ['知识库', s.kb_count, '个知识库', '📚'], ['文档', s.doc_count, '篇文档', '📄'],
      ['切片', s.chunk_count, '个索引块', '🧩'], ['会话', s.session_count, '个会话', '💬'],
      ['查询', s.query_count, '次问答', '🔍'], ['平均耗时', s.avg_latency_ms, '毫秒', '⚡'],
    ];
    $('#statGrid').innerHTML = cards.map(c=>`<div class="stat-card"><div class="stat-icon">${c[3]}</div><div class="lbl">${c[0]}</div><div class="num">${c[1]}</div><div class="sub">${c[2]}</div></div>`).join('');
    $('#queryRows').innerHTML = s.recent_queries.map(q=>`<tr><td>${esc(q.query)}</td><td>${q.hit_count}</td><td>${Number(q.top_score).toFixed(4)}</td><td>${q.latency_ms}ms</td><td>${esc(q.created_at)}</td></tr>`).join('') || '<tr><td colspan="5" class="empty-cell">暂无查询记录，去问答页提个问题试试</td></tr>';
  } catch (e) { toast(e.message, 'error'); }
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
document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

$('#kbSelect').onchange = e => { state.kbId = e.target.value ? Number(e.target.value) : null; updateBadge(); updateFilterBar(); };

init();
