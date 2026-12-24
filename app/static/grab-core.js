// ============================================================
// 抢课核心 — 列表管理、自动轮询、冲突替换
// ============================================================

// ---------- Grab List Management ----------

function addToGrab(kcrwdm, kcmc, jxbmc, teaxms, pkrs, jxbrs, xqjc, xklxdm, kcptdm) {
    if (grabRunning || grabPausedByAuth) return showTmpMsg('请先停止任务再修改列表');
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
    if (grabRunning || grabPausedByAuth || !grabCourses[index] || !grabCourses[dest]) return;
    [grabCourses[index], grabCourses[dest]] = [grabCourses[dest], grabCourses[index]];
    renderGrabList();
    return apiSaveGrabList(grabCourses);
}

function removeGrab(kcrwdm) {
    if (grabRunning || grabPausedByAuth) return showTmpMsg('请先停止任务再修改列表');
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
    if (grabRunning || grabPausedByAuth) return;
    const target = grabCourses[i];
    if (replacements.delete(target.kcrwdm)) return renderGrabList();
    button.disabled = true;
    try {
        const data = await apiQuerySelected();
        const options = checkedRows(data).filter(c => c.kcrwdm && c.kcrwdm !== target.kcrwdm);
        if (!button.isConnected || grabRunning || grabPausedByAuth) return;
        if (!options.length) return alert('没有可配对的已选课程');
        if (!data.session_id) return alert('未能核对会话，请刷新后重试');
        const select = document.createElement('select');
        select.style.maxWidth = '220px';
        select.add(new Option('请选择允许退选的原课', ''));
        options.forEach((c, index) => select.add(new Option(courseLabel(c), index)));
        select.onchange = () => {
            if (grabRunning || grabPausedByAuth || !select.value) return;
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
    if (addingBatch || grabRunning || grabPausedByAuth) return showTmpMsg('请等待当前任务结束');
    addingBatch = true;
    document.getElementById('btn-grab-start').disabled = true;
    try {
        await collectChecked();
    } finally {
        addingBatch = false;
        document.getElementById('btn-grab-start').disabled = false;
    }
}

async function collectChecked() {
    if (grabRunning || grabPausedByAuth) return showTmpMsg('请先停止任务再修改列表');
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
            if (grabRunning || grabPausedByAuth) break;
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



// ---------- 有界任务与停止 ----------
const MAX_ROUNDS = 10;
let skipConflicts = true;
let nextRound = [];
let authFailures = 0;
let progress = new Map();
let authorized = new Map();

function readDelay(id, saved) {
    const field = document.getElementById(id);
    const n = Number(saved ?? field.value);
    field.value = Math.max(Number(field.min), Math.min(Number(field.max), n || Number(field.defaultValue)));
    return Number(field.value);
}

function waitOrStop(ms, signal) {
    if (signal.aborted) return Promise.resolve();
    return new Promise(resolve => {
        const timer = setTimeout(done, ms);
        function done() {
            clearTimeout(timer);
            signal.removeEventListener('abort', done);
            resolve();
        }
        signal.addEventListener('abort', done, {once: true});
    });
}

function taskStatus(course, text, cls = 'text-muted') {
    const el = progress.get(course.kcrwdm);
    if (el) {
        el.textContent = text;
        el.className = cls;
    }
}

function initProgress() {
    const list = document.getElementById('progress-list');
    list.replaceChildren();
    progress.clear();
    for (const c of grabCourses) {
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
    const busy = grabRunning || grabPausedByAuth;
    document.getElementById('btn-grab-start').disabled = busy;
    document.getElementById('btn-grab-stop').disabled = !busy;
    document.getElementById('grab-state').textContent = message;
    document.querySelectorAll('#clear-start, #grab-tbody button, #grab-tbody select, #page-grab input')
        .forEach(el => el.disabled = busy || el.hasAttribute('data-edge'));
}

function startGrab() {
    if (grabRunning || grabPausedByAuth || addingBatch) return;
    if (!grabCourses.length) return alert('请先加入课程');
    const timeField = document.getElementById('start-at');
    const startAt = timeField.value ? new Date(timeField.value).getTime() : 0;
    if (!timeField.validity.valid || !Number.isFinite(startAt) ||
        (timeField.value && (startAt <= Date.now() || startAt - Date.now() > 86400000))) {
        return alert('请选择未来 24 小时内的本机时间，或清空时间立即执行');
    }
    skipConflicts = document.getElementById('f-skip-conflict').checked;
    authorized = skipConflicts ? new Map() : new Map(replacements);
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
    grabQueue = [...grabCourses];
    nextRound = [];
    grabSucceeded = [];
    grabSkipped = [];
    authFailures = 0;
    grabAttempt = 1;
    grabStop = false;
    document.getElementById('progress-card').style.display = 'block';
    document.getElementById('status-log').replaceChildren();
    initProgress();
    taskSession = null;
    addLog('info', '已创建任务，共 ' + grabQueue.length + ' 个教学班');
    return runGrabCycle(startAt);
}

function stopGrab() {
    grabStop = true;
    grabController?.abort();
    addLog('warn', '停止后不再提交新操作，已发出的请求请核对结果');
    if (!grabRunning) {
        grabPausedByAuth = false;
        finishGrab();
    } else controls('等待当前操作结束');
}

function resumeGrabIfPaused() {
    if (!grabPausedByAuth || grabRunning || grabStop) return;
    grabPausedByAuth = false;
    addLog('info', '登录已恢复，继续未完成任务');
    return runGrabCycle();
}

async function runGrabCycle(startAt = 0) {
    grabRunning = true;
    grabController = new AbortController();
    const signal = grabController.signal;
    controls('任务进行中');
    try {
        const req = readDelay('f-req-delay');
        const cycle = readDelay('f-cycle-delay');
        localStorage.setItem('grab_req_delay', req);
        localStorage.setItem('grab_cycle_delay', cycle);
        localStorage.setItem('grab_skip_conflict', skipConflicts ? '1' : '0');
        if (startAt) {
            const state = await apiSessionStatus();
            if (signal.aborted) return;
            if (!state.session_id) throw new Error('请先登录再设置定时任务');
            taskSession = state.session_id;
            const when = new Date(startAt).toLocaleString();
            controls('等待启动 · ' + when);
            addLog('info', '定时启动 · ' + when);
            await waitForStart(startAt, signal);
            if (signal.aborted) return;
            controls('任务进行中');
        }
        if (grabQueue.some(c => c.group) || nextRound.some(c => c.group)) {
            const data = await apiQuerySelected(signal);
            if (signal.aborted) return;
            const rows = checkedRows(data);
            if (!data.session_id || (taskSession && taskSession !== data.session_id)) {
                throw new Error('会话已改变，请重新确认任务');
            }
            taskSession = data.session_id;
            excludeSelectedGroups(rows);
        }
        if (startAt && Date.now() - startAt > 60000) throw new Error('错过启动时间，未提交');
        while (!grabStop && grabQueue.length) {
            const c = grabQueue[0];
            taskStatus(c, '第 ' + grabAttempt + ' 轮');
            const outcome = await attemptEnroll(c, signal);
            if (outcome === 'auth' && grabStop) break;
            if (outcome === 'auth') {
                if (++authFailures > 2) throw new Error('多次登录失败，已停止');
                const renewal = await apiRenewSession();
                if (grabStop) break;
                if (renewal.code === 0) {
                    await waitOrStop(req, signal);
                    continue;
                }
                grabPausedByAuth = true;
                setLoginStatus(false);
                break;
            }
            if (outcome === 'stop') {
                grabStop = true;
                break;
            }
            grabQueue.shift();
            if (outcome === 'success') {
                grabSucceeded.push(c);
                taskStatus(c, '已选上', 'text-green');
                addLog('ok', '选课成功 · ' + courseLabel(c));
                notifyTask('成功选入一门课程，请核对结果');
                if (c.group) dropAlternatives(new Set([c.group]));
            } else if (outcome === 'retry') {
                nextRound.push(c);
                taskStatus(c, '等待下一轮');
            } else {
                grabSkipped.push(c);
                taskStatus(c, outcome, 'text-orange');
                addLog('warn', courseLabel(c) + ' · ' + outcome);
            }
            if (grabStop) break;
            if (grabQueue.length) {
                await waitOrStop(req, signal);
            } else if (nextRound.length && grabAttempt < MAX_ROUNDS) {
                grabQueue = nextRound;
                nextRound = [];
                grabAttempt++;
                await waitOrStop(cycle, signal);
            }
        }
    } catch (error) {
        grabStop = true;
        if (error.name !== 'AbortError') addLog('fail', error.message + '，请核对官方系统');
    } finally {
        grabRunning = false;
        grabController = null;
        finishGrab();
    }
}

function finishGrab() {
    if (grabPausedByAuth) {
        controls('登录失效，已暂停');
        notifyTask('登录失效，任务已暂停');
        addLog('warn', '登录恢复后继续，可按停止取消');
        return;
    }
    const reason = grabStop ? '任务已停止' : nextRound.length ? '已到轮次上限' : '任务结束';
    for (const c of [...grabQueue, ...nextRound]) taskStatus(c, '未完成，请核对', 'text-orange');
    authorized.clear();
    controls(reason);
    notifyTask(reason + '，成功 ' + grabSucceeded.length + ' 门，请核对结果');
    addLog('info', reason + '，成功 ' + grabSucceeded.length + '，跳过 ' + grabSkipped.length);
}

function requireResult(data) {
    if (!Number.isInteger(data?.code) || [-429, -502, -503, -409].includes(data.code)) {
        throw new Error(data?.message || '返回结果不明');
    }
    return data;
}

async function attemptEnroll(c, signal) {
    if (signal.aborted) return 'stop';
    const pairSession = authorized.get(c.kcrwdm)?.session_id;
    if (pairSession && taskSession && pairSession !== taskSession) throw new Error('替换授权已失效');
    const d = requireResult(await apiAddCourse(c.kcrwdm, c.kcmc, c.xklxdm, false,
                                             pairSession || taskSession));
    if (d.code >= 0) return 'success';
    if (signal.aborted) return 'stop';
    if (d.code === -401) return 'auth';
    const message = d.message || '';
    if (d.code === -2 || message.includes('上课时间有冲突')) {
        if (skipConflicts) return '已跳过冲突';
        if (authorized.has(c.kcrwdm)) return attemptReplace(c, message, signal);
        return '需人工确认，已跳过';
    }
    addLog('info', courseLabel(c) + ' · ' + (message || '提交失败'));
    return /已满|满额|余量不足|无余量|名额不足|人数已达/.test(message) ? 'retry' : '未选入';
}

async function selectedFor(original, signal) {
    const d = await apiQuerySelected(signal);
    const rows = checkedRows(d);
    if (!original.session_id || d.session_id !== original.session_id) {
        throw new Error('登录会话变化，替换授权已失效');
    }
    return rows;
}

async function attemptReplace(c, message, signal) {
    const original = authorized.get(c.kcrwdm);
    const names = [...message.matchAll(/与\s*您的《([^》]+)》上课时间有冲突/g)];
    if (!original || names.length !== 1 || names[0][1] !== original.kcmc ||
        !original.kcrwdm || original.kcrwdm === c.kcrwdm || !c.kcptdm) return '冲突与授权不符';
    const selected = await selectedFor(original, signal);
    if (signal.aborted) return 'stop';
    if (selected.some(r => r.kcrwdm === c.kcrwdm)) return 'success';
    const matches = selected.filter(r => r.kcmc === original.kcmc);
    const current = matches[0];
    if (matches.length !== 1 || current.kcrwdm !== original.kcrwdm ||
        current._xklxdm !== original._xklxdm || current.jxbdm !== original.jxbdm) {
        return '原课不唯一或已变化';
    }
    const detail = await apiQueryDetail(c.kcptdm, c.xklxdm, signal);
    const targets = checkedRows(detail).filter(r => r.kcrwdm === c.kcrwdm);
    if (signal.aborted) return 'stop';
    if (targets.length !== 1 || targets[0].kcmc !== c.kcmc) return '目标教学班已变化';
    const {jxbrs, pkrs} = targets[0];
    if (!/^\d+$/.test(jxbrs) || !/^\d+$/.test(pkrs) || Number(jxbrs) >= Number(pkrs)) return 'retry';

    // 写请求一旦发出就等待结果。停止只中止读请求和后续步骤。
    const id = original.session_id;
    addLog('info', '尝试退选 ' + courseLabel(current));
    const cancel = requireResult(await apiCancelCourse(current.kcrwdm, current.kcmc,
                                                       current._xklxdm, current.jxbdm, id));
    if (cancel.code === -401) return 'auth';
    if (cancel.code < 0) return '退课失败，未改选 · ' + (cancel.message || cancel.code);
    addLog('warn', '已退选 ' + courseLabel(current));
    try {
        if (signal.aborted) return 'stop';
        addLog('info', '尝试改选 ' + courseLabel(c));
        const result = requireResult(await apiAddCourse(c.kcrwdm, c.kcmc, c.xklxdm, false, id));
        if (result.code >= 0) return 'success';
        if (result.code === -401) throw new Error('登录失效，请立即核对已选课程');
        if (signal.aborted) return 'stop';
        addLog('warn', '目标课未选入，正在核对已选课程并尝试补回原课');
        const rows = await selectedFor(original, signal);
        if (signal.aborted) return 'stop';
        if (rows.some(r => r.kcrwdm === c.kcrwdm)) return 'success';
        if (rows.some(r => r.kcrwdm === current.kcrwdm)) return '原课仍在';
        const restore = requireResult(await apiAddCourse(current.kcrwdm, current.kcmc,
                                                        current._xklxdm, false, id));
        if (restore.code >= 0) {
            addLog('ok', '已补回原教学班 ' + courseLabel(current));
            return '改选失败，已补回原课';
        }
        throw new Error('补选失败 · ' + (restore.message || '请检查原课名额'));
    } catch (error) {
        addLog('fail', '退课后未确认恢复 · ' + courseLabel(current) + ' · ' + error.message);
        return 'stop';
    } finally {
        if (signal.aborted) addLog('warn', '已发出退选请求，请立即核对原课和目标课');
    }
}

let notificationsEnabled = false;
let taskSession = null;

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

async function waitForStart(startAt, signal) {
    while (!signal.aborted && Date.now() < startAt) {
        await waitOrStop(Math.min(30000, startAt - Date.now()), signal);
    }
    if (!signal.aborted && Date.now() - startAt > 60000) throw new Error('错过启动时间，未提交');
}

function setGroup(index, field) {
    if (grabRunning || grabPausedByAuth) return;
    field.value = field.value.trim();
    grabCourses[index].group = field.value;
    return apiSaveGrabList(grabCourses);
}

// 本轮尚未处理的候选和已排入下一轮的候选都必须移除。
function dropAlternatives(groups) {
    function keep(c) {
        if (!c.group || !groups.has(c.group)) return true;
        taskStatus(c, '同组已选', 'text-orange');
        grabSkipped.push(c);
        addLog('info', '同组已有课程，跳过 ' + courseLabel(c));
        return false;
    }
    grabQueue = grabQueue.filter(keep);
    nextRound = nextRound.filter(keep);
}

function excludeSelectedGroups(rows) {
    const ids = new Set(rows.map(r => r.kcrwdm));
    const groups = new Set(grabCourses.filter(c => c.group && ids.has(c.kcrwdm)).map(c => c.group));
    if (groups.size) dropAlternatives(groups);
    if (!grabQueue.length && nextRound.length && grabAttempt < MAX_ROUNDS) {
        grabQueue = nextRound;
        nextRound = [];
        grabAttempt++;
    }
}
