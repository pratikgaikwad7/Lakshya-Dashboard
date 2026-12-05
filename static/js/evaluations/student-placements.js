const rotationDialog = document.getElementById('rotationDialog');
const rotationForm = rotationDialog.querySelector('form');
const rotationTitle = rotationDialog.querySelector('h2');
const rotationError = rotationDialog.querySelector('[role="alert"]');
const rotationSave = rotationForm.querySelector('[type="submit"]');
let rotationTrigger;

function updateRotationPeriod() {
    const { start_date: start, end_date: end } = rotationForm.elements;
    const period = rotationForm.querySelector('output');
    end.min = start.value;
    start.required = Boolean(end.value);
    const days = (end.valueAsNumber - start.valueAsNumber) / 86400000 + 1;
    if (!start.value) {
        period.textContent = 'Select a start date';
    } else if (!end.value) {
        period.textContent = 'Ongoing';
    } else if (days < 1) {
        period.textContent = 'End date must be on or after the start date';
    } else {
        period.textContent = days === 1 ? '1 day' : `${days} days`;
    }
}

document.addEventListener('click', (event) => {
    const trigger = event.target.closest('[data-rotation-edit]');
    if (!trigger || rotationDialog.open) return;

    rotationTrigger = trigger;
    const values = JSON.parse(trigger.dataset.values);
    rotationForm.reset();
    rotationForm.action = trigger.dataset.action;
    for (const field of rotationForm.elements) {
        if (Object.hasOwn(values, field.name)) {
            const value = values[field.name];
            field.value = Array.isArray(value) ? value.join('\n') : (value ?? '');
        }
    }

    rotationTitle.textContent = `Edit Rotation · Semester ${trigger.dataset.semester}`;
    rotationError.hidden = true;
    updateRotationPeriod();
    rotationDialog.showModal();
    rotationTitle.focus();
    rotationDialog.querySelector('.rotation-dialog__body').scrollTop = 0;
});

rotationForm.addEventListener('input', updateRotationPeriod);
rotationDialog.querySelector('[data-rotation-cancel]').addEventListener('click', () => rotationDialog.close());
rotationDialog.addEventListener('cancel', (event) => {
    if (rotationSave.disabled) event.preventDefault();
});
rotationDialog.addEventListener('close', () => rotationTrigger.focus({ preventScroll: true }));

rotationForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (rotationSave.disabled) return;

    const cancel = rotationDialog.querySelector('[data-rotation-cancel]');
    rotationSave.disabled = cancel.disabled = true;
    rotationError.hidden = true;
    try {
        const response = await fetch(rotationForm.action, {
            method: 'POST',
            body: new FormData(rotationForm),
            headers: { Accept: 'application/json' },
        });
        if (!response.ok) {
            const error = response.headers.get('content-type')?.includes('application/json')
                ? (await response.json()).error
                : 'The rotation could not be saved. Check your session and try again.';
            throw new Error(error);
        }

        const panel = rotationTrigger.closest('[data-semester-panel]');
        const page = new DOMParser().parseFromString(await response.text(), 'text/html');
        const updated = page.getElementById(panel.dataset.placementPanelId || panel.id)?.querySelector('.semester-placement');
        if (!updated) throw new Error('The updated profile could not be loaded. Refresh the page to check your changes.');

        for (const semester of document.querySelectorAll('[data-semester-panel]')) {
            const placement = page.getElementById(semester.dataset.placementPanelId || semester.id)?.querySelector('.semester-placement');
            if (placement) semester.querySelector('.semester-placement').replaceWith(placement);
        }
        rotationTrigger = panel.querySelector('[data-rotation-edit]');
        rotationDialog.close();
    } catch (error) {
        rotationError.textContent = error.message;
        rotationError.hidden = false;
        rotationDialog.querySelector('.rotation-dialog__body').scrollTop = 0;
    } finally {
        rotationSave.disabled = cancel.disabled = false;
    }
});
