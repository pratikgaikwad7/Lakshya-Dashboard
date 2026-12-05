(function () {
    const initialYearOne = window.location.hash === '#year-1';
    function initAcademicJourney() {
        const years = Array.from(document.querySelectorAll('[data-course-year]'));
        const track = document.getElementById('yearSemesterTrack');
        const records = document.getElementById('semesterRecords');
        const training = document.getElementById('yearTrainingRecord');
        const message = document.getElementById('yearRecordMessage');
        if (!years.length || !track || !records) return;

        const items = Array.from(track.querySelectorAll('[data-semester-year]'));
        function selectYear(year, selectRecord = true) {
            years.forEach(button => button.setAttribute('aria-pressed', String(Number(button.dataset.courseYear) === year)));
            const visibleItems = items.filter(item => Number(item.dataset.semesterYear) === year);
            items.forEach(item => { item.hidden = !visibleItems.includes(item); });
            track.hidden = year === 1;
            if (selectRecord && year === 1) window.history.replaceState(null, '', '#year-1');
            training.hidden = year !== 1;
            const available = visibleItems.flatMap(item => Array.from(item.querySelectorAll('[data-semester-target], a[href]')));
            const hasRecords = year !== 1 && available.length > 0;
            records.hidden = !hasRecords;
            document.querySelectorAll('.evaluation-nav__actions > form, .evaluation-edit-action').forEach(action => {
                action.hidden = !hasRecords;
            });
            message.hidden = year === 1 || hasRecords;
            message.textContent = hasRecords || year === 1 ? '' : `No semester records are available for Year ${year} yet.`;

            // Profile buttons switch locally; evaluation sheet links open the matching record.
            if (hasRecords && selectRecord) {
                const selected = available.find(button => button.getAttribute('aria-selected') === 'true');
                if (!selected) available[0].click();
                else if (selected.dataset.semesterTarget) window.history.replaceState(null, '', `#${selected.dataset.semesterTarget}`);
                else window.history.replaceState(null, '', window.location.pathname + window.location.search);
            }
            if (window.ScrollTrigger) window.ScrollTrigger.refresh();
        }
        years.forEach(button => button.addEventListener('click', () => selectYear(Number(button.dataset.courseYear))));
        const selected = items.find(item => item.querySelector('[aria-selected="true"], [aria-current="page"]'));
        selectYear(initialYearOne ? 1 : (selected ? Number(selected.dataset.semesterYear) : 1), false);
        if (initialYearOne) window.history.replaceState(null, '', '#year-1');
        const dialog = document.getElementById('yearOneDialog');
        if (dialog) {
            let trigger;
            document.querySelectorAll('[data-year-one-edit]').forEach(button => button.addEventListener('click', () => {
                trigger = button;
                dialog.showModal();
                dialog.querySelector('h2').focus();
            }));
            dialog.querySelector('[data-year-one-cancel]').addEventListener('click', () => dialog.close());
            dialog.addEventListener('close', () => trigger?.focus());
            dialog.querySelector('form').addEventListener('submit', () => {
                dialog.querySelector('[type="submit"]').disabled = true;
            });
        }
    }
    document.addEventListener('DOMContentLoaded', initAcademicJourney);
}());
