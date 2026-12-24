import {amountText} from './model.mjs';
import {decimal, multiply, ratesAt, rounded} from './money.mjs';
import {normalize} from './search.mjs';
import {readOnlyMessage} from './accounts.mjs';

const abs = n => n < 0n ? -n : n;
const $ = id => document.getElementById(id);

export function candidates(model, source, account, quotes, days=7, tolerance=5) {
    const row = model.register.get(source.transaction_id);
    const target = model.accounts.get(account);
    const matches = [];
    if (!target || row.account_id === account || !source.amount ||
        source.opening_balance || model.reviewed?.has(source.id)) return {matches};
    const from = row.currency, to = target.currency;
    const same = from === to;
    const day = row.entered_date;
    const rate = same ? {value:[1n,1n]} : day && ratesAt(quotes.filter(q => q[0] === day),day)(from,to);
    const [n,d] = decimal(source.amount);
    const expected = rate && !rate.conflict ? multiply([-n,d],rate.value) : null;
    for (const partner of model.register.values()) {
        if (partner.account_id !== account) continue;
        const distance = row.entered_date && partner.entered_date
            ? Math.abs(Date.parse(partner.entered_date) - Date.parse(row.entered_date)) / 86400000
            : Infinity;
        if (distance > days) continue;
        for (const entry of partner.entries) {
            if (entry.transfer_status === 'paired' || entry.amount == null ||
                entry.opening_balance || model.reviewed?.has(entry.id)) continue;
            const [a,b] = decimal(entry.amount);
            if (a*n >= 0n) continue;
            const gap = expected ? abs(a*expected[1] - expected[0]*b) : 0n;
            if (same && gap) continue;
            if (!same && expected && isFinite(tolerance) &&
                    gap * 100n > abs(expected[0])*b*BigInt(tolerance)) continue;
            matches.push({partner,entry,distance,gap,scale:b});
        }
    }
    matches.sort((a,b) => {
        if (a.distance !== b.distance) return a.distance - b.distance;
        const delta = a.gap*b.scale - b.gap*a.scale;
        return delta < 0n ? -1 : delta > 0n ? 1 : 0;
    });
    return {matches,rate,expected};
}

export function unlinkedReference(entry) {
    return !entry.opening_balance && ['account_only','unresolved'].includes(entry.transfer_status);
}

