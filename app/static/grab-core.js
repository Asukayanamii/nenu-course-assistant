// ============================================================
// 抢课核心 — 列表管理、自动轮询、冲突替换
// ============================================================

// ---------- Grab List Management ----------

function addToGrab(kcrwdm, kcmc, jxbmc, teaxms, pkrs, jxbrs, xqjc, xklxdm, kcptdm) {
    if (grabRunning || commandPending) return showTmpMsg('请先停止任务再修改列表');
    if (grabCourses.some(g => g.kcrwdm === kcrwdm)) return;
    grabCourses.push({
        kcrwdm, kcmc, jxbmc, teaxms,
        pkrs: parseInt(pkrs), jxbrs: parseInt(jxbrs),
        xqjc, xklxdm: xklxdm || '',
        kcptdm: kcptdm || ''
    });
    renderGrabList();
    apiSaveGrabList(grabCourses);
    showTmpMsg('已加入任务列表: ' + kcmc);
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
    grabCourses = grabCourses.filter(g => g.kcrwdm !== kcrwdm);
    renderGrabList();
    apiSaveGrabList(grabCourses);
}

// 配对只在当前页面有效，不从磁盘恢复退课授权。
const replacements = new Map();

function courseLabel(c) {
    return [c.kcmc, c.jxbmc, c.teaxms, c.kcrwdm].filter(Boolean).join(' · ');
}

async function chooseReplacement(i, button) {
    if (grabRunning || commandPending) return;
    const target = grabCourses[i];
    if (replacements.delete(target.kcrwdm)) return renderGrabList();
    button.disabled = true;
    try {
        const data = await apiQuerySelected();
        const options = checkedRows(data).filter(c => c.kcrwdm && c.kcrwdm !== target.kcrwdm);
        if (!button.isConnected || grabRunning || commandPending) return;
        if (!options.length) return alert('没有可配对的已选课程');
        if (!data.session_id) return alert('未能核对会话，请刷新后重试');
        const select = document.createElement('select');
        select.style.maxWidth = '220px';
        select.add(new Option('请选择允许退选的原课', ''));
        options.forEach((c, index) => select.add(new Option(courseLabel(c), index)));
        select.onchange = () => {
            if (grabRunning || commandPending || !select.value) return;
            replacements.set(target.kcrwdm, {...options[select.value], session_id: data.session_id});
            renderGrabList();
        };
        button.replaceWith(select);
    } catch (error) {
        alert(error.message);
    } finally {
        button.disabled = false;
    }
}

let addingBatch = false;

async function addCheckedToGrab() {
    if (addingBatch || grabRunning || commandPending) return showTmpMsg('请等待当前任务结束');
    addingBatch = true;
    document.getElementById('btn-grab-start').disabled = true;
    try {
        await collectChecked();
    } finally {
        addingBatch = false;
        document.getElementById('btn-grab-start').disabled = grabRunning;
    }
}

async function collectChecked() {
    if (grabRunning || commandPending) return showTmpMsg('请先停止任务再修改列表');
    const classCbs = document.querySelectorAll('.chk-class:checked');
    const courseCbs = document.querySelectorAll('.chk-course:checked');
    if (!classCbs.length && !courseCbs.length) {
        alert('请勾选要加入的课程（勾选课程行可加入该课所有课堂，勾选具体课堂可单独加入）');
        return;
    }
    let count = 0;

    // 1) 已勾选的单个课堂
    classCbs.forEach(cb => {
        const kcrwdm = cb.dataset.kcrwdm;
        if (!kcrwdm || grabCourses.some(g => g.kcrwdm === kcrwdm)) return;
        grabCourses.push({
            kcrwdm, kcptdm: cb.dataset.kcptdm || '',
            kcmc: cb.dataset.kcmc || '',
            jxbmc: cb.dataset.jxbmc || '',
            teaxms: cb.dataset.teaxms || '',
            pkrs: parseInt(cb.dataset.pkrs) || 0,
            jxbrs: parseInt(cb.dataset.jxbrs) || 0,
            xqjc: cb.dataset.xqjc || '',
            xklxdm: cb.dataset.xklxdm || '',
        });
        count++;
    });

    // 2) 已勾选的课程行 → 查全部分课堂后加入
    for (const cb of courseCbs) {
        const kcptdm = cb.dataset.kcptdm;
        const kcmc = cb.dataset.kcmc;
        const xklxdm = cb.dataset.xklxdm;
        if (!kcptdm) continue;
        try {
            const d = await apiQueryDetail(kcptdm, xklxdm);
            if (grabRunning || commandPending) break;
            checkedRows(d).forEach(row => {
                if (grabCourses.some(g => g.kcrwdm === row.kcrwdm)) return;
                grabCourses.push({
                    kcrwdm: row.kcrwdm,
                    kcmc: row.kcmc || kcmc || '',
                    jxbmc: row.jxbmc || '',
                    teaxms: row.teaxms || '',
                    pkrs: parseInt(row.pkrs) || 0,
                    jxbrs: parseInt(row.jxbrs) || 0,
                    xqjc: (row.xqjc || '').substring(0, 30),
                    xklxdm: row._xklxdm || xklxdm || '',
                    kcptdm: kcptdm || '',
                });
                count++;
            });
        } catch(e) {
            alert('查询中断：' + e.message);
            renderGrabList();
            if (count) apiSaveGrabList(grabCourses);
            return;
        }
    }

    if (count) {
        renderGrabList();
        apiSaveGrabList(grabCourses);
        showTmpMsg('已批量加入 ' + count + ' 个课堂');
    } else {
        alert('勾选的课堂已在任务列表中');
    }
}

