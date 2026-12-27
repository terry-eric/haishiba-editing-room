"use strict";
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), vm = require("node:vm");
const app = fs.readFileSync(require("node:path").join(__dirname,"../frontend/app.js"),"utf8");
const start = app.indexOf("  function canSyncProject()");
const end = app.indexOf("  setInterval(syncActiveProject",start);
assert(start >= 0 && end > start);
const initial = {_project_id:"p1",_revision:3,_editor_instance:"instance",media:[{}]};
const marker = {_project_id:"p1",_revision:3,_editor_instance:"instance",_unchanged:true};
function harness(options={}) {
  const events=[], paths=[], state={project:initial,pendingActions:0,dragging:false,
    textGestures:{isDragging:()=>false},screenDirty:false,analysisUnsaved:false,nameDirty:false,
    textTrack:{hasDrafts:()=>false},document:{activeElement:null,querySelector:()=>null},
    URLSearchParams,playhead:2,
    api:async path=>{paths.push(path);return options.result?options.result(path,state):marker;},
    syncScreenFields:()=>events.push("fields"),render:()=>events.push("render"),
    adoptProject:fresh=>{state.project=fresh;events.push("adopt")},notify:()=>events.push("notify"),
    ...options.context};
  vm.createContext(state);vm.runInContext(app.slice(start,end),state);
  return {state,events,paths};
}
test("same version avoids render and leaves full snapshot",async()=>{
  const h=harness();await h.state.syncActiveProject();
  assert.equal(h.state.project,initial);assert.equal(h.state.playhead,2);
  assert.deepEqual(h.events,[]);assert.match(h.paths[0],/if_project=p1&if_revision=3&if_instance=instance/);
});
test("changed revision updates original page without moving playhead",async()=>{
  const fresh={...initial,_revision:4};const h=harness({result:()=>fresh});
  await h.state.syncActiveProject();assert.equal(h.state.project,fresh);
  assert.equal(h.state.playhead,2);assert.deepEqual(h.events,["fields","render","notify"]);
});
test("older server, missing instance uses full snapshot",async()=>{
  const old={...initial};delete old._editor_instance;
  const h=harness({context:{project:old},result:()=>old});await h.state.syncActiveProject();
  assert.deepEqual(h.paths,["/api/project"]);assert.deepEqual(h.events,[]);
});
test("wrong marker retries full snapshot",async()=>{
  const fresh={...initial,_revision:4};const h=harness({result:path=>path.includes("?")?{...marker,_revision:4}:fresh});
  await h.state.syncActiveProject();assert.equal(h.paths.length,2);assert.equal(h.state.project,fresh);
});
test("request cannot replace a newer local response",async()=>{
  const newer={...initial,_revision:5};const h=harness({result:(_,s)=>{s.project=newer;return {...initial,_revision:4};}});
  await h.state.syncActiveProject();assert.equal(h.state.project,newer);assert.deepEqual(h.events,[]);
});
test("draft blocks polling and completed request respects a draft created during it",async()=>{
  const h=harness({context:{nameDirty:true}});await h.state.syncActiveProject();assert.equal(h.paths.length,0);
  const i=harness({result:(_,s)=>{s.nameDirty=true;return {...initial,_revision:4};}});
  await i.state.syncActiveProject();assert.equal(i.state.project,initial);assert.deepEqual(i.events,[]);
});
test("overlapping requests are suppressed",async()=>{
  let release;const h=harness({result:()=>new Promise(resolve=>release=resolve)});
  const first=h.state.syncActiveProject();await h.state.syncActiveProject();
  assert.equal(h.paths.length,1);release(marker);await first;assert.equal(h.state.project,initial);
});
