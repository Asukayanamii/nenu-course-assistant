// 任务行为测试在 test_tasks.py。这里仅验证网页同步、错误恢复和通知。
const {test} = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const source = ['state','api','grab-core','ui'].map(name =>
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
