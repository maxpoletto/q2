import { cashAt, reconciliation } from './reconciliation.mjs';
import { buildModel, amountText, matches, isVisible } from './model.mjs';
import { compileQuery } from './search.mjs';
import { inspector } from './details.mjs';

const $ = id => document.getElementById(id);
const number = n => n.toLocaleString('en-US');
const types = {
    CHECKING: 'Checking', CREDITCARD: 'Credit cards', SAVINGS: 'Savings',
    BROKERAGENORMAL: 'Brokerage', BROKERAGEOTHER: 'Other investments',
    BROKERAGEEDUCATIONSAVINGS: 'Education savings', RETIREMENTIRA: 'IRA',
    RETIREMENTROTHIRA: 'Roth IRA', DEFERREDCOMPRETIREMENT401K: '401(k)',
    DEFERREDCOMPRETIREMENT403B: '403(b)', ASSET: 'Assets', LOAN: 'Loans',
    LIABILITY: 'Liabilities', MORTGAGE: 'Mortgages',
};
const date = new Intl.DateTimeFormat('en-US', {
    month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC',
});

async function fetchSnapshot() {
    const token = location.hash.slice(1);
    history.replaceState(null, '', '/');
    if (!token) throw new Error('Launch link required');
    const response = await fetch('/snapshot', {
        headers: { Authorization: 'Bearer ' + token },
        redirect: 'error',
        cache: 'no-store',
    });
    if (!response.ok) throw new Error('Snapshot unavailable');
    return response.json();
}

function accountList(model, data, filters, refresh) {
    const today = new Date();
    const day = [today.getFullYear(), today.getMonth() + 1, today.getDate()]
        .map(n => String(n).padStart(2, '0')).join('-');
    const balances = cashAt(data, day);
    const accountIndex = data.positions.columns.indexOf('account_id');
    const investments = new Set(data.positions.rows.map(row => row[accountIndex]));
    const groups = new Map();
    const accounts = Array.from(model.accounts.values());
    accounts.sort((a, b) => (a.name || '').localeCompare(b.name || ''));
    for (const account of accounts) {
        const name = types[account.type] || account.type || 'Other';
        if (!groups.has(name)) groups.set(name, []);
        groups.get(name).push(account);
    }
    const groupNames = [...groups.keys()].sort((a, b) => a.localeCompare(b));
    const toggle = open => {
        $('workspace').classList.toggle('drawer', open);
        if (open) $('hide').focus();
        else $('show').focus();
    };
    $('show').onclick = () => toggle(true);
    $('hide').onclick = () => toggle(false);
    document.addEventListener('keydown', event => {
        if (event.key === 'Escape' && $('workspace').classList.contains('drawer')) toggle(false);
    });
    function choose(account) {
        filters.account = account?.id;
        $('title').textContent = account?.name || 'Register';
        $('all').setAttribute('aria-pressed', String(!account));
        for (const button of $('groups').querySelectorAll('button')) {
            button.setAttribute('aria-pressed', String(button.dataset.id === filters.account));
        }
        if ($('workspace').classList.contains('drawer')) toggle(false);
        refresh();
    }
    function render() {
        filters.closed = $('closed').checked;
        filters.inactive = $('inactive').checked;
        $('groups').replaceChildren();
        let count = 0;
        for (const name of groupNames) {
            const group = groups.get(name).filter(a => isVisible(a, filters));
            if (!group.length) continue;
            count += group.length;
            const title = document.createElement('h2');
            title.textContent = name;
            $('groups').append(title);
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
                $('groups').append(button);
            }
        }
        $('account-count').textContent = count;
        const selected = model.accounts.get(filters.account);
        choose(isVisible(selected, filters) ? selected : null);
    }
    $('all').onclick = () => choose(null);
    $('closed').onchange = $('inactive').onchange = render;
    render();
}

