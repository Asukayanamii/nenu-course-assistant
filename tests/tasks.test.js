// 任务行为测试在 test_tasks.py。这里仅验证网页同步、错误恢复和通知。
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = ['state','api','grab-list','grab-core','ui'].map(name =>
    fs.readFileSync(__dirname+'/../app/static/'+name+'.js','utf8')).join('\n');

function runtime() {
    const elements = {};
    const logs = [], messages = [], calls = [];
    const document = {
        getElementById(id) {
            return elements[id] ??= {style:{}, replaceChildren(){}};
        },
        addEventListener(){}, querySelectorAll:()=>[]
    };
    const ctx = vm.createContext({document, logs, messages, calls});
    vm.runInContext(source + `
        addLog=(level,text,time)=>logs.push([time,text]);
        showTmpMsg=text=>messages.push(text);
        const snapshot={id:'first',active:true,state:'running',version:'first:1',
            items:[],progress:{},round:2,success:0,logs:[{n:1,time:'12:01',text:'开始'}]};
    `, ctx);
    return {elements, logs, messages, calls, run: code=>vm.runInContext(code,ctx)};
}

test('刷新后锁定列表，增量状态不重复添加日志', async () => {
    const t = runtime();
    t.run('applyTask(snapshot);applyTask(snapshot)');
    assert.equal(t.elements['btn-grab-start'].disabled,true);
    assert.equal(t.elements['background-stop'].disabled,false);
    assert.deepEqual(t.logs.map(row=>Array.from(row)),[['12:01','开始']]);
    await t.run('taskRequest=async p=>{calls.push(p);return {unchanged:true}};refreshTask()');
    assert.deepEqual(t.calls,['?since=first%3A1']);
});

test('停止命令绑定任务编号，结束后允许下一次启动', async () => {
    const t = runtime();
    await t.run(`
        applyTask(snapshot);
        taskRequest=async(path,body)=>{
            calls.push(path,body.id);
            return {...snapshot,active:false,state:'stopped'};
        };
        stopGrab()
    `);
    assert.deepEqual(t.calls,['/stop','first']);
    assert.equal(t.elements['btn-grab-start'].disabled,false);
    assert.equal(t.elements['background-stop'].hidden,true);
});

test('失联期间禁止新启动，仍可停止；恢复后同步任务', async () => {
    const t = runtime();
    await t.run('applyTask(snapshot);taskRequest=async()=>{throw Error()};refreshTask()');
    assert.match(t.elements['grab-state'].textContent,/中断/);
    assert.equal(t.elements['btn-grab-start'].disabled,true);
    assert.equal(t.elements['btn-grab-stop'].disabled,false);
    await t.run('taskRequest=async()=>({unchanged:true});refreshTask()');
    assert.match(t.elements['background-state'].textContent,/第 2 轮/);
});

test('旧轮询响应不能让已停止的任务重新显示为运行中', async () => {
    const t = runtime();
    await t.run(`
        applyTask(snapshot);
        let resolve;
        taskRequest=()=>new Promise(done=>resolve=done);
        const pending=refreshTask();
        taskRequest=async()=>({...snapshot,active:false,state:'stopped'});
        stopGrab().then(()=>{resolve(snapshot);return pending})
    `);
    assert.equal(t.elements['grab-state'].textContent,'任务已停止');
});

test('通知不可用时保留任务状态', () => {
    const t = runtime();
    t.run('notificationsEnabled=true;applyTask(snapshot);applyTask({...snapshot,active:false,state:"done"})');
    assert.match(t.logs.at(-1)[1],/发送失败/);
    assert.equal(t.run('grabRunning'),false);
});

test('后台重启后清除旧任务视图，不提交旧计划', () => {
    const t = runtime();
    t.run('applyTask(snapshot);applyTask({state:"idle",active:false,id:null})');
    assert.equal(t.elements['background-task'].hidden,true);
    assert.equal(t.elements['progress-card'].style.display,'none');
    assert.equal(t.run('currentTask.id'),null);
});

