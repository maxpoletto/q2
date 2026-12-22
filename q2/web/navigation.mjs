import { inspector } from './details.mjs';

const $ = id => document.getElementById(id);
const movement = new Map([['ArrowUp', -1], ['i', -1], ['ArrowDown', 1], ['k', 1]]);

export function navigation(table, model, {toggleAccounts, clearSearch}) {
    const body = $('register').querySelector('tbody');
    const panel = $('panel');
    const help = $('help');
    const current = () => body.querySelector('tr[aria-current=true]');
    let lastButton;
    body.addEventListener('focusin', event => { lastButton = event.target; });
    const scroller = body.closest('.sortable-table-wrapper');
    let checkOrigin;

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
        if (!panel.open && !id) {
            // Migration checks can lead to a transaction on a distant page.
            checkOrigin = {page:table.currentPage, scroll:scroller.scrollTop};
        }
        if (!id) return;
        const index = table.data.findIndex(row => row[0] === id);
        const row = $('reconciliation').open ? body.querySelector('tr[data-index="' + index + '"]')
            : reveal(index);
        row?.setAttribute('aria-current', 'true');
    }

    function restore(id) {
        if (checkOrigin) {
            table.goToPage(checkOrigin.page);
            scroller.scrollTop = checkOrigin.scroll;
            checkOrigin = null;
        } else if (id && !$('reconciliation').open) {
            const index = table.data.findIndex(row => row[0] === id);
            reveal(index)?.querySelector('button').focus({preventScroll:true});
        }
    }

    const details = inspector(model, highlight, restore);
    function accounts() {
        if (getComputedStyle($('accounts')).display === 'none') toggleAccounts(true);
        $('accounts').querySelector('[aria-pressed=true]').focus();
    }
    function closeDrawer() {
        if ($('workspace').classList.contains('drawer')) toggleAccounts(false);
    }
    function transactions() {
        closeDrawer();
        const button = lastButton?.isConnected ? lastButton : body.querySelector('button');
        (button || $('register')).focus();
        button?.closest('tr').scrollIntoView({block:'nearest'});
    }
    function moveAccount(button, delta) {
        const buttons = [$('all'), ...$('groups').querySelectorAll('button')];
        buttons[buttons.indexOf(button) + delta]?.focus();
    }

    $('show-help').onclick = () => help.showModal();
    $('close-help').onclick = () => help.close();
    body.onclick = event => {
        const button = event.target.closest('tr')?.querySelector('button[data-id]');
        if (button) details.show(button.dataset.id);
    };
    document.addEventListener('keydown', event => {
        if (event.defaultPrevented || event.isComposing || event.ctrlKey || event.metaKey ||
            event.altKey || help.open) return;
        const {key, target} = event;
        if (target === $('query') && (key === 'Escape' || key === 'Enter')) {
            event.preventDefault();
            transactions();
            return;
        }
        if (target.isContentEditable || target.matches('input:not([type=checkbox]), textarea, select')) return;
        if (key === '?') {
            event.preventDefault();
            help.showModal();
            return;
        }
        if (event.shiftKey || $('reconciliation').open) return;
        const account = target.closest('#all, #groups button');
        if (!panel.open && key === 'Escape') {
            if (target.closest('#accounts')) transactions();
            else if (target.closest('#register')) accounts();
            return;
        }
        if (key === 'Enter' && account) {
            event.preventDefault();
            account.click();
            transactions();
            return;
        }
        if (['a', 't', '/', 'Backspace'].includes(key)) {
            event.preventDefault();
            if (panel.open) details.dismiss();
            if (key === 'a') return accounts();
            closeDrawer();
            if (key === '/') return $('query').focus();
            if (key === 'Backspace') clearSearch();
            transactions();
            return;
        }
        const delta = movement.get(key);
        if (!delta) return;
        if (account) {
            event.preventDefault();
            moveAccount(account, delta);
            return;
        }
        const row = panel.open ? current() : target.closest('#register tbody tr[data-index]');
        if (!row) {
            if (target === document.body) {
                event.preventDefault();
                transactions();
            }
            return;
        }
        event.preventDefault();
        const next = reveal(Number(row.dataset.index) + delta);
        if (!next) return;
        const button = next.querySelector('button');
        if (panel.open) details.replace(button.dataset.id);
        else button.focus({preventScroll:true});
    });
    return details.show;
}
