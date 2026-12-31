// Filter and sort the table of the instruments. Without scripts the whole table is shown.
(function () {
  const table = document.querySelector("table.sortable");
  if (!table) return;
  const body = table.tBodies[0], form = document.getElementById("filter"), rows = Array.from(body.rows);

  function filter() {
    const text = form.text.value.trim().toLowerCase();
    let shown = 0;
    rows.forEach(function (row) {
      const ok = (!form.laser.value || row.dataset.laser === form.laser.value) &&
        (!form.state.value || row.dataset.state === form.state.value) &&
        row.textContent.toLowerCase().includes(text);
      row.hidden = !ok;
      shown += ok;
    });
    form.querySelector("output").textContent = shown + " of " + rows.length;
  }

  function value(row, column) {
    const cell = row.cells[column];
    return cell.dataset.sort || cell.textContent.trim();
  }

  function sort(head) {
    const down = head.getAttribute("aria-sort") === "ascending", column = head.cellIndex;
    table.querySelectorAll("th").forEach(function (th) { th.removeAttribute("aria-sort"); });
    head.setAttribute("aria-sort", down ? "descending" : "ascending");
    rows.sort(function (a, b) {
      const x = value(a, column), y = value(b, column);
      if (!x || !y) return (x ? 0 : 1) - (y ? 0 : 1);  // empty cells stay last
      const numbers = !isNaN(x) && !isNaN(y);
      return (down ? -1 : 1) * (numbers ? x - y : x.localeCompare(y));
    });
    rows.forEach(function (row) { body.appendChild(row); });
  }

  form.addEventListener("input", filter);
  form.addEventListener("submit", function (event) { event.preventDefault(); });
  table.querySelectorAll("th").forEach(function (head) {
    head.tabIndex = 0;
    head.addEventListener("click", function () { sort(head); });
    head.addEventListener("keydown", function (event) { if (event.key === "Enter") sort(head); });
  });
  filter();
})();
