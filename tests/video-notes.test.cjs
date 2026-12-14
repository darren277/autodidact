const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const ctx = {};
vm.runInNewContext(fs.readFileSync(require.resolve('../static/js/video-notes.js'), 'utf8'), ctx);

test('adjacent ranges switch exactly at the boundary, including after seeking back', () => {
    const notes = [{id:1,start:0,end:100}, {id:2,start:100,end:200}, {id:3,start:50,end:150,shared:true}];
    const active = t => ctx.activeVideoNotes(notes,t).map(n => n.id);
    assert.deepEqual(active(100), [2,3]);
    assert.deepEqual(active(200), []);
    assert.deepEqual(active(99), [1,3]);
    assert.equal(ctx.videoTime(61250), '1:01.25');
});

test('native playback clock reads seconds and refreshes after seeking', async () => {
    const events = {};
    const player = {currentTime:2, addEventListener: (name,fn) => events[name] = fn};
    let time;
    const clock = await ctx.videoClock(player, {native:true}, t => time = t);
    assert.equal(clock.read(), 2);
    clock.seek(7.5);
    events.seeked();
    assert.equal(time, 7.5);
});
