import { amountText, securityParts } from './model.mjs';

function records(data, key) {
    const {columns, rows} = data[key];
    return rows.map(row => {
        const record = {};
        columns.forEach((name, i) => { record[name] = row[i]; });
        return record;
    });
}

function latest(data, key, id, date) {
    const result = new Map();
    for (const row of records(data, key)) {
        if (row.date <= date) result.set(row[id], row);
    }
    return result;
}

// Python produces dated states. Selecting a cutoff requires no financial arithmetic.
export function cashAt(data, date) {
    return latest(data, 'cash_history', 'account_id', date);
}

export function datedView(data, date) {
    const cash = cashAt(data, date);
    return {
        date,
        cash: records(data, 'accounts').map(a => ({
            account_id: a.id, currency: a.currency, amount: null, posting_gaps: 0, count: 0,
            ...cash.get(a.id),
        })),
        holdings: [...latest(data, 'position_history', 'position_id', date).values()],
        lots: [...latest(data, 'lot_history', 'lot_id', date).values()],
        observations: records(data, 'observations').filter(o => o.date === date),
        findings: records(data, 'findings').filter(f => f.date <= date),
    };
}

const labels = {
    exact:'Exact', precision:'Report precision', difference:'Difference', missing:'Missing',
    currency:'Currency mismatch', conflict:'Conflict', context:'Context', ambiguous:'Ambiguous',
    unmapped:'Unmapped', units:'Units', basis:'Basis', cash:'Cash', closing:'Statement closing',
    available:'Available cash', institution:'Institution', report:'Report',
    unit_mismatch:'Register and lot units disagree', opening_mismatch:'Opening lot mismatch',
    latest_mismatch:'Latest lot mismatch', position_mismatch:'Position snapshot mismatch',
    ambiguous_order:'Uncertain same-day order', missing_position:'Missing position',
    unknown_action:'Unknown action', split_review:'Review split', discontinuity:'Lot history gap',
    incomplete_lot:'Incomplete lot values', placeholder:'Placeholder adjustment',
    uncertain_units:'Uncertain unit movement', change_link:'Check lot change link',
    missing_date:'Missing date', missing_amount:'Missing amount',
};

function el(tag, text, className) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
}

function detail(label, text) {
    const node = el('details');
    const summary = el('summary', label);
    if (text) summary.append(el('strong', text));
    node.append(summary);
    return node;
}

