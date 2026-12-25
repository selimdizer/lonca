// A picture shown more than once is in the file once.
for (const image of document.querySelectorAll("img[data-picture]")) {
  const first = document.getElementById(image.dataset.picture)
  if (first) image.src = first.src
}
// A click on a table heading sorts by that column. It only moves rows that are there: it never makes markup from text.
for (const table of document.querySelectorAll("table")) {
  const body = table.tBodies[0], heads = [...table.tHead.rows[0].cells]
  if (body.rows.length < 2) continue
  heads.forEach((head, column) => {
    const button = document.createElement("button")
    button.append(...head.childNodes)
    head.append(button)
    button.onclick = () => {
      const down = head.ariaSort === "ascending"
      for (const other of heads) other.removeAttribute("aria-sort")
      head.setAttribute("aria-sort", down ? "descending" : "ascending")
      const rows = [...body.rows].map(row => [row, (row.cells[column]?.textContent ?? "").trim()])
      // numbers when every cell is one, with the same unit; else text, with the numbers inside it in order
      const parts = rows.filter(([, text]) => text).map(([, text]) => /^([-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(\D*)$/.exec(text))
      const numbers = parts.every(part => part && part[2] === parts[0][2])
      const value = text => parseFloat(text.replaceAll(",", ""))
      const text = new Intl.Collator(undefined, { numeric: true })
      rows.sort(([, a], [, b]) => !a || !b ? !a - !b : (numbers ? value(a) - value(b) : text.compare(a, b)) * (down ? -1 : 1))
      body.append(...rows.map(([row]) => row))
    }
  })
}
