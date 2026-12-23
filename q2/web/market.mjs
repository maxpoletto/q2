import {amountText, catalogLabels, securityParts} from './model.mjs';
import {rounded, places} from './money.mjs';

const $ = id => document.getElementById(id);
const element = (tag,text,style) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (style) node.className = style;
    return node;
};
const money = (pair,code) => pair ? amountText(rounded(pair.map(BigInt),places(code)),0)+' '+code : '—';

function plot(points, label) {
    // Binary floating point is confined to canvas coordinates.
    const data = points.map(([day,value]) => ({x:Date.parse(day),y:value === null ? null : Number(value)}));
    const format = new Intl.DateTimeFormat('en',{month:'short',year:'2-digit',timeZone:'UTC',
        ...(data.at(-1).x-data[0].x < 86400000*90 ? {day:'numeric'} : {})});
    $('series').setAttribute('aria-label',label);
    return new Chart($('series'), {
        type:'line',
        data:{datasets:[{label,data,borderColor:'#096859',borderWidth:1.8,
            pointRadius:data.length > 120 ? 0 : 2,pointBackgroundColor:'#096859',
            backgroundColor:'rgba(9,104,89,.07)',fill:true}]},
        options:{
            animation:false, maintainAspectRatio:false, parsing:false, normalized:true,
            interaction:{mode:'nearest',axis:'x',intersect:false},
            scales:{
                x:{type:'linear',grid:{display:false},bounds:'data',
                    afterBuildTicks(axis) {
                        const n = Math.min(7,data.length);
                        axis.ticks = Array.from({length:n},(_,i)=>({
                            value:data[Math.round(i*(data.length-1)/Math.max(1,n-1))].x,
                        }));
                    },
                    ticks:{maxRotation:0,maxTicksLimit:7,
                    callback:value => format.format(value)}},
                y:{grid:{color:'#e8edeb'},ticks:{maxTicksLimit:6}},
            },
            plugins:{
                legend:{display:false},
                tooltip:{callbacks:{
                    title:items => points[items[0].dataIndex][0],
                    label:item => points[item.dataIndex][1]+' · '+points[item.dataIndex][2],
                }},
            },
        },
    });
}

function quoteTable(points,alternatives) {
    const list = $('quote-rows');
    list.replaceChildren();
    let index = points.length;
    const more = element('button','Show earlier dates','action');
    more.onclick = () => {
        const end = Math.max(0,index-100);
        for (;index>end;) {
            const [date,text,source] = points[--index];
            const row = element('div');
            const others = alternatives?.[date]?.filter(([v,s]) => v!==text || s!==source) || [];
            const notes = others.map(([v,s])=>s+' '+v);
            row.append(element('span',date),element('span',text || '—'),element('span',[source,...notes].join(' · ')));
            list.append(row);
        }
        if (index) list.append(more);
        else more.remove();
    };
    more.onclick();
    list.scrollTop = 0;
}

function listingControls(state, submit) {
    const container = $('listing-state');
    container.replaceChildren();
    if (!state) return;
    $('key-info').hidden = state.configured;
    $('enable-listing').disabled = !state.configured;
    for (const row of state.listings.filter(r=>r.security===$('instrument').value)) {
        const busy = state.configured && (row.busy || row.pending);
        const status = !row.enabled ? 'Paused' : !state.configured ? 'Key required' :
            busy ? 'Updating…' : row.failures ? 'Check listing, coverage or quota' :
            row.success ? 'Updated '+row.success.slice(0,10) : 'Awaiting a completed session';
        container.append(element('p',[row.symbol,row.isin,row.unit,row.first,row.last,status,
            row.newest && 'Latest close '+row.newest,
            row.gap && 'Check gap from '+row.gap].filter(Boolean).join(' · ')));
        function control(label,command) {
            const button = element('button',label,'action');
            button.onclick = ()=>submit('feed',{series:row.id,command});
            container.append(button);
        }
        if (row.enabled) {
            control('Pause listing','pause');
            if (!busy && state.configured) control('Refresh listing','refresh');
        } else {
            if (state.configured) control('Resume listing','resume');
            control('Detach listing','detach');
        }
    }
}