export function reconciliation(data, model, show) {
    const dialog = document.querySelector('#reconciliation');
    const day = document.querySelector('#as-of');
    const select = document.querySelector('#reference-date');
    const content = document.querySelector('#results');
    const positions = new Map(records(data, 'positions').map(p => [p.id,p]));
    const refs = records(data, 'observations');
    const byDate = new Map();
    for (const {date, status} of refs) {
        if (!byDate.has(date)) byDate.set(date, {difference:0, conflict:0});
        if (status === 'difference' || status === 'conflict') byDate.get(date)[status]++;
    }
    const dates = [...byDate.keys()].sort().reverse();
    for (const date of dates) {
        const parts = [date];
        for (const [name, n] of Object.entries(byDate.get(date))) {
            if (n) parts.push(n + ' ' + name + (n === 1 ? '' : 's'));
        }
        select.add(new Option(parts.join(' · '), date));
    }
    select.disabled = !dates.length;
    const register = [...model.register.values()];
    const accounts = new Map();
    for (const t of register) {
        if (!accounts.has(t.account_id)) accounts.set(t.account_id, []);
        accounts.get(t.account_id).push(t);
    }
    day.value = register.find(t => t.entered_date)?.entered_date || dates[0] || '';
    const name = id => model.accounts.get(id)?.name || 'Unmapped account';
    const security = id => {
        const {name,ticker} = securityParts(positions.get(id));
        return name || ticker || 'Unmapped security';
    };

    function transaction(t) {
        const button = el('button', [t.entered_date || 'Undated', t.title, amountText(t.amount),
            t.currency].join(' · '), 'link');
        button.dataset.transaction = t.id;
        button.onclick = () => show(t.id);
        return button;
    }

    function movements(parent, account, position, since) {
        const items = (accounts.get(account) || []).filter(t => t.entered_date &&
            (!position || position === t.position_id) && t.entered_date <= day.value &&
            (!since || t.entered_date > since));
        const list = detail(since ? 'Activity since ' + since : 'Contributing transactions', String(items.length));
        let index = 0;
        const more = el('button', 'Show more', 'link');
        function appendPage() {
            more.remove();
            for (const t of items.slice(index, index + 50)) list.append(transaction(t));
            index += 50;
            if (index < items.length) list.append(more);
        }
        more.onclick = appendPage;
        list.ontoggle = () => { if (list.open && !index) appendPage(); };
        parent.append(list);
    }

    function references(result) {
        content.append(el('h3', 'Dated comparisons'));
        content.append(el('p', 'Compare Q2’s cash balances, units and cost basis with statements or reports for the selected date. This leaves transaction status unchanged.'));
        if (!result.observations.length) {
            content.append(el('p', dates.length ? 'No dated references at this cutoff.'
                : 'No dated references loaded. Reader exports omit institution evidence.'));
            return;
        }
        const groups = new Map();
        for (const o of result.observations) {
            const key = labels[o.source] + ' · ' + labels[o.measure];
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(o);
        }
        for (const [key, group] of groups) {
            const matched = group.filter(o => ['exact','precision'].includes(o.status)).length;
            content.append(el('h4', key + ' · ' + matched + ' of ' + group.length + ' agree'));
            for (const o of group) {
                const label = name(o.account_id) + (o.position_id ? ' / ' + security(o.position_id) : '');
                const row = detail(label, labels[o.status]);
                row.className = o.status;
                const fmt = value => amountText(value, o.measure === 'units' ? 0 : 2);
                row.append(el('p', [o.source_key, o.date, o.currency || 'units'].join(' · ')),
                    el('p', 'Calculated ' + fmt(o.calculated) + '  /  Reference ' + fmt(o.value) +
                        '  /  Difference ' + fmt(o.delta), 'figures'));
                if (o.reason) row.append(el('p', o.reason));
                const previous = refs.filter(r => r.account_id === o.account_id &&
                    r.position_id === o.position_id && r.measure === o.measure &&
                    r.currency === o.currency && r.source === o.source && r.date < o.date &&
                    ['exact','precision','difference'].includes(r.status))
                    .map(r => r.date).sort().at(-1);
                if (o.status !== 'unmapped') {
                    movements(row, o.account_id, o.position_id, previous);
                }
                content.append(row);
            }
        }
    }

    function balances(result) {
        content.append(el('h3', 'Accounts · ' + result.cash.length));
        const currencies = [...new Set(result.cash.map(r => r.currency))].sort();
        for (const currency of currencies) {
            content.append(el('h4', currency || 'Unspecified currency'));
            for (const c of result.cash.filter(c => c.currency === currency)) {
                const id = c.account_id;
                const row = detail(name(id), 'Cash  ' + amountText(c.amount) + ' ' + (currency || ''));
                row.dataset.account = id;
                const account = model.accounts.get(id);
                const flags = [account.closed ? 'Closed' : account.active === 0 ? 'Inactive' : 'Active',
                    c.count + ' transactions', c.posting_gaps + ' posting gaps'];
                if (!result.observations.some(o => o.account_id === id && o.measure === 'cash')) {
                    flags.push('No cash reference');
                }
                row.append(el('p', flags.join(' · ')));
                for (const h of result.holdings.filter(h => h.account_id === id)) {
                    const pid = h.position_id;
                    const position = detail(security(pid), h.uncertain ? 'Review' : amountText(h.units, 0) + ' units');
                    position.dataset.position = pid;
                    position.append(el('p', 'Lot units ' + amountText(h.units,0) + '  /  Register units ' +
                        amountText(h.register_units,0) + '  /  Basis ' + amountText(h.cost_basis) + ' ' + currency));
                    for (const lot of result.lots.filter(l => l.position_id === pid)) {
                        const line = el('p', 'Lot #' + lot.lot_id + ' · ' + amountText(lot.units,0) +
                            ' units · basis ' + amountText(lot.cost_basis));
                        position.append(line);
                    }
                    movements(position, id, pid);
                    row.append(position);
                }
                movements(row, id);
                content.append(row);
            }
        }
    }

    function refresh() {
        select.value = dates.includes(day.value) ? day.value : '';
        const result = datedView(data, day.value);
        content.replaceChildren();
        if (!day.value) {
            content.append(el('p', 'Select a date to inspect the register.'));
            return;
        }
        references(result);
        const issues = detail('Review through ' + day.value, String(result.findings.length));
        for (const f of result.findings) {
            const row = el('div');
            row.append(el('p', [labels[f.code], f.date, name(f.account_id),
                f.position_id && security(f.position_id), f.lot_id && 'Lot #' + f.lot_id].filter(Boolean).join(' · ')));
            if (model.register.has(f.transaction_id)) row.append(transaction(model.register.get(f.transaction_id)));
            issues.append(row);
        }
        content.append(issues);
        balances(result);
        content.scrollTop = 0;
    }

    day.onchange = refresh;
    select.onchange = () => { if (select.value) { day.value = select.value; refresh(); } };
    document.querySelector('#reconcile').onclick = () => { refresh(); dialog.showModal(); };
    dialog.querySelector('button').onclick = () => dialog.close();
    return (cutoff, id, pid) => {
        day.value = cutoff;
        refresh();
        dialog.showModal();
        const account = content.querySelector('[data-account="' + id + '"]');
        const position = account.querySelector('[data-position="' + pid + '"]');
        account.open = true;
        if (position) position.open = true;
        (position || account).scrollIntoView({block:'start'});
    };
}
