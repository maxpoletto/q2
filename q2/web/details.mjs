import { amountText, balanceText } from './model.mjs';
import { unlinkedReference } from './transfers.mjs';

const recipients = new Intl.Collator(undefined, {sensitivity:'base', numeric:true});

export function splitDetails(entries, accounts) {
    return entries.map(entry => {
        const category = entry.category?.replaceAll(':', ' › ');
        const account = accounts.get(entry.other_account_id)?.name;
        const fallback = entry.transfer_status === 'paired' ? 'Transfer' : entry.transfer_ref;
        const recipient = account || category || fallback || 'Uncategorized';
        return {entry, category, recipient};
    }).sort((a, b) => recipients.compare(a.recipient, b.recipient));
}

function element(tag, text, className) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (className) el.className = className;
    return el;
}

function button(text, action) {
    const el = element('button', text, 'link');
    el.onclick = action;
    return el;
}

function fields(parent, pairs) {
    const list = element('dl');
    for (const [label, value] of pairs) {
        if (value == null || value === '') continue;
        list.append(element('dt', label), element('dd', value));
    }
    if (list.children.length) parent.append(list);
}

export function balanceDetails(parent, row) {
    const {running, currency} = row;
    const money = pair => pair ? balanceText(pair,currency) + ' ' + currency : '—';
    const invested = running?.holdings || row.investment;
    parent.replaceChildren();
    fields(parent, [
        ['Balance', money(running?.value)],
        ['Cash', invested && running?.cash != null ? amountText(running.cash) + ' ' + (currency || '') : null],
        ['Holdings', running?.holdings && running.value ? money(running.holdings) : null],
        ['Oldest close', running?.close_day],
        ['Oldest FX rate', running?.fx_day],
    ]);
    if (!running?.value) {
        parent.append(element('p', running?.issues.join(' · ') || 'Balance unavailable', 'notice'));
    }
    if (running?.stale) parent.append(element('p', 'Stale price or FX rate (over seven days old).', 'notice'));
    if (running?.holdings) {
        parent.append(element('p', 'Holdings use shares after this transaction and the latest daily closes and FX rates through the entered date.'));
    }
    if (running?.fallback) {
        parent.append(element('p', 'Same-day order is missing or tied. Q2 sorts missing orders first and breaks ties by record ID.'));
    }
}

const references = {
    account_only: 'Account named, no linked transaction',
    unresolved: 'Unrecognized transfer references',
};
const review = {
    same_account: 'Transfers within one account',
    unknown: 'Unknown investment action',
    no_position: 'Missing position',
    other: 'Outside the register',
};
const integrity = {
    entries: 'Entry total mismatch',
    unequal: 'Transfer amounts differ',
    unmatched_lots: 'Unmatched lot history',
    broken: 'Broken database reference',
};

