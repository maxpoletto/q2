import {cashAt} from './reconciliation.mjs';
import {amountText, isVisible} from './model.mjs';

const $ = id => document.getElementById(id);
const types = {
    CHECKING: 'Checking', CREDITCARD: 'Credit cards', SAVINGS: 'Savings',
    BROKERAGENORMAL: 'Brokerage', BROKERAGEOTHER: 'Other investments',
    BROKERAGEEDUCATIONSAVINGS: 'Education savings',
    ASSET: 'Assets', LOAN: 'Loans',
    LIABILITY: 'Liabilities', MORTGAGE: 'Mortgages',
};

function preference(key, fallback) {
    try { return JSON.parse(sessionStorage.getItem(key)) ?? fallback; }
    catch { return fallback; }
}

function remember(key, value) {
    try { sessionStorage.setItem(key, JSON.stringify(value)); }
    catch { /* Preferences are optional when storage is disabled. */ }
}

function groupName(account) {
    if (/^(RETIREMENT|DEFERREDCOMPRETIREMENT)/.test(account.type)) return 'Retirement accounts';
    return types[account.type] || account.type || 'Other';
}

export function accountList(model, data, filters, refresh) {
    const today = new Date();
    const day = [today.getFullYear(), today.getMonth() + 1, today.getDate()]
        .map(n => String(n).padStart(2, '0')).join('-');
    const balances = cashAt(data, day);
    const accountIndex = data.positions.columns.indexOf('account_id');
    const investments = new Set(data.positions.rows.map(row => row[accountIndex]));
    let folded = new Set(preference('q2.folded', []));
    const selected = () => $('groups').querySelector('button[aria-pressed=true]');
    const toggle = open => {
        $('workspace').classList.toggle('drawer', open);
        if (open) $('hide').focus();
        else $('show').focus();
    };
    $('show').onclick = () => toggle(true);
    $('hide').onclick = () => toggle(false);
    function choose(account) {
        filters.account = account?.id;
        $('title').textContent = account?.name || 'Register';
        $('all').setAttribute('aria-pressed', String(!account));
        for (const button of $('groups').querySelectorAll('button[data-id]')) {
            button.setAttribute('aria-pressed', String(button.dataset.id === filters.account));
        }
        for (const header of $('groups').querySelectorAll('.disclosure')) {
            header.classList.toggle('contains-selection', header.nextElementSibling.contains(selected()));
        }
        if ($('workspace').classList.contains('drawer')) toggle(false);
        refresh();
    }
    function disclose(header, open) {
        const name = header.dataset.group;
        if (open) folded.delete(name);
        else folded.add(name);
        header.setAttribute('aria-expanded', String(open));
        header.nextElementSibling.hidden = !open;
        remember('q2.folded', [...folded]);
    }
    function reveal() {
        const button = selected() || $('all');
        if (button.parentElement.hidden) disclose(button.parentElement.previousElementSibling, true);
        button.scrollIntoView({block:'nearest'});
        return button;
    }
    function render() {
        filters.closed = $('closed').checked;
        filters.inactive = $('inactive').checked;
        $('groups').replaceChildren();
        const groups = new Map();
        const accounts = [...model.accounts.values()].filter(a => isVisible(a, filters));
        accounts.sort((a,b) => (a.name || '').localeCompare(b.name || ''));
        for (const account of accounts) {
            const name = groupName(account);
            if (!groups.has(name)) groups.set(name, []);
            groups.get(name).push(account);
        }
        for (const name of [...groups.keys()].sort((a,b) => a.localeCompare(b))) {
            const group = groups.get(name);
            const header = document.createElement('button');
            header.className = 'disclosure';
            header.dataset.group = name;
            header.textContent = name;
            header.setAttribute('aria-expanded', String(!folded.has(name)));
            const members = document.createElement('div');
            members.hidden = folded.has(name);
            header.onclick = () => disclose(header, members.hidden);
            header.onkeydown = e => {
                if (['ArrowLeft','ArrowRight'].includes(e.key)) {
                    e.preventDefault();
                    disclose(header, e.key === 'ArrowRight');
                }
            };
            $('groups').append(header, members);
            for (const account of group) {
                const button = document.createElement('button');
                const label = document.createElement('div');
                const name = document.createElement('span');
                const balance = document.createElement('div');
                balance.className = 'balance';
                const amount = amountText(balances.get(account.id)?.amount);
                const cashOnly = investments.has(account.id) ||
                    /^(BROKERAGE|RETIREMENT|DEFERREDCOMP|MUTUALFUND)/.test(account.type);
                const currency = document.createElement('small');
                name.textContent = account.name || 'Unnamed account';
                label.append(name);
                currency.textContent = (cashOnly ? 'Cash · ' : '') + (account.currency || '—');
                balance.append(amount, currency);
                button.title = name.textContent;
                button.dataset.id = account.id;
                if (account.closed || account.active === 0) {
                    const state = account.closed ? 'Closed' : 'Inactive';
                    const badge = document.createElement('small');
                    badge.className = 'account-state';
                    badge.textContent = state;
                    label.append(badge);
                    button.className = state.toLowerCase();
                    button.title += ' (' + state + ')';
                }
                button.title += '\n' + (amount === '—' ? 'Balance unavailable' : amount + ' ' + currency.textContent)
                    + ' through ' + day;
                button.append(label, balance);
                button.onclick = () => choose(account);
                members.append(button);
            }
        }
        $('account-count').textContent = accounts.length;
        const selected = model.accounts.get(filters.account);
        choose(isVisible(selected, filters) ? selected : null);
    }
    $('all').onclick = () => choose(null);
    $('closed').onchange = $('inactive').onchange = render;
    render();
    return {
        toggle, reveal, render,
        state: () => ({account:filters.account, inactive:filters.inactive, closed:filters.closed,
            folded:[...folded], scroll:$('groups').scrollTop}),
        apply(state) {
            filters.account = state.account;
            $('closed').checked = state.closed;
            $('inactive').checked = state.inactive;
            folded = new Set(state.folded);
            remember('q2.folded', [...folded]);
            render();
            $('groups').scrollTop = state.scroll;
        },
    };
}