test('后发的冲突预览优先，旧响应不覆盖原课编号', async () => {
    const t = runtime();
    await t.run(`
        grabCourses = [{kcrwdm:'target'}];
        let finish;
        taskRequest = () => new Promise(resolve => finish = resolve);
        const oldPreview = refreshPreviews();
        taskRequest = async () => ({previews:{target:{status:'matched', matches:[{kcrwdm:'new'}]}}});
        refreshPreviews().then(() => {
            finish({previews:{target:{status:'matched', matches:[{kcrwdm:'old'}]}}});
            return oldPreview;
        });
    `);
    assert.match(t.run("previewText(grabCourses[0])"), /new/);
});

test('其他页面启动任务时丢弃仍在等待的批量查询', async () => {
    const t = runtime();
    await t.run(`
        applyTask({id:null,active:false,state:'idle'});
        let resume;
        document.querySelectorAll = q => q === '.chk-course:checked' ? [{dataset:{kcptdm:'p'}}] : [];
        apiQueryDetail = () => new Promise(resolve => resume = resolve);
        apiSaveGrabList = () => calls.push('save');
        const batch = addCheckedToGrab();
        applyTask(snapshot);
        resume({code:0,rows:[{kcrwdm:'stale'}]});
        batch
    `);
    assert.deepEqual(t.calls, []);
    assert.equal(t.run('grabCourses.length'), 0);
    assert.equal(t.elements['btn-grab-start'].disabled, true);
});

test('手动退选携带已选课表对应的会话编号', async () => {
    const t = runtime();
    await t.run(`
        reviewAction = async () => true;
        reviewClass = () => null;
        apiCancelCourse = async (...args) => { calls.push(...args); return {code:-409}; };
        doCancel({kcrwdm:'old',kcmc:'体育',_xklxdm:'02',jxbdm:'class'},'original-session')
    `);
    assert.deepEqual(t.calls, ['old','体育','02','class','original-session']);
});

test('开关只绑定勾选时的教学班和会话，不能转移给后来匹配的原班', () => {
    const t = runtime();
    t.run(`
        grabCourses=[{kcrwdm:'new'}];
        const old={kcrwdm:'old',kcmc:'体育',_xklxdm:'02',jxbdm:'a'};
        const info={sessionId:'s',status:'matched',matches:[old]};
        previews.set('new',info);
        toggleReplacement(0,{checked:true});
    `);
    assert.equal(t.run("replacementPlan(false).pairs.get('new').kcrwdm"), 'old');
    assert.equal(t.run("replacementPlan(true).pairs.size"), 0);
    for (const change of ["{kcrwdm:'different'}", "{_xklxdm:'06'}", "{jxbdm:'b'}", "{kcmc:'其他'}"]) {
        assert.equal(t.run("info.matches=[{...old, ..."+change+"}];replacementPlan(false).pairs.size"), 0);
    }
    assert.equal(t.run("info.matches=[old];info.sessionId='new';replacementPlan(false).pairs.size"), 0);
});

test('重复原班仅影响对应目标，其他替换照常授权', () => {
    const t = runtime();
    t.run(`
        grabCourses=['a','b','c'].map(kcrwdm => ({kcrwdm}));
        grabCourses.forEach(({kcrwdm}, i) => {
            previews.set(kcrwdm,{status:'matched',sessionId:'s',matches:[{kcrwdm:i===2?'unique':'shared'}]});
            toggleReplacement(i,{checked:true});
        });
    `);
    assert.deepEqual(Array.from(t.run('[...replacementPlan(false).pairs.keys()]')), ['c']);
    assert.equal(t.run("grabCourses.push({kcrwdm:'unique'});replacementPlan(false).pairs.size"), 0);
});

test('已授权原班一致时直接启动，无需打开安排窗口', async () => {
    const t = runtime();
    await t.run(`
        applyTask({id:null,state:'idle',active:false});
        const localStorage = {setItem(){}};
        document.getElementById('start-at').validity = {valid:true};
        document.getElementById('btn-grab-start').focus = () => {};
        document.getElementById('f-skip-conflict').checked = false;
        readDelay = () => 300;
        grabCourses=[{kcrwdm:'target'}];
        const preview = {status:'matched',matches:[{kcrwdm:'old',kcmc:'体育',jxbdm:'01',_xklxdm:'02'}]};
        previews.set('target',{...preview,sessionId:'s'});
        toggleReplacement(0,{checked:true});
        taskRequest = async () => ({session_id:'s',previews:{target:preview}});
        sendCommand = async (path, body) => calls.push(path, body.pairs.target.kcrwdm);
        reviewAction = () => { throw Error('不应弹窗'); };
        startGrab()
    `);
    assert.deepEqual(t.calls, ['/start','old']);
});

