(() => {
    const el = name => document.getElementById('tour-' + name);
    const dialog = el('dialog');
    if (!dialog) return;
    const config = JSON.parse(el('config').textContent);
    const launch = el('launch');
    const tools = el('tools');
    let steps, index;
    let saves = Promise.resolve();

    function label() {
        launch.textContent = config.status === 'new' ? 'Start tour' :
            config.status === 'paused' ? 'Resume tour' : 'Replay tour';
    }

    // Serialize rapid moves so an earlier checkpoint cannot overwrite Finish.
    function save(status, step) {
        config.status = status;
        config.step = step;
        label();
        tools.classList.remove('tour-invite');
        el('welcome').hidden = el('dismiss').hidden = true;
        saves = saves.then(async () => {
            const response = await fetch(dialog.dataset.url, {
                method: 'POST', keepalive: true,
                headers: {'Content-Type': 'application/json',
                    'X-CSRFToken': document.querySelector('meta[name="csrf-token"]').content},
                body: JSON.stringify({key: config.key, step, status})
            });
            if (!response.ok || (await response.json()).status !== status) throw new Error();
            el('status').textContent = '';
        }).catch(() => {
            el('status').textContent = 'Tour progress could not be saved. Check your connection and try again.';
        });
    }

    function place() {
        if (!dialog.open) return;
        const rect = steps[index].target.getBoundingClientRect();
        const px = n => Math.round(n) + 'px';
        Object.assign(el('highlight').style, {
            top: px(rect.top - 4), left: px(rect.left - 4),
            width: px(rect.width + 8), height: px(rect.height + 8)
        });
        const w = dialog.offsetWidth, h = dialog.offsetHeight;
        const clamp = (value, max) => Math.max(16, Math.min(value, max - 16));
        let x = rect.left + (rect.width - w) / 2;
        let y = rect.top + (rect.height - h) / 2;
        if (rect.right + w + 36 <= innerWidth) x = rect.right + 20;
        else if (rect.left >= w + 36) x = rect.left - w - 20;
        else y = innerHeight - rect.bottom > rect.top ? rect.bottom + 20 : rect.top - h - 20;
        dialog.style.left = px(clamp(x, innerWidth - w));
        dialog.style.top = px(clamp(y, innerHeight - h));
    }

    function show(i) {
        index = i;
        const step = steps[i];
        save('paused', step.id);
        el('count').textContent = 'Step ' + (i + 1) + ' of ' + steps.length;
        el('title').textContent = step.title;
        el('text').textContent = step.text;
        el('back').hidden = i === 0;
        el('next').textContent = i === steps.length - 1 ? 'Finish' : 'Next';
        if (!dialog.open) dialog.showModal();
        step.target.scrollIntoView({block: 'nearest', inline: 'nearest', behavior: 'instant'});
        place();
        el('title').focus({preventScroll: true});
    }

    function close(status) {
        if (status) save(status, steps[index].id);
        dialog.close();
        launch.focus();
    }

    launch.onclick = () => {
        steps = config.steps.map(step => ({
            ...step, target: [...document.querySelectorAll('[data-tour="' + step.id + '"]')]
                .find(node => node.getClientRects().length && getComputedStyle(node).visibility === 'visible')
        })).filter(step => step.target);
        if (!steps.length) {
            el('status').textContent = 'This tour is unavailable in the current layout.';
            return;
        }
        const start = config.status === 'paused' ? steps.findIndex(s => s.id === config.step) : 0;
        show(Math.max(0, start));
    };
    el('dismiss').onclick = () => {
        save('skipped', config.steps[0].id);
        launch.focus();
    };
    el('back').onclick = () => show(index - 1);
    el('next').onclick = () => index + 1 < steps.length ? show(index + 1) : close('completed');
    el('skip').onclick = () => close('skipped');
    el('pause').onclick = () => close();
    dialog.oncancel = event => {
        event.preventDefault();
        close();
    };
    dialog.onkeydown = event => {
        event.stopPropagation();
        if (event.key === 'ArrowLeft' && index > 0) show(index - 1);
        if (event.key === 'ArrowRight' && index + 1 < steps.length) show(index + 1);
    };
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    label();
    tools.hidden = false;
})();
