// ============================================================
// 抢课核心 — 列表管理、自动轮询、冲突替换
// ============================================================

// ---------- Grab List Management ----------

function addToGrab(kcrwdm, kcmc, jxbmc, teaxms, pkrs, jxbrs, xqjc, xklxdm, kcptdm) {
    if (addingBatch || grabRunning || commandPending) return showTmpMsg('请先停止任务再修改列表');
    if (grabCourses.some(g => g.kcrwdm === kcrwdm)) return;
    grabCourses.push({
        kcrwdm, kcmc, jxbmc, teaxms,
        pkrs: parseInt(pkrs), jxbrs: parseInt(jxbrs),
        xqjc, xklxdm: xklxdm || '',
        kcptdm: kcptdm || ''
    });
    renderGrabList();
    apiSaveGrabList(grabCourses);
    refreshPreviews([grabCourses.at(-1)]);
}

function moveGrab(index, offset) {
    const dest = index + offset;
    if (grabRunning || commandPending || !grabCourses[index] || !grabCourses[dest]) return;
    [grabCourses[index], grabCourses[dest]] = [grabCourses[dest], grabCourses[index]];
    renderGrabList();
    return apiSaveGrabList(grabCourses);
}

function removeGrab(kcrwdm) {
    if (grabRunning || commandPending) return showTmpMsg('请先停止任务再修改列表');
    replacements.delete(kcrwdm);
    previews.delete(kcrwdm);
    grabCourses = grabCourses.filter(g => g.kcrwdm !== kcrwdm);
    renderGrabList();
    apiSaveGrabList(grabCourses);
}

// 开关只在本页有效，启动时重新核对原课。
const replacements = new Map();
const previews = new Map();

function courseLabel(c) {
    return [c.kcmc, c.jxbmc, c.teaxms, c.kcrwdm].filter(Boolean).join(' · ');
}

function previewOriginal(key) {
    const info = previews.get(key);
    if (info?.status !== 'matched' || !info.sessionId || info.matches.length !== 1) return null;
    return {...info.matches[0], session_id:info.sessionId};
}

function sameOriginal(a, b) {
    return !!a && !!b && ['session_id', 'kcrwdm', 'kcmc', 'jxbdm', '_xklxdm']
        .every(k => a[k] === b[k]);
}

function previewText(course, plan) {
    const key = course.kcrwdm;
    const active = currentTask?.active && currentTask.replacements?.[key];
    if (active) return '已授权退选 ' + courseLabel(active);
    if (currentTask?.active && currentTask.excluded?.includes(key)) return '本次只选不退';
    const info = previews.get(key);
    if (!info) {
        if (previewPending) return '正在核对课表…';
        return loginState ? '待核对' : '等待登录，登录后自动核对';
    }
    const labels = info.matches.map(courseLabel).join('、');
    if (info.status === 'matched') {
        if (!replacements.has(key)) return '可能冲突 · ' + labels;
        const reason = (plan || currentPlan()).excluded.get(key);
        if (reason) return reason + '，不退课 · ' + labels;
        return '本次允许退选 · ' + labels;
    }
    const status = {already:'已选此班，无需替换', none:'未发现时间冲突', multiple:'多门冲突，不退课',
                    unknown:'信息不全，不退课', failed:'查询失败，请刷新预览',
                    retry:'查询暂时失败，将自动重试', limited:'请求受限，请稍后刷新预览'}[info.status];
    return [status, labels].filter(Boolean).join(' · ');
}

function currentPlan() {
    return replacementPlan(document.getElementById('f-skip-conflict').checked);
}

function updatePreviews() {
    const plan = currentPlan();
    document.querySelectorAll('#grab-tbody .conflict-preview').forEach((el, i) => {
        el.textContent = previewText(grabCourses[i], plan);
        const input = el.parentElement.querySelector('input');
        const unavailable = !input.checked && !previewOriginal(grabCourses[i].kcrwdm);
        input.toggleAttribute('data-unavailable', unavailable);
        input.disabled = unavailable || grabRunning || commandPending || addingBatch;
    });
}

let previewVersion = 0;
let previewPending = false;
let previewSession = null;
let retryAt = 0;
let retryCount = 0;