test('临时错误退避后自动恢复，成功后不再重复查课表', async () => {
    const t = runtime();
    await t.run(`
        loginState=true;
        grabCourses=[{kcrwdm:'target'}];
        taskRequest=async () => {
            calls.push('preview');
            if (calls.length===1) throw Object.assign(Error(), {code:-503});
            return {session_id:'s',previews:{target:{status:'already',matches:[]}}};
        };
        syncPreviews('s')
    `);
    assert.equal(t.run('previews.get("target").status'),'retry');
    await t.run("syncPreviews('s')");
    assert.equal(t.calls.length,1);
    await t.run("retryAt=1; syncPreviews('s')");
    await t.run("syncPreviews('s')");
    assert.equal(t.calls.length,2);
    assert.equal(t.run('previewText(grabCourses[0])'),'已选此班，无需替换');
    assert.equal(t.run("previewOriginal('target')"),null);
});

test('限流不自动重试，切换会话清除旧授权', async () => {
    const t = runtime();
    await t.run(`
        loginState=true;
        grabCourses=[{kcrwdm:'target'}];
        previewSession='old';
        replacements.set('target',{session_id:'old'});
        taskRequest=async () => {calls.push('preview'); throw Object.assign(Error(),{code:-429});};
        syncPreviews('new')
    `);
    assert.equal(t.run('replacements.size'),0);
    assert.equal(t.run("previews.get('target').status"),'limited');
    await t.run("syncPreviews('new')");
    assert.equal(t.calls.length,1);
    assert.equal(t.run('retryAt'),0);
});

test('连续编辑按提交时的快照和上一笔返回的版本保存', async () => {
    const t = runtime();
    await t.run(`
        fetch = async (_, options) => {
            if (!options.body) return {ok:true,json:async()=>({code:0,revision:4,data:[]})};
            const {items,revision} = JSON.parse(options.body);
            calls.push(revision,items.length);
            return {ok:true,json:async()=>({code:0,revision:revision+1})};
        };
        apiLoadGrabList().then(() => {
            const items = [{kcrwdm:'a'}];
            apiSaveGrabList(items);
            items.push({kcrwdm:'b'});
            return apiSaveGrabList(items);
        })
    `);
    assert.deepEqual(t.calls,[4,1,5,2]);
    assert.equal(t.run('listRevision'),6);
});

test('旧页面冲突后保留旧版本，不能覆盖其他页面', async () => {
    const t = runtime();
    await t.run(`
        listRevision=2;
        fetch=async (_, options)=>{
            calls.push(JSON.parse(options.body).revision);
            return {ok:false,json:async()=>({code:-409,message:'列表版本已变化'})};
        };
        apiSaveGrabList([]);
        apiSaveGrabList([])
    `);
    assert.deepEqual(t.calls,[2,2]);
    assert.equal(await t.run('saveQueue'),false);
    assert.match(t.elements['list-warning'].textContent,/版本已变化/);
});

test('失效时独立登录与手动进入选课页使用各自的接口', async () => {
    const t = runtime();
    await t.run(`
        fetch = async (url, init) => {
            calls.push([url,init.method]);
            return {json:async()=>({code:0})};
        };
        apiBrowserOpen(true).then(()=>apiBrowserRefresh(true))
    `);
    assert.deepEqual(t.calls.map(row=>Array.from(row)),[
        ['/api/browser/open?fresh=1','POST'], ['/api/browser/refresh?course=1','POST']
    ]);
    t.run("renderBrowserStatus({browser:{available:true,running:true,message:'连接教务系统失败'}})");
    assert.match(t.elements['browser-box'].innerHTML,/连接教务系统失败/);
    assert.equal(t.elements['btn-browser-course'].disabled,false);
});