function register(model, data) {
    const show = inspector(model);
    reconciliation(data, model, show);
    const range = document.createElement('span');
    const rows = Array.from(model.register.values(), (row, index) => [
        row.id, model.register.size - index, row.title, row.category,
        row.account?.name || 'Unknown account', row.rank,
    ]);
    const filters = {};
    const columns = [
        {key:'id', hidden:true},
        {key:'date', label:'Date', type:'number', formatter: (_, [id]) => {
            const day = model.register.get(id).entered_date;
            return day ? date.format(new Date(day)) : '—';
        }},
        {key:'payee', label:'Payee / action', renderCell(cell, label, [id]) {
            const row = model.register.get(id);
            const button = document.createElement('button');
            button.dataset.id = id;
            button.textContent = label;
            cell.append(button);
            if (row.subtitle) {
                const memo = document.createElement('small');
                memo.textContent = row.subtitle;
                cell.append(memo);
            }
        }},
        {key:'category', label:'Category'},
        {key:'account', label:'Account'},
        {key:'amount', label:'Amount', type:'number', renderCell(cell, _, [id]) {
            const row = model.register.get(id);
            const currency = document.createElement('small');
            currency.textContent = row.currency || '—';
            if (row.amount && !row.amount.startsWith('-') && /[1-9]/.test(row.amount)) {
                cell.classList.add('credit');
            }
            cell.append(amountText(row.amount), ' ', currency);
        }},
    ];
    const table = new window.SortableTable({
        container: $('register'), columns, data: rows, rowsPerPage: 50,
        sort: {column:'date', ascending:false},
        controlsStart: range, emptyMessage:'No matching transactions',
        onPageChange: update, onSort: update,
    });
    const wrapper = document.querySelector('.sortable-table-wrapper');
    function update() {
        wrapper.scrollTop = 0;
        const first = (table.currentPage - 1) * table.rowsPerPage;
        const total = table.data.length;
        range.textContent = total
            ? number(first + 1) + '–' + number(Math.min(first + table.rowsPerPage, total)) + ' of ' + number(total)
            : '0 transactions';
        for (const th of $('register').querySelectorAll('th')) {
            th.setAttribute('aria-sort', th.dataset.column !== table.currentSort.column
                ? 'none' : table.currentSort.ascending ? 'ascending' : 'descending');
        }
    }
    const labels = {first:'First page', prev:'Previous page', next:'Next page', last:'Last page'};
    for (const button of $('register').querySelectorAll('button[data-action]')) {
        button.setAttribute('aria-label', labels[button.dataset.action]);
    }
    for (const th of $('register').querySelectorAll('th')) {
        th.tabIndex = 0;
        th.onkeydown = e => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                th.click();
            }
        };
    }
    $('register').querySelector('tbody').onclick = e => {
        const button = e.target.closest('tr')?.querySelector('button[data-id]');
        if (button) show(button.dataset.id);
    };
    function refresh() {
        filters.query = $('query').value;
        filters.from = $('from').value;
        filters.to = $('to').value;
        $('reset').disabled = !(filters.query || filters.from || filters.to);
        const error = $('query-error');
        let test;
        try {
            test = compileQuery(filters.query);
            error.textContent = '';
        } catch (e) {
            if (!(e instanceof SyntaxError)) throw e;
            error.textContent = e.message;
            test = () => false;
        }
        error.hidden = !error.textContent;
        $('query').setAttribute('aria-invalid', String(!error.hidden));
        table.filter(([id]) => matches(model.register.get(id), filters, test));
        $('summary').textContent = number(table.data.length) +
            (table.data.length === 1 ? ' transaction' : ' transactions');
        update();
    }
    for (const id of ['query', 'from', 'to']) $(id).oninput = refresh;
    $('reset').onclick = () => {
        for (const id of ['query', 'from', 'to']) $(id).value = '';
        refresh();
        $('query').focus();
    };
    document.addEventListener('keydown', event => {
        if (event.key === '/' && !document.querySelector('dialog[open]') && event.target.tagName !== 'INPUT') {
            event.preventDefault();
            $('query').focus();
        }
    });
    accountList(model, data, filters, refresh);
}

try {
    const data = await fetchSnapshot();
    if (data) register(buildModel(data), data);
    else {
        $('welcome').hidden = false;
        for (const id of ['filters', 'register', 'accounts', 'checks', 'reconcile', 'show']) $(id).hidden = true;
    }
    $('status').hidden = true;
    $('workspace').hidden = false;
} catch (error) {
    $('status').textContent = 'Could not load the register. Reopen the private launch link or run q2 again.';
}