export function transferEditor(model,data,edit,query) {
    const dialog = $('transfer-editor');
    const form = dialog.querySelector('form');
    const account = $('target-account');
    const search = $('target-name');
    const tolerance = $('tolerance');
    const dates = $('window');
    const results = $('candidates');
    const save = $('confirm-transfer');
    const message = $('transfer-message');
    const lookup = $('lookup-rate');
    const editable = data.settings?.version >= 2;
    const canReview = data.settings?.version >= 4;
    const mark = $('review-transfer');
    let source, refresh, busy = false, local = null;
    const destination = () => model.accounts.get(account.value);

    function find() {
        results.replaceChildren();
        mark.hidden = true;
        save.disabled = true;
        const target = destination();
        const row = model.register.get(source.transaction_id);
        const cross = target && row.currency !== target.currency;
        tolerance.parentElement.hidden = !cross;
        const info = $('match-info');
        lookup.hidden = true;
        if (!target) {
            info.textContent = source.other_account_id === row.account_id
                ? 'Quicken names the same account. Choose the other account to search.'
                : 'Choose the other account.';
            return;
        }
        const quotes = data.quotes.rows.concat(local || data.settings?.rates || []);
        const {matches,rate,expected} = candidates(model,source,target.id,quotes,
            dates.value === 'all' ? Infinity : Number(dates.value),
            tolerance.value === 'all' ? Infinity : Number(tolerance.value));
        tolerance.disabled = !expected;
        if (!cross) info.textContent = 'Exact opposing amounts only.';
        else if (!expected) {
            const day = row.entered_date;
            const reason = !day ? 'No transaction date' : rate?.conflict
                ? 'Conflicting rates for ' + day : 'No rate for ' + day;
            info.textContent = reason + '. Showing all opposing amounts in range.';
            lookup.hidden = !day || day < '1999-01-04' || day > new Date().toISOString().slice(0,10)
                || (local || data.settings?.rates)?.some(q => q[0] === day);
        } else {
            info.textContent = 'Estimate ' + amountText(rounded(expected,4)) + ' ' + target.currency +
                ' · 1 ' + row.currency + ' = ' + rounded(rate.value,8) + ' ' + target.currency +
                ' · ' + rate.source + ' · ' + rate.day;
        }
        if (!matches.length) {
            results.textContent = 'No eligible entries. Try a wider range or another account.';
            mark.hidden = !canReview || !unlinkedReference(source);
            return;
        }
        let offset = 0;
        function more() {
            const batch = matches.slice(offset,offset+40);
            for (const {partner,entry} of batch) {
                const label = document.createElement('label');
                const radio = document.createElement('input');
                radio.type = 'radio';
                radio.name = 'candidate';
                radio.value = entry.id;
                radio.onchange = () => { save.disabled = !editable; };
                const description = document.createElement('div');
                description.textContent = [partner.entered_date || 'Undated',partner.title,
                    amountText(entry.amount) + ' ' + partner.currency].join(' · ');
                const detail = document.createElement('small');
                detail.textContent = [entry.category,entry.note || partner.note,
                    partner.entries.length > 1 ? 'Split' : '', 'Entry #' + entry.id].filter(Boolean).join(' · ');
                description.append(detail);
                label.append(radio,description);
                results.append(label);
            }
            offset += batch.length;
            if (offset < matches.length) {
                const button = document.createElement('button');
                button.type = 'button';
                button.textContent = 'More candidates';
                button.onclick = () => { button.remove(); more(); };
                results.append(button);
            }
        }
        more();
    }
    function list(preferred) {
        const query = normalize(search.value);
        const choices = [...model.accounts.values()].filter(a =>
            a.id !== model.register.get(source.transaction_id).account_id &&
            normalize(a.name || '').includes(query));
        choices.sort((a,b) => (a.name || '').localeCompare(b.name || ''));
        account.replaceChildren(new Option('Choose account',''));
        for (const a of choices) {
            const label = [a.name || 'Unnamed account',a.currency,'#' + a.id,
                a.closed ? 'Closed' : a.active === 0 ? 'Inactive' : ''].filter(Boolean).join(' · ');
            account.add(new Option(label,a.id));
        }
        account.value = choices.some(a=>a.id===preferred) ? preferred :
            choices.length === 1 ? choices[0].id : '';
        find();
    }
    search.oninput = () => list();
    account.onchange = tolerance.onchange = dates.onchange = find;
    lookup.onclick = async () => {
        const day = model.register.get(source.transaction_id).entered_date;
        form.inert = busy = true;
        lookup.textContent = 'Looking up rate…';
        try {
            await edit('rates',{day});
            local = null;
            find();
        } catch (error) {
            $('match-info').textContent = error.message + ' Showing all opposing amounts in range.';
        } finally {
            lookup.textContent = 'Look up ECB rate';
            form.inert = busy = false;
        }
    };
    dialog.querySelector('.panel-header button').onclick = $('cancel-transfer').onclick = () => {
        if (!busy) dialog.close();
    };
    dialog.oncancel = event => { if (busy) event.preventDefault(); };
    form.onsubmit = async event => {
        event.preventDefault();
        if (!editable || busy || save.disabled) return;
        const other = source.manual || form.elements.candidate.value;
        await submit(source.manual ? 'unlink' : 'link',{entry:source.id,other});
    };
    mark.onclick = () => submit('review',{entry:source.id});
    async function submit(action, fields) {
        busy = true;
        form.inert = true;
        try {
            await edit(action,fields);
            dialog.close();
            refresh();
        } catch (error) {
            message.textContent = error.message;
        } finally {
            form.inert = busy = false;
        }
    }
    async function open(entry,redraw) {
        source = entry;
        refresh = redraw;
        form.reset();
        mark.hidden = true;
        lookup.hidden = true;
        results.replaceChildren();
        const row = model.register.get(entry.transaction_id);
        local = null;
        if (!entry.manual && data.settings?.version>=3 && row.entered_date) {
            try {
                const result = await query('rates',{day:row.entered_date});
                if (entry!==source) return;
                local = result.rows;
            } catch {
                // The register still offers manual review if the local cache is unavailable.
            }
        }
        $('transfer-origin').textContent = [row.account.name,row.entered_date,row.title,
            amountText(entry.amount) + ' ' + row.currency].filter(Boolean).join(' · ');
        $('transfer-title').textContent = entry.manual ? 'Unlink transfer' : 'Find transfer';
        $('match-options').hidden = Boolean(entry.manual);
        save.textContent = entry.manual ? 'Confirm unlink' : 'Link transfer';
        save.hidden = !editable;
        message.textContent = editable ? '' : readOnlyMessage(data);
        if (entry.manual) {
            const other = model.entries.get(entry.manual);
            const partner = model.register.get(other.transaction_id);
            $('match-info').textContent = 'Remove the link to ' + partner.account.name + ' · ' +
                amountText(other.amount) + ' ' + partner.currency + '? Both entries will remain.';
            save.disabled = false;
        } else list(entry.other_account_id);
        dialog.showModal();
        if (!entry.manual) search.focus();
    }
    return {
        open,
        review: entry => edit(model.reviewed.has(entry.id) ? 'reopen' : 'review',{entry:entry.id}),
        reviewHint: canReview ? null : data.settings?.version
            ? 'To save reviews, run q2 upgrade original.q2 reviewed.q2 with your file and open the new copy.'
            : readOnlyMessage(data),
    };
}
