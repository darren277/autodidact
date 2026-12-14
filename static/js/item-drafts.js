// One shared preview dialog for pages containing multiple independently saved forms.
(() => {
    const el = id => document.getElementById(id);
    const dialog = el('magic-dialog');
    if (!dialog) return;
    const objective = dialog.dataset.kind === 'objective';
    const labels = {statement: 'Statement', acceptance_criteria: 'Acceptance criteria',
        estimated_minutes: 'Minutes', question: 'Question', correct: 'Correct answers',
        choice_A: 'Option A', choice_B: 'Option B', choice_C: 'Option C', choice_D: 'Option D',
        explanation: 'Explanation'};
    const actions = {
        replace: 'Draft a new question, four options, answer key and explanation together. Saving a replacement with a new question preserves the old answers separately.',
        distractors: 'Replace only unchecked options. Mark the correct answers first. Check that the existing explanation still fits.',
        explanation: 'Explain the current question and marked answers. Check the reasoning before saving.'
    };
    const message = el('magic-message');
    const generate = el('magic-generate');
    const apply = el('magic-apply');
    const fields = el('magic-fields');
    const suggestions = el('magic-suggestions');
    const history = new WeakMap();
    let button, form, before, draft, pending;

    function read(form) {
        const data = new FormData(form);
        const keys = objective ? ['statement', 'acceptance_criteria', 'estimated_minutes', 'blooms_level']
            : ['question', 'choice_A', 'choice_B', 'choice_C', 'choice_D', 'explanation', 'objective_id', 'replace_card'];
        const values = Object.fromEntries(keys.map(key => [key, data.get(key) || '']));
        if (!objective) values.correct = data.getAll('correct');
        return values;
    }

    function write(form, values) {
        for (const [key, value] of Object.entries(values)) {
            if (key === 'correct') {
                for (const box of form.querySelectorAll('[name=correct]')) box.checked = value.includes(box.value);
            } else {
                form.elements.namedItem(key).value = value;
            }
        }
    }

    function choice(parent, key, checked) {
        const label = document.createElement('label');
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.value = key;
        box.checked = checked;
        label.append(box, labels[key]);
        parent.append(label);
    }

    function stage(review) {
        el('magic-options').hidden = generate.hidden = review;
        el('magic-review').hidden = el('magic-back').hidden = apply.hidden = !review;
        message.textContent = '';
        el('magic-title').textContent = review ? 'Review draft' : button.textContent.trim();
        dialog.scrollTop = 0;
        el('magic-title').focus();
    }

    document.querySelectorAll('.item-drafts [data-action]').forEach(trigger => {
        trigger.addEventListener('click', () => {
            button = trigger;
            form = trigger.form;
            before = read(form);
            if (objective && !before.blooms_level) {
                form.querySelector('.draft-status').textContent = "Choose a Bloom's level first.";
                form.elements.blooms_level.focus();
                return;
            }
            fields.replaceChildren();
            if (objective) {
                for (const key of ['statement', 'acceptance_criteria', 'estimated_minutes']) {
                    choice(fields, key, !before[key].trim());
                }
            } else {
                el('draft-description').textContent = actions[button.dataset.action];
            }
            el('magic-instructions').value = '';
            dialog.showModal();
            stage(false);
        });
    });

    el('magic-close').onclick = () => dialog.close();
    dialog.addEventListener('close', () => pending?.abort());
    el('magic-back').onclick = () => stage(false);

    generate.onclick = async () => {
        if (pending) return;
        const selected = Array.from(fields.querySelectorAll(':checked'), box => box.value);
        if (objective && !selected.length) {
            message.textContent = 'Choose at least one field.';
            return;
        }
        pending = new AbortController();
        generate.disabled = true;
        dialog.querySelectorAll('input, textarea').forEach(input => input.disabled = true);
        message.textContent = 'Drafting… Closing stops the preview. Charges may still apply.';
        try {
            const response = await fetch(button.dataset.url, {
                method: 'POST', signal: pending.signal,
                headers: {'Content-Type': 'application/json', 'X-CSRFToken': form.elements.csrf_token.value},
                body: JSON.stringify({
                    action: button.dataset.action, fields: selected, values: before,
                    objective_id: Number(objective ? button.dataset.id : before.objective_id) || null,
                    instructions: el('magic-instructions').value
                })
            });
            const data = await response.json();
            if (!dialog.open || pending.signal.aborted) return;
            if (!response.ok) {
                message.textContent = data.error || 'Could not create a draft.';
                return;
            }
            draft = data.suggestions;
            suggestions.replaceChildren();
            for (const key of Object.keys(labels)) {
                if (!(key in draft)) continue;
                const section = document.createElement('section');
                if (objective) choice(section, key, true);
                else {
                    const title = document.createElement('strong');
                    title.textContent = labels[key];
                    section.append(title);
                }
                if (String(before[key])) {
                    const details = document.createElement('details');
                    const summary = document.createElement('summary');
                    summary.textContent = 'Current value';
                    details.append(summary, String(before[key]));
                    section.append(details);
                }
                const value = document.createElement('p');
                value.textContent = Array.isArray(draft[key]) ? draft[key].join(', ') : draft[key];
                section.append(value);
                suggestions.append(section);
            }
            stage(true);
        } catch (error) {
            if (error.name !== 'AbortError') message.textContent = 'Draft unavailable. Check your connection and sign-in.';
        } finally {
            generate.disabled = false;
            dialog.querySelectorAll('input, textarea').forEach(input => input.disabled = false);
            pending = null;
        }
    };

    apply.onclick = () => {
        if (JSON.stringify(before) !== JSON.stringify(read(form))) {
            message.textContent = 'The form changed. Cancel and draft again to keep your edits.';
            return;
        }
        const updates = objective ? Object.fromEntries(Array.from(suggestions.querySelectorAll(':checked'),
            box => [box.value, draft[box.value]])) : {...draft};
        if (!Object.keys(updates).length) {
            message.textContent = 'Select a suggestion or cancel.';
            return;
        }
        if (button.dataset.action === 'replace') updates.replace_card = '1';
        write(form, updates);
        const original = Object.fromEntries(Object.keys(updates).map(key => [key, before[key]]));
        history.set(form, {original, applied: read(form)});
        form.querySelector('[data-undo]').hidden = false;
        form.querySelector('.draft-status').textContent = 'Draft applied. Save this form before moving on.';
        dialog.close();
    };

    document.querySelectorAll('.item-drafts [data-undo]').forEach(undo => {
        undo.onclick = () => {
            const target = undo.form;
            const {original, applied} = history.get(target);
            const now = read(target);
            const status = target.querySelector('.draft-status');
            if (Object.keys(original).some(key => JSON.stringify(now[key]) !== JSON.stringify(applied[key]))) {
                status.textContent = 'Draft fields have newer edits. Nothing was overwritten.';
                return;
            }
            write(target, original);
            status.textContent = 'Draft undone.';
            history.delete(target);
            undo.hidden = true;
        };
    });
})();
