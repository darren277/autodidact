// Only explicit, standalone [Video: title](URL) paragraphs become players.
function lessonVideoSource(value) {
    let url;
    try { url = new URL(value); } catch { return null; }
    if (url.protocol !== 'https:' || url.username || url.password) return null;
    const host = url.host.replace(/^www\./, '');
    const path = url.pathname;
    let id;
    if (host === 'youtu.be') {
        id = path.slice(1);
    } else if (['youtube.com', 'm.youtube.com', 'youtube-nocookie.com'].includes(host)) {
        id = path === '/watch' ? url.searchParams.get('v') :
            path.match(/^\/(?:embed|shorts|live)\/([^/]+)\/?$/)?.[1];
    } else if (host === 'vimeo.com' || host === 'player.vimeo.com') {
        id = path.match(/^\/(?:video\/)?(\d+)\/?$/)?.[1];
        return id ? {src: 'https://player.vimeo.com/video/' + id} : null;
    } else if (/\.(mp4|webm)$/i.test(path)) {
        return {src: url.href, native: true};
    }
    if (!id || !/^[\w-]{11}$/.test(id)) return null;
    const time = url.searchParams.get('t') || url.searchParams.get('start') || '';
    const start = time.match(/^(\d+)s?$/)?.[1];
    return {src: 'https://www.youtube-nocookie.com/embed/' + id + (start ? '?start=' + start : '')};
}

function embedLessonVideos(root) {
    for (const link of root.querySelectorAll('p > a:only-child[href]')) {
        const paragraph = link.parentElement;
        const label = link.textContent.trim();
        if (paragraph.textContent.trim() !== label || !/^video:\s*\S/i.test(label)) continue;
        const source = lessonVideoSource(link.getAttribute('href'));
        if (!source) continue;
        const player = document.createElement(source.native ? 'video' : 'iframe');
        player.title = label.slice(6).trim();
        player.style.cssText = 'display:block;width:100%;aspect-ratio:16/9;border:0;margin-bottom:.5rem';
        if (source.native) {
            player.controls = true;
            player.playsInline = true;
            player.preload = 'none';
        } else {
            player.loading = 'lazy';
            player.allowFullscreen = true;
            player.referrerPolicy = 'strict-origin-when-cross-origin';
        }
        const timed = typeof attachVideoNotes === 'function';
        const url = new URL(source.src);
        if (timed && url.hostname === 'www.youtube-nocookie.com' && !source.native) {
            url.searchParams.set('enablejsapi', '1');
            url.searchParams.set('origin', location.origin);
        }
        player.src = url.href;
        paragraph.prepend(player);
        if (timed) attachVideoNotes(player, source, paragraph);
    }
}
