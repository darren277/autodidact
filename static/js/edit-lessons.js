document.addEventListener('DOMContentLoaded', function() {
    // Learning Outcomes (for modules)
    const outcomesList = document.getElementById('learning-outcomes-list');
    const addOutcomeBtn = document.getElementById('add-outcome');

    if (addOutcomeBtn && outcomesList) {
        addOutcomeBtn.addEventListener('click', function() {
            const newOutcome = document.createElement('div');
            newOutcome.className = 'objective-item';
            newOutcome.innerHTML = `
                <input type="text" name="learning_outcomes[]" class="form-control" placeholder="Learning outcome">
                <button type="button" class="remove-objective" title="Remove outcome">✕</button>
            `;
            outcomesList.appendChild(newOutcome);

            // Focus on the new input
            const input = newOutcome.querySelector('input');
            input.focus();
        });
    }

    outcomesList?.addEventListener('click', event => {
        event.target.closest('.remove-objective')?.closest('.objective-item').remove();
    });

    // Tab switching in editor
    const tabButtons = document.querySelectorAll('.tab-btn');
    const tabContents = document.querySelectorAll('.tab-content');

    if (tabButtons.length > 0) {
        tabButtons.forEach(button => {
            button.addEventListener('click', function() {
                if (markdownPreview.style.display === 'block') togglePreviewBtn.click();
                // Deactivate all tabs
                tabButtons.forEach(btn => btn.classList.remove('active'));
                tabContents.forEach(content => content.classList.remove('active'));

                // Activate the clicked tab
                const tabName = this.dataset.tab;
                this.classList.add('active');
                const targetTab = document.getElementById(`tab-${tabName}`);
                if (targetTab) {
                    targetTab.classList.add('active');
                    togglePreviewBtn.disabled = !targetTab.querySelector('textarea');
                }
            });
        });
    }

    // Preview toggle
    const togglePreviewBtn = document.getElementById('toggle-preview');
    const markdownPreview = document.getElementById('markdown-preview');
    const editorContainer = document.querySelector('.editor-container');

    const insertVideo = document.getElementById('insert-video');
    insertVideo?.addEventListener('click', () => {
        const field = editorContainer.querySelector('.tab-content.active textarea');
        const url = prompt('Paste a YouTube, public Vimeo, MP4 or WebM HTTPS link')?.trim();
        if (!url) return;
        if (!lessonVideoSource(url)) {
            alert('Unsupported video link. Use a YouTube or public Vimeo video URL, or an HTTPS .mp4 or .webm file.');
            return;
        }
        const title = prompt('Video title', field.value.slice(field.selectionStart, field.selectionEnd) || 'Watch video')?.trim();
        if (!title) return;
        const label = title.replace(/[\\[\]<>*_`~]/g, char => '\\' + char);
        const href = new URL(url).href.replaceAll('(', '%28').replaceAll(')', '%29');
        field.setRangeText('\n\n[Video: ' + label + '](' + href + ')\n\n', field.selectionStart, field.selectionEnd, 'end');
        field.dispatchEvent(new Event('input', {bubbles: true}));
        field.focus();
    });

    const saveContent = document.getElementById('save-lesson-content');
    saveContent?.addEventListener('click', async () => {
        const status = document.getElementById('content-status');
        const body = new URLSearchParams({csrf_token: saveContent.form.elements.csrf_token.value});
        const fields = editorContainer.querySelectorAll('textarea');
        fields.forEach(field => body.set(field.name, field.value));
        saveContent.disabled = true;
        status.textContent = 'Saving...';
        try {
            const response = await fetch(saveContent.dataset.url, {method: 'POST', body});
            if (!response.ok || !(await response.json()).saved) throw new Error();
            status.textContent = Array.from(fields).some(field => field.value !== body.get(field.name))
                ? 'Newer edits remain unsaved.' : 'All three content tabs saved.';
        } catch {
            status.textContent = 'Could not save. Check your connection and teacher mode, then retry.';
        } finally {
            saveContent.disabled = false;
        }
    });
    if (saveContent) editorContainer.addEventListener('input', () => {
        document.getElementById('content-status').textContent = 'Unsaved content changes';
    });

    let previewVersion = 0;
    if (togglePreviewBtn && markdownPreview && editorContainer) {
        togglePreviewBtn.addEventListener('click', async function() {
            const version = ++previewVersion;
            const activeTab = document.querySelector('.tab-content.active');
            if (!activeTab) return;
            
            const activeTextarea = activeTab.querySelector('textarea');
            if (!activeTextarea) return;

            if (markdownPreview.style.display === 'block') {
                // Hide preview
                markdownPreview.style.display = 'none';
                activeTab.style.display = '';
                markdownPreview.replaceChildren();
                if (insertVideo) insertVideo.disabled = false;
                togglePreviewBtn.textContent = 'Preview';
            } else {
                // Show preview
                markdownPreview.style.display = 'block';
                activeTab.style.display = 'none';
                togglePreviewBtn.textContent = 'Edit';

                if (insertVideo) insertVideo.disabled = true;
                markdownPreview.textContent = 'Loading preview...';
                try {
                    const response = await fetch(togglePreviewBtn.dataset.url, {
                        method: 'POST', body: new URLSearchParams({
                            text: activeTextarea.value,
                            csrf_token: document.querySelector('meta[name="csrf-token"]').content
                        })
                    });
                    if (!response.ok) throw new Error();
                    const data = await response.json();
                    if (version !== previewVersion) return;
                    markdownPreview.innerHTML = data.html;
                    if (insertVideo) embedLessonVideos(markdownPreview);
                } catch {
                    if (version === previewVersion) markdownPreview.textContent = 'Preview unavailable. Try again.';
                }
            }
        });
    }

    // Markdown help toggle
    const toggleMarkdownHelpBtn = document.getElementById('toggle-markdown-help');
    const markdownHelpPanel = document.getElementById('markdown-help-panel');

    if (toggleMarkdownHelpBtn && markdownHelpPanel) {
        toggleMarkdownHelpBtn.addEventListener('click', function() {
            if (markdownHelpPanel.style.display === 'block') {
                markdownHelpPanel.style.display = 'none';
            } else {
                markdownHelpPanel.style.display = 'block';
            }
        });
    }

    // Hide markdown help panel when clicking outside
    if (markdownHelpPanel) {
        document.addEventListener('click', function(e) {
            if (!e.target.closest('.markdown-help') && markdownHelpPanel.style.display === 'block') {
                markdownHelpPanel.style.display = 'none';
            }
        });
    }

    const lessonForm = document.getElementById('lesson-form');
    lessonForm?.addEventListener('submit', event => {
        const content = lessonForm.elements.content;
        if (content.value.trim()) return;
        event.preventDefault();
        document.querySelector('[data-tab="content"]').click();
        content.setCustomValidity('Enter the main lesson content.');
        content.reportValidity();
        content.setCustomValidity('');
    });

    // Featured image preview
    const featuredImageInput = document.getElementById('featured_image');
    const featuredImagePreview = document.getElementById('featured-image-preview');
    const removeFeaturedImageBtn = document.getElementById('remove-featured-image');
    const removeFeaturedImageInput = document.getElementById('remove_featured_image');

    let previewUrl;
    featuredImageInput?.addEventListener('change', () => {
        const file = featuredImageInput.files[0];
        if (!file) return;
        if (previewUrl) URL.revokeObjectURL(previewUrl);
        const image = new Image();
        image.src = previewUrl = URL.createObjectURL(file);
        image.alt = 'Featured image';
        featuredImagePreview.replaceChildren(image);
        featuredImagePreview.classList.add('has-image');
        removeFeaturedImageBtn.hidden = false;
        removeFeaturedImageInput.value = '0';
    });

    removeFeaturedImageBtn?.addEventListener('click', () => {
        if (previewUrl) URL.revokeObjectURL(previewUrl);
        featuredImagePreview.textContent = 'No image selected';
        featuredImagePreview.classList.remove('has-image');
        featuredImageInput.value = '';
        removeFeaturedImageInput.value = '1';
        removeFeaturedImageBtn.hidden = true;
    });

    const uploads = document.getElementById('attachment_files');
    const container = document.getElementById('attachments-container');
    const pending = [];
    function syncFiles() {
        const transfer = new DataTransfer();
        pending.forEach(file => transfer.items.add(file));
        uploads.files = transfer.files;
    }

    uploads?.addEventListener('change', () => {
        for (const file of uploads.files) {
            pending.push(file);
            const row = document.createElement('div');
            row.className = 'attachment-item';
            row.textContent = file.name;
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.textContent = 'Remove';
            remove.addEventListener('click', () => {
                pending.splice(pending.indexOf(file), 1);
                syncFiles();
                row.remove();
            });
            row.append(remove);
            container.append(row);
        }
        syncFiles();
    });

    container?.addEventListener('click', event => {
        const button = event.target.closest('.remove-attachment');
        if (!button) return;
        const removal = document.createElement('input');
        removal.type = 'hidden';
        removal.name = 'remove_attachments[]';
        removal.value = button.dataset.id;
        button.form.append(removal);
        button.closest('.attachment-item').remove();
    });

    const fullscreen = document.getElementById('toggle-fullscreen');
    fullscreen?.addEventListener('click', () => {
        if (document.fullscreenElement) document.exitFullscreen();
        else editorContainer.closest('.content-card').requestFullscreen();
    });
});