// 只在会话变化或查询失败时重查。复用本地状态同步，不定时轮询学校课表。
function syncPreviews(sessionId, force = false) {
    if (grabRunning) {
        previewSession = sessionId;
        return;
    }
    if ((commandPending || addingBatch) && loginState) return;
    const changed = sessionId !== previewSession;
    if (changed || !loginState) {
        previewSession = sessionId;
        previewVersion++;
        previewPending = false;
        retryAt = retryCount = 0;
        previews.clear();
        replacements.clear();
        renderGrabList();
    }
    if (!loginState || previewPending || !grabCourses.length) return;
    if (changed || force || (retryAt && Date.now() >= retryAt)) {
        return refreshPreviews([], !changed && !force);
    }
}

async function refreshPreviews(added = [], retry = false) {
    if (!grabCourses.length || grabRunning) return;
    const version = ++previewVersion;
    previewPending = true;
    retryAt = 0;
    if (!retry) retryCount = 0;
    if (!commandPending) {
        previews.clear();
        updatePreviews();
    }
    try {
        const data = await taskRequest('/preview', {items:grabCourses});
        if (version !== previewVersion || grabRunning) return;
        previewPending = false;
        retryCount = 0;
        previews.clear();
        for (const [id, info] of Object.entries(data.previews)) previews.set(id, {...info, sessionId:data.session_id});
        updatePreviews();
        if (added.length === 1) showTmpMsg('已加入 ' + added[0].kcmc + ' · ' + previewText(added[0]));
        if (added.length > 1) showTmpMsg('已加入 ' + added.length + ' 个教学班，请在任务列表查看冲突');
        return data;
    } catch (error) {
        if (version !== previewVersion || grabRunning) return;
        previewPending = false;
        if (error.code === -401) {
            setLoginStatus(false);
            return;
        }
        let status = error.code === -429 || error.code === 429 ? 'limited' : 'failed';
        if (status !== 'limited' && retryCount < 3 && loginState &&
                (error.code == null || error.code === -502 || error.code === -503 ||
                 error.name === 'TimeoutError')) {
            retryAt = Date.now() + [5000, 15000, 30000][retryCount++];
            status = 'retry';
        }
        for (const c of grabCourses) previews.set(c.kcrwdm, {status, matches:[]});
        updatePreviews();
        if (added.length) showTmpMsg('已加入，暂时无法核对冲突');
    } finally {
        if (version === previewVersion) previewPending = false;
    }
}

function toggleReplacement(index, input) {
    if (grabRunning || commandPending) return;
    const key = grabCourses[index].kcrwdm;
    if (input.checked) {
        const old = previewOriginal(key);
        if (!old) {
            input.checked = false;
            return updatePreviews();
        }
        replacements.set(key, old);
        if (document.getElementById('f-skip-conflict').checked) showTmpMsg('需关闭「跳过时间冲突」才能替换');
    } else replacements.delete(key);
    updatePreviews();
}

let addingBatch = false;

async function addCheckedToGrab() {
    if (!currentTask || addingBatch || grabRunning || commandPending) return showTmpMsg('请等待当前任务结束');
    addingBatch = true;
    controls('正在加入教学班…');
    try {
        await collectChecked();
    } finally {
        addingBatch = false;
        controls(taskTitle(currentTask));
    }
}

