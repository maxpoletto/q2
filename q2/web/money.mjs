// [numerator, denominator] stays exact through currency conversion and addition.
export function decimal(text) {
    const [whole, fraction = ''] = text.split('.');
    return [BigInt(whole + fraction), 10n ** BigInt(fraction.length)];
}

export const multiply = ([a,b], [c,d]) => [a*c,b*d];
const add = ([a,b], [c,d]) => b === d ? [a+c,b] : [a*d+c*b,b*d];
const equal = ([a,b], [c,d]) => a*d === c*b;

export function rounded([n,d], places) {
    const magnitude = (n < 0n ? -n : n) * 10n ** BigInt(places);
    let ticks = magnitude / d;
    const remainder = magnitude % d * 2n;
    if (remainder > d || (remainder === d && ticks % 2n)) ticks++;
    const digits = ticks.toString().padStart(places + 1, '0');
    return (n < 0n && ticks ? '-' : '') +
        (places ? digits.slice(0,-places) + '.' + digits.slice(-places) : digits);
}

export function places(currency) {
    if (!/^[A-Z]{3}$/.test(currency)) return 2;
    return new Intl.NumberFormat('en', {style:'currency',currency}).resolvedOptions().maximumFractionDigits;
}

// Build both directions for each day. Never stitch together different dates.
export function ratesAt(rows, cutoff) {
    const days = new Map();
    for (const [day,from,to,text,source] of rows) {
        if (!day || day > cutoff || !from || !to || from === to || !text) continue;
        const [n,d] = decimal(text);
        if (n <= 0n) continue;
        if (!days.has(day)) days.set(day, new Map());
        const pairs = days.get(day);
        function put(base, quote, value) {
            if (!pairs.has(base)) pairs.set(base,new Map());
            const targets = pairs.get(base);
            const previous = targets.get(quote);
            const priority = {Manual:3, ECB:2, Quicken:1}[source];
            if (!previous || previous.priority < priority) {
                targets.set(quote,{day,source,value,priority});
            } else if (previous.priority === priority && !equal(value,previous.value)) {
                previous.conflict = true;
            }
        }
        put(from,to,[n,d]);
        put(to,from,[d,n]);
    }
    const dates = [...days.keys()].sort().reverse();
    return (from,to) => {
        if (from === to) return {value:[1n,1n]};
        for (const day of dates) {
            const pairs = days.get(day);
            const first = pairs.get(from);
            if (!first) continue;
            if (first.has(to)) return first.get(to);
            let result;
            for (const [via,a] of first) {
                const b = pairs.get(via)?.get(to);
                if (!b) continue;
                const value = multiply(a.value,b.value);
                if (a.conflict || b.conflict || (result && !equal(result.value,value))) {
                    return {day,conflict:true};
                }
                const source = a.source === b.source ? a.source : a.source + ' / ' + b.source;
                result = {day,source,value,via};
            }
            if (result) return result;
        }
        return null;
    };
}

export function totals(accounts, cash, target, rates) {
    const sums = new Map();
    const missing = [];
    for (const account of accounts) {
        const currency = account.currency || '—';
        if (!sums.has(currency)) sums.set(currency,null);
        const balance = cash.get(account.id);
        const amount = balance?.value?.map(BigInt) ?? (balance?.amount != null && decimal(balance.amount));
        if (!amount || !account.currency) missing.push(account);
        else sums.set(currency,add(sums.get(currency) || [0n,1n],amount));
    }
    const lines = [], details = [];
    let total = null;
    for (const currency of [...sums.keys()].sort()) {
        const sum = sums.get(currency);
        const text = sum && rounded(sum,places(currency));
        const rate = target && sum ? rates(currency,target) : null;
        details.push({currency,text,rate});
        if (rate && !rate.conflict) {
            total = add(total || [0n,1n],multiply(sum,rate.value));
        } else if (!target || sum) lines.push([currency,text]);
    }
    const incomplete = Boolean(missing.length || (target && lines.length));
    if (target && accounts.length) lines.unshift([target,total && rounded(total,places(target))]);
    const stale = accounts.some(a => cash.get(a.id)?.stale);
    return {lines,details,missing,incomplete,stale};
}
