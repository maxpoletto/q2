import { inspector } from './details.mjs';

const $ = id => document.getElementById(id);
const movement = new Map([['ArrowUp', -1], ['i', -1], ['ArrowDown', 1], ['k', 1]]);

export function navigation(table, model) {
    const body = $('register').querySelector('tbody');
    const panel = $('panel');
    const current = () => body.querySelector('tr[aria-current=true]');

    // SortableTable replaces the entire tbody contents when changing pages.
    // Resolve an index against the filtered data before looking up a DOM row.
    function reveal(index) {
        if (index < 0 || index >= table.data.length) return;
        table.goToPage(Math.floor(index / table.rowsPerPage) + 1);
        const row = body.rows[index % table.rowsPerPage];
        row.scrollIntoView({block:'nearest'});
        return row;
    }

    function highlight(id) {
        current()?.removeAttribute('aria-current');
        if (!id) return;
        const index = table.data.findIndex(row => row[0] === id);
        const row = $('reconciliation').open ? body.querySelector('tr[data-index="' + index + '"]')
            : reveal(index);
        row?.setAttribute('aria-current', 'true');
    }

    function restore(id) {
        if (!$('reconciliation').open) {
            const index = table.data.findIndex(row => row[0] === id);
            reveal(index)?.querySelector('button').focus({preventScroll:true});
        }
    }

    const details = inspector(model, highlight, restore);
    body.onclick = event => {
        const button = event.target.closest('tr')?.querySelector('button[data-id]');
        if (button) details.show(button.dataset.id);
    };
    document.addEventListener('keydown', event => {
        if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey ||
            event.altKey || event.shiftKey || $('reconciliation').open) return;
        const delta = movement.get(event.key);
        const row = panel.open ? current() : event.target.closest('#register tbody tr[data-index]');
        if (!delta || !row) return;
        event.preventDefault();
        const next = reveal(Number(row.dataset.index) + delta);
        if (!next) return;
        const button = next.querySelector('button');
        if (panel.open) details.replace(button.dataset.id);
        else button.focus({preventScroll:true});
    });
    return details.show;
}
