# Styling the Gantt chart page and the HTML export

This note is for developers who change the page that `python jira_smurf.py gantt` writes, or the
story table that `python jira_smurf.py html` writes. The chart itself comes from DHTMLX Gantt, and
its style sheet defines the font, sizes and colors as CSS variables, such as
`--dhx-gantt-font-size`. The rest of the page takes its look from those variables, so the toolbar,
the sections under the chart and the chart look like one page.

The shared part of the CSS is the constant `PAGE_CSS` in `jira_smurf.py`. Both pages include it:
`write_gantt_html` adds the rules of the chart page after it, and `write_html` adds the colors of
the statuses. The HTML export does not load the style sheet of DHTMLX, so each page variable also
has the value of the chart as a fallback. The export then has the same sizes and colors, but it
uses Helvetica or Arial when the Inter font of the chart is not installed on the computer.

## Use the variables, not your own values

The top of `PAGE_CSS` sets a short list of page variables from the variables of the chart. A
new rule uses these and does not type a size, weight or color of its own, because a value that is
only close to the one of the chart is what makes text look slightly off.

| Variable             | Use it for                                                               |
| -------------------- | ------------------------------------------------------------------------ |
| `--text-size`        | Normal text, buttons and fields: 14px, the text of the chart             |
| `--small-size`       | Notes, legends and small buttons: 12px                                   |
| `--heading-size`     | The titles of the sections: 16px                                         |
| `--badge-size`       | The text in badges, which fit in a row of the grid: 10px                 |
| `--regular-weight`   | Normal text                                                              |
| `--bold-weight`      | Bold text, such as epic rows and totals: 600, the bold of the chart      |
| `--text-color`       | Text                                                                     |
| `--muted-color`      | Grey text, such as notes and the dates in the header                     |
| `--done-color`       | Rows of done or removed stories                                          |
| `--border-color`     | Borders of buttons, fields, sections and cards                           |
| `--row-border`       | The line under a row, as under the rows of the chart                     |
| `--panel-background` | The title bar of a section and other light grey areas                    |
| `--hover-background` | A button under the mouse                                                 |
| `--accent`           | Active buttons, focused fields and links                                 |
| `--today-color`      | The line of the current moment, in the chart and in the workload section |
| `--radius`           | The corners of buttons and fields                                        |

The marks in the date header, such as the holiday flags and the initials of a member who is off,
fit in a line of 16px, so they keep small fixed sizes of their own. The colors of the bars, the
statuses and the lines in the charts are part of what they show, so they are not page variables.

## Use the shared classes

A new part of the page uses the classes that exist for its kind of element, so it looks like the
parts that are already there. Give an element its own class only for what is different about it.

- `.button` is a button, with `.active` while it is selected. `.button.small` is the small button in
  the header of the grid, such as Collapse all, and `.button.pill` is a round button, such as the
  name buttons. `.link-button` is a button that looks like a link, such as Show all.
- `.input` is a text, date or select field.
- `.badge` is a small label after the title of a row, with `.badge-blue`, `.badge-grey`,
  `.badge-green` or `.badge-orange` for its color.
- `.note` is grey small text, such as a help text, a key next to a title or the hours next to a name.
- `.section` is a part under the chart that opens and closes: a `<details>` element with a
  `<summary>` that has an `<h3>` title. Its content has the class `.section-body`, and `.padded` adds
  space around that content. A `.legend` in the title shows only while the section is open.
- `.section-rows` puts rows on the timeline of the chart, as the workload section does. It has a
  `.row-labels` column, as wide as the grid of the chart, with a `.row-label` per row, and a
  `.row-timeline` with a `.row-canvas` that the script fills and scrolls with the chart.
- `.legend` with `.legend-item` is a legend, in the title of a section or above a chart.
- `.chart-svg` is a chart drawn as scalable vector graphics. Its `.axis` text has the normal text
  size in grey, as the dates in the header of the Gantt chart.
  Draw such a chart at the size it is shown, one unit of its `viewBox` to one pixel, and do not
  stretch it to the width of its section. A stretched chart has larger text, lines and dots than
  the rest of the page.
- `.table` is a table with the header and the row lines of the grid of the chart, such as the table
  in the trend section and the table of the HTML export.

The comment at the top of `PAGE_CSS` lists the same variables and classes, so they can be
looked up while editing the CSS.
