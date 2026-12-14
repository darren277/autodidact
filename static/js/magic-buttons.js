// All changes stay in the form until its normal submit action.
document.addEventListener('DOMContentLoaded', () => {
    const byId = id => document.getElementById(id);
    const form = byId('course-form');
    const dialog = byId('magic-dialog');
    if (!form || !dialog) return;

    const labels = new Map(Array.from(form.querySelectorAll('[data-draft]'),
        button => [button.dataset.draft, button.dataset.label]));
    const lists = {objectives: 'objective', requirements: 'prerequisite'};
    const options = byId('magic-options');
    const fields = byId('magic-fields');
    const review = byId('magic-review');
    const suggestions = byId('magic-suggestions');
    const message = byId('magic-message');
    const status = byId('magic-status');
    const generate = byId('magic-generate');
    const apply = byId('magic-apply');
    const back = byId('magic-back');
    const undo = byId('magic-undo');
    const guidance = byId('magic-instructions');
    let pending;
    let before;
    let lastChanges = [];

    function read(key) {
        if (!lists[key]) return form.elements.namedItem(key).value;
        return Array.from(form.querySelectorAll('[name="' + key + '[]"]'), input => input.value);
    }

    function write(key, value) {
        if (lists[key]) {
            const list = byId(lists[key] + 's-list');
            list.replaceChildren();
            for (const entry of value) {
                byId('add-' + lists[key]).click();
                list.lastElementChild.querySelector('input').value = entry;
            }
        } else {
            const input = form.elements.namedItem(key);
            input.value = value;
            input.dispatchEvent(new Event('input', {bubbles: true}));
        }
    }

    function snapshot() {
        const keys = ['title', 'code', 'term', 'subject_code', 'credits', ...labels.keys()];
        const values = Object.fromEntries(keys.map(key => [key, read(key)]));
        values.prerequisite_courses = Array.from(byId('prerequisite_courses').selectedOptions,
            option => option.textContent.trim());
        return values;
    }

    function filled(value) {
        return Array.isArray(value) ? value.some(item => item.trim()) : Boolean(value.trim());
    }

    function check(parent, key, text, checked) {
        const label = document.createElement('label');
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.value = key;
        box.checked = checked;
        label.append(box, text);
        parent.append(label);
        return box;
    }

    function showReview(enabled) {
        options.hidden = enabled;
        generate.hidden = enabled;
        review.hidden = back.hidden = apply.hidden = !enabled;
        byId('magic-title').textContent = enabled ? 'Review draft' : 'Draft course';
        message.textContent = '';
        dialog.scrollTop = 0;
        byId('magic-title').focus();
    }

    function openDraft(target) {
        if (!read('title').trim()) {
            status.textContent = 'Enter a course title first.';
            byId('title').focus();
            return;
        }
        fields.replaceChildren();
        for (const [key, label] of labels) {
            const exists = filled(read(key));
            const action = exists ? (lists[key] ? ' (add)' : ' (replace)') : '';
            check(fields, key, label + action, target ? target === key : !exists);
        }
        guidance.value = '';
        dialog.showModal();
        showReview(false);
    }

    byId('draft-course').addEventListener('click', () => openDraft());
    form.querySelectorAll('[data-draft]').forEach(button => {
        button.addEventListener('click', () => openDraft(button.dataset.draft));
    });
    byId('magic-close').addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => pending?.abort());
    back.addEventListener('click', () => showReview(false));

    function display(data, requested) {
        suggestions.replaceChildren();
        for (const key of requested) {
            const section = document.createElement('section');
            const value = data[key];
            const label = labels.get(key);
            if (lists[key]) {
                const heading = document.createElement('strong');
                heading.textContent = label + (value ? ' to add' : ' — no new items');
                section.append(heading);
                for (const entry of value || []) check(section, key, entry, true).draft = entry;
            } else {
                const replace = filled(before[key]);
                check(section, key, (replace ? 'Replace ' : 'Use ') + label, true).draft = String(value);
                if (replace) {
                    const details = document.createElement('details');
                    const summary = document.createElement('summary');
                    summary.textContent = 'Show current value';
                    const original = document.createElement('p');
                    original.textContent = before[key];
                    details.append(summary, original);
                    section.append(details);
                }
                const draft = document.createElement('p');
                draft.textContent = value;
                section.append(draft);
            }
            suggestions.append(section);
        }
        showReview(true);
    }

    generate.addEventListener('click', async () => {
        if (pending) return;
        const requested = Array.from(fields.querySelectorAll(':checked'), box => box.value);
        if (!requested.length) {
            message.textContent = 'Choose at least one field.';
            return;
        }
        before = snapshot();
        pending = new AbortController();
        generate.disabled = true;
        options.querySelectorAll('input, textarea').forEach(input => input.disabled = true);
        message.textContent = 'Drafting your course… Closing stops the preview. Charges may still apply.';
        try {
            const response = await fetch(dialog.dataset.url, {
                method: 'POST',
                headers: {'Content-Type': 'application/json', 'X-CSRFToken': form.elements.csrf_token.value},
                signal: pending.signal,
                body: JSON.stringify({
                    course_id: Number(form.elements.course_id?.value) || null,
                    fields: requested, values: before, instructions: guidance.value
                })
            });
            const data = await response.json();
            if (!dialog.open || pending.signal.aborted) return;
            if (!response.ok) {
                message.textContent = data.error || 'Unable to generate a draft.';
                return;
            }
            display(data.suggestions, requested);
        } catch (error) {
            if (error.name !== 'AbortError') message.textContent = 'Draft unavailable. Check your connection and sign-in, then try again.';
        } finally {
            pending = null;
            generate.disabled = false;
            options.querySelectorAll('input, textarea').forEach(input => input.disabled = false);
        }
    });

    function update(changes, reverse = false) {
        const applied = [];
        for (const change of changes) {
            const {key, original, draft} = change;
            if (JSON.stringify(read(key)) !== JSON.stringify(reverse ? draft : original)) continue;
            if (key === 'overview' && byId('markdown-preview').style.display === 'block') {
                byId('toggle-preview').click();
            }
            write(key, reverse ? original : draft);
            applied.push({...change, draft: read(key)});
        }
        const action = reverse ? 'Undid draft' : 'Applied draft';
        status.textContent = action + ' for ' + applied.length + ' of ' + changes.length +
            (changes.length === 1 ? ' field. ' : ' fields. ') +
            (applied.length < changes.length ? 'Newer edits were kept. ' : '') + 'Changes are unsaved.';
        return applied;
    }

    apply.addEventListener('click', () => {
        const selected = Array.from(suggestions.querySelectorAll(':checked'));
        if (!selected.length) {
            message.textContent = 'Select at least one suggestion or cancel.';
            return;
        }
        const changes = [];
        for (const key of labels.keys()) {
            const picked = selected.filter(box => box.value === key).map(box => box.draft);
            if (!picked.length) continue;
            const original = before[key];
            const draft = lists[key] ? [...original.filter(item => item.trim()), ...picked] : picked[0];
            changes.push({key, original, draft});
        }
        lastChanges = update(changes);
        undo.hidden = !lastChanges.length;
        dialog.close();
        if (!undo.hidden) undo.focus();
    });

    undo.addEventListener('click', () => {
        update(lastChanges, true);
        lastChanges = [];
        undo.hidden = true;
        byId('draft-course').focus();
    });
});
