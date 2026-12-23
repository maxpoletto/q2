// SortableTable owns the columns, header, filtering and sort order. Keep a
// small window of rows attached while the scrollbar covers all results.
export class RegisterTable extends window.SortableTable {
    constructor(options) {
        super({...options, showPagination:false});
        this.wrapper = this.container.querySelector('.sortable-table-wrapper');
        this.table = this.wrapper.querySelector('table');
        this.body = this.table.tBodies[0];
        this.rowHeight = parseFloat(getComputedStyle(this.table).getPropertyValue('--row-height'));
        this.wrapper.addEventListener('scroll', () => this.draw());
        new ResizeObserver(() => {
            if (!this.wrapper.clientHeight) return;
            const selected = this.body.querySelector('tr[aria-current=true], tr:focus-within');
            if (selected) this.reveal(Number(selected.dataset.index));
            else this.draw();
        }).observe(this.wrapper);
        this.renderBody(this.body);
    }

    // Called by SortableTable on initialization and when the data order changes.
    renderBody(body) {
        if (!this.wrapper) return; // The initial table is still being constructed.
        this.table.setAttribute('aria-rowcount', this.data.length + 1);
        body.replaceChildren();
        body.style.removeProperty('--before');
        body.style.removeProperty('--after');
        this.wrapper.scrollTop = 0;
        if (this.data.length) this.draw();
        else super.renderBody(body);
    }

    get availableHeight() {
        // clientHeight rounds to the nearest pixel, which can clip the last row.
        return Math.floor(this.wrapper.getBoundingClientRect().height - this.table.tHead.getBoundingClientRect().height);
    }

    get pageSize() {
        return Math.max(1, Math.floor(this.availableHeight / this.rowHeight));
    }

    get firstVisible() {
        return Math.min(this.data.length - 1, Math.ceil(this.wrapper.scrollTop / this.rowHeight));
    }

    // A quote update can change the sort order. Keep the same transaction
    // selected in that case, otherwise leave the focused DOM nodes intact.
    refreshColumn(key) {
        if (this.currentSort.column === key) {
            const scroll = this.wrapper.scrollTop;
            const selected = this.body.querySelector('tr[aria-current=true], tr:focus-within');
            const id = selected?.querySelector('button').dataset.id;
            this.setData(this.originalData);
            this.wrapper.scrollTop = scroll;
            this.draw();
            if (id) {
                const row = this.reveal(this.data.findIndex(data => data[0] === id));
                if (selected.hasAttribute('aria-current')) row.setAttribute('aria-current','true');
                else row.querySelector('button').focus({preventScroll:true});
            }
        } else if (this.data.length) {
            const {column,index} = this.visibleColumns.find(item => item.column.key === key);
            for (const tr of this.body.rows) {
                const data = this.data[tr.dataset.index];
                column.renderCell(tr.querySelector('td[data-column="' + key + '"]'),data[index],data);
            }
        }
    }

    reveal(index) {
        if (index < 0 || index >= this.data.length) return;
        const top = index * this.rowHeight;
        const bottom = top + this.rowHeight;
        const height = this.availableHeight;
        if (top < this.wrapper.scrollTop) this.wrapper.scrollTop = top;
        else if (bottom > this.wrapper.scrollTop + height) this.wrapper.scrollTop = bottom - height;
        this.draw();
        return this.body.querySelector('tr[data-index="' + index + '"]');
    }

    rowsBetween(start, end) {
        const fragment = document.createDocumentFragment();
        for (let i = start; i < end; i++) {
            const data = this.data[i];
            const tr = this.rowPrototype.cloneNode(true);
            tr.dataset.index = i;
            tr.setAttribute('aria-rowindex', i + 2); // The header is row 1.
            this.visibleColumns.forEach(({ column, index }, j) => {
                const value = data[index] ?? '';
                const cell = tr.cells[j];
                if (column.renderCell) column.renderCell(cell, value, data);
                else cell.textContent = this.formatCellValue(value, column, data);
            });
            fragment.append(tr);
        }
        return fragment;
    }

    draw() {
        if (!this.data.length) return;
        const {body, wrapper, rowHeight} = this;
        const buffer = 6;
        const start = Math.max(0, Math.floor(wrapper.scrollTop / rowHeight) - buffer);
        const end = Math.min(this.data.length,
            Math.ceil((wrapper.scrollTop + wrapper.clientHeight) / rowHeight) + buffer);
        // Keep overlapping rows in place so a focused button stays focused.
        while (body.rows.length && Number(body.rows[0].dataset.index) < start) body.rows[0].remove();
        while (body.rows.length && Number(body.lastElementChild.dataset.index) >= end) body.lastElementChild.remove();
        if (!body.rows.length) {
            body.append(this.rowsBetween(start, end));
        } else {
            const first = Number(body.rows[0].dataset.index);
            const last = Number(body.lastElementChild.dataset.index);
            if (first > start) body.prepend(this.rowsBetween(start, first));
            if (last + 1 < end) body.append(this.rowsBetween(last + 1, end));
        }
        body.style.setProperty('--before', start * rowHeight + 'px');
        body.style.setProperty('--after', (this.data.length - end) * rowHeight + 'px');
    }
}
