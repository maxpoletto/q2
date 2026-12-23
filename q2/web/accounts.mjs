import {cashAt} from './reconciliation.mjs';
import {amountText, isVisible} from './model.mjs';
import {ratesAt, rounded, totals, places} from './money.mjs';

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

function defaultGroup(account) {
    if (/^(RETIREMENT|DEFERREDCOMPRETIREMENT)/.test(account.type)) return 'Retirement accounts';
    return types[account.type] || account.type || 'Other';
}

function summary(result) {
    const block = document.createElement('div');
    block.className = 'subtotal';
    for (const [currency,text] of result.lines) {
        const amount = document.createElement('div');
        amount.textContent = amountText(text,0) + ' ' + currency;
        block.append(amount);
    }
    if (result.incomplete || result.stale) {
        const marker = document.createElement('small');
        marker.className = 'attention';
        marker.textContent = result.incomplete ? 'Incomplete' : 'Stale';
        block.append(marker);
    }
    return block;
}

function breakdown(result, target, day) {
    const root = $('breakdown');
    root.replaceChildren();
    function line(text, tag = 'p') {
        const row = document.createElement(tag);
        row.textContent = text;
        root.append(row);
    }
    line('Balances through ' + day, 'strong');
    for (const {currency,text,rate} of result.details) {
        line(amountText(text,0) + ' ' + currency);
        if (!target || currency === target || !text) continue;
        if (!rate || rate.conflict) {
            line((rate ? 'Conflicting rates' : 'No rate') + ' · Excluded from ' + target + ' total', 'small');
        } else {
            line('1 ' + currency + ' = ' + rounded(rate.value,8) + ' ' + target +
                (rate.via ? ' via ' + rate.via : '') + ' · ' + rate.source + ' · ' + rate.day, 'small');
        }
    }
    if (result.missing.length) {
        line('Missing balances', 'strong');
        for (const account of result.missing) line(account.name || 'Unnamed account');
    }
}

export function readOnlyMessage(data) {
    return data.settings?.version === 1
        ? 'To edit a copy, run q2 upgrade original.q2 working.q2 and open working.q2.'
        : 'To edit a copy, run q2 import source.quickenbackup working.q2 with your source file and open working.q2.';
}

function accountEditor(model, data, filters, edit) {
    const dialog = $('account-editor');
    const name = $('account-name');
    const group = $('account-group');
    const custom = $('new-group');
    const message = $('account-message');
    const form = dialog.querySelector('form');
    const editable = data.settings?.version >= 2;
    const close = dialog.querySelector('.panel-header button');
    close.onclick = $('cancel-account').onclick = () => dialog.close();
    name.disabled = group.disabled = $('save-account').hidden = $('defaults').hidden = !editable;
    group.onchange = () => {
        custom.required = group.selectedIndex === group.length - 1;
        custom.parentElement.hidden = !custom.required;
    };
    let groups, account;
    function fill(label, value) {
        name.value = label || '';
        group.value = value;
        custom.value = '';
        message.textContent = editable ? '' : readOnlyMessage(data);
        group.onchange();
    }
    $('account-settings').onclick = () => {
        account = model.accounts.get(filters.account);
        groups = new Set([...Object.values(types),'Retirement accounts',...(data.settings?.groups || [])]);
        for (const a of model.accounts.values()) groups.add(defaultGroup(a));
        group.replaceChildren(...[...groups].sort().map(g => new Option(g,g)),new Option('New group…',''));
        fill(account.name,account.group || defaultGroup(account));
        $('account-info').textContent = [account.original,account.type,account.currency,'#' + account.id]
            .filter(Boolean).join(' · ');
        dialog.showModal();
    };
    $('defaults').onclick = () => fill(account.original,defaultGroup(account));
    dialog.oncancel = e => { if ($('save-account').disabled) e.preventDefault(); };
    form.onsubmit = async event => {
        event.preventDefault();
        if (!editable || $('save-account').disabled) return;
        const label = name.value.trim();
        const value = group.value || custom.value.trim();
        if (!label || !value) {
            message.textContent = 'Enter a name and group.';
            return;
        }
        if (!group.value && [...groups].some(g => g.toLowerCase() === value.toLowerCase())) {
            message.textContent = 'This group already exists. Select it from the list.';
            return;
        }
        for (const field of form.elements) field.disabled = true;
        try {
            await edit('account',{account:account.id,name:label === account.original ? null : label,
                group:value === defaultGroup(account) ? null : value});
            dialog.close();
        } catch (error) {
            message.textContent = error.message;
        } finally {
            for (const field of form.elements) field.disabled = false;
        }
    };
}

