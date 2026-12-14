// Run with node --test tests/lesson-video.test.cjs
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const context = {URL};
vm.runInNewContext(fs.readFileSync(require.resolve('../static/js/lesson-video.js'), 'utf8'), context);
const source = context.lessonVideoSource;

test('video links map to known players', () => {
    for (const url of ['https://youtu.be/abcdefghijk?t=42s', 'https://www.youtube.com/watch?v=abcdefghijk&start=42']) {
        assert.equal(source(url).src, 'https://www.youtube-nocookie.com/embed/abcdefghijk?start=42');
    }
    assert.equal(source('https://vimeo.com/123').src, 'https://player.vimeo.com/video/123');
    assert.ok(source('https://example.org/file.mp4?v=2').native);
    assert.ok(source('https://example.org/file.webm').native);
});

test('unsupported links stay links', () => {
    for (const url of ['https://youtube.com.example/watch?v=abcdefghijk', 'https://youtube.com/watch',
        'https://vimeo.com/abc', 'http://example.org/video.mp4', 'data:text/plain,test', '/test']) {
        assert.equal(source(url), null);
    }
});

test('only a standalone labelled link gets a player and the link remains', () => {
    const player = {style: {}};
    context.document = {createElement: tag => { assert.equal(tag, 'iframe'); return player; }};
    let count = 0;
    const p = {textContent: 'Video: Demo', prepend: el => { count++; assert.equal(el, player); }};
    const link = {parentElement: p, textContent: p.textContent, getAttribute: () => 'https://vimeo.com/123'};
    const root = {querySelectorAll: () => [link]};
    context.embedLessonVideos(root);
    assert.equal(player.title, 'Demo');
    p.textContent += ' extra';
    context.embedLessonVideos(root);
    p.textContent = link.textContent = 'Demo';
    context.embedLessonVideos(root);
    assert.equal(count, 1);
});
