import {preference, remember} from './accounts.mjs';
import {amountText} from './model.mjs';
import {places, rounded} from './money.mjs';
import {lineChart} from './plot.mjs';

const $ = id => document.getElementById(id);
const dayMs = 86400000;

function yearsBefore(day, years) {
    const d = new Date(day);
    const month = d.getUTCMonth();
    d.setUTCFullYear(d.getUTCFullYear()-years);
    if (d.getUTCMonth() !== month) d.setUTCDate(0); // Feb 29 in a non-leap year
    return d.toISOString().slice(0,10);
}

function status(p) {
    if (p.stale) return 'Stale';
    if ([p.close_day,p.fx_day,p.conversion?.[0]].some(d=>d && d<p.day)) return 'Carried forward';
    return 'Current';
}

function formatted(p, code) {
    return p.value ? amountText(rounded(p.value.map(BigInt),places(code)),0)+' '+code : 'Incomplete';
}

function sources(p, base, code) {
    const notes = p.value ? [status(p)] : [...p.issues];
    if (p.close_day) notes.push('Oldest close '+p.close_day);
    if (p.fx_day) notes.push('Oldest holding FX '+p.fx_day);
    if (p.conversion) {
        const [day,rate,source] = p.conversion;
        notes.push('1 '+base+' = '+rate+' '+code+' · '+source+' '+day);
    }
    return notes.join(' · ');
}

function plot(canvas, points, label, choose, inspect, mark) {
    const colors = {'Current':'#096859','Carried forward':'#598598','Stale':'#b56a11'};
    const data = points.map(p=>({
        x:Date.parse(p.day), y:p.value ? Number(p.value[0])/Number(p.value[1]) : null,
        color:colors[status(p)],
    }));
    // Use the x coordinate even over a gap. Nearest non-null points could
    // otherwise open a different day's balance.
    function select(event, _, chart) {
        const time = chart.scales.x.getValueForPixel(event.x);
        choose(Math.round((time-data[0].x)/dayMs));
    }
    return lineChart(canvas,label,data,{
        dataset:{
            segment:{borderColor:s=>data[s.p1DataIndex].color},
            spanGaps:false,
            pointRadius:data.map((p,i)=>data.length<=90 || (data[i-1]?.y==null && data[i+1]?.y==null) ? 3 : 0),
            pointBackgroundColor:data.map(p=>p.color),
            pointBorderWidth:0,
            pointHoverRadius:0,
        },
        tooltip:{enabled:false},
        options:{
            onHover:select,
            onClick(...args) { select(...args); inspect(); },
            onResize:()=>requestAnimationFrame(mark),
        },
    });
}