export function accountList(model, data, filters, refresh, edit, query) {
    accountEditor(model,data,filters,edit);
    function localDay() {
        const today = new Date();
        return [today.getFullYear(), today.getMonth() + 1, today.getDate()]
            .map(n => String(n).padStart(2, '0')).join('-');
    }
    let day = localDay();
    let cash = cashAt(data, day);
    let balances = cash, request = 0;
    const mode = $('balance-mode');
    const info = $('balance-info');
    const cashText = info.textContent;
    async function updateValues() {
        const id = ++request;
        if (mode.value === 'value') {
            info.textContent = 'Calculating account values…';
            try {
                const result = await query('balances',{day});
                if (id !== request) return;
                balances = new Map(Object.entries(result.accounts));
                info.textContent = 'Cash plus holdings. Click a balance to inspect it. Incomplete accounts are excluded. Stale prices or rates are over seven days old.';
            } catch {
                if (id !== request) return;
                mode.value = 'cash';
                info.textContent = 'Valuation unavailable. Showing cash only.';
                balances = cash;
            }
        } else {
            balances = cash;
            info.textContent = cashText;
        }
        remember('q2.balances',mode.value);
        const scroll = $('groups').scrollTop;
        const focus = $('groups').contains(document.activeElement) ? document.activeElement.dataset : null;
        render(false);
        $('groups').scrollTop = scroll;
        if (focus) {
            const buttons = [...$('groups').querySelectorAll('button')];
            buttons.find(b=>b.dataset.id===focus.id && b.dataset.group===focus.group)?.focus({preventScroll:true});
        }
    }
    mode.onchange = updateValues;
    const reporting = $('reporting');
    const currencies = new Set([...model.accounts.values()].map(a => a.currency).filter(Boolean));
    for (const code of [...currencies].sort()) reporting.add(new Option(code,code));
    const preferred = preference('q2.currency', '');
    reporting.value = currencies.has(preferred) ? preferred : '';
    let rates, history = [];
    function updateRates() {
        const stored = new Set(history.map(row=>row[0]+row[2]));
        const saved = (data.settings?.rates || []).filter(row=>!stored.has(row[0]+row[2]));
        const rows = data.quotes.rows.concat(saved,history);
        rates = ratesAt(rows,day);
    }
    updateRates();
    function rollover() {
        const now = localDay();
        if (day===now) return;
        day = now;
        cash = cashAt(data, day);
        updateRates();
        updateValues();
    }
    document.addEventListener('visibilitychange',rollover);
    setInterval(rollover,60000);
    const sum = accounts => totals(accounts,balances,reporting.value,rates);
    $('refresh-rates').onclick = async () => {
        const status = $('rate-status');
        $('refresh-rates').disabled = true;
        status.textContent = 'Requesting rates…';
        try {
            await edit('rates',{});
            status.textContent = 'Latest ECB publication in Q2 · ' + data.settings.rates.at(-1)[0];
        } catch (error) {
            status.textContent = error.message;
        } finally {
            $('refresh-rates').disabled = false;
        }
    };
    $('totals-settings').onclick = () => $('totals').showModal();
    $('totals').querySelector('button').onclick = () => $('totals').close();
    reporting.onchange = () => {
        remember('q2.currency', reporting.value);
        render(false);
    };
    $('include-all').onclick = () => {
        $('closed').checked = $('inactive').checked = true;
        render();
    };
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
    function choose(account, update = true) {
        filters.account = account?.id;
        $('account-settings').hidden = !account;
        $('view-balance').hidden = !account;
        $('title').textContent = account?.name || 'Register';
        $('all').setAttribute('aria-pressed', String(!account));
        for (const button of $('groups').querySelectorAll('button[data-id]')) {
            button.setAttribute('aria-pressed', String(button.dataset.id === filters.account));
        }
        for (const header of $('groups').querySelectorAll('.disclosure')) {
            header.classList.toggle('contains-selection', header.nextElementSibling.contains(selected()));
        }
        if (update) refresh();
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
    function select(account) {
        if ($('workspace').classList.contains('drawer')) toggle(false);
        choose(account);
    }
    function render(update = true) {
        filters.closed = $('closed').checked;
        filters.inactive = $('inactive').checked;
        $('groups').replaceChildren();
        const groups = new Map();
        const accounts = [...model.accounts.values()].filter(a => isVisible(a, filters));
        const all = sum(accounts);
        const label = document.createElement('div');
        label.textContent = balances === cash ? 'Cash' : 'Value';
        const dates = new Set(all.details.filter(d => d.rate?.value && d.rate.day).map(d => d.rate.day));
        if (dates.size) {
            const date = document.createElement('small');
            date.textContent = (dates.size > 1 ? 'FX from ' : 'FX · ') + [...dates].sort()[0];
            label.append(date);
        }
        $('grand').replaceChildren(label,summary(all));
        $('grand').hidden = !accounts.length;
        breakdown(all,reporting.value,day);
        $('include-all').disabled = filters.closed && filters.inactive;
        accounts.sort((a,b) => (a.name || '').localeCompare(b.name || ''));
        for (const account of accounts) {
            const name = account.group || defaultGroup(account);
            if (!groups.has(name)) groups.set(name, []);
            groups.get(name).push(account);
        }
        for (const name of [...groups.keys()].sort((a,b) => a.localeCompare(b))) {
            const group = groups.get(name);
            const header = document.createElement('button');
            header.className = 'disclosure';
            header.dataset.group = name;
            const label = document.createElement('div');
            label.textContent = name;
            header.append(label,summary(sum(group)));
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
                const entry = balances.get(account.id);
                const amount = balances === cash ? amountText(entry?.amount) :
                    entry?.value ? amountText(rounded(entry.value.map(BigInt),places(account.currency)),0) : '—';
                const cashOnly = investments.has(account.id) ||
                    /^(BROKERAGE|RETIREMENT|DEFERREDCOMP|MUTUALFUND)/.test(account.type);
                const currency = document.createElement('small');
                name.textContent = account.name || 'Unnamed account';
                label.append(name);
                const prefix = balances === cash ? (cashOnly ? 'Cash · ' : '') :
                    !entry?.value ? 'Incomplete · ' : entry.stale ? 'Stale · ' : '';
                currency.textContent = prefix + (account.currency || '—');
                if (balances !== cash) {
                    balance.classList.add('inspect');
                    balance.title = 'View balance';
                    balance.onclick = event => {
                        event.stopPropagation();
                        inspect(account.id);
                    };
                }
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
                button.onclick = () => select(account);
                members.append(button);
            }
        }
        $('account-count').textContent = accounts.length;
        const selected = model.accounts.get(filters.account);
        choose(isVisible(selected, filters) ? selected : null, update);
    }
    $('all').onclick = () => select(null);
    let inspect;
    $('view-balance').onclick = () => inspect(filters.account);
    $('closed').onchange = $('inactive').onchange = render;
    render();
    if (preference('q2.balances','cash') === 'value') {
        mode.value = 'value';
        updateValues();
    }
    return {
        toggle, reveal, render,
        get day() { return day; },
        onInspect(fn) { inspect = fn; },
        refreshRates(rows=history) {
            history = rows;
            updateRates();
            return updateValues();
        },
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
