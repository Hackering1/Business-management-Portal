"use strict";

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-group-permissions]").forEach((picker) => {
    const tools = picker.querySelector("[data-permission-tools]");
    const search = picker.querySelector("[data-permission-search]");
    const selectedOnly = picker.querySelector("[data-permission-selected]");
    const count = picker.querySelector("[data-permission-count]");
    const empty = picker.querySelector("[data-permission-empty]");
    const sections = [...picker.querySelectorAll(".permission-section")].map((section) => ({
      section,
      options: [...section.querySelectorAll("[data-permission-option]")],
    }));
    let wasFiltering = true;

    const update = () => {
      const terms = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      const filtering = terms.length > 0 || selectedOnly.checked;
      let selected = 0;
      let visible = 0;

      sections.forEach(({ section, options }) => {
        const heading = section.querySelector("summary").textContent.toLowerCase();
        let shown = 0;
        options.forEach((option) => {
          const checked = option.querySelector("input").checked;
          const text = heading + " " + option.textContent.toLowerCase();
          const matches = terms.every((term) => text.includes(term)) && (!selectedOnly.checked || checked);
          selected += Number(checked);
          shown += Number(matches);
          option.hidden = !matches;
        });
        visible += shown;
        section.hidden = shown === 0;
        if (filtering) section.open = shown > 0;
        else if (wasFiltering) section.open = options.some((option) => option.querySelector("input").checked);
      });

      count.textContent = selected + (selected === 1 ? " permission selected" : " permissions selected");
      empty.hidden = visible > 0;
      wasFiltering = filtering;
    };

    search.addEventListener("input", update);
    picker.addEventListener("change", update);
    tools.hidden = false;
    update();
  });
});
