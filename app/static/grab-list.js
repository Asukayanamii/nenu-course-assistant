// 每页独立维护版本。只在成功保存后推进，冲突时保留本页编辑供核对。
let listRevision = null;
let saveQueue = Promise.resolve();

function listWarning(message) {
    const warning = document.getElementById('list-warning');
    warning.textContent = message;
    warning.hidden = !message;
    if (message) showTmpMsg(message);
}

async function apiLoadGrabList() {
    const r = await fetch('/api/grab_list', {cache: 'no-store'});
    const data = await r.json();
    if (!r.ok || data.code !== 0 || !Array.isArray(data.data) || !Number.isSafeInteger(data.revision)) {
        throw new Error('列表加载失败');
    }
    listRevision = data.revision;
    return data;
}

function apiSaveGrabList(items) {
    // 立即复制内容，等上一笔保存完成后再读取版本。
    const snapshot = JSON.parse(JSON.stringify(items));
    saveQueue = saveQueue.then(async () => {
        if (listRevision === null) throw new Error();
        const r = await fetch('/api/grab_list', {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({items: snapshot, revision: listRevision})
        });
        const data = await r.json();
        if (!r.ok || data.code !== 0 || data.revision !== listRevision + 1) {
            throw new Error(data.message);
        }
        listRevision = data.revision;
        listWarning('');
        return true;
    }).catch(error => {
        listWarning('本页修改未保存。' + (error.message || '请核对列表并刷新页面'));
        return false;
    });
    return saveQueue;
}
