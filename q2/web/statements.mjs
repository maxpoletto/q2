import { amountText } from './model.mjs';
import { splitDetails } from './details.mjs';
import { decimal, places, rounded } from './money.mjs';

const $ = id => document.getElementById(id);
function el(tag, text, style) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (style) node.className = style;
    return node;
}
function button(text, click, style='outline') {
    const node = el('button',text,style);
    node.onclick = click;
    return node;
}
function selector(label, id, options, current, change) {
    const node = el('label',label);
    const select = el('select');
    select.id = id;
    for (const [value,name] of options) select.add(new Option(name,value));
    select.value = current ?? '';
    select.onchange = () => change(select.value);
    node.append(select);
    return node;
}
function read(file) {
    if (!file.size || file.size>5*1024*1024) throw new Error('Select a nonempty file up to 5 MiB.');
    return new Promise((resolve,reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(',')[1]);
        reader.onerror = () => reject(new Error('Could not read this file.'));
        reader.readAsDataURL(file);
    });
}
function sum(p, values) {
    const digits = Math.max(places(p.currency), ...values.map(v=>v.split('.')[1]?.length || 0));
    const scale = 10n**BigInt(digits);
    let total = 0n;
    for (const value of values) {
        const [n,d] = decimal(value);
        total += n*(scale/d);
    }
    return {total,scale,text:amountText(rounded([total,scale],digits),0)+' '+p.currency};
}
function addedTotal(p) {
    return sum(p,p.rows.filter(r=>r.choice==='add').map(r=>r.amount)).text;
}
function closing(p) {
    const movements = p.rows.filter(r=>r.choice==='add' && r.date<=p.closing_date).map(r=>r.amount);
    const projected = sum(p,[p.ledger_closing,...movements]);
    const [n,d] = decimal(p.closing);
    return projected.total*d===n*projected.scale
        ? el('p','Projected closing balance agrees with the statement on '+p.closing_date+'.','credit')
        : el('p','Projected closing cash on '+p.closing_date+' is '+projected.text+
            '. The statement reports '+amountText(p.closing)+' '+p.currency+'. Check possible overlaps.','attention');
}
function description(row) {
    const cell = el('td');
    cell.append(el('strong',row.name));
    const summary = [row.kind!=='Cash' && row.kind!=='STMTTRN' && row.kind,
        row.income,row.reversal && 'Reversal',row.units && row.units!=='0' && row.units+' units',
        row.original && row.original_currency && row.original+' '+row.original_currency,
        row.place].filter(Boolean).join(' · ');
    if (summary) cell.append(el('small',summary));
    const info = el('details');
    info.append(el('summary',row.path));
    for (const text of [row.ref,row.memo!==row.name && row.memo,row.security,
        row.value_date && 'Value date '+row.value_date,row.gross && 'Reported total '+row.gross,
        row.price && 'Price '+row.price,row.fees && 'Fees '+row.fees,
        row.withholding && 'Withholding '+row.withholding,row.rate && 'Exchange rate '+row.rate]) {
        if (text) info.append(el('div',text));
    }
    for (const part of row.parts) {
        info.append(el('div',[part.amount,part.name,part.memo!==part.name && part.memo,part.ref,
            part.original,part.original_currency].filter(Boolean).join(' · ')));
    }
    cell.append(info);
    return cell;
}
function comparison(model,row, account) {
    const cell = el('td');
    for (const m of row.matches) {
        const existing = model.register.get(m.id);
        const label = ['#'+m.id,existing?.title || m.name,m.date,amountText(m.amount),
            existing?.posted_date && existing.posted_date!==m.date && 'Posted '+existing.posted_date,
            m.transfer && 'Transfer',m.same_id && 'Same ID'].filter(Boolean);
        cell.append(el('div',label.join(' · ')));
        if (existing?.entries.length) {
            const info = el('details');
            info.append(el('summary',m.entries===1 ? existing.category : m.entries+' entries'));
            for (const {entry,recipient} of splitDetails(existing.entries,model.accounts)) {
                info.append(el('div',[recipient,amountText(entry.amount),entry.note].filter(Boolean).join(' · ')));
            }
            cell.append(info);
        }
    }
    cell.append(el('small',account ? row.reason || 'No candidate' : 'Select an account'));
    return cell;
}
function positions(p) {
    const info = el('details',null,'statement-positions');
    const count = p.positions.filter(pos=>pos.agrees).length;
    const label = p.account ? count+' of '+p.positions.length+' projected quantities agree' : p.positions.length;
    info.append(el('summary','Reported holdings · '+label));
    if (p.account) info.append(el('p','Projection adds movements without a register candidate to Q2 units. '+
        'It assumes each candidate is already recorded.'));
    for (const pos of p.positions) {
        const text = [pos.ticker || pos.security,pos.units+' units',pos.price && 'at '+pos.price,
            pos.market_value && amountText(pos.market_value)+' '+p.currency,pos.date].filter(Boolean);
        if (p.account) {
            if (pos.projected==null) text.push('Comparison unavailable');
            else text.push('Q2 '+pos.ledger+(pos.register_only ? ' (register only)' : ''),
                'Projected '+pos.projected,pos.agrees ? 'Agrees' : 'Differs');
        }
        info.append(el('div',text.join(' · '),p.account && !pos.agrees ? 'attention' : ''));
    }
    if (p.available_cash) info.append(el('div','Available cash '+p.available_cash+' '+p.currency));
    return info;
}