async function collectChecked() {
    if (grabRunning || commandPending) return showTmpMsg('请先停止任务再修改列表');
    const classCbs = document.querySelectorAll('.chk-class:checked');
    const courseCbs = document.querySelectorAll('.chk-course:checked');
    if (!classCbs.length && !courseCbs.length) {
        showTmpMsg('请勾选要加入的课程（勾选课程行可加入该课所有课堂，勾选具体课堂可单独加入）');
        return;
    }
    const batch = [];
    const taskId = currentTask.id;
    const seen = new Set(grabCourses.map(c => c.kcrwdm));

    // 1) 已勾选的单个课堂
    classCbs.forEach(cb => {
        const kcrwdm = cb.dataset.kcrwdm;
        if (!kcrwdm || seen.has(kcrwdm)) return;
        batch.push({
            kcrwdm, kcptdm: cb.dataset.kcptdm || '',
            kcmc: cb.dataset.kcmc || '',
            jxbmc: cb.dataset.jxbmc || '',
            teaxms: cb.dataset.teaxms || '',
            pkrs: parseInt(cb.dataset.pkrs) || 0,
            jxbrs: parseInt(cb.dataset.jxbrs) || 0,
            xqjc: cb.dataset.xqjc || '',
            xklxdm: cb.dataset.xklxdm || '',
        });
        seen.add(kcrwdm);
    });

    // 2) 已勾选的课程行 → 查全部分课堂后加入
    for (const cb of courseCbs) {
        const kcptdm = cb.dataset.kcptdm;
        const kcmc = cb.dataset.kcmc;
        const xklxdm = cb.dataset.xklxdm;
        if (!kcptdm) continue;
        try {
            const d = await apiQueryDetail(kcptdm, xklxdm);
            if (grabRunning || commandPending || currentTask.id !== taskId) return;
            checkedRows(d).forEach(row => {
                if (!row.kcrwdm || seen.has(row.kcrwdm)) return;
                batch.push({
                    kcrwdm: row.kcrwdm,
                    kcmc: row.kcmc || kcmc || '',
                    jxbmc: row.jxbmc || '',
                    teaxms: row.teaxms || '',
                    pkrs: parseInt(row.pkrs) || 0,
                    jxbrs: parseInt(row.jxbrs) || 0,
                    xqjc: row.xqjc || '',
                    xklxdm: row._xklxdm || xklxdm || '',
                    kcptdm: kcptdm || '',
                });
                seen.add(row.kcrwdm);
            });
        } catch(e) {
            showTmpMsg('查询中断：' + e.message);
            if (!batch.length) return;
            break;
        }
    }

    if (grabRunning || commandPending || currentTask.id !== taskId) return;
    if (batch.length) {
        grabCourses.push(...batch);
        renderGrabList();
        apiSaveGrabList(grabCourses);
        refreshPreviews(batch);
    } else {
        showTmpMsg('勾选的课堂已在任务列表中');
    }
}

function renderGrabList() {
    const tb = document.getElementById('grab-tbody');
    document.getElementById('grab-count').textContent = grabCourses.length + ' 门';
    if (!grabCourses.length) {
        tb.innerHTML = '<tr><td colspan="8" class="text-center text-muted">暂无课程</td></tr>';
        return;
    }
    const plan = currentPlan();
    let h = '';
    grabCourses.forEach((g, i) => {
        const enabled = grabRunning ? currentTask?.replacements?.[g.kcrwdm] : replacements.has(g.kcrwdm);
        const hasSlot = parseInt(g.jxbrs) < parseInt(g.pkrs);
        const poolName = POOL_NAMES[g.xklxdm] || g.xklxdm || '';
        h += '<tr>'
            + '<td><strong>' + esc(g.kcmc) + '</strong><br><small>' + esc(g.kcrwdm) + '</small></td>'
            + '<td>' + esc(g.jxbmc || '') + '</td>'
            + '<td>' + esc(g.teaxms || '') + '</td>'
            + '<td>' + (poolName ? '<span class="badge-status badge-info">' + esc(poolName) + '</span>' : '') + '</td>'
            + '<td>' + esc(String(g.pkrs ?? '?')) + '/' + esc(String(g.jxbrs ?? '?')) + ' '
            + (hasSlot ? '<span class="badge-status badge-success">有名额</span>' : '<span class="badge-status badge-danger">已满</span>') + '</td>'
            + '<td><input aria-label="候选组" maxlength="24" style="width:86px" placeholder="独立" value="'
            + esc(g.group) + '" onchange="setGroup(' + i + ', this)"></td>'
            + '<td><label class="toggle toggle-sm"><input aria-label="自动替换" type="checkbox"'
            + (enabled ? ' checked' : '') + ' onchange="toggleReplacement(' + i + ', this)">'
            + '<span class="slider"></span></label><div class="conflict-preview">'
            + esc(previewText(g, plan)) + '</div></td>'
            + '<td style="white-space:nowrap">'
            + '<button class="btn btn-sm btn-outline" aria-label="上移" onclick="moveGrab(' + i + ',-1)"'
            + (i === 0 ? ' disabled data-edge' : '') + '>↑</button> '
            + '<button class="btn btn-sm btn-outline" aria-label="下移" onclick="moveGrab(' + i + ',1)"'
            + (i === grabCourses.length - 1 ? ' disabled data-edge' : '') + '>↓</button> '
            + '<button class="btn btn-sm btn-danger" onclick="removeGrab(grabCourses[' + i + '].kcrwdm)">移除</button></td>'
            + '</tr>';
    });
    tb.innerHTML = h;
    updatePreviews();
}



// 执行状态以本机后台为准，页面只发送控制请求。
const progress = new Map();
let currentTask = null;
let pollPending = false;
let commandPending = false;
let requestGeneration = 0;
let lastLog = 0;

