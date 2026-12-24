import { inspector } from './details.mjs';
import { compileQuery } from './search.mjs';

const $ = id => document.getElementById(id);
const movement = new Map([['ArrowUp', -1], ['i', -1], ['ArrowDown', 1], ['k', 1]]);

export function navigation(table, model, {sidebar, clearSearch, transfer}) {
    const body = $('register').querySelector('tbody');
    const panel = $('panel');
    const help = $('help');
    const current = () => body.querySelector('tr[aria-current=true]');
    let lastButton;
    body.addEventListener('focusin', event => { lastButton = event.target; });
    const scroller = body.closest('.sortable-table-wrapper');
    let checkOrigin;

    function highlight(id) {
        current()?.removeAttribute('aria-current');
        if (!panel.open && !id) {
            checkOrigin = scroller.scrollTop;
        }
        if (!id) return;
        const index = table.data.findIndex(row => row[0] === id);
        const row = $('reconciliation').open ? body.querySelector('tr[data-index="' + index + '"]')
            : table.reveal(index);
        row?.setAttribute('aria-current', 'true');
    }

    function restore(id) {
        if (checkOrigin != null) {
            scroller.scrollTop = checkOrigin;
            table.draw();
            checkOrigin = null;
        } else if (id && !$('reconciliation').open) {
            const index = table.data.findIndex(row => row[0] === id);
            table.reveal(index)?.querySelector('button').focus({preventScroll:true});
        }
    }

    function jump(source, target, reopen) {
        const review = $('reconciliation');
        const fromReview = review.open;
        if (fromReview) review.close();
        const state = sidebar.state();
        const sort = table.currentSort;
        const scroll = scroller.scrollTop;
        const fields = ['query', 'from', 'to'];
        const values = fields.map(id => $(id).value);
        const changes = [];
        const next = {...state, account:target.account_id};
        const flag = target.account.closed ? 'closed' : target.account.active === 0 ? 'inactive' : null;
        if (flag && !next[flag]) {
            next[flag] = true;
            changes.push('Included ' + flag + ' accounts');
        }
        function clear(id, label) {
            if (!$(id).value) return;
            $(id).value = '';
            changes.push('Cleared ' + label);
        }
        try {
            if (!compileQuery(values[0])(target)) clear('query', 'search');
        } catch { clear('query', 'invalid search'); }
        if (!target.entered_date || target.entered_date < values[1]) clear('from', 'start date');
        if (!target.entered_date || target.entered_date > values[2]) clear('to', 'end date');
        $('jump').hidden = false;
        $('jump').querySelector('span').textContent = changes.join(' · ');
        sidebar.apply(next);
        sidebar.reveal();
        restore(target.id);
        $('return-source').onclick = () => {
            $('jump').hidden = true;
            $('return-source').onclick = null;
            fields.forEach((id,i) => { $(id).value = values[i]; });
            sidebar.apply(state);
            table.sort(sort.column, null, sort.ascending);
            scroller.scrollTop = scroll;
            table.draw();
            if (fromReview) review.showModal();
            if (reopen) reopen();
            else if (fromReview) details.show(source.id);
            else restore(source.id);
        };
    }
    const details = inspector(model, highlight, restore, jump, transfer);
    function accounts() {
        if (getComputedStyle($('accounts')).display === 'none') sidebar.toggle(true);
        sidebar.reveal().focus();
    }
    function closeDrawer() {
        if ($('workspace').classList.contains('drawer')) sidebar.toggle(false);
    }
    function transactions() {
        closeDrawer();
        const index = lastButton?.isConnected ? Number(lastButton.closest('tr').dataset.index) : table.firstVisible;
        const button = table.reveal(index)?.querySelector('button');
        (button || $('register')).focus({preventScroll:true});
    }
    function moveAccount(button, delta) {
        const buttons = [$('all'), ...$('groups').querySelectorAll('div:not([hidden]) > button[data-id]')];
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
            event.altKey || help.open || document.querySelector('.settings[open]')) return;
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
        const account = target.closest('#all, #groups button[data-id]');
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
        if (account && delta) {
            event.preventDefault();
            moveAccount(account, delta);
            return;
        }
        const jump = ['Home','End','PageUp','PageDown'].includes(key);
        if ((!delta && !jump) || target.closest('#accounts')) return;
        const check = panel.open && details.checkRows();
        const length = check ? check.ids.length : table.data.length;
        const row = panel.open ? current() : target.closest('#register tbody tr[data-index]');
        if (!length || (!check && !row && (panel.open || !jump || target !== document.body))) return;
        event.preventDefault();
        const index = check ? check.index : row ? Number(row.dataset.index) : table.firstVisible;
        let destination = index;
        if (key === 'Home') destination = 0;
        else if (key === 'End') destination = length - 1;
        else if (jump) {
            const step = key === 'PageUp' ? -table.pageSize : table.pageSize;
            destination = Math.max(0, Math.min(length - 1, index + step));
            if (!check) scroller.scrollTop += step * table.rowHeight;
        } else destination += delta;
        if (check) {
            if (check.ids[destination]) details.replace(check.ids[destination]);
            return;
        }
        const next = table.reveal(destination);
        if (!next) return;
        const button = next.querySelector('button');
        if (panel.open) details.replace(button.dataset.id);
        else button.focus({preventScroll:true});
    });
    return details.show;
}