export function inspector(model, highlight, restore, jump, transfer) {
    const panel = document.getElementById('panel');
    const body = document.getElementById('details');
    const back = document.getElementById('back');
    const close = document.getElementById('close');
    const checks = model.checks;
    const stack = [];

    function render() {
        const view = stack.at(-1);
        document.getElementById('panel-title').textContent = view.heading;
        body.replaceChildren();
        back.hidden = stack.length < 2;
        view.draw();
        highlight(view.transaction);
        if (!panel.open) panel.showModal();
        close.focus({preventScroll:true});
        body.scrollTop = view.scroll || 0;
    }
    function push(heading, draw, {transaction,check,replace} = {}) {
        if (replace) stack.pop();
        else if (stack.length) stack.at(-1).scroll = body.scrollTop;
        stack.push({heading, draw, transaction, check});
        render();
    }
    function dismiss() {
        const id = stack[0]?.transaction;
        stack.length = 0;
        highlight(null);
        panel.close();
        restore(id);
    }
    back.onclick = () => { stack.pop(); render(); };
    close.onclick = dismiss;
    panel.oncancel = event => {
        event.preventDefault();
        if (stack.length > 1) back.click();
        else dismiss();
    };
    panel.onclick = event => {
        if (event.clientX < panel.getBoundingClientRect().left && event.target === panel) dismiss();
    };

    function transactionLink(id) {
        const row = model.register.get(id);
        if (!row) return element('p', 'Transaction #' + id + ' is outside the register.');
        stack.at(-1).check?.ids.add(id);
        const link = button('', () => show(id));
        link.append(element('span', row.title));
        link.append(element('small', [row.entered_date, row.account?.name, amountText(row.amount),
            row.currency].filter(Boolean).join(' · ')));
        return link;
    }

    function lotDetails(id) {
        const lot = model.lots.get(id);
        if (!lot) return;
        push('Lot #' + id, () => {
            fields(body, [
                ['Acquired', lot.acquisition_date],
                ['Initial units', amountText(lot.initial_units, 0)],
                ['Latest units', amountText(lot.latest_units, 0)],
                ['Initial cost basis', amountText(lot.initial_cost_basis)],
                ['Latest cost basis', amountText(lot.latest_cost_basis)],
            ]);
            body.append(element('h3', 'Related transactions'));
            const related = new Set();
            for (const change of model.changes.values()) {
                if (change.lot_id === id) related.add(change.transaction_id);
            }
            for (const transaction of related) body.append(transactionLink(transaction));
            if (!related.size) body.append(element('p', 'No lot changes recorded.'));
        });
    }

    function reviewInfo() {
        body.append(element('p', transfer.reviewHint ||
            'Mark an entry reviewed to clear its check and keep the original reference and amounts. Reopen it under Reviewed transfers.',
            'review-note'));
    }

    async function changeReview(group, entry) {
        const view = stack.at(-1);
        view.scroll = body.scrollTop;
        body.inert = true;
        try {
            await transfer.review(entry);
            updateIssues();
            if (stack.length) render();
        } catch (error) {
            group.querySelector('[role=alert]')?.remove();
            const message = element('p',error.message,'notice');
            message.setAttribute('role','alert');
            group.append(message);
        } finally {
            body.inert = false;
        }
    }

    function transferActions(group, entry) {
        if (entry.opening_balance || !(entry.manual || unlinkedReference(entry) || entry.transfer_category)) return;
        const actions = element('div', null, 'transfer-links');
        const reviewed = model.reviewed.has(entry.id);
        if (reviewed) {
            actions.append(element('span','Reviewed','credit'));
        } else if (model.register.has(entry.transaction_id) &&
                  (entry.manual || (entry.transfer_status !== 'paired' && /[1-9]/.test(entry.amount)))) {
            actions.append(button(entry.manual ? 'Unlink transfer' : 'Find transfer', () => {
                stack.at(-1).scroll = body.scrollTop;
                transfer.open(entry, () => { updateIssues(); render(); });
            }));
        }
        if (unlinkedReference(entry) && !transfer.reviewHint) {
            actions.append(button(reviewed ? 'Reopen' : 'Mark reviewed', () => changeReview(group,entry)));
        }
        if (actions.children.length) group.append(actions);
    }

    function show(id, replace = false) {
        const row = model.register.get(id);
        if (!row) return;
        push('Transaction', () => {
            const origin = stack.at(-2);
            if (origin?.check) body.append(element('p','From ' + origin.heading,'review-note'));
            body.append(element('h3', row.title, 'record-title'),
                element('p', amountText(row.amount) + ' ' + (row.currency || ''), 'value'));
            const balance = element('div', null, 'running');
            balance.dataset.id = id;
            balanceDetails(balance,row);
            body.append(balance);
            fields(body, [
                ['Account', row.account?.name], ['Entered', row.entered_date], ['Posted', row.posted_date],
                ['Memo', row.note], ['Statement memo', row.fi_note], ['Check', row.check_number],
                ['Reference', row.reference], ['Record ID', id],
            ]);
            if (row.investment_code != null || row.position_id) {
                body.append(element('h3', 'Investment'));
                if (!row.position_id) body.append(element('p', 'Missing position', 'notice'));
                fields(body, [
                    ['Security', row.security], ['Ticker', row.ticker], ['Action code', row.investment_code],
                    ['Acquired', row.acquisition_date], ['Units', amountText(row.units, 0)],
                    ['Commission', amountText(row.commission)], ['Cost basis', amountText(row.cost_basis)],
                ]);
            }
            const split = row.entries.length > 1;
            body.append(element('h3', split ? 'Splits' : 'Entry'));
            if (row.entries.some(e => unlinkedReference(e) && !model.reviewed.has(e.id))) reviewInfo();
            if (!row.entries.length) body.append(element('p', 'No entries recorded.', 'notice'));
            for (const {entry, category, recipient} of splitDetails(row.entries, model.accounts)) {
                const group = element('section');
                const title = entry.opening_balance ? 'Opening balance' :
                    split || entry.other_account_id ? recipient : category || 'Uncategorized';
                fields(group, [
                    [title, amountText(entry.amount)],
                    [entry.opening_balance ? 'Quicken category' : 'Category', category !== title ? category : null],
                    ['Memo', entry.note],
                ]);
                const target = model.register.get(entry.other_transaction_id);
                if (entry.opening_balance) {
                    fields(group, [['Quicken reference', entry.transfer_ref]]);
                } else if (entry.transfer_status === 'paired' && target) {
                    const links = element('div', null, 'transfer-links');
                    links.append(button('View transfer', () => show(target.id)),
                        button('Go to transfer', () => {
                            const saved = stack.slice();
                            saved.at(-1).scroll = body.scrollTop;
                            dismiss();
                            jump(row, target, saved.length > 1 ? () => {
                                stack.push(...saved);
                                render();
                            } : null);
                        }));
                    group.append(links);
                } else if (entry.transfer_status === 'paired') {
                    group.append(element('small', 'Linked transaction outside the register'));
                } else if (entry.transfer_status === 'account_only') {
                    group.append(element('small', referenceNote(entry,row)));
                } else if (entry.transfer_status === 'unresolved') {
                    fields(group, [['Unresolved reference', entry.transfer_ref || '—']]);
                } else if (entry.transfer_category) {
                    group.append(element('small', 'Category only · No linked transaction'));
                }
                transferActions(group,entry);
                body.append(group);
            }
            if (row.changes.length) body.append(element('h3', 'Lot changes'));
            for (const change of row.changes) {
                const group = element('section');
                const lot = model.lots.get(change.lot_id);
                if (lot) group.append(button('Lot #' + lot.id, () => lotDetails(lot.id)));
                fields(group, [
                    ['Acquired', lot?.acquisition_date],
                    ['Units', amountText(change.before_units, 0) + ' → ' + amountText(change.after_units, 0)],
                    ['Cost basis', amountText(change.before_cost_basis) + ' → ' + amountText(change.after_cost_basis)],
                ]);
                body.append(group);
            }
        }, {transaction:id,replace});
    }

    function referenceNote(entry,row) {
        return entry.other_account_id === row?.account_id
            ? 'Quicken names this same account. No linked transaction.'
            : 'Quicken names an account. No linked transaction.';
    }

    function affected(key, item) {
        const group = element('section');
        if (key === 'unmatched_lots') {
            group.append(button('Lot #' + item, () => lotDetails(item)));
        } else if (key === 'broken') {
            const [table, id, target] = item;
            group.append(element('p', table + ' #' + id + ' → ' + target));
            const transaction = table === 'transactions' ? id : model[table]?.get(id)?.transaction_id;
            if (transaction) group.append(transactionLink(transaction));
        } else if (key === 'unequal' || key === 'same_account') {
            for (const id of item) group.append(transactionLink(id));
        } else if (key === 'account_only' || key === 'unresolved' || key === 'reviewed') {
            const [id,transaction] = item;
            const entry = model.entries.get(id);
            const row = model.register.get(transaction);
            const amount = amountText(entry.amount) + ' ' + (row?.currency || '');
            group.append(element('p', ['Entry #'+id,amount,entry.transfer_ref].join(' · ')),
                transactionLink(transaction));
            if (entry.transfer_status === 'account_only') group.append(element('small',referenceNote(entry,row)));
            transferActions(group,entry);
        } else {
            group.append(transactionLink(item));
        }
        body.append(group);
    }

    function checkGroup(title, labels) {
        body.append(element('h3', title));
        for (const [key, label] of Object.entries(labels)) {
            const items = checks[key];
            const line = items.length
                ? button('', () => push(label, () => {
                    stack.at(-1).check.ids.clear();
                    if (!checks[key].length) body.append(element('p', 'No remaining items.'));
                    else if (key in references) {
                        body.append(element('p',key === 'account_only'
                            ? 'The Quicken reference matches an account name, but it does not identify the other transaction.'
                            : 'Q2 could not match the Quicken reference to an account or a transaction.'));
                        reviewInfo();
                    }
                    checks[key].forEach(item => affected(key, item));
                }, {check:{key,ids:new Set()}}))
                : element('div');
            line.className = 'check';
            line.append(element('span', label), element('span', items.length || '✓',
                items.length && key !== 'reviewed' ? 'attention' : 'credit'));
            body.append(line);
        }
    }
    function updateIssues() {
        const count = Object.keys({...references, ...review, ...integrity})
            .reduce((sum, key) => sum + checks[key].length, 0);
        document.getElementById('issues').textContent = count || '';
    }
    updateIssues();
    document.getElementById('checks').onclick = () => push('Migration checks', () => {
        body.append(element('p', 'All accounts are included, even when hidden from the register.'));
        fields(body, [
            ['Transactions', model.register.size.toLocaleString()],
            ['Multi-entry transactions', checks.splits.toLocaleString()],
            ['Paired transfers', checks.paired.toLocaleString()],
            ['Lots', model.lots.size.toLocaleString()],
        ]);
        checkGroup('Transfer references', references);
        checkGroup('Review', review);
        checkGroup('Consistency', integrity);
        if (checks.reviewed.length) checkGroup('Completed', {reviewed:'Reviewed transfers'});
    });
    return {
        show, dismiss,
        checkRows() {
            const group = stack.at(-2)?.check;
            const current = stack.at(-1)?.transaction;
            if (!group || !current) return null;
            let ids = [...group.ids];
            if (group.key in references || group.key === 'reviewed') {
                // A link or review may have removed a row since the list was drawn.
                const live = new Set(checks[group.key].map(([,id]) => id));
                ids = ids.filter(id => id === current || live.has(id));
            }
            return {ids,index:ids.indexOf(current)};
        },
        replace(id) {
            show(id,true);
        },
    };
}