function resetDelays() {
    if (grabRunning || commandPending) return;
    for (const [id, key] of [['f-req-delay', 'grab_req_delay'], ['f-cycle-delay', 'grab_cycle_delay']]) {
        const field = document.getElementById(id);
        field.value = field.defaultValue;
        localStorage.removeItem(key);
    }
}

function readDelay(id, saved) {
    const field = document.getElementById(id);
    const raw = saved ?? field.value;
    const n = raw === '' ? Number(field.defaultValue) : Number(raw);
    if (!Number.isInteger(n) || n < 0 || n > Number(field.max)) {
        if (saved != null) return Number(field.defaultValue);
        throw new Error('间隔须为 0 至 ' + field.max + ' 之间的整数毫秒');
    }
    const value = id === 'f-cycle-delay' && n === 0 ? 300 : n;
    field.value = value;
    return value;
}

function taskStatus(course, text, cls = 'text-muted') {
    const el = progress.get(course.kcrwdm);
    if (el) {
        el.textContent = text;
        el.className = cls;
    }
}

function initProgress(items) {
    const list = document.getElementById('progress-list');
    list.replaceChildren();
    progress.clear();
    for (const c of items) {
        const row = document.createElement('div');
        row.className = 'progress-item';
        const name = document.createElement('span');
        name.className = 'name';
        name.textContent = courseLabel(c);
        const status = document.createElement('span');
        row.append(name, status);
        list.append(row);
        progress.set(c.kcrwdm, status);
        taskStatus(c, '待处理');
    }
}

function controls(message) {
    const busy = grabRunning || commandPending || addingBatch;
    document.getElementById('btn-grab-start').disabled = busy || !currentTask;
    document.getElementById('btn-grab-stop').disabled = commandPending || !grabRunning ||
        currentTask?.state === 'stopping';
    document.getElementById('grab-state').textContent = message;
    document.getElementById('background-task').hidden = !currentTask?.id && !commandPending;
    document.getElementById('background-state').textContent = message;
    const stop = document.getElementById('background-stop');
    stop.hidden = !grabRunning;
    stop.disabled = document.getElementById('btn-grab-stop').disabled;
    document.querySelectorAll('#review-plan, #refresh-previews, #reset-delays, #clear-start, #grab-tbody button, #grab-tbody select, #page-grab input')
        .forEach(el => el.disabled = busy || el.hasAttribute('data-edge') || el.hasAttribute('data-unavailable'));
}

function reviewClass(course, label, drop = false) {
    const el = document.createElement('div');
    el.className = 'review-class' + (drop ? ' drop' : '');
    const details = [course.jxbmc, course.teaxms].filter(Boolean).join(' · ');
    for (const [tag, text] of [['small', label], ['strong', course.kcmc],
                               ['code', course.kcrwdm], ['span', details]]) {
        if (!text) continue;
        const part = document.createElement(tag);
        part.textContent = text;
        el.append(part);
    }
    return el;
}

function reviewAction(title, note, rows, risk, action, danger = false) {
    const dialog = document.getElementById('review');
    if (dialog.open) return Promise.resolve(false);
    document.getElementById('review-title').textContent = title;
    document.getElementById('review-note').textContent = note;
    const warning = document.getElementById('review-risk');
    warning.hidden = !risk;
    warning.textContent = risk;
    const accept = document.getElementById('review-accept');
    accept.textContent = action;
    accept.className = 'btn ' + (danger ? 'btn-danger' : 'btn-primary');
    const list = document.getElementById('review-list');
    list.replaceChildren(...rows.map(parts => {
        const row = document.createElement('div');
        row.className = 'review-row';
        row.append(...parts);
        return row;
    }));
    dialog.returnValue = '';
    dialog.showModal();
    list.scrollTop = 0;
    return new Promise(resolve => {
        dialog.addEventListener('close', () => resolve(dialog.returnValue === 'accept'), {once:true});
    });
}

