(() => {
    const lines = document.getElementById('inventory-lines');
    const addLine = document.getElementById('inventory-add-line');
    const total = document.getElementById('id_lines-TOTAL_FORMS');
    const template = document.getElementById('inventory-empty-line');
    if (!lines || !addLine || !total || !template) return;

    const conversions = document.getElementById('inventory-unit-conversions');
    const factors = conversions ? JSON.parse(conversions.textContent) : {};
    const transactionType = document.getElementById('id_kind');
    const linkedTransactions = new Set([
        'GRN', 'SUPPLIER_RETURN', 'RESERVE', 'RELEASE', 'DISPATCH', 'SALES_RETURN',
        'TRANSFER_SEND', 'TRANSFER_RECEIVE', 'TRANSFER_RETURN', 'CONDITION', 'REVERSE',
        'PROD_RESERVE', 'PROD_RELEASE', 'MATERIAL_ISSUE', 'MATERIAL_RETURN', 'CONSUME', 'WASTE', 'OUTPUT',
    ]);

    function updateUnitSummary(row) {
        const summary = row.querySelector('[data-unit-summary]');
        if (!summary) return;
        const product = row.querySelector('[name$="-product"]').selectedOptions[0];
        const unit = row.querySelector('[name$="-entry_unit"]').value;
        const quantity = row.querySelector('[name$="-quantity"]').value;
        const base = product?.dataset.baseUnit;
        if (!base) {
            summary.textContent = '';
            return;
        }
        if (!unit || unit === product.dataset.baseUnitId) {
            summary.textContent = 'Enter quantities and unit cost in ' + base + '.';
            return;
        }
        const factor = factors[product.value + ':' + unit];
        if (!factor) {
            summary.textContent = 'Choose the base unit or set up a conversion for this product and unit.';
            return;
        }
        const baseQuantity = Number(quantity) * Number(factor);
        summary.textContent = quantity && Number.isFinite(baseQuantity)
            ? 'Stock quantity preview: ' + baseQuantity.toLocaleString(undefined, { maximumFractionDigits: 9 })
                + ' ' + base + '. Enter cost per ' + base + '.'
            : 'Each entry unit contains ' + Number(factor).toLocaleString(undefined, { maximumFractionDigits: 6 })
                + ' ' + base + '. Enter cost per ' + base + '.';
    }

    function openRelatedDetails(row) {
        const details = row.querySelector('[data-stock-details]');
        if (details && linkedTransactions.has(transactionType?.value)) details.open = true;
    }

    addLine.addEventListener('click', () => {
        const count = Number(total.value);
        const max = Number(document.getElementById('id_lines-MAX_NUM_FORMS')?.value || 30);
        if (!Number.isSafeInteger(count) || count >= max) return;
        const newLine = template.content.cloneNode(true);
        for (const element of newLine.querySelectorAll('*')) {
            for (const attribute of [...element.attributes]) {
                if (attribute.value.includes('__prefix__')) {
                    element.setAttribute(attribute.name, attribute.value.replaceAll('__prefix__', String(count)));
                }
            }
        }
        const row = newLine.querySelector('fieldset');
        lines.append(newLine);
        total.value = count + 1;
        openRelatedDetails(row);
    });

    if (!lines.dataset.scanUrl) return;

    async function scan(row) {
        const input = row.querySelector('[data-scan-input]');
        const message = row.querySelector('[data-scan-message]');
        try {
            const url = new URL(lines.dataset.scanUrl, location.origin);
            url.searchParams.set('code', input.value);
            const response = await fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || 'Product lookup failed.');
            const product = row.querySelector('[name$="-product"]');
            const batch = row.querySelector('[name$="-batch"]');
            if (![...product.options].some(option => option.value === String(result.product))) {
                throw new Error('This product is unavailable.');
            }
            product.value = String(result.product);
            batch.value = result.batch ? String(result.batch) : '';
            if (result.batch) row.querySelector('[data-stock-details]').open = true;
            message.textContent = 'Product selected.';
            input.setCustomValidity('');
            input.value = '';
            updateUnitSummary(row);
        } catch (error) {
            message.textContent = error.message;
            input.setCustomValidity(error.message);
            input.reportValidity();
        }
    }

    lines.addEventListener('click', event => {
        if (event.target.matches('[data-scan-button]')) scan(event.target.closest('fieldset'));
    });
    lines.addEventListener('keydown', event => {
        if (event.key === 'Enter' && event.target.matches('[data-scan-input]')) {
            event.preventDefault();
            scan(event.target.closest('fieldset'));
        }
    });
    lines.addEventListener('input', event => {
        if (event.target.matches('[data-scan-input]')) event.target.setCustomValidity('');
        if (event.target.matches('[name$="-quantity"]')) updateUnitSummary(event.target.closest('fieldset'));
    });
    lines.addEventListener('change', event => {
        if (event.target.matches('[name$="-product"], [name$="-entry_unit"]')) {
            updateUnitSummary(event.target.closest('fieldset'));
        }
    });
    transactionType?.addEventListener('change', () => lines.querySelectorAll('fieldset').forEach(openRelatedDetails));
    lines.querySelectorAll('fieldset').forEach(row => {
        updateUnitSummary(row);
        openRelatedDetails(row);
    });
})();
