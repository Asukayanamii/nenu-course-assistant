const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const src = ['state', 'api', 'grab-core', 'ui'].map(name =>
    fs.readFileSync(__dirname + '/../app/static/' + name + '.js', 'utf8')).join('\n');

function runtime() {
    const logs = [], writes = [], controller = new AbortController();
    const original = {kcmc:'原课', kcrwdm:'old', jxbdm:'class', _xklxdm:'02', session_id:'s'};
    const target = {kcmc:'目标', kcrwdm:'new', xklxdm:'08', kcptdm:'p'};
    const ctx = vm.createContext({
        document:{addEventListener(){}}, console, AbortController, setTimeout, clearTimeout,
        original, target, logs, writes, controller, localStorage:{setItem(){}}
    });
    vm.runInContext(src + `
        addLog = (type,msg) => logs.push(msg);
        setLoginStatus = controls = () => {};
        readDelay = () => 0;
        waitOrStop = async () => {};
        skipConflicts = false;
        authorized.set('new', original);
        let queries = 0;
        apiQuerySelected = async () => ({code:0, session_id:'s', rows:queries++ ? [] : [original]});
        apiQueryDetail = async () => ({code:0, rows:[{...target, jxbrs:1, pkrs:2}]});
        apiCancelCourse = async (id, name, pool, cls) => { writes.push('cancel:'+id+pool+cls); return {code:0}; };
        apiAddCourse = async (id,name,pool) => { writes.push(id+pool); return {code:id==='new' ? -1 : 0}; };
        run = () => attemptReplace(target, '与 您的《原课》上课时间有冲突', controller.signal);
    `, ctx);
    return {logs, writes, eval: code => vm.runInContext(code, ctx)};
}

test('改选明确失败后尝试补回原教学班一次', async () => {
    const t = runtime();
    assert.match(await t.eval('run()'), /已补回/);
    assert.deepEqual(t.writes, ['cancel:old02class','new08','old02']);
});
test('补选失败报告风险并停止', async () => {
    const t = runtime();
    assert.equal(await t.eval('apiAddCourse = async () => ({code:-1}); run()'), 'stop');
    assert.ok(t.logs.some(s => s.includes('补选失败')));
});
for (const [name, statement] of [
    ['同名不唯一', 'apiQuerySelected=async()=>({code:0,session_id:"s",rows:[original,original]})'],
    ['停止后不再退选', 'apiQueryDetail=async()=>{controller.abort();return {code:0,rows:[target]}}'],
    ['满额', 'apiQueryDetail=async()=>({code:0,rows:[{...target,jxbrs:2,pkrs:2}]})'],
    ['配对不符', 'original.kcmc="其他"'],
]) test(name, async () => {
    const t = runtime();
    await t.eval(statement+'; run()');
    assert.deepEqual(t.writes, []);
});
test('退课失败不继续', async () => {
    const t = runtime();
    await t.eval('apiCancelCourse=async()=>({code:-1}); run()');
    assert.deepEqual(t.writes, []);
});
test('退课后停止不发新请求', async () => {
    const t = runtime();
    await t.eval('apiCancelCourse=async()=>{controller.abort();return {code:0}}; run()');
    assert.deepEqual(t.writes, []);
});
for (const code of [-429,-503,-401,-502]) test('改选异常不盲目补选 '+code, async () => {
    const t = runtime();
    assert.equal(await t.eval('apiAddCourse=async id=>{writes.push(id);return {code:'+code+'}}; run()'), 'stop');
    assert.deepEqual(t.writes, ['cancel:old02class','new']);
});
test('核对时目标已选上，无需再补选', async () => {
    const t = runtime();
    assert.equal(await t.eval('apiQuerySelected=async()=>({code:0,session_id:"s",rows:[queries++?target:original]});run()'), 'success');
    assert.deepEqual(t.writes, ['cancel:old02class','new08']);
});
test('优先跳过冲突，无二次提交', async () => {
    const t = runtime();
    await t.eval('skipConflicts=true;apiAddCourse=async()=>{writes.push(1);return {code:-2}};attemptEnroll(target,controller.signal)');
    assert.deepEqual(t.writes, [1]);
});
test('恢复登录只处理未完成任务，保留本轮待重试项', async () => {
    const t = runtime();
    await t.eval(`
        grabQueue = ['a','b','c','d','e'].map(kcrwdm=>({kcrwdm}));
        grabAttempt = 1;
        apiRenewSession = async()=>({code:-1});
        let actions = ['success','已跳过','retry','auth','success','success','success'];
        attemptEnroll = async c=>{writes.push(c.kcrwdm);return actions.shift()};
        runGrabCycle()
    `);
    assert.equal(t.eval('grabPausedByAuth'), true);
    await t.eval('resumeGrabIfPaused()');
    assert.deepEqual(t.writes,['a','b','c','d','d','e','c']);
    assert.equal(t.eval('grabSucceeded.length'),4);
});
test('重试轮数受限', async () => {
    const t = runtime();
    await t.eval('grabQueue=[target];grabAttempt=1;attemptEnroll=async()=>{writes.push(1);return "retry"};runGrabCycle()');
    assert.equal(t.writes.length, 10);
});

test('同组成功移除本轮及下一轮候选，独立课程保留', async () => {
    const t = runtime();
    await t.eval(`
        grabCourses = ['a','b','c','d'].map(kcrwdm=>({kcrwdm, group:kcrwdm==='d'?'':'一组'}));
        grabQueue = [...grabCourses];
        grabAttempt = 1;
        attemptEnroll = async c=>{writes.push(c.kcrwdm);return c.kcrwdm==='a'?'retry':'success'};
        runGrabCycle()
    `);
    assert.deepEqual(t.writes, ['a','b','d']);
    assert.equal(t.eval('nextRound.length'), 0);
});
test('启动时已选候选组不重复提交', async () => {
    const t = runtime();
    await t.eval(`
        grabCourses = [original,target].map(c=>({...c,group:'选一'}));
        grabQueue = [...grabCourses];
        runGrabCycle()
    `);
    assert.deepEqual(t.writes, []);
    assert.equal(t.eval('grabSkipped.length'), 2);
});
test('候选组检查失败不提交', async () => {
    const t = runtime();
    await t.eval(`
        grabQueue=[{...target,group:'a'}];
        apiQuerySelected=async()=>({code:-429});
        runGrabCycle()
    `);
    assert.deepEqual(t.writes, []);
    assert.equal(t.eval('grabStop'), true);
});
test('错过计划时间不补发', async () => {
    const t = runtime();
    await t.eval('apiSessionStatus=async()=>({session_id:"s"});grabQueue=[target];runGrabCycle(Date.now()-61000)');
    assert.deepEqual(t.writes, []);
    assert.equal(t.eval('grabStop'), true);
});
test('计划时间到达后单次提交', async () => {
    const t = runtime();
    await t.eval(`
        Date.now=()=>100;
        apiSessionStatus=async()=>({session_id:'s'});
        waitOrStop=async ms=>{Date.now=()=>100+ms};
        grabQueue=[target];
        runGrabCycle(1000)
    `);
    assert.deepEqual(t.writes, ['new08']);
});
test('通知无权限或发送失败不影响任务', () => {
    const t = runtime();
    t.eval('notificationsEnabled=true;notifyTask("结束")');
    assert.match(t.logs[0], /发送失败/);
});
