// ============================================================
// API 层 — 封装所有后端 fetch 调用，返回解析后的 JSON 数据
// 不操作 DOM，不关心 UI 状态
// ============================================================

// ---------- Cookie ----------
async function apiSetCookie(cookieStr) {
    const r = await fetch('/api/cookies/set', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({cookies: cookieStr})
    });
    return await r.json();
}

async function apiCheckLogin() {
    const r = await fetch('/api/cookies/check');
    return await r.json();
}

async function apiSessionStatus() {
    const r = await fetch('/api/session/status');
    return await r.json();
}

async function apiRenewSession() {
    const r = await fetch('/api/session/renew', {method: 'POST'});
    return await r.json();
}

// ---------- 内置浏览器 ----------
async function apiBrowserStatus() {
    const r = await fetch('/api/browser/status');
    return await r.json();
}

async function apiBrowserOpen() {
    const r = await fetch('/api/browser/open', {method: 'POST'});
    return await r.json();
}

async function apiBrowserClose() {
    const r = await fetch('/api/browser/close', {method: 'POST'});
    return await r.json();
}

async function apiBrowserRefresh() {
    const r = await fetch('/api/browser/refresh', {method: 'POST'});
    return await r.json();
}

async function apiBrowserSettings(autoClose) {
    const r = await fetch('/api/browser/settings', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({auto_close_browser: autoClose})
    });
    return await r.json();
}

// ---------- Config & Combo ----------
async function apiGetCombo(guid) {
    const r = await fetch('/api/combo/' + guid);
    return await r.json();
}

async function apiGetWallet() {
    const r = await fetch('/api/wallet');
    return await r.json();
}

// ---------- Course Query ----------
async function apiQueryCourses(pools, params) {
    const r = await fetch('/api/courses/query', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pools, ...params})
    });
    return await r.json();
}

async function apiQueryDetail(kcptdm, xklxdm, signal) {
    const r = await fetch('/api/courses/query_detail', {signal,
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({kcptdm, xklxdm})
    });
    return await r.json();
}

async function apiQuerySelected(signal) {
    const r = await fetch('/api/courses/selected', {signal});
    return await r.json();
}

// ---------- Course Actions ----------
async function apiCancelCourse(kcrwdm, kcmc, xklxdm, jxbdm, session_id) {
    const body = {kcrwdm, kcmc, jxbdm, session_id};
    if (xklxdm) body.xklxdm = xklxdm;
    const r = await fetch('/api/courses/cancel', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(body)
    });
    return await r.json();
}

// ---------- Grab List Persistence ----------
async function apiLoadGrabList() {
    const r = await fetch('/api/grab_list');
    return await r.json();
}

// 保留编辑顺序，防止慢请求覆盖最新列表。
let saveQueue = Promise.resolve();
function apiSaveGrabList(items) {
    const body = JSON.stringify({items});
    saveQueue = saveQueue.then(async () => {
        const r = await fetch('/api/grab_list', {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body
        });
        if (!r.ok || (await r.json()).code !== 0) throw new Error('保存失败');
        return true;
    }).catch(() => {
        showTmpMsg('列表未保存，请检查后台任务或刷新页面');
        return false;
    });
    return saveQueue;
}

async function taskRequest(path, body) {
    const r = await fetch('/api/task' + path, {
        cache: 'no-store',
        signal: AbortSignal.timeout(path === '/preview' ? 60000 : 6000),
        ...(body ? {method:'POST', headers:{'Content-Type':'application/json'},
                    body:JSON.stringify(body)} : {})
    });
    const data = await r.json();
    if (!r.ok || data.code !== 0) {
        const error = new Error(data.message || '无法获取后台状态');
        error.code = r.status === 429 ? -429 : data.code;
        throw error;
    }
    return data;
}