export function accountHistory(model, query, sidebar, inspect) {
    const dialog = $('account-history'), currency = $('history-currency');
    const from = $('history-start'), end = $('history-end'), day = $('history-day');
    const canvas = $('account-series'), message = $('history-status');
    const range = $('history-range').querySelectorAll('button');
    const key = 'q2.history.currency';
    for (const c of [...sidebar.currencies].sort()) currency.add(new Option(c,c));
    let account, chart, controller, points, selected;

    function mark() {
        if (!chart || !points[selected]) return;
        const {x,y} = chart.getDatasetMeta(0).data[selected];
        const {top,bottom} = chart.chartArea;
        const marker = $('history-marker');
        marker.style.left = x+'px';
        marker.style.top = top+'px';
        marker.style.height = bottom-top+'px';
        marker.firstElementChild.hidden = !points[selected].value;
        marker.firstElementChild.style.top = y-top+'px';
    }

    function choose(index) {
        selected = Math.max(0,Math.min(index,points.length-1));
        const p = points[selected], code = currency.value;
        day.value = p.day;
        $('history-value').textContent = formatted(p,code);
        $('history-notes').textContent = sources(p,account.currency,code);
        $('history-notes').classList.toggle('warning',!p.value || p.stale);
        mark();
    }

    function breakdown() {
        inspect(account.id,points[selected].day);
    }
    $('history-inspect').onclick = breakdown;
    day.onchange = () => {
        if (day.value && day.validity.valid) choose((day.valueAsNumber-Date.parse(day.min))/dayMs);
        else day.value = points[selected].day;
    };
    canvas.onkeydown = e => {
        if (e.key==='Enter') breakdown();
        else if (e.key==='ArrowLeft') choose(selected-1);
        else if (e.key==='ArrowRight') choose(selected+1);
        else return;
        e.preventDefault();
    };

    function clear() {
        controller?.abort();
        chart?.destroy();
        chart = null;
        points = [];
        $('history-reading').hidden = $('history-plot').hidden = $('history-key').hidden = true;
        $('history-guide').hidden = true;
    }

    async function refresh(years, keepDay) {
        clear();
        for (const button of range) button.setAttribute('aria-pressed',String(button.dataset.years===years));
        if (from.value && end.value && from.value>end.value) {
            message.textContent = 'The end date precedes the start date.';
            return;
        }
        if (!end.validity.valid || !from.validity.valid) {
            message.textContent = 'Choose dates through today.';
            return;
        }
        controller = new AbortController();
        const {signal} = controller;
        const fields = {account:account.id,end:end.value || sidebar.day};
        if (from.value) fields.start = from.value;
        if (currency.value) fields.target = currency.value;
        message.textContent = 'Calculating daily values…';
        try {
            const result = await query('history',fields,signal);
            if (signal.aborted) return;
            end.value = fields.end;
            if (!from.value && result.first) from.value = result.first;
            if (!result.points.length) {
                message.textContent = 'No dated activity through this date.';
                return;
            }
            await import('./chart.umd.js');
            if (signal.aborted) return;
            points = result.points;
            day.min = points[0].day;
            day.max = points.at(-1).day;
            $('history-reading').hidden = false;
            const gaps = points.filter(p=>!p.value).length;
            if (gaps===points.length) {
                message.textContent = 'No complete values in this range. Choose a day to review the balance.';
            } else {
                message.textContent = '';
                $('history-gaps').textContent = gaps ? gaps.toLocaleString('en-US')+
                    (gaps===1?' missing day':' missing days') : '';
                $('history-plot').hidden = $('history-key').hidden = false;
                $('history-guide').hidden = false;
                const label = account.name+' · Daily value in '+currency.value;
                chart = plot(canvas,points,label,choose,breakdown,mark);
            }
            const index = points.findIndex(p=>p.day===keepDay);
            choose(index<0 ? points.length-1 : index);
        } catch {
            if (!signal.aborted) {
                clear();
                message.textContent = 'Could not display account history. Check the dates and try again.';
            }
        }
    }

    function preset(years) {
        from.value = Number(years) ? yearsBefore(sidebar.day,Number(years)) : '';
        end.value = sidebar.day;
        refresh(years);
    }
    for (const button of range) button.onclick = () => preset(button.dataset.years);
    from.onchange = end.onchange = () => refresh();
    const selectedRange = () => $('history-range').querySelector('[aria-pressed=true]')?.dataset.years;
    currency.onchange = () => {
        remember(key,currency.value);
        refresh(selectedRange(),day.value);
    };
    dialog.querySelector('button').onclick = () => dialog.close();
    dialog.onclose = clear;
    $('view-history').onclick = () => {
        account = model.accounts.get(sidebar.state().account);
        $('history-title').textContent = (account.name || 'Account')+' · History';
        const preferred = preference(key,null);
        currency.value = sidebar.currencies.has(preferred) ? preferred : account.currency;
        from.max = end.max = sidebar.day;
        dialog.showModal();
        preset('0');
    };
    return {
        refreshIfOpen() {
            if (dialog.open) return refresh(selectedRange(),day.value);
        },
        conversion(id,date) {
            if (!dialog.open || id!==account.id || account.currency===currency.value) return;
            const p = points[(Date.parse(date)-Date.parse(day.min))/dayMs];
            if (p?.conversion) return formatted(p,currency.value)+' · '+sources(p,account.currency,currency.value);
            if (p?.issues.some(issue=>issue.endsWith(' FX'))) return p.issues.join(' · ')+' for '+currency.value;
        },
    };
}
