async function fetchSnapshot() {
    const token = location.hash.slice(1);
    history.replaceState(null, '', '/');
    if (!token) throw new Error('Launch link required');
    const response = await fetch('/snapshot', {
        headers: { Authorization: 'Bearer ' + token },
        redirect: 'error',
        cache: 'no-store',
    });
    if (!response.ok) throw new Error('Snapshot unavailable');
    return response.json();
}

const status = document.querySelector('#status');
try {
    const data = await fetchSnapshot();
    status.textContent = data
        ? `Q2 · ${data.register.rows.length} transactions`
        : 'Open a backup or SQLite export with q2 <file>.';
} catch {
    status.textContent = 'Reopen Q2 with the private launch link or run q2 again.';
}
