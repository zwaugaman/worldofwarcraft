"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const CaptureControls = require("../static/capture-controls.js");
const deferred = () => { let resolve, reject; const promise = new Promise((a,b) => { resolve=a; reject=b; }); return { promise,resolve,reject }; };
const state = (revision=0, on=false, session="viewer-a") => ({ enabled:true,busy:false,revision,session,auto:{enabled:on,interval:30,settings:{width:1600,height:900}} });

test("Stop aborts a manual request and ignores its late result", async () => {
  const pending=deferred(); let signal;
  const controls=new CaptureControls((path,options) => { if(path==="/api/captures/stop")return Promise.resolve(state(1)); signal=options.signal; return pending.promise; });
  controls.receive(state());
  const capture=controls.capture({width:1600,height:900});
  await controls.stop();
  assert.equal(signal.aborted,true); assert.equal(controls.capturing,false); assert.equal(controls.state.auto.enabled,false);
  pending.resolve({name:"late-fixture-result"});
  assert.equal(await capture,null); assert.equal(controls.error,""); assert.match(controls.message,/stopped/);
});

test("Stop discards pending and queued automatic enables", async () => {
  const pending=deferred(); let posted;
  const controls=new CaptureControls((path,options) => { if(path==="/api/captures/stop")return Promise.resolve(state(2)); posted=JSON.parse(options.body); return pending.promise; });
  controls.receive(state());
  const first=controls.configure({enabled:true,settings:{width:1280}});
  const queued=controls.configure({enabled:true,settings:{width:2560}});
  await controls.stop(); pending.resolve(state(1,true));
  assert.equal(await first,null); assert.equal(await queued,null);
  assert.equal(posted.revision,0); assert.equal(posted.session,"viewer-a"); assert.equal(controls.state.auto.enabled,false);
});

test("Settings updates serialize and retain only the latest queued edit", async () => {
  const first=deferred(), last=deferred(), requests=[];
  const controls=new CaptureControls((path,options) => { requests.push(JSON.parse(options.body)); return requests.length===1?first.promise:last.promise; });
  controls.receive(state());
  const a=controls.configure({enabled:true,settings:{width:1280}});
  const b=controls.configure({enabled:true,settings:{width:1920}});
  const c=controls.configure({enabled:true,settings:{width:2560}});
  assert.equal(requests.length,1); assert.equal(await b,null);
  first.resolve(state(1,true)); await a;
  assert.equal(requests.length,2); assert.equal(requests[1].revision,1); assert.equal(requests[1].settings.width,2560);
  last.resolve(state(2,true)); await c;
  assert.equal(controls.configuring,false); assert.equal(controls.state.revision,2);
});

test("A settings conflict adopts Stop and never retries an enable", async () => {
  let writes=0;
  const controls=new CaptureControls((path) => {
    if(path==="/api/captures")return Promise.resolve(state(4));
    writes++; return Promise.reject(Object.assign(new Error("settings changed elsewhere"),{status:409}));
  });
  controls.receive(state(3,true));
  await controls.configure({enabled:true,settings:{width:2560}});
  assert.equal(writes,1); assert.equal(controls.state.auto.enabled,false); assert.match(controls.error,/changed elsewhere/);
});

test("Old status replies and retired viewer sessions cannot overwrite current state", () => {
  const controls=new CaptureControls(() => {});
  controls.receive(state(4));
  assert.equal(controls.receive(state(3,true)),false); assert.equal(controls.state.auto.enabled,false);
  assert.equal(controls.receive(state(0,false,"viewer-b")),true);
  assert.equal(controls.receive(state(9,true,"viewer-a")),false); assert.equal(controls.state.session,"viewer-b");
});

test("Capture errors survive polling until a new user action", async () => {
  const controls=new CaptureControls(() => Promise.reject(new Error("fixture disk unavailable")));
  controls.receive(state());
  await controls.capture({width:1600});
  controls.receive(state()); assert.match(controls.error,/disk unavailable/);
  controls.feedback(); assert.equal(controls.error,"");
});

test("Completed cancellation clears the stopping message and ignores stale progress", async () => {
  const controls=new CaptureControls(() => Promise.resolve({...state(1),version:2,busy:true,active:{stage:"stopping"}}));
  controls.receive({...state(),version:1,busy:true});
  await controls.stop(); assert.equal(controls.waitingToStop,true);
  controls.receive({...state(1),version:3});
  assert.equal(controls.waitingToStop,false); assert.match(controls.message,/Captures stopped/);
  assert.equal(controls.receive({...state(1),version:2,busy:true}),false); assert.equal(controls.state.busy,false);
});
