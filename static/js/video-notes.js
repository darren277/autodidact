// All note boundaries are integer milliseconds on the source video's timeline.
const videoSDKs = new Map();
function loadVideoSDK(url, youtube) {
    if (!videoSDKs.has(url)) videoSDKs.set(url, new Promise((resolve, reject) => {
        const script = document.createElement('script');
        script.src = url;
        script.onerror = reject;
        if (youtube) {
            const previous = window.onYouTubeIframeAPIReady;
            window.onYouTubeIframeAPIReady = () => { resolve(); previous?.(); };
        } else script.onload = resolve;
        document.head.append(script);
    }));
    return videoSDKs.get(url);
}

async function videoClock(player, source, update) {
    if (source.native) {
        const tick = () => update(player.currentTime);
        for (const event of ['loadedmetadata', 'timeupdate', 'seeked', 'pause', 'ended'])
            player.addEventListener(event, tick);
        return {read: () => player.currentTime, seek: seconds => { player.currentTime = seconds; }};
    }
    if (source.src.startsWith('https://player.vimeo.com/')) {
        if (!window.Vimeo?.Player) await loadVideoSDK('https://player.vimeo.com/api/player.js');
        const vimeo = new Vimeo.Player(player);
        await vimeo.ready();
        for (const event of ['timeupdate', 'seeked', 'pause', 'ended'])
            vimeo.on(event, e => update(e.seconds));
        return {read: () => vimeo.getCurrentTime(), seek: seconds => vimeo.setCurrentTime(seconds)};
    }
    if (!window.YT?.Player) await loadVideoSDK('https://www.youtube.com/iframe_api', true);
    return new Promise((resolve, reject) => {
        new YT.Player(player, {events: {
            onError: reject,
            onReady({target}) {
                const read = () => target.getCurrentTime();
                const timer = setInterval(() => {
                    if (!player.isConnected) clearInterval(timer);
                    else update(read());
                }, 150);
                resolve({read, seek: seconds => target.seekTo(seconds, true)});
            }
        }});
    });
}

function videoTime(ms) {
    const seconds = Math.floor(ms / 1000);
    return Math.floor(seconds / 60) + ':' + String(seconds % 60).padStart(2, '0') +
        (ms % 1000 ? '.' + String(ms % 1000).padStart(3, '0').replace(/0+$/, '') : '');
}

function activeVideoNotes(notes, ms) {
    return notes.filter(n => n.start <= ms && ms < n.end);
}