function renderGrabList() {
    const tb = document.getElementById('grab-tbody');
    document.getElementById('grab-count').textContent = grabCourses.length + ' 门';
    if (!grabCourses.length) {
        tb.innerHTML = '<tr><td colspan="8" class="text-center text-muted">暂无课程</td></tr>';
        return;
    }
    let h = '';
    grabCourses.forEach((g, i) => {
        const original = replacements.get(g.kcrwdm);
        const hasSlot = parseInt(g.jxbrs) < parseInt(g.pkrs);
        const poolName = POOL_NAMES[g.xklxdm] || g.xklxdm || '';
        h += '<tr>'
            + '<td><strong>' + esc(g.kcmc) + '</strong></td>'
            + '<td>' + esc(g.jxbmc || '') + '</td>'
            + '<td>' + esc(g.teaxms || '') + '</td>'
            + '<td>' + (poolName ? '<span class="badge-status badge-info">' + esc(poolName) + '</span>' : '') + '</td>'
            + '<td>' + (g.pkrs || '?') + '/' + (g.jxbrs || '?') + ' '
            + (hasSlot ? '<span class="badge-status badge-success">有名额</span>' : '<span class="badge-status badge-danger">已满</span>') + '</td>'
            + '<td><input aria-label="候选组" maxlength="24" style="width:86px" placeholder="独立" value="'
            + esc(g.group) + '" onchange="setGroup(' + i + ', this)"></td>'
            + '<td><button class="btn btn-sm btn-outline" onclick="chooseReplacement(' + i + ', this)">'
            + (original ? '取消配对 · ' + esc(courseLabel(original)) : '指定原课') + '</button></td>'
            + '<td style="white-space:nowrap">'
            + '<button class="btn btn-sm btn-outline" aria-label="上移" onclick="moveGrab(' + i + ',-1)"'
            + (i === 0 ? ' disabled data-edge' : '') + '>↑</button> '
            + '<button class="btn btn-sm btn-outline" aria-label="下移" onclick="moveGrab(' + i + ',1)"'
            + (i === grabCourses.length - 1 ? ' disabled data-edge' : '') + '>↓</button> '
            + '<button class="btn btn-sm btn-danger" onclick="removeGrab(grabCourses[' + i + '].kcrwdm)">移除</button></td>'
            + '</tr>';
    });
    tb.innerHTML = h;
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
    document.querySelectorAll('#reset-delays, #clear-start, #grab-tbody button, #grab-tbody select, #page-grab input')
        .forEach(el => el.disabled = busy || el.hasAttribute('data-edge'));
}

async function startGrab() {
    if (grabRunning || commandPending || addingBatch) return;
    if (!grabCourses.length) return alert('请先加入课程');
    const timeField = document.getElementById('start-at');
    const startAt = timeField.value ? new Date(timeField.value).getTime() : 0;
    if (!timeField.validity.valid || !Number.isFinite(startAt) ||
        (timeField.value && (startAt <= Date.now() || startAt - Date.now() > 86400000))) {
        return alert('请选择未来 24 小时内的本机时间，或清空时间立即执行');
    }
    let delay, cycle;
    try {
        delay = readDelay('f-req-delay');
        cycle = readDelay('f-cycle-delay');
    } catch (error) {
        return alert(error.message);
    }
    const skipConflicts = document.getElementById('f-skip-conflict').checked;
    const authorized = skipConflicts ? new Map() : new Map(replacements);
    if (authorized.size) {
        const before = [...authorized.values()].map(o => o.kcrwdm);
        if (new Set(before).size !== before.length) {
            return alert('同一门原课只能授权给一个目标，以免反复退选');
        }
        const targets = new Set(grabCourses.map(c => c.kcrwdm));
        if ([...authorized.values()].some(old => targets.has(old.kcrwdm))) {
            return alert('原课同时在任务列表内，请先移除原课或取消配对');
        }
        const pairs = grabCourses.filter(c => authorized.has(c.kcrwdm))
            .map(c => '退选 ' + courseLabel(authorized.get(c.kcrwdm)) + '\n改选 ' + courseLabel(c));
        if (!confirm('仅授权本次任务以下配对。退课有丢失名额的风险，改选失败时将尝试补回原课，无法保证成功。\n\n' +
                     pairs.join('\n\n') + '\n\n确认启动？')) return;
    }
    localStorage.setItem('grab_req_delay', delay);
    localStorage.setItem('grab_cycle_delay', cycle);
    localStorage.setItem('grab_skip_conflict', skipConflicts ? '1' : '0');
    await sendCommand('/start', {previous:currentTask?.id, items:grabCourses, delay, cycle, startAt, skip:skipConflicts,
                                 pairs:Object.fromEntries(authorized)});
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
            renderGrabList();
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
            renderGrabList();
        }
        if (previous?.state !== 'idle' || document.getElementById('grab-state').textContent !== '就绪') {
            controls('就绪');
        }
        return;
    }
    if (task.id !== previous?.id) {
        lastLog = 0;
        document.getElementById('progress-card').style.display = 'block';
        document.getElementById('status-log').replaceChildren();
        initProgress(task.items);
        if (task.active) {
            replacements.clear();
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