function updates(query,sidebar,refresh,onStatus) {
    const toggle = $('enable-history'), now = $('update-now');
    const status = $('update-status'), coverage = $('coverage');
    $('history').hidden = false;
    let timer, previous, enabled, request = 0;
    async function check(command) {
        const token = ++request;
        clearTimeout(timer);
        try {
            const state = await query('updates',{command});
            if (token!==request) return;
            onStatus(state);
            enabled = state.enabled;
            toggle.hidden = false;
            toggle.textContent = enabled ? 'Pause updates' : 'Enable ECB history';
            now.hidden = !enabled;
            const busy = state.series.some(r=>r.busy || r.pending);
            now.disabled = busy;
            status.textContent = busy ? 'Updating rates…' :
                enabled && state.series.some(r=>r.failures) ? 'Refresh failed. Saved rates are still available.' :
                enabled ? 'Daily updates on' : 'Automatic updates off';
            coverage.replaceChildren();
            for (const s of state.series) {
                const row = element('p',s.currency+' · '+(s.newest?s.oldest+' – '+s.newest:'No observations'));
                if (s.success) row.append(element('small','Last checked '+s.success.slice(0,10)+
                    (s.gap?' · First missing rate '+s.gap:'')));
                coverage.append(row);
            }
            const active = state.configured ? state.listings.filter(r=>r.enabled) : [];
            const running = busy || active.some(r=>r.busy || r.pending);
            const version = JSON.stringify([state.rates,state.series.map(s=>s.success),
                state.listings.map(r=>[r.id,r.success])]);
            if (previous!==version && (previous || state.rates.length)) {
                sidebar.refreshRates(state.rates);
                if ($('market').open) refresh();
            }
            previous = version;
            if (enabled || active.length) timer = setTimeout(()=>check(),running ? 750 : 60000);
        } catch {
            status.textContent = 'Could not check the saved rate history.';
            if (enabled) timer = setTimeout(()=>check(),60000);
        }
    }
    toggle.onclick = () => check(enabled?'pause':'enable');
    now.onclick = () => check('refresh');
    check();
    return check;
}

