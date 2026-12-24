// ===== Constants =====
const POOL_NAMES = {'02':'本部专业','06':'本部公共','07':'净月专业','08':'净月公共'};

// ===== Global State =====
let loginConfig = null;     // 最近一次选课配置（会话状态刷新时复用，避免展示被清空）
let loginState = false;     // 界面上的登录状态，用于与后台会话状态同步
let grabCourses = [];       // {kcrwdm,kcmc,jxbmc,teaxms,pkrs,jxbrs,xqjc,xklxdm,kcptdm}
let grabRunning = false;
// ===== Utilities =====
function esc(s) {
    if (!s) return '';
    return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function now() {
    const d = new Date();
    return String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0')+':'+String(d.getSeconds()).padStart(2,'0');
}

function addLog(type, msg, timestamp = now(), summary = null) {
    const el = document.getElementById('status-log');
    const cls = {ok:'ok',fail:'fail',info:'info',warn:'warn'};
    const row = document.createElement('div');
    const time = document.createElement('span');
    time.className = 't';
    time.textContent = '[' + timestamp + '] ';
    const message = document.createElement('span');
    message.className = cls[type] || 'info';
    message.textContent = summary || msg;
    if (summary && summary !== msg) {
        const details = document.createElement('details');
        const heading = document.createElement('summary');
        heading.append(time, message);
        const detail = document.createElement('div');
        detail.className = 'log-detail';
        detail.textContent = msg;
        details.append(heading, detail);
        row.append(details);
    } else {
        row.append(time, message);
    }
    const follow = el.scrollHeight - el.clientHeight - el.scrollTop < 24;
    el.append(row);
    document.getElementById('export-log').disabled = false;
    while (el.childElementCount > 500) el.firstElementChild.remove();
    if (follow && !el.querySelector('details[open]')) el.scrollTop = el.scrollHeight;
}

function showTmpMsg(msg) {
    const el = document.createElement('div');
    el.style.cssText = 'position:fixed;bottom:20px;right:20px;background:#16a34a;color:#fff;padding:12px 20px;border-radius:8px;font-size:13px;z-index:9999;box-shadow:0 2px 10px rgba(0,0,0,0.2)';
    el.textContent = msg;
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 2000);
}

function exportTaskLog() {
    const rows = document.querySelectorAll('#status-log > div');
    if (!rows.length) return;
    const text = Array.from(rows, row => {
        const detail = row.querySelector('.log-detail');
        return detail ? row.querySelector('.t').textContent + detail.textContent : row.textContent;
    }).join('\r\n');
    const url = URL.createObjectURL(new Blob(['\uFEFF', text], {type:'text/plain;charset=utf-8'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = '选课任务-' + new Date().toISOString().replace(/[:.]/g, '-') + '.txt';
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}
