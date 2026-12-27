(() => {
  const form = document.querySelector("[data-document-editor]");
  if (!form) return;

  for (const party of form.querySelectorAll("[data-party-field]")) {
    const select = party.querySelector("select");
    const actions = party.querySelector("[data-party-actions]");
    const selectedFields = party.querySelector("[data-party-select]");
    const manualFields = party.querySelector("[data-party-manual]");
    if (manualFields && selectedFields) {
      const syncMode = () => {
        const manual = party.querySelector('input[name="party_entry"]:checked')?.value === "manual";
        manualFields.hidden = !manual;
        selectedFields.hidden = manual;
        for (const input of manualFields.querySelectorAll("input, textarea")) {
          input.disabled = !manual;
        }
      };
      for (const mode of party.querySelectorAll('input[name="party_entry"]')) {
        mode.addEventListener("change", syncMode);
      }
      syncMode();
    }
    if (!select || !actions) continue;
    const editLink = actions.querySelector("[data-party-edit]");
    const syncEditLink = () => {
      const url = select.selectedOptions[0]?.dataset.partyEditUrl;
      actions.hidden = !url;
      if (url) editLink.href = url;
      else editLink.removeAttribute("href");
    };
    select.addEventListener("change", syncEditLink);
    syncEditLink();
  }

  const add = form.querySelector("#add-line-item");
  const container = form.querySelector("#line-items");
  const template = form.querySelector("#empty-line-form");
  const total = form.querySelector("#id_items-TOTAL_FORMS");
  const announcement = form.querySelector("[data-line-announcement]");

  const branch = form.querySelector('[data-branch-sales="true"]');
  const branchStatus = form.querySelector("[data-branch-tax-status]");
  const nonGstBranch = () => branch?.selectedOptions[0]?.dataset.billingStatus === "UNREGISTERED";
  const syncBranchTax = () => {
    const nonGst = nonGstBranch();
    if (branchStatus) branchStatus.hidden = !nonGst;
    for (const rate of container.querySelectorAll('[name$="-gst_rate"]')) {
      if (nonGst) rate.value = "0";
      rate.readOnly = nonGst;
    }
  };
  branch?.addEventListener("change", syncBranchTax);
  syncBranchTax();

  form.addEventListener("change", (event) => {
    if (!event.target.matches("[data-inventory-product]")) return;
    const option = event.target.selectedOptions[0];
    if (!option || !option.value || !option.dataset.unit) return;
    const row=event.target.closest("[data-line-item]");
    for (const [field,value] of Object.entries({description:option.dataset.description,hsn_sac:option.dataset.hsn,unit:option.dataset.unit,gst_rate:option.dataset.gst,unit_price:option.dataset.price})) {
      const input=row.querySelector(`[name$="-${field}"]`);
      if(input && value !== undefined && value !== "") {input.value=field === "gst_rate" && nonGstBranch() ? "0" : value;input.dispatchEvent(new Event("input",{bubbles:true}));}
    }
  });
  add.addEventListener("click", () => {
    const index = Number(total.value);
    if (!Number.isSafeInteger(index) || index < 0) return;

    const fragment = template.content.cloneNode(true);
    const item = fragment.querySelector("[data-line-item]");
    for (const control of fragment.querySelectorAll("*")) {
      for (const attribute of control.attributes) {
        if (attribute.value.includes("__prefix__")) {
          control.setAttribute(attribute.name, attribute.value.replaceAll("__prefix__", String(index)));
        }
      }
    }
    for (const label of item.querySelectorAll("[data-line-number]")) {
      label.textContent = String(index + 1);
    }

    container.append(fragment);
    syncBranchTax();
    total.value = String(index + 1);
    announcement.textContent = "Added item " + (index + 1);
    item.querySelector(".line-fields input:not([type=hidden])")?.focus();
  });
})();
