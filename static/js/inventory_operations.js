(() => {
    const lines = document.getElementById('inventory-lines');
    const addLine = document.getElementById('inventory-add-line');
    const total = document.getElementById('id_lines-TOTAL_FORMS');
    const template = document.getElementById('inventory-empty-line');
    if (!lines || !addLine || !total || !template) return;

    const conversions = document.getElementById('inventory-unit-conversions');
    const factors = conversions ? JSON.parse(conversions.textContent) : {};
    const workflowData = document.getElementById('inventory-stock-actions');
    const workflow = workflowData ? JSON.parse(workflowData.textContent) : null;
    const transactionType = document.getElementById('id_kind');
    const actionHelp = document.querySelector('[data-stock-action-help]');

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
        const costField = row.querySelector('[data-stock-field="unit_cost"]');
        const costHelp = costField && !costField.hidden ? ' Enter cost per ' + base + '.' : '';
        if (!unit || unit === product.dataset.baseUnitId) {
            summary.textContent = 'Quantity is in ' + base + '.' + costHelp;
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
                + ' ' + base + '.' + costHelp
            : 'Each entry unit contains ' + Number(factor).toLocaleString(undefined, { maximumFractionDigits: 6 })
                + ' ' + base + '.' + costHelp;
    }

    function updateLine(row) {
        if (!workflow) return;
        const kind = transactionType.value;
        const product = row.querySelector('[name$="-product"]').selectedOptions[0];
        for (const section of row.querySelectorAll('[data-stock-field]')) {
            const name = section.dataset.stockField;
            const kinds = workflow.fields[name];
            if (!kinds && name !== 'batch') continue;
            const value = section.querySelector('select, input')?.value;
            const used = value && value !== 'USABLE' && (Number.isNaN(Number(value)) || Number(value) !== 0);
            const relevant = name === 'batch' ? product?.dataset.tracksBatches === 'yes' : kinds.includes(kind);
            // Keep existing entries and errors visible when someone changes the transaction type.
            section.hidden = !relevant && !used && !section.hasAttribute('data-field-error');
        }
        updateUnitSummary(row);
    }

    function updateAction() {
        if (actionHelp) {
            actionHelp.textContent = workflow.actions[transactionType.value]?.help
                || 'Choose the products, locations and quantities for this stock transaction.';
        }
        lines.querySelectorAll('fieldset').forEach(updateLine);
    }

    function selectLinkedProduct(row, linkedField) {
        const productId = linkedField.selectedOptions[0]?.dataset.productId;
        const product = row.querySelector('[name$="-product"]');
        if (productId && !product.value && [...product.options].some(option => option.value === productId)) {
            product.value = productId;
        }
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
        updateLine(row);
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
            message.textContent = 'Product selected.';
            input.setCustomValidity('');
            input.value = '';
            updateLine(row);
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
        const row = event.target.closest('fieldset');
        if (!row) return;
        if (event.target.matches('[name$="-po_item"], [name$="-invoice_item"]')) {
            selectLinkedProduct(row, event.target);
        }
        updateLine(row);
    });
    transactionType?.addEventListener('change', updateAction);
    updateAction();
})();