function charts(query,edit,sidebar) {
    const dialog = $('market'), kind = $('market-kind'), instrument = $('instrument');
    const base = $('fx-base'), target = $('fx-target');
    const from = $('market-from'), to = $('market-to');
    let chart, securities, current = 0, manual = new Map(), state, lastInstrument;
    const priceDay = $('price-day'), undo = $('undo-price');
    priceDay.onchange = () => {
        undo.hidden = !manual.has(priceDay.value);
        $('price').value = manual.get(priceDay.value) || '';
    };
    async function refresh() {
        const request = ++current;
        const fx = kind.value === 'fx';
        const security = securities[instrument.value];
        $('symbol-field').hidden = fx;
        $('pair').hidden = !fx;
        $('manual').hidden = !edit || fx || !security?.currency;
        $('equity').hidden = $('manual').hidden;
        if (instrument.value!==lastInstrument && security) {
            lastInstrument = instrument.value;
            $('equity').querySelector('form').reset();
            $('feed-symbol').value = security.ticker || '';
            $('feed-isin').value = security.isin || '';
            $('feed-unit').replaceChildren(new Option(security.currency,security.currency));
            if (security.currency==='GBP') $('feed-unit').add(new Option('GBX (pence)','GBX'));
            listingControls(state,submit);
        }
        $('watch').hidden = !edit || fx && Boolean(instrument.length);
        $('market-edit-message').textContent = '';
        manual.clear();
        undo.hidden = true;
        $('market-last').textContent = $('market-note').textContent = $('market-error').textContent = '';
        $('quotes').hidden = $('plot').hidden = $('split-options').hidden = true;
        chart?.destroy();
        chart = null;
        if (fx ? !base.value || !target.value || base.value === target.value : !security) {
            $('market-note').textContent = fx ? 'Choose two different currencies.' : 'No securities in this file.';
            return;
        }
        if (from.value && to.value && from.value > to.value) {
            $('market-error').textContent = 'The end date precedes the start date.';
            return;
        }
        const fields = fx ? {base:base.value,target:target.value} : {security:instrument.value};
        if (from.value) fields.start = from.value;
        if (to.value) fields.end = to.value;
        const unit = fx ? base.value : security.ticker || security.name || 'unit';
        const code = fx ? target.value : security.currency || '(unknown currency)';
        try {
            const {points,alternatives,splits=[],adjusted=[]} = await query(kind.value,fields);
            if (request !== current) return;
            $('split-options').hidden = !splits.length;
            $('split-dates').textContent = splits.map(([d,n,m])=>
                (n ? n+' for '+m : 'Unresolved split')+' · '+d).join(' / ');
            const adjust = splits.length && $('adjust-splits').checked;
            const series = adjust ? points.map(([date,,source],i)=>[date,adjusted[i],source]) : points;
            const last = series.at(-1);
            manual = new Map(points.filter(r=>r[2]==='Manual').map(([d,v])=>[d,v]));
            priceDay.onchange();
            const label = '1 '+unit+' in '+code;
            const note = !fx && security.ambiguous ? ' · Shared ticker, check the listing' : '';
            $('market-last').textContent = !last ? 'No observations' :
                last[1] ? '1 '+unit+' = '+last[1]+' '+code : 'Review quotes or splits';
            $('market-note').textContent = (last ? last[0]+' · '+last[2] : label)+note;
            if (!last) return;
            $('quotes').hidden = false;
            $('quote-count').textContent = points.length+' observation'+(points.length===1?'':'s')+
                ' · '+points[0][0]+' – '+last[0]+(adjust ? ' · As traded' : '');
            quoteTable(points,alternatives);
            await import('./chart.umd.js');
            if (request !== current) return;
            $('plot').hidden = false;
            chart = plot(series,label);
        } catch {
            if (request === current) $('market-error').textContent = 'Could not display this series.';
        }
    }
    function reset() {
        from.value = to.value = '';
        refresh();
    }
    const check = edit && updates(query,sidebar,refresh,next=>{
        state = next;
        listingControls(state,submit);
    });
    dialog.querySelector('button').onclick = () => dialog.close();
    dialog.onclose = () => { current++; chart?.destroy(); chart = null; };
    from.onchange = to.onchange = $('adjust-splits').onchange = refresh;
    kind.onchange = instrument.onchange = base.onchange = target.onchange = $('market-reset').onclick = reset;
    $('invert').onclick = () => {
        [base.value,target.value] = [target.value,base.value];
        refresh();
    };
    $('inventory').ontoggle = async () => {
        if (!$('inventory').open) return;
        try {
            const catalog = await query('catalog');
            const list = $('listed');
            list.replaceChildren();
            for (const option of instrument.options) {
                const s = catalog.securities[option.value];
                const button = element('button',option.textContent);
                const coverage = s.newest ? s.oldest+' – '+s.newest : 'No closes';
                button.append(element('small',[coverage,s.ambiguous && 'Shared ticker',
                    !securityParts(s).ticker && 'No ticker',!s.currency && 'No currency',
                    s.unsupported && 'Review multiplier'].filter(Boolean).join(' · ')));
                button.onclick = () => {
                    $('inventory').open = false;
                    kind.value = 'prices';
                    instrument.value = option.value;
                    reset();
                    dialog.scrollTop = 0;
                };
                list.append(button);
            }
        } catch {
            $('market-error').textContent = 'Could not read coverage.';
        }
    };
    async function open(id) {
        try {
            const catalog = await query('catalog');
            securities = catalog.securities;
            const symbols = Object.entries(catalogLabels(securities)).map(([key,label]) => new Option(label,key));
            for (const s of Object.values(securities)) Object.assign(s,securityParts(s));
            instrument.replaceChildren(...symbols.sort((a,b) => a.text.localeCompare(b.text)));
            if (id) instrument.value = id;
            for (const field of [base,target]) field.replaceChildren(...catalog.currencies.map(c=>new Option(c,c)));
            if (catalog.currencies.includes('EUR')) base.value = 'EUR';
            target.value = catalog.currencies.includes('USD') && base.value !== 'USD' ? 'USD' :
                catalog.currencies.find(c=>c!==base.value) || '';
            kind.value = symbols.length ? 'prices' : 'fx';
            $('inventory').hidden = !symbols.length;
            $('inventory').open = false;
            $('quotes').open = false;
            if (!dialog.open) dialog.showModal();
            if (check) check();
            priceDay.max = priceDay.value = sidebar.day;
            $('manual').open = $('watch').open = $('equity').open = false;
            reset();
        } catch {
            $('market-error').textContent = 'Could not load the market catalog.';
            if (!dialog.open) dialog.showModal();
        }
    }
    async function submit(action,fields) {
        const section = dialog.querySelector('section');
        section.inert = true;
        try {
            await edit(action,fields);
            if (action==='watch') {
                const catalog = await query('catalog');
                const added = Object.keys(catalog.securities).find(k=>!securities[k]);
                $('watch').querySelector('form').reset();
                if (dialog.open) await open(added);
            } else if (action==='feed' || action==='listing') {
                await check();
            } else if (dialog.open) reset();
        } catch (error) {
            $('market-edit-message').textContent = error.message;
        } finally {
            section.inert = false;
        }
    }
    function save(price) {
        return submit('price',{security:instrument.value,day:priceDay.value,price});
    }
    undo.onclick = () => save(null);
    $('equity').querySelector('form').onsubmit = e => {
        e.preventDefault();
        submit('listing',{security:instrument.value,symbol:$('feed-symbol').value.trim().toUpperCase(),
            isin:$('feed-isin').value.trim().toUpperCase(),unit:$('feed-unit').value,
            first:$('feed-first').value,last:$('feed-last').value});
    };
    $('manual').querySelector('form').onsubmit = e => {
        e.preventDefault();
        save($('price').value.trim());
    };
    $('watch').querySelector('form').onsubmit = e => {
        e.preventDefault();
        submit('watch',{name:$('watch-name').value,ticker:$('watch-ticker').value,
            currency:$('watch-currency').value.toUpperCase()});
    };
    return open;
}