// 只使用打开开关时看到的原班。授权不随课表变化而转移。
function replacementPlan(skip) {
    const pairs = new Map();
    const excluded = new Map();
    const targets = new Set(grabCourses.map(c => c.kcrwdm));
    const counts = new Map();
    for (const [key, saved] of replacements) {
        const old = previewOriginal(key);
        if (skip) excluded.set(key, '已启用跳过冲突');
        else if (!old) excluded.set(key, '无法唯一匹配原班');
        else if (!sameOriginal(saved, old)) excluded.set(key, '请核对后重新打开开关');
        else if (targets.has(old.kcrwdm)) excluded.set(key, '原班也在任务列表中');
        else {
            pairs.set(key, old);
            counts.set(old.kcrwdm, (counts.get(old.kcrwdm) || 0) + 1);
        }
    }
    for (const [key, old] of pairs) {
        if (counts.get(old.kcrwdm) > 1) {
            pairs.delete(key);
            excluded.set(key, '多个目标指向同一原班');
        }
    }
    return {pairs, excluded};
}

function showReplacementPlan() {
    if (!replacements.size) return showTmpMsg('未开启自动替换，本次不会退课');
    const {pairs, excluded} = currentPlan();
    const rows = grabCourses.filter(c => replacements.has(c.kcrwdm)).map(c => {
        const old = pairs.get(c.kcrwdm);
        if (old) return [reviewClass(old, '拟退选', true), reviewClass(c, '改选目标')];
        return [reviewClass(c, '不退课 · ' + excluded.get(c.kcrwdm))];
    });
    return reviewAction('核对自动替换', '按当前预览，有 ' + pairs.size + ' 个目标班允许替换。查看安排不会启动任务。',
        rows, pairs.size ? '先退原班再改选，原名额可能丢失。启动时会重新核对原班。' : '', '关闭');
}

async function startGrab() {
    if (!currentTask || grabRunning || commandPending || addingBatch) return;
    if (!grabCourses.length) return showTmpMsg('请先加入课程');
    const timeField = document.getElementById('start-at');
    const startAt = timeField.value ? new Date(timeField.value).getTime() : 0;
    if (!timeField.validity.valid || !Number.isFinite(startAt) ||
        (timeField.value && (startAt <= Date.now() || startAt - Date.now() > 86400000))) {
        return showTmpMsg('请选择未来 24 小时内的本机时间，或清空时间立即执行');
    }
    let delay, cycle;
    try {
        delay = readDelay('f-req-delay');
        cycle = readDelay('f-cycle-delay');
    } catch (error) {
        return showTmpMsg(error.message);
    }
    const skipConflicts = document.getElementById('f-skip-conflict').checked;
    if (!skipConflicts && replacements.size) {
        commandPending = true;
        requestGeneration++;
        controls('正在核对任务…');
        try {
            const data = await refreshPreviews();
            if (!data?.session_id) return showTmpMsg('未能核对课表，请检查登录状态或关闭自动替换后重试');
            if ([...replacements.values()].some(old => old.session_id !== data.session_id)) {
                return showTmpMsg('登录会话已变化，请核对账号并重新开启替换');
            }
        } finally {
            commandPending = false;
            controls(taskTitle(currentTask));
            document.getElementById('btn-grab-start').focus();
        }
    }
    const {pairs, excluded} = replacementPlan(skipConflicts);
    if (excluded.size) showTmpMsg(excluded.size + ' 个教学班只选不退，详见任务日志');
    localStorage.setItem('grab_req_delay', delay);
    localStorage.setItem('grab_cycle_delay', cycle);
    localStorage.setItem('grab_skip_conflict', skipConflicts ? '1' : '0');
    await sendCommand('/start', {previous:currentTask?.id, items:grabCourses, delay, cycle, startAt, skip:skipConflicts,
                                 pairs:Object.fromEntries(pairs), requested:[...replacements.keys()]});
}

function stopGrab() {
    if (currentTask?.active) return sendCommand('/stop', {id:currentTask.id});
}

async function sendCommand(path, payload) {
    if (commandPending) return;
    commandPending = true;
    requestGeneration++;
    controls('正在联系后台…');
    try {
        if (path === '/start' && await saveQueue === false) throw new Error('列表未保存，请刷新后核对');
        const task = await taskRequest(path, payload);
        commandPending = false;
        applyTask(task);
        if (path === '/start' && !task.active) {
            replacements.clear();
            previews.clear();
            renderGrabList();
            if (task.state !== 'failed') refreshPreviews();
            notifyTask(taskTitle(task) + '，请核对结果');
        }
    } catch (error) {
        commandPending = false;
        showTmpMsg(error.message + '，请核对后台状态');
        controls('重新核对后台状态…');
        await refreshTask(true);
    }
}