async function attachVideoNotes(player, source, paragraph) {
    const box = document.createElement('section');
    box.className = 'video-notes';
    box.setAttribute('aria-label', 'Timed notes for ' + player.title);
    box.innerHTML = `
        <header><strong>Timed notes</strong><time>0:00</time></header>
        <div class="vn-active" aria-live="polite"></div>
        <div class="vn-editor" hidden>
            <label>Note visibility
                <select><option value="mine">Only me</option></select>
            </label>
            <textarea rows="2" maxlength="10000" aria-label="Timed note in Markdown"
                placeholder="Start typing to mark the start time. Markdown supported."></textarea>
            <div class="vn-controls">
                <label>Start (s) <input type="number" min="0" step="0.001" placeholder="First input"></label>
                <label>End (s) <input type="number" min="0" step="0.001" placeholder="On save"></label>
                <button type="button" class="vn-save">Save note</button>
                <button type="button" class="vn-reset">Clear</button>
            </div>
            <small>Paused? Save adds 5 seconds by default. You can adjust both times.</small>
        </div>
        <div role="status">Connecting to video…</div>
        <details><summary></summary><div class="vn-list"></div></details>`;
    paragraph.after(box);
    const find = selector => box.querySelector(selector);
    const status = find('[role=status]');
    const editor = find('.vn-editor');
    const text = find('textarea');
    const track = find('select');
    const [start, end] = box.querySelectorAll('input');
    const live = find('.vn-active');
    const list = find('.vn-list');
    const url = new URL(lessonData.notesUrl, location.href);
    // Ignore YouTube start offsets when identifying the same video.
    const identity = source.native ? source.src.split('#')[0] : source.src.split('?')[0];
    if (!window.crypto?.subtle) {
        status.textContent = 'Timed notes require HTTPS or localhost.';
        return;
    }
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(identity));
    url.searchParams.set('video', Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join(''));
    let notes = [], current = 0, activeKey = '', editing = null, capture = null, clock;
    const label = n => n.shared ? 'Instructor' : 'Only me';

    function update(seconds) {
        if (!Number.isFinite(seconds)) return;
        current = Math.round(seconds * 1000);
        find('time').textContent = videoTime(Math.floor(seconds) * 1000);
        const active = activeVideoNotes(notes, current);
        const key = active.map(n => n.id).join(',');
        if (key === activeKey) return;
        activeKey = key;
        live.replaceChildren();
        for (const n of active) {
            const card = document.createElement('article');
            card.className = n.shared ? 'vn-shared' : 'vn-private';
            card.innerHTML = '<strong>' + label(n) + '</strong>' + n.html;
            live.append(card);
        }
    }

    function reset() {
        editing = capture = null;
        text.value = start.value = end.value = '';
        track.disabled = false;
        track.value = 'mine';
        find('.vn-save').textContent = 'Save note';
        status.textContent = '';
    }

    function render(data) {
        notes = data.notes;
        activeKey = null;
        update(current / 1000);
        list.replaceChildren();
        find('summary').textContent = 'All notes (' + notes.length + ')';
        for (const n of notes) {
            const row = document.createElement('div');
            function button(title, click) {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.textContent = title;
                btn.onclick = click;
                row.append(btn);
            }
            button(videoTime(n.start) + ' – ' + videoTime(n.end), async () => {
                try { await clock.seek(n.start / 1000); }
                catch { status.textContent = 'Could not seek to this note.'; }
            });
            row.append(' ' + label(n) + ' ');
            if (!lessonData.preview && (!n.shared || data.instructor)) {
                button('Edit', () => {
                    if (text.value && !confirm('Replace the current draft?')) return;
                    reset();
                    editing = n.id;
                    track.value = n.shared ? 'shared' : 'mine';
                    track.disabled = true;
                    start.value = n.start / 1000;
                    end.value = n.end / 1000;
                    text.value = n.body;
                    find('.vn-save').textContent = 'Update note';
                    text.focus();
                });
                button('Delete', () => {
                    if (confirm('Delete this ' + (n.shared ? 'instructor' : 'personal') + ' note?'))
                        write('DELETE', {id: n.id});
                });
            }
            const content = document.createElement('div');
            content.innerHTML = n.html;
            row.append(content);
            list.append(row);
        }
    }

    async function request(method = 'GET', data) {
        const response = await fetch(url, {
            method, cache: 'no-store', body: JSON.stringify(data),
            headers: {'Content-Type': 'application/json',
                'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content}
        });
        const result = await response.json().catch(() => null);
        if (!response.ok || !result?.notes) throw new Error(result?.error || 'Could not access notes. Reload and try again.');
        return result;
    }

    async function write(method, data) {
        box.inert = true;
        try {
            const result = await request(method, data);
            if (method === 'POST' || editing === data.id) reset();
            render(result);
            status.textContent = method === 'DELETE' ? 'Note deleted.' : 'Note saved.';
        } catch (error) {
            status.textContent = error.message;
        } finally { box.inert = false; }
    }

    try {
        const [timer, data] = await Promise.all([videoClock(player, source, update), request()]);
        clock = timer;
        update(await clock.read());
        if (data.instructor) track.add(new Option('Instructor · visible to everyone', 'shared'));
        render(data);
        status.textContent = '';
        if (lessonData.preview) return;
        editor.hidden = false;
    } catch {
        status.textContent = 'Timed notes unavailable. Check the player and reload.';
        return;
    }

    text.addEventListener('input', () => {
        if (editing !== null) return;
        if (!text.value) {
            capture = null;
            start.value = end.value = '';
        } else if (!start.value && !capture) {
            const pending = Promise.resolve(clock.read());
            capture = pending;
            pending.then(seconds => {
                if (capture === pending && !start.value) start.value = Math.round(seconds * 1000) / 1000;
            }).catch(() => { status.textContent = 'Enter the start time manually.'; });
        }
    });
    find('.vn-reset').onclick = reset;
    find('.vn-save').onclick = async () => {
        if (!text.value.trim()) {
            status.textContent = 'Write a note first.';
            return;
        }
        if (box.inert) return;
        box.inert = true;
        const now = Promise.resolve(clock.read()).catch(() => NaN);
        if (!start.value && capture) await capture.catch(() => {});
        const a = Math.round(start.valueAsNumber * 1000);
        let b = Math.round((end.value ? end.valueAsNumber : await now) * 1000);
        if (!end.value && b === a) b += 5000;
        if (!Number.isFinite(a) || !Number.isFinite(b) || a < 0 || b <= a) {
            box.inert = false;
            status.textContent = 'Enter a start time and a later end time.';
            return;
        }
        end.value = b / 1000;
        const note = {body: text.value, start: a, end: b, shared: track.value === 'shared'};
        if (editing !== null) note.id = editing;
        await write('POST', note);
    };
}
