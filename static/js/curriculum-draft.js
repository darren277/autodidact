(() => {
    const el = id => document.getElementById(id);
    const dialog = el('magic-dialog');
    if (!dialog) return;

    const form = document.querySelector('.curriculum-form');
    const description = form.elements.description;
    const rows = new Map([...form.querySelectorAll('input[name="courses[]"]')].map(box => [
        Number(box.value), {box, position: form.elements['position_' + box.value], row: box.closest('tr')}
    ]));
    const tbody = form.querySelector('tbody');
    const message = el('magic-message');
    const generate = el('magic-generate');
    const apply = el('magic-apply');
    const undo = el('magic-undo');
    const status = el('magic-status');
    let pending;

    function choice(parent, text, checked) {
        const label = document.createElement('label');
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.checked = checked;
        label.append(input, text);
        parent.append(label);
        return input;
    }

    const fields = el('magic-fields');
    const summary = choice(fields, 'Curriculum overview', false);
    const courses = choice(fields, 'Course selection and order', true);
    courses.disabled = !rows.size;

    function options() {
        el('magic-title').textContent = 'Draft curriculum';
        el('magic-options').hidden = generate.hidden = false;
        el('magic-review').hidden = apply.hidden = el('magic-back').hidden = true;
        message.textContent = '';
        dialog.scrollTop = 0;
    }

    function open(field) {
        options();
        summary.checked = field ? field === 'description' : !description.value.trim();
        courses.checked = rows.size > 0 && field !== 'description';
        dialog.showModal();
    }

    el('draft-curriculum').onclick = () => open();
    form.querySelectorAll('[data-draft]').forEach(button => {
        button.onclick = () => open(button.dataset.draft);
    });
    el('magic-close').onclick = () => dialog.close();
    el('magic-back').onclick = options;
    dialog.onclose = () => {
        pending?.abort();
        pending = null;
        generate.disabled = false;
    };
    generate.onclick = () => request(false);
    el('sequence-courses')?.addEventListener('click', () => {
        options();
        el('magic-title').textContent = 'Order by prerequisites';
        el('magic-options').hidden = generate.hidden = true;
        dialog.showModal();
        request(true);
    });

    async function request(sequence) {
        const selected = [];
        for (const [id, {box, position}] of rows) {
            if (box.checked) selected.push({id, position: position.value});
        }
        const body = {selected, curriculum_id: Number(form.dataset.id) || null,
            action: sequence ? 'sequence' : 'draft'};
        if (!sequence) {
            body.title = form.elements.title.value;
            body.description = description.value;
            body.instructions = el('magic-instructions').value;
            body.fields = [];
            if (summary.checked) body.fields.push('description');
            if (courses.checked) body.fields.push('courses');
            if (!body.title.trim()) {
                message.textContent = 'Enter a curriculum title first.';
                return;
            }
            if (!body.fields.length) {
                message.textContent = 'Choose what to draft.';
                return;
            }
        }
        generate.disabled = true;
        message.textContent = sequence ? 'Checking prerequisites...' : 'Generating draft...';
        const controller = new AbortController();
        pending = controller;
        try {
            const response = await fetch(dialog.dataset.url, {
                method: 'POST', signal: controller.signal,
                headers: {'Content-Type': 'application/json', 'X-CSRFToken': form.elements.csrf_token.value},
                body: JSON.stringify(body)
            });
            const data = await response.json();
            if (controller.signal.aborted) return;
            if (!response.ok) {
                message.textContent = data.error || 'Unable to prepare a draft.';
                return;
            }
            if (data.suggestions.courses?.some(c => !rows.has(c.id))) {
                message.textContent = 'The catalog changed. Refresh the editor to see new courses.';
                return;
            }
            review(data.suggestions, sequence);
        } catch {
            if (!controller.signal.aborted) message.textContent = 'Unable to load suggestions. Please try again.';
        } finally {
            if (pending === controller) {
                pending = null;
                generate.disabled = false;
            }
        }
    }

    function review(draft, sequence) {
        const panel = el('magic-suggestions');
        panel.replaceChildren();
        el('magic-options').hidden = generate.hidden = true;
        el('magic-review').hidden = apply.hidden = false;
        el('magic-back').hidden = sequence;
        message.textContent = '';
        let useText, useOrder;
        if (draft.description) {
            const section = document.createElement('section');
            useText = choice(section, description.value.trim() ? 'Replace overview' : 'Use overview', true);
            const text = document.createElement('p');
            text.textContent = draft.description;
            section.append(text);
            panel.append(section);
        }
        const plan = draft.courses || [];
        const choices = new Map();
        const included = () => plan.filter(c => choices.get(c.id).checked);
        if (plan.length) {
            const section = document.createElement('section');
            useOrder = choice(section, 'Apply course selection and order', true);
            const note = document.createElement('p');
            note.textContent = 'Current selections are kept. Unchecked prerequisites remain outside the curriculum.';
            const list = document.createElement('ol');
            list.className = 'course-preview';
            section.append(note, list);
            for (const course of plan) {
                const item = document.createElement('li');
                const name = [course.code, course.title].filter(Boolean).join(' - ');
                const kind = course.selected ? 'Selected' : course.recommended ? 'Suggested' : 'Prerequisite';
                const box = choice(item, name, course.selected || course.recommended);
                box.disabled = course.selected;
                choices.set(course.id, box);
                const detail = document.createElement('div');
                detail.className = 'magic-note';
                detail.textContent = [kind, course.reason].filter(Boolean).join(' - ');
                item.append(detail);
                list.append(item);
            }
            function update() {
                const active = included();
                const required = new Set(active.map(c => c.id));
                // Walk dependents first so external prerequisites also expose their own requirements.
                for (let i = plan.length - 1; i >= 0; i--) {
                    if (required.has(plan[i].id)) plan[i].requires.forEach(id => required.add(id));
                }
                const missing = plan.filter(c => required.has(c.id) && !choices.get(c.id).checked);
                message.textContent = useOrder.checked && missing.length ?
                    'Required outside this curriculum: ' + missing.map(c => c.title).join(', ') : '';
                let index = 0;
                for (const box of choices.values()) {
                    const item = box.closest('li');
                    item.classList.toggle('excluded', !box.checked);
                    if (box.checked) item.value = ++index;
                }
                list.hidden = note.hidden = !useOrder.checked;
            }
            section.onchange = update;
            update();
            panel.append(section);
        } else if (draft.courses) {
            panel.append('No matching courses were suggested.');
        }
        apply.hidden = !useText && !useOrder;
        apply.onclick = () => {
            const order = useOrder?.checked ? included() : [];
            if (!useText?.checked && !order.length) {
                message.textContent = 'Select at least one suggestion.';
                return;
            }
            applyDraft(useText?.checked ? draft.description : null, order);
            dialog.close();
        };
        dialog.scrollTop = 0;
        el('magic-title').focus();
    }

    function applyDraft(text, order) {
        const previous = description.value;
        const originalRows = [...tbody.children];
        const changes = [];
        if (text) description.value = text;
        const applied = description.value;
        order.forEach(({id}, index) => {
            const {box, position, row} = rows.get(id);
            changes.push({box, position, checked: box.checked, value: position.value});
            box.checked = true;
            position.value = String(index + 1);
            tbody.insertBefore(row, tbody.children[index]);
        });
        status.textContent = 'Draft applied. Review the form and save to keep it.';
        undo.hidden = false;
        undo.onclick = () => {
            let skipped = false;
            if (text && description.value === applied) description.value = previous;
            else if (text) skipped = true;
            changes.forEach(({box, position, checked, value}, index) => {
                if (box.checked && position.value === String(index + 1)) {
                    box.checked = checked;
                    position.value = value;
                } else skipped = true;
            });
            if (changes.length) tbody.append(...originalRows);
            status.textContent = skipped ? 'Draft undone where unchanged. Later edits kept.' : 'Draft undone.';
            undo.hidden = true;
        };
    }
})();
