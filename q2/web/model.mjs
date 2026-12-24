import { compileQuery, normalize } from './search.mjs';
import { places, rounded } from './money.mjs';

export function securityParts({name,ticker} = {}) {
    // Some funds repeat a QCSGUID in both the symbol and the display name.
    if (/^[0-9a-f]{32}$/i.test(ticker)) {
        const suffix = '(' + ticker + ')';
        if (name?.endsWith(suffix)) name = name.slice(0,-suffix.length).trimEnd();
        ticker = '';
    }
    return {name,ticker};
}

export function catalogLabels(securities) {
    const labels = {};
    const counts = new Map();
    for (const [id,s] of Object.entries(securities)) {
        const {name,ticker} = securityParts(s);
        const label = [ticker!==name && ticker,name || (!ticker && 'Unnamed security'),s.currency]
            .filter(Boolean).join(' · ');
        labels[id] = label;
        counts.set(label,(counts.get(label) || 0)+1);
    }
    const duplicates = new Map();
    for (const [id,label] of Object.entries(labels)) {
        const {oldest,newest} = securities[id];
        if (counts.get(label)>1 && oldest) {
            labels[id] += ' · '+oldest+(newest!==oldest ? ' – '+newest : '');
        }
        duplicates.set(labels[id],(duplicates.get(labels[id]) || 0)+1);
    }
    for (const id of Object.keys(labels)) {
        if (duplicates.get(labels[id])>1) labels[id] += ' · #'+id;
    }
    return labels;
}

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

export function balanceText(value, currency) {
    return value ? amountText(rounded(value.map(BigInt),places(currency)),0) : '—';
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
    const model = {checks: {...data.checks, reviewed:[]}, reviewed:new Set()};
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
    for (const [id] of data.opening_balances?.rows || []) model.entries.get(id).opening_balance = true;
    for (const entry of model.entries.values()) {
        model.register.get(entry.transaction_id)?.entries.push(entry);
    }
    for (const change of model.changes.values()) {
        model.register.get(change.transaction_id)?.changes.push(change);
    }
    for (const row of rows) {
        row.title = row.investment_action || (row.investment_code != null
            ? 'Action ' + row.investment_code : row.payee || row.action || row.note || 'No payee');
        const {name,ticker} = securityParts({name:row.security,ticker:row.ticker});
        row.security = name;
        row.ticker = ticker;
        row.subtitle = name || (row.note !== row.title && row.note) || row.fi_note || '';
        row.category = row.entries.length > 1 ? 'Split · ' + row.entries.length
            : row.entries[0]?.opening_balance ? 'Opening balance'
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
        entry.opening_balance = false;
        entry.transfer_status = 'paired';
        entry.other_transaction_id = transaction;
        entry.other_account_id = model.register.get(transaction).account_id;
    }
    for (const [a,b] of data.settings.links) {
        attach(a,b);
        attach(b,a);
    }
    model.checks.paired = data.checks.paired + data.settings.links.length;
    model.reviewed = new Set(data.settings.reviewed);
    model.checks.reviewed = [];
    for (const kind of ['account_only','unresolved']) {
        model.checks[kind] = data.checks[kind].filter(item => {
            const [id] = item;
            if (model.entries.get(id)?.manual) return false;
            if (!model.reviewed.has(id)) return true;
            model.checks.reviewed.push(item);
            return false;
        });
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
