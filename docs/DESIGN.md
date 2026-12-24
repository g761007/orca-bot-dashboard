# Design: warm desk

How the pages look and why. The pages themselves are the reference: every colour, size and time is in `static/tokens.css`, the components are in `static/style.css`, and there is no second copy for documentation.

This unofficial, read-only dashboard puts decisions first and stalled work second. The three-bar mark stands beside the full project name `orca-bot-dashboard`. The pages are called 總覽 and 專案牆.

## Colours, type and space

- The canvas (`--bg`) separates raised items (`--sheet`, `--lift`, `--r`) from quiet groups (`--subtle`).
- `--ink` is for titles, `--dim` for explanations, `--accent` for navigation, `--focus` for the keyboard focus.
- A status class such as `.st-waiting` sets `--tone` and `--bright`. `--tone` always comes with a label and an icon. `--bright` is for chart marks only, never for text.
- `--warning` is used sparingly: for a wait that is too long and for errors.
- System fonts, tabular numbers, a 4 px scale from `--s1` to `--s6`.
- Text reaches a contrast of at least 4.5:1 in both themes.

`light-dark()` keeps both themes of a colour in one line. The system decides which one is shown. The one round button in the header changes to the other theme and shows where it leads: a moon to dark, a sun to light. A choice is stored under `dashboard.appearance` only while it differs from the system. The button is in the header only, not in the item window.

## States

Hover lifts a card by 3 px and gives it an accent edge. Pressed is an inset shadow. Focus is a 3 px ring with a 2 px offset. Disabled is dashed and really disabled. A card moves in 150 ms, the theme icon turns in 180 ms, the item window opens in 200 ms. With reduced motion nothing moves.

Links, buttons and labelled selects are the native ones. A select sits in a pill with a decorative icon; a chosen bot shows its face there.

## Order

Counters, the wall, the matrices and stacked groups use 待你處理 → 等待中 → 進行中 → 已規劃 → 結案, so what needs the owner comes first. Only the board follows the work itself: 已規劃 → 進行中 → 等待中 → 待你處理 → 結案. The matrices keep 已完成 and 已取消 apart. 已取消 is never struck through.

## Words and times

- A face always has its name beside it, or as its label in a row of faces.
- Questions and reasons are shown as they were written.
- Minutes below one hour, whole hours below 24 hours, whole days after that. Exactly 24 hours is 1 天 without a warning; the warning starts after that. A new note on the same status changes the reason, not the clock.
- All dates use the time zone of the computer.
- Labels may grow, and long identifiers wrap anywhere.

## Pages

**總覽.** 等你決定 shows up to five questions, 等待最久 the three longest waits, and 查看全部 only when there are more. A block with nothing in it is one quiet line without a heading, and the other one takes the full width; the line speaks of now only after a good sync and a good load. Then one counter per status, the last seven days, undelivered messages with items that had no activity for 72 hours, the two matrices, the trend and the list. Only numbers above zero filter the list; zero is a quiet dash. The period changes new, completed and canceled items and the trend. Open counts always come from the last successful sync.

**專案牆.** The headings stay on top. Projects are sorted by decisions, waits that are too long, open items and name, with 未分類 last. A cell shows 3, 4, 3, 3 and 4 items before 還有 N 件, and the title of a closed item takes one line. From 801 to 1120 px the face, 已取消 and the time move above the title; at 800 px and below everything is stacked. Four rows fit into 1440 × 900 with a normal amount of work.

**專案看板.** One project from plan to outcome. The title of a card opens the item; links to pull requests and other projects are separate. At 900 px and below the columns are stacked; a little above that only the board itself scrolls sideways.

**工作項目.** A native dialog, up to 860 px or 92 % wide and 88 % high, that scrolls inside. It opens with the focus on its close button and closes with Escape, the buttons or a click beside it. The focus then returns to where it was. 尚未同步內容, Orca 已不保留 and （未填寫） are three different things.

## Faces

A face is drawn from the bot's name, so any team works without pictures.

- Names are compared in NFC, sorted, and hashed (32-bit FNV-1a over the code points).
- The hash picks a first choice among 12 colours and 16 combinations of ears and eyes. A choice that is taken moves on to the next free one, colour and features separately, so 12 bots never share a colour. Larger teams use them again.
- A bot that joins while the page is open changes nobody's face.
- The owner's own picture replaces the face only after it has been decoded. The bot keeps its place in the colours.
- Names never become part of the drawing or of a file path. The page asks for a picture with `/api/avatar?name=<bot>`. The name is a query parameter, because a browser resolves names like `..` in a path before it sends them.

## Charts

A chart shows only what the database knows. **A gap is not a zero.**

- The seven days end with the date of the last successful sync.
- A counter shows two different things. The large number is a total: the items that have the status now, and for 結案 the items closed in the chosen period (總覽) or range (專案牆). The line is a flow: the items that entered the status, or were closed, on each of the seven days. The line does not add up to the number.
- The line counts each item once per day and status it entered; a new note on the same status is no entry. 結案 goes by closing time and includes canceled items.
- The activity counts status changes and comments of bots, not of the owner. The table per bot uses the bands 0, 1, 2–3, 4–7 and 8 or more; the totals compare with the busiest day.
- The trend shows created and closed items per day, week (from Monday) or month.
- An item with an unknown time is on no day, least of all today.
- A day is unknown before the first item, after the last successful sync, while an item number is missing (Orca numbers items one after the other), and for status changes also where an item's earlier events are gone.
- A gap breaks the line; a day or month without data has a dash. With fewer than two known days there is no line, and a trend without any data says 資料不足.
- Every chart has its dates and values as text: in its label, and as a table for the activity and the trend.

## If a page is added later

Use the navigation, the filter pills, the cards and the item window again. A timeline would group the same cards by local date, a page per bot the same cards by bot. A mode for screen sharing would have to replace titles, texts, labels and tooltips by item numbers before drawing, and leave the item window out.
