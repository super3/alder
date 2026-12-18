# Terminal dashboard style guide (general)

Full-screen ANSI terminal dashboards: dense but calm, everything readable at a glance, nothing decorative.
Draw the whole screen on a timer (cursor home, draw, clear the rest). Hide the cursor while running.
Single-key controls; `q` quits. Design for a fixed size (e.g. 128×40) and degrade gracefully when narrower.

## Layout
- Top bar: an untitled box with one line. Left side: `<name> MONITOR   <context · time>`, plus the 2–4
  headline figures (e.g. `CASH $48.2k  AR $12.9k  AP $7.4k`). Right side: `● all ok` in green, or
  `♦ N ALERTS  <short list>` in red.
- Below it, a grid of boxes, usually two columns. Boxes in the same row get stretched to equal height.
  Avoid blank rows at the bottom of a box: change the content or graph height so they come out level.
- One row per entity, with related boxes side by side: the entity's overview box on the left, its detail
  or actions box on the right (e.g. `ACCOUNT · Operating` beside `ACCOUNT · Operating · ACTIVITY`).
- Use one blank line to separate groups inside a box, and between text and a graph. Never put two blank
  lines in a row, and never a blank line between a bar and the text line directly under it.
- The last screen line is a dim key legend: `↑/↓ select  ←/→ change  / filter  q quit · refresh 2s`.

## Boxes
- Square corners `┌┐└┘`, with the title set into the top border one space in: `┌─ TITLE ─────┐`.
- Each kind of box has its own border color (e.g. summary cyan, money green, risk orange, lists magenta).
- Titles name the entity first and then the role: `CLIENT · Acme Corp`, `CLIENT · Acme Corp · INVOICES`.
  Short context can go in the title (`RECEIVABLES · 30 days`). Longer explanations belong in the title
  after a colon, not on an extra body line.
- Padding is one space inside the border on both sides. Every row (bars, text, graphs) ends at the same
  right column.

## Bars (nvtop style)
- `LABEL[|||||||||          value]`: a 4–5 character label, then the bar. Fill with thin `|` characters;
  leave the empty part blank. No block characters and no background colors.
- The value sits inside the bar, right-aligned against the closing `]`. Where the fill reaches it, the
  value takes the bar color; past the fill, it uses the normal value color.
- What goes inside the bar:
  - Utilization bars show only the percentage (`BUDGET[…72%]`).
  - Capacity bars show only used/total (`CREDIT[…$18.2k/$25.0k]`).
  - Threshold bars (e.g. overdue days) are scaled to the item's own real limit, not an arbitrary 100.
- Bar color: green normally, yellow at 80% or more, red at 95% or more. Margin-based warnings are fine
  too, e.g. yellow within 7 days of a due date, red within 2.
- Only use a bar for a quantity measured against a real limit. Other figures go on a single dense text
  line under the bars: `TERMS net30  OPEN 4  LAST PAID 12d  CURRENCY USD`.
- Leave out values the user doesn't act on. If a number never changes a decision, it goes.

## Graphs
- Line graph drawn with box characters (`─ │ ┌ ┐ └ ┘`), at most two series: the primary in cyan, the
  secondary in orange. The legend sits inside the graph, top-left.
- Left scale evenly spaced: five marks (`100 75 50 25 0`) need a plot height of 4k+1 rows, three marks
  (`100 50 0`) need 2k+1. Put spare rows elsewhere, never inside the graph.
- A time ruler runs along the bottom: `└30d───21d───14d───7d───0d`.

## Text rows and tables
- Grid rows: a 6-character label column, then three equal columns, so numbers line up down the box.
  The section name is the label on a section's first row only (orange bold); later rows leave it blank.
- Sibling sections use the same row structure, e.g. INCOME and EXPENSES:
  - now: `$4,210 today | last 2h ago | 37 entries`
  - trend: `avg 7d … | 30d … | 90d …`
  - period totals: `$/week | $/month | $/year`
- Extra detail goes in parentheses right after the main value: `$12.9k (14 invoices)`.
- Tables: bold header row; columns sized to their widest cell; numbers right-aligned and text left-aligned.
  Name an item the same way everywhere (e.g. `<name> <qualifier>`, qualifier dimmed).
- Status words: short, colored, used consistently, e.g. `● OPEN` / `● PAID` / `● OVERDUE`, or lowercase
  `idle` / `busy` / `off`. Don't mix styles for the same concept.
- Ages look like `27s ago`, `5m ago`, `3d ago`, colored green / yellow / red by how stale they are.
- Notes columns hold 1–2 word explanations of why something is flagged (`awaiting PO`, `disputed`,
  `weights promised`).

## Colors (256-color palette)
| Use | Code |
|---|---|
| Labels | cyan `38;5;44` |
| Values | light grey `38;5;252` |
| Dim and units | grey `38;5;242` |
| Names | magenta `38;5;170` |
| Money and good states | green `38;5;71` |
| Warning | orange/yellow `38;5;208` / `178` |
| Error | red `38;5;196` |
| Bar fill: OK / warn / hot | `34` / `178` / `160` |

- Units and secondary words are dim (`/day`, `ago`, `avg 7d`); the numbers carry the color.
- On a 16-color Linux console, map every 256-color code to the nearest VGA color. Otherwise the greys
  render black and disappear.
- Use only characters the target font has; fall back (e.g. `░ ▒ █` for `▁▂▃`) when it lacks them.

## Units and formatting
- One unit per quantity across all screens. Compact suffixes (`12.9k`, `1.2M`); binary sizes as `Gi`.
- Crowded lines use compact numbers: one decimal below 10, whole numbers from 10 up.
- Money: currency symbol on totals, no decimals above $1k unless precision matters.

## Interaction
- Selectors are a single row of options: `MODE  › AUTO (live state)  MANUAL  PAUSED  OFF`. The selected
  option is shown in reverse color, and `›` marks the selected row.
- ↑/↓ moves between rows, ←/→ changes the value. Show a spinner while the change is in progress.
  A change fires only after the selection has been still for 1 s.
- Toggling a filter or view keeps the cursor on the same item; if that item gets hidden, move to the
  nearest visible one.
- Alerts are real thresholds (the item's own limit), never a generic fixed number.

## Principles
- Consistency over cleverness: same label width, same right edge, same row shapes, same naming everywhere.
- Every value shown once. If it's inside a bar, don't repeat it next to the bar.
- Remove anything the user can't act on; add a brief explanation where something looks wrong.