async function refreshTask(force = false) {
    if (commandPending || (pollPending && !force)) return;
    const generation = requestGeneration;
    pollPending = true;
    try {
        const version = !force && currentTask?.version;
        const data = await taskRequest(version ? '?since=' + encodeURIComponent(version) : '');
        if (generation !== requestGeneration) return;
        if (!data.unchanged) applyTask(data);
        else if (document.getElementById('grab-state').textContent !== taskTitle(currentTask)) {
            controls(taskTitle(currentTask));
        }
    } catch {
        if (generation !== requestGeneration) return;
        controls('后台连接中断，正在重连，请勿重复启动');
        document.getElementById('btn-grab-start').disabled = true;
    } finally {
        pollPending = false;
    }
}

function taskTitle(task) {
    if (task.state === 'waiting') return '等待启动 · ' + new Date(task.startAt).toLocaleString();
    if (task.state === 'running') return '后台执行中 · 第 ' + Math.max(1,task.round) + ' 轮';
    if (task.state === 'done') return '任务结束 · 成功 ' + task.success + ' 门';
    return ({idle:'就绪', paused:'认证未通过，等待原会话恢复', stopping:'正在停止',
             stopped:'任务已停止', failed:'任务中断，请核对日志'})[task.state];
}

function applyTask(task) {
    const previous = currentTask;
    currentTask = task;
    grabRunning = task.active;
    if (!task.id) {
        if (previous?.id) {
            document.getElementById('progress-card').style.display = 'none';
            document.getElementById('status-log').replaceChildren();
            document.getElementById('export-log').disabled = true;
            replacements.clear();
            previewVersion++;
            previewPending = false;
            retryAt = 0;
            previews.clear();
            renderGrabList();
        }
        if (previous?.state !== 'idle' || document.getElementById('grab-state').textContent !== '就绪') {
            controls('就绪');
        }
        return;
    }
    if (task.id !== previous?.id) {
        if (task.active || previous?.id) {
            previewVersion++;
            previewPending = false;
            retryAt = 0;
            previews.clear();
            replacements.clear();
            if (!task.active) renderGrabList();
        }
        lastLog = 0;
        document.getElementById('progress-card').style.display = 'block';
        document.getElementById('status-log').replaceChildren();
        initProgress(task.items);
        if (task.active) {
            grabCourses = task.items;
            renderGrabList();
            document.getElementById('f-req-delay').value = task.delay;
            document.getElementById('f-cycle-delay').value = task.cycle;
            document.getElementById('f-skip-conflict').checked = task.skip;
        }
    }
    for (const c of task.items) {
        const text = task.progress[c.kcrwdm];
        taskStatus(c, text, text === '已选上' ? 'text-green' : task.active ? 'text-muted' : 'text-orange');
    }
    for (const log of task.logs) {
        if (log.n <= lastLog) continue;
        addLog(log.level, log.text, log.time, log.summary);
        lastLog = log.n;
    }
    controls(taskTitle(task));
    if (task.id === previous?.id && previous.active && !task.active) {
        previews.clear();
        renderGrabList();
        if (task.state !== 'failed') refreshPreviews();
        notifyTask(taskTitle(task) + '，请核对结果');
    } else if (task.id === previous?.id && task.success > previous.success) {
        notifyTask('成功选入课程，请核对结果');
    } else if (task.state === 'paused' && previous?.state !== 'paused') {
        notifyTask('认证未通过，任务已暂停');
    }
}

let notificationsEnabled = false;

async function toggleNotifications() {
    const button = document.getElementById('notify-toggle');
    try {
        if (!notificationsEnabled) {
            if (!('Notification' in window) || await Notification.requestPermission() !== 'granted') {
                return showTmpMsg('桌面通知不可用或未获许可，任务仍可正常运行');
            }
        }
        notificationsEnabled = !notificationsEnabled;
        button.setAttribute('aria-pressed', String(notificationsEnabled));
        button.textContent = notificationsEnabled ? '关闭桌面通知' : '开启桌面通知';
    } catch {
        showTmpMsg('无法申请通知权限，请检查浏览器设置');
    }
}

function notifyTask(body) {
    if (!notificationsEnabled) return;
    try {
        new Notification('NENU 选课辅助', {body, silent:true});
    } catch {
        addLog('warn', '桌面通知发送失败，请查看页面进度');
    }
}

function setGroup(index, field) {
    if (grabRunning || commandPending) return;
    field.value = field.value.trim();
    grabCourses[index].group = field.value;
    return apiSaveGrabList(grabCourses);
}
