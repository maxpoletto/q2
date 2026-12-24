import { reconciliation } from './reconciliation.mjs';
import { buildModel, applyLinks, applySettings, amountText, balanceText, matches } from './model.mjs';
import { balanceDetails } from './details.mjs';
import { transferEditor } from './transfers.mjs';
import { statementImport } from './statements.mjs';
import { compileQuery } from './search.mjs';
import { accountList } from './accounts.mjs';
import { marketView } from './market.mjs';
import { navigation } from './navigation.mjs';
import { RegisterTable } from './register-table.mjs';

const $ = id => document.getElementById(id);
const number = n => n.toLocaleString('en-US');
const date = new Intl.DateTimeFormat('en-US', {
    month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC',
});

async function fetchSnapshot() {
    const key = 'q2.token';
    const launchToken = location.hash.slice(1);
    history.replaceState(null, '', '/');
    const token = launchToken || sessionStorage.getItem(key);
    if (!token) throw new Error('Launch link required');
    const response = await fetch('/snapshot', {
        headers: { Authorization: 'Bearer ' + token },
        redirect: 'error',
        cache: 'no-store',
    });
    try {
        if (launchToken && response.ok) sessionStorage.setItem(key, launchToken);
        if (!launchToken && response.status === 403) sessionStorage.removeItem(key);
    } catch {
        // A private launch link still works when the browser blocks storage.
    }
    if (!response.ok) throw new Error('Snapshot unavailable');
    async function save(action, fields, revision, path='/settings', signal) {
        const result = await fetch(path, {
            method:'POST', redirect:'error', cache:'no-store', signal,
            headers:{Authorization:'Bearer ' + token, 'Content-Type':'application/json'},
            body:JSON.stringify({action, revision, ...fields}),
        });
        if (result.status === 409) throw new Error('Another window saved changes. Reload before editing.');
        if (result.status === 404) throw new Error('No ECB publication for this date.');
        if (result.status === 502) throw new Error('ECB rates unavailable. Previous rates retained.');
        if (result.status === 400) throw new Error('Check the selected records and values.');
        if (!result.ok) throw new Error('Could not save. Check the file and restart Q2.');
        return result.json();
    }
    function reopen(target) {
        // Carry only the native destination through this tab's refresh.
        let saved = false;
        try { saved = sessionStorage.getItem(key)===token; } catch { /* Storage blocked */ }
        history.replaceState(target,'',saved ? '/' : '/#'+token);
        location.reload();
    }
    return {data:await response.json(),save,reopen};
}

async function register(model, data, save, reopen, target) {
    const rows = Array.from(model.register.values(), (row, index) => [
        row.id, model.register.size - index, row.title, row.category,
        row.account?.name || 'Unknown account', row.rank, 0,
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
            const subtitle = document.createElement('small');
            subtitle.className = 'row-account';
            subtitle.textContent = row.account?.name || 'Unknown account';
            cell.append(subtitle);
            if (row.subtitle) {
                const memo = document.createElement('small');
                memo.className = 'row-memo';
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
            const amount = amountText(row.amount);
            cell.classList.toggle('long-amount',amount.length >= 12);
            cell.title = amount + ' ' + currency.textContent;
            cell.append(amount, ' ', currency);
        }},
        {key:'balance', label:'Balance', type:'number', renderCell(cell, _, [id]) {
            const {running, currency} = model.register.get(id);
            const amount = balanceText(running?.value,currency);
            const note = document.createElement('small');
            note.textContent = (running?.stale ? 'Stale · ' : '') + (currency || '—');
            note.classList.toggle('stale', Boolean(running?.stale));
            cell.classList.toggle('long-amount',amount.length >= 12);
            cell.replaceChildren(amount, ' ', note);
            cell.title = [amount, currency, ...(running?.issues || []),
                running?.holdings && 'Estimated with daily closes',
                running?.stale && 'Stale price or FX rate',
                running?.fallback && 'Missing or tied same-day order'].filter(Boolean).join(' · ');
        }},
    ];
    const table = new RegisterTable({
        container: $('register'), columns, data: rows,
        sort: {column:'date', ascending:false},
        emptyMessage:'No matching transactions', onSort: update,
    });
    function update() {
        for (const th of $('register').querySelectorAll('th')) {
            th.setAttribute('aria-sort', th.dataset.column !== table.currentSort.column
                ? 'none' : table.currentSort.ascending ? 'ascending' : 'descending');
        }
    }
    for (const th of $('register').querySelectorAll('th')) {
        if (th.dataset.column === 'balance') th.title = 'Account balance after this transaction in date order';
        th.tabIndex = 0;
        th.onkeydown = e => {
            if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                th.click();
            }
        };
    }
    function updateRunning(values, initial) {
        for (const row of rows) {
            const running = values?.[row[0]];
            model.register.get(row[0]).running = running;
            row[6] = running?.rank ?? 0;
        }
        if (initial) return; // The first sidebar selection draws the register.
        table.refreshColumn('balance');
        const panel = $('details').querySelector('.running');
        if (panel) balanceDetails(panel, model.register.get(panel.dataset.id));
    }
    function refresh() {
        $('register').classList.toggle('single-account', Boolean(filters.account));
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
    function clearSearch() {
        for (const id of ['query', 'from', 'to']) $(id).value = '';
        refresh();
    }
    $('reset').onclick = () => {
        clearSearch();
        $('query').focus();
    };
    async function edit(action, fields) {
        data.settings = await save(action,fields,data.settings?.revision ?? 0);
        if (action === 'rates' || action === 'price') await sidebar.refreshRates();
        if (['link','unlink','review','reopen'].includes(action)) applyLinks(model,data);
        if (action === 'account') {
            const scroll = table.wrapper.scrollTop;
            applySettings(model,data.settings);
            for (const row of rows) row[4] = model.register.get(row[0]).account?.name || 'Unknown account';
            table.setData(rows);
            sidebar.render();
            sidebar.reveal();
            table.wrapper.scrollTop = scroll;
            table.draw();
        }
    }
    document.querySelector('.readonly').hidden = data.settings?.version >= 2;
    const queryMarket = (action, fields, signal) => save(action, fields, undefined, '/market', signal);
    const sidebar = await accountList(model, data, filters, refresh, edit, queryMarket, updateRunning);
    const transfer = transferEditor(model,data,edit,queryMarket);
    const show = navigation(table, model, {sidebar, clearSearch, transfer});
    const review = reconciliation(data, model, show);
    marketView(model, queryMarket, sidebar, review, data.settings?.version >= 3 ? edit : null);
    if (data.settings?.version >= 3) {
        statementImport(model,(action,fields) => save(action,fields,
            action==='cancel' ? undefined : data.settings.revision,'/statement'),reopen);
        if (target?.file===data.settings.uuid && model.accounts.has(target.account)) {
            const account = model.accounts.get(target.account);
            const state = sidebar.state();
            sidebar.apply({...state,account:account.id,closed:state.closed || !!account.closed,
                inactive:state.inactive || account.active===0});
            sidebar.reveal();
            if (target.id) show(target.id);
        }
    }
}

try {
    const target = history.state;
    const {data,save,reopen} = await fetchSnapshot();
    if (data) await register(buildModel(data), data, save,
        fields=>reopen({...fields,file:data.settings.uuid}),target);
    else {
        $('welcome').hidden = false;
        for (const id of ['filters', 'register', 'accounts', 'checks', 'reconcile', 'show','markets']) $(id).hidden = true;
    }
    $('status').hidden = true;
    $('workspace').hidden = false;
} catch (error) {
    $('status').textContent = 'Could not load the register. Reopen the private launch link or run q2 again.';
}
