// Parse the query once per input change. Never evaluate user-supplied code or regexes.
const fields = ['payee', 'category', 'account', 'date', 'amount'];

export function normalize(text) {
    return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim();
}

const compare = {
    '=': (a, b) => a === b,
    '>': (a, b) => a > b,
    '<': (a, b) => a < b,
    '>=': (a, b) => a >= b,
    '<=': (a, b) => a <= b,
};

function dateTest(value, op) {
    if (/^\d{4}$/.test(value) && value !== '0000') {
        return row => Boolean(row.entered_date) && compare[op](row.entered_date.slice(0, 4), value);
    }
    const slash = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(value);
    const day = slash ? [slash[3], slash[1].padStart(2, '0'), slash[2].padStart(2, '0')].join('-') : value;
    const parsed = new Date(day + 'T00:00:00Z');
    if (!/^\d{4}-\d\d-\d\d$/.test(day) || day.startsWith('0000') ||
        isNaN(parsed.getTime()) || parsed.toISOString().slice(0, 10) !== day) {
        throw new SyntaxError('Use a year or a valid date in M/D/YYYY or YYYY-MM-DD format.');
    }
    return row => Boolean(row.entered_date) && compare[op](row.entered_date, day);
}

function decimal(text) {
    const [whole, fraction = ''] = text.split('.');
    return [BigInt(whole + fraction), 10n ** BigInt(fraction.length)];
}

function amountTest(value, op) {
    const currency = value.match(/[a-z]{3}$/)?.[0];
    const matchesCurrency = row => !currency || row.currency?.toLowerCase() === currency;
    if (currency === value && !op) return matchesCurrency;
    const number = currency ? value.slice(0, -3) : value;
    if (!/^[+-]?(?:\d+|\d*\.\d+)$/.test(number)) {
        throw new SyntaxError('Enter an amount with an optional currency, such as am:<2000eur.');
    }
    const signed = /^[+-]/.test(number);
    const [target, scale] = decimal(number);
    return row => {
        if (!matchesCurrency(row) || row.amount == null) return false;
        const [amount, unit] = decimal(row.amount);
        const actual = signed || amount >= 0n ? amount : -amount;
        return compare[op || '='](actual * scale, target * unit);
    };
}

function term(token) {
    const prefix = /^([a-z]+):/.exec(token);
    const keys = prefix ? fields.filter(key => key.startsWith(prefix[1])) : [];
    if (keys.length > 1) throw new SyntaxError('Use ac: for account or am: for amount.');
    if (!keys.length) {
        const text = token.replaceAll('"', '');
        return row => row.search.includes(text);
    }
    const key = keys[0];
    const raw = token.slice(prefix[0].length);
    const value = raw.replaceAll('"', '');
    if (!value) throw new SyntaxError('Enter a value for ' + key + '.');
    if (key === 'payee') return row => normalize(row.payee || '').includes(value);
    if (key === 'account') return row => normalize(row.account?.name || '').includes(value);
    if (key === 'category') {
        if (raw === 'split') return row => row.entries.length > 1;
        return row => row.entries.some(e => normalize(e.category || '').includes(value));
    }
    const op = value.match(/^(?:[<>]=?|=)/)?.[0] || '';
    const operand = value.slice(op.length);
    return key === 'date' ? dateTest(operand, op || '=') : amountTest(operand, op);
}

export function compileQuery(query) {
    const text = normalize(query).replaceAll('−', '-');
    if (text.split('"').length % 2 === 0) throw new SyntaxError('Close the quoted phrase.');
    const tests = (text.match(/(?:[^\s"]|"[^"]*")+/g) || []).map(term);
    return row => tests.every(test => test(row));
}