export function statementImport(model,request,reopen) {
    const dialog = $('statement'), input = $('statement-file'), title = $('statement-title');
    const content = $('statement-content'), actions = $('statement-actions'), close = $('statement-close');
    const trigger = $('import-statement');
    let p, busy, receipt, fileName;
    const accountName = () => p.accounts.find(a=>a.id===p.account)?.name;
    const dismiss = () => receipt ? reopen({account:p.account}) : dialog.close();
    const cancel = () => button('Cancel',dismiss);
    const discard = session => request('cancel',{session}).catch(()=>{});
    trigger.hidden = false;
    trigger.onclick = () => input.click();
    close.onclick = dismiss;
    dialog.oncancel = event => {
        event.preventDefault();
        if (!busy) dismiss();
    };
    dialog.onclose = () => {
        if (p && !receipt) discard(p.session);
        p = receipt = null;
        content.replaceChildren();
        actions.replaceChildren();
    };
    async function run(task) {
        busy = close.disabled = true;
        content.inert = actions.inert = true;
        for (const select of content.querySelectorAll('select')) select.disabled = true;
        actions.prepend(el('span','Working…','muted'));
        try {
            await task();
        } catch (err) {
            title.textContent = 'Check statement';
            content.replaceChildren(el('p',err.message,'attention'));
            actions.replaceChildren(cancel());
        } finally {
            busy = close.disabled = false;
            content.inert = actions.inert = false;
        }
    }
    input.onchange = () => {
        const file = input.files[0];
        if (!file) return;
        input.value = '';
        fileName = file.name;
        title.textContent = 'Reading statement';
        dialog.showModal();
        run(async () => {
            const result = await request('open',{content:await read(file)});
            if (result.error) throw new Error(result.error);
            p = result;
            review();
        });
    };
    function preview(index,account) {
        run(async () => {
            p = await request('preview',{session:p.session,index,account});
            review();
        });
    }
    function review() {
        title.textContent = 'Review statement';
        const controls = el('div',null,'statement-controls');
        const sections = p.sections.map((s,i) => [i,[i+1,s.format,s.suffix && '••'+s.suffix,
            s.currency,s.count+' rows'].filter(Boolean).join(' · ')]);
        controls.append(selector('Statement','statement-section',sections,p.index,
            value=>preview(Number(value),null)));
        const accounts = p.accounts.map(a=>[a.id,a.name+(a.closed ? ' (closed)' : '')]);
        const prompt = accounts.length ? 'Choose an account' : 'No account in '+p.currency;
        controls.append(selector('Destination account','statement-account',[['',prompt],...accounts],
            p.account,value=>preview(p.index,value || null)));
        const suggestion = p.accounts.find(a=>a.id===p.suggested);
        const reason = suggestion ? 'Suggested '+suggestion.name+' · '+p.suggestion : p.suggestion;
        const info = [fileName,p.start && p.start+' – '+p.end,
            p.opening && 'Opening '+amountText(p.opening),
            (p.investment ? 'Reported cash movements ' : 'Net ')+amountText(p.total)+' '+p.currency,
            p.closing && 'Closing '+amountText(p.closing),
            p.difference==='0' && 'Balances agree',p.pending && p.pending+' excluded'].filter(Boolean);
        content.replaceChildren(controls,el('p',reason,'muted'),el('p',info.join(' · ')));
        for (const issue of p.issues) content.append(el('p',issue,'attention'));
        const editable = p.account && !p.issues.length;
        const list = el('div',null,'statement-rows');
        if (p.positions.length) list.append(positions(p));
        const table = el('table');
        const head = table.createTHead().insertRow();
        for (const label of ['Date','Statement',p.currency,'Register',...(editable ? ['Decision'] : [])]) {
            head.append(el('th',label));
        }
        const body = table.createTBody();
        const filter = el('select');
        filter.id = 'statement-filter';
        filter.setAttribute('aria-label','Show statement rows');
        filter.add(new Option('All rows · '+p.rows.length,'all'));
        const overlaps = p.rows.filter(r=>r.matches.length).length;
        filter.add(new Option('With candidates · '+overlaps,'matches'));
        filter.add(new Option('Without candidates · '+(p.rows.length-overlaps),'new'));
        if (editable) filter.add(new Option('Needs review','review'));
        const next = button('Review changes',confirm,'primary');
        const status = el('span');
        const lines = [];
        function update() {
            const used = new Set();
            let conflict = false, todo = 0;
            for (const [row,tr] of lines) {
                if (!row.choice) todo++;
                if (/^\d+$/.test(row.choice)) {
                    if (used.has(row.choice)) conflict = true;
                    used.add(row.choice);
                }
                tr.hidden = (filter.value==='review' && !!row.choice) ||
                    (filter.value==='matches' && !row.matches.length) ||
                    (filter.value==='new' && !!row.matches.length);
                tr.classList.toggle('undecided',!!editable && !row.choice);
            }
            next.disabled = !!todo || conflict;
            status.textContent = conflict ? 'An existing transaction is selected twice.' :
                todo ? todo+' to review' : 'Net addition '+addedTotal(p);
        }
        for (const row of p.rows) {
            const tr = body.insertRow();
            lines.push([row,tr]);
            tr.append(el('td',row.date),description(row),el('td',amountText(row.amount)),comparison(model,row,p.account));
            if (editable) {
                const cell = tr.insertCell();
                const choice = el('select');
                choice.setAttribute('aria-label','Decision for '+row.path);
                choice.add(new Option('Review…',''));
                for (const m of row.matches) choice.add(new Option('Match #'+m.id,m.id));
                choice.add(new Option('Add','add'));
                choice.add(new Option('Skip','skip'));
                choice.value = row.choice;
                choice.onchange = () => { row.choice = choice.value; update(); };
                cell.append(choice);
            }
        }
        filter.onchange = update;
        list.append(table);
        content.append(list);
        actions.replaceChildren(filter,...(editable ? [status,cancel(),next] : [cancel()]));
        update();
    }
    function confirm() {
        title.textContent = 'Confirm changes';
        const choices = p.rows.map(r=>r.choice);
        const add = choices.filter(c=>c==='add').length;
        const skip = choices.filter(c=>c==='skip').length;
        const match = choices.length-add-skip;
        content.replaceChildren(el('h3',accountName()),
            el('p',add+' addition'+(add===1?'':'s')+' · '+match+' matched · '+skip+' skipped'),
            el('strong','Net change '+addedTotal(p)),
            el('p','New transactions are uncategorized. Matches keep the existing entries and notes. '+
                'Confirming records this section as processed, including skipped rows.'));
        if (p.ledger_closing!=null) content.append(closing(p));
        actions.replaceChildren(cancel(),button('Back',review),button('Confirm import',commit,'primary'));
    }
    function commit() {
        run(async () => {
            receipt = await request('confirm',{session:p.session,index:p.index,account:p.account,
                key:p.key,choices:p.rows.map(r=>r.choice)});
            title.textContent = 'Import complete';
            const list = el('div',null,'statement-rows');
            let i = 0;
            for (const row of p.rows) {
                if (row.choice==='skip') continue;
                const id = receipt.ids[i++];
                const text = [row.choice==='add' ? 'Added' : 'Matched','#'+id,row.date,
                    row.name,amountText(row.amount)].join(' · ');
                list.append(button(text,()=>reopen({account:p.account,id}),'link'));
            }
            content.replaceChildren(el('h3',accountName()+' · '+amountText(receipt.total)+' '+p.currency),
                el('p',receipt.added+' added · '+receipt.matched+' matched · '+receipt.skipped+' skipped'),list);
            actions.replaceChildren(button('View in register',dismiss,'primary'));
        });
    }
}
