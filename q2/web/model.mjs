import { compileQuery, normalize } from './search.mjs';

// Only the integer rank reaches SortableTable's number comparator.
export function amountRanks(values) {
    const parts = [...new Set(values)].filter(value => value != null)
        .map(value => [value, ...value.split('.')]);
    let scale = 0;
    for (const [, , fraction = ''] of parts) scale = Math.max(scale, fraction.length);
    const scaled = parts.map(([value, whole, fraction = '']) =>
        [value, BigInt(whole + fraction.padEnd(scale, '0'))]);
    scaled.sort((a, b) => a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0);
    const ranks = new Map([[null, 0]]);
    let previous;
    let rank = 0;
    for (const [value, integer] of scaled) {
        if (previous !== integer) rank++;
        previous = integer;
        ranks.set(value, rank);
    }
    return ranks;
}

export function amountText(value, places = 2) {
    if (value == null) return '—';
    const [whole, fraction = ''] = value.split('.');
    const grouped = whole.replace('-', '−').replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return places || fraction ? grouped + '.' + fraction.padEnd(places, '0') : grouped;
}

export function isVisible(account, filters) {
    if (account?.closed) return Boolean(filters.closed);
    if (account?.active === 0) return Boolean(filters.inactive);
    return true;
}

export function matches(row, filters, test = compileQuery(filters.query || '')) {
    return isVisible(row.account, filters)
        && (!filters.account || row.account_id === filters.account)
        && (!filters.from || row.entered_date >= filters.from)
        && (!filters.to || (row.entered_date && row.entered_date <= filters.to))
        && test(row);
}

function keyed({columns, rows}) {
    const result = new Map();
    for (const values of rows) {
        const record = {};
        for (let i = 0; i < columns.length; i++) record[columns[i]] = values[i];
        result.set(record.id, record);
    }
    return result;
}

export function buildModel(data) {
    const model = {checks: {...data.checks}};
    for (const name of ['accounts', 'register', 'entries', 'lots', 'changes']) {
        model[name] = keyed(data[name]);
    }
    const rows = Array.from(model.register.values());
    const ranks = amountRanks(rows.map(row => row.amount));
    for (const account of model.accounts.values()) account.original = account.name;
    for (const row of rows) {
        row.entries = [];
        row.changes = [];
        row.account = model.accounts.get(row.account_id);
        row.rank = ranks.get(row.amount);
    }
    for (const entry of model.entries.values()) {
        model.register.get(entry.transaction_id)?.entries.push(entry);
    }
    for (const change of model.changes.values()) {
        model.register.get(change.transaction_id)?.changes.push(change);
    }
    for (const row of rows) {
        row.title = row.investment_action || (row.investment_code != null
            ? 'Action ' + row.investment_code : row.payee || row.action || row.note || 'No payee');
        row.subtitle = row.security || (row.note !== row.title && row.note) || row.fi_note || '';
        row.category = row.entries.length > 1 ? 'Split · ' + row.entries.length
            : row.entries[0]?.category?.replaceAll(':', ' › ') || 'Uncategorized';
    }
    applySettings(model, data.settings);
    if (data.settings) applyLinks(model,data);
    return model;
}

export function applyLinks(model,data) {
    // Restore the original reference before overlaying the current manual pairs.
    for (const [entry,original] of model.overrides || []) {
        Object.assign(entry,original);
        delete entry.manual;
    }
    model.overrides = new Map();
    function attach(key,other) {
        const entry = model.entries.get(key);
        const transaction = model.entries.get(other).transaction_id;
        model.overrides.set(entry,{...entry});
        entry.manual = other;
        entry.transfer_status = 'paired';
        entry.other_transaction_id = transaction;
        entry.other_account_id = model.register.get(transaction).account_id;
    }
    for (const [a,b] of data.settings.links) {
        attach(a,b);
        attach(b,a);
    }
    model.checks.paired = data.checks.paired + data.settings.links.length;
    for (const kind of ['account_only','unresolved']) {
        model.checks[kind] = data.checks[kind].filter(([id]) => !model.entries.get(id)?.manual);
    }
}

export function applySettings(model, settings) {
    for (const account of model.accounts.values()) {
        const saved = settings?.accounts[account.id];
        account.name = saved?.name ?? account.original;
        account.group = saved?.group;
    }
    for (const row of model.register.values()) {
        row.search = normalize([row.title, row.payee, row.note, row.fi_note, row.security,
            row.ticker, row.check_number, row.reference, row.account?.name,
            ...row.entries.flatMap(e => [e.category, e.note])].join(' '));
    }
}
