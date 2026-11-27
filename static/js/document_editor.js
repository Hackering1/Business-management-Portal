(() => {
  const form = document.querySelector("[data-document-editor]");
  if (!form) return;

  const add = form.querySelector("#add-line-item");
  const container = form.querySelector("#line-items");
  const template = form.querySelector("#empty-line-form");
  const total = form.querySelector("#id_items-TOTAL_FORMS");
  const announcement = form.querySelector("[data-line-announcement]");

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
    total.value = String(index + 1);
    announcement.textContent = "Added item " + (index + 1);
    item.querySelector(".line-fields input:not([type=hidden])")?.focus();
  });
})();