export function marketView(model, query, sidebar, review, edit) {
    const open = charts(query,edit,sidebar);
    $('markets').onclick = () => open();
    const dialog = $('valuation'), day = $('value-date'), lines = $('value-lines');
    let account, request = 0;
    function action(text,fn) {
        const button = element('button',text,'action');
        button.onclick = fn;
        return button;
    }
    async function show() {
        const id = ++request;
        lines.replaceChildren();
        if (!day.value) return;
        try {
            const {accounts} = await query('balances',{day:day.value});
            if (id !== request) return;
            const a = accounts[account];
            const code = a.currency || '';
            const total = element('article');
            total.append(element('strong',a.value ? money(a.value,code) : 'Incomplete'),
                element('p','Cash '+amountText(a.cash)+' '+code+' · Priced holdings '+money(a.holdings,code)));
            if (a.issues.length) total.append(element('p',a.issues.join(' · '),'issue'));
            const movements = pid => {
                dialog.close();
                review(day.value,account,pid);
            };
            if (!a.positions.length || a.issues.length) total.append(action('Review account',()=>movements()));
            lines.append(total);
            for (const p of a.positions) {
                const row = element('article');
                const {name,ticker} = securityParts(p);
                const label = [ticker,name || 'Unknown security',money(p.value,code)].filter(Boolean).join(' · ');
                row.append(element('strong',label));
                row.append(element('p','Lot units '+amountText(p.units,0)+' · Register units '+amountText(p.register,0)));
                if (p.price_day) row.append(element('p',[amountText(p.price,0)+' '+(p.currency || ''),
                    p.price_day,p.source].join(' · ')));
                if (p.raw_price) row.append(element('p','Adjusted for split · As traded '+
                    amountText(p.raw_price,0)+' '+p.currency));
                if (p.fx) row.append(element('p','1 '+p.currency+' = '+p.fx+' '+code+' · '+p.fx_source+' · '+p.fx_day));
                if (p.stale) row.append(element('p','Stale price or FX rate','issue'));
                if (p.local && !p.value) row.append(element('p','Excluded '+money(p.local,p.currency),'issue'));
                if (p.issues.length) row.append(element('p',p.issues.join(' · '),'issue'));
                row.append(action('Review movements',()=>movements(p.position)));
                if (p.security) row.append(action('Price history',()=>open(p.security)));
                lines.append(row);
            }
        } catch {
            if (id === request) lines.textContent = 'Could not calculate this balance.';
        }
    }
    dialog.querySelector('button').onclick = () => dialog.close();
    day.onchange = show;
    $('market').addEventListener('close',()=>{ if (dialog.open) show(); });
    sidebar.onInspect(id => {
        account = id;
        $('value-title').textContent = model.accounts.get(id).name || 'Balance';
        day.value = sidebar.day;
        dialog.showModal();
        show();
    });
}
