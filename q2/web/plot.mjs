// All dates are calendar days on a UTC axis. Only canvas coordinates use floats.
export function lineChart(canvas, label, data, {dataset, tooltip, options}) {
    const format = new Intl.DateTimeFormat('en',{month:'short',year:'2-digit',timeZone:'UTC',
        ...(data.at(-1).x-data[0].x < 86400000*90 ? {day:'numeric'} : {})});
    canvas.setAttribute('aria-label',label);
    return new Chart(canvas, {
        type:'line',
        data:{datasets:[{label,data,borderColor:'#096859',borderWidth:1.8,
            pointRadius:data.length > 120 ? 0 : 2,pointBackgroundColor:'#096859',
            backgroundColor:'rgba(9,104,89,.07)',fill:true,...dataset}]},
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
            plugins:{legend:{display:false},tooltip},
            ...options,
        },
    });
}
