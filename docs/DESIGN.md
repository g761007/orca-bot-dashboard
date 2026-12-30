# Design: warm desk

How the pages look and why. The pages themselves are the reference: every colour, size and time is in `static/tokens.css`, the components are in `static/style.css`, and there is no second copy for documentation.

This unofficial, read-only dashboard puts decisions first and stalled work second. The three-bar mark stands beside the full project name `orca-bot-dashboard`. This document uses the English names of the pages and labels; the other languages are in the table under [Languages](#languages).

## Colours, type and space

- The canvas (`--bg`) separates raised items (`--sheet`, `--lift`, `--r`) from quiet groups (`--subtle`).
- `--ink` is for titles, `--dim` for explanations, `--accent` for navigation, `--focus` for the keyboard focus.
- A status class such as `.st-waiting` sets `--tone` and `--bright`. `--tone` always comes with a label and an icon. `--bright` is for chart marks only, never for text.
- `--warning` is used sparingly: for a wait that is too long and for errors.
- System fonts, tabular numbers, a 4 px scale from `--s1` to `--s6`.
- Text reaches a contrast of at least 4.5:1 in both themes.

`light-dark()` keeps both themes of a colour in one line. The system decides which one is shown. The round button at the right end of the header changes to the other theme and shows where it leads: a moon to dark, a sun to light. A choice is stored under `dashboard.appearance` only while it differs from the system. This button and the one for the language stand side by side, in the header only, not in the item window.

## States

Hover lifts a card by 3 px and gives it an accent edge. Pressed is an inset shadow. Focus is a 3 px ring with a 2 px offset. Disabled is dashed and really disabled. A card moves in 150 ms, the theme icon turns in 180 ms, the item window opens in 200 ms. With reduced motion nothing moves. The one longer movement is a card that changes its column on the project board, see [Pages](#pages).

Links, buttons and labelled selects are the native ones. A select sits in a pill with a decorative icon; a chosen bot shows its face there.

## Order

Counters, the project board, the matrices and stacked groups use Needs you → Waiting → In progress → Planned → Closed, so what needs the owner comes first. Only the page of a single project follows the work itself: Planned → In progress → Waiting → Needs you → Closed. The matrices keep Done and Canceled apart. Canceled is never struck through.

## Words and times

- A face always has its name beside it, or as its label in a row of faces.
- Questions and reasons are shown as they were written.
- Minutes below one hour, whole hours below 24 hours, whole days after that. Exactly 24 hours is 1 day without a warning; the warning starts after that. A new note on the same status changes the reason, not the clock.
- All dates use the time zone of the computer.
- Labels may grow, and long identifiers wrap anywhere.

## Languages

The pages speak Traditional Chinese (Taiwan), English and Japanese. The languages of the browser decide, in their order: any kind of Chinese gets the Chinese pages, Japanese and English their own, and a browser with none of them gets English. The globe button opens a menu with every language in its own name. A choice is stored under `dashboard.language`; a stored value that is no language here counts as no choice. The page changes without a reload and keeps filters, unfolded parts, the open item, the place and the focus.

### Where the words are

`static/words/` has one file per language with all its words and date formats. `static/language.js` picks the language and fills in the values. No word stands in `index.html` or in another script. The server has no sentences for the pages either: it sends a code with values, and the page has a sentence for each code (`server.…`). `dashboard/messages.py` holds the same English sentences for the terminal, whose output is always English.

- A key names a place and a meaning (`wait.none_now`), not a word. The same meaning uses the same key everywhere.
- A sentence is whole and has places for its values: `"{from}–{to} of {n}"`. It is never put together from pieces, because the order differs between languages. Parts that stand side by side, such as "3 days · Acorn", may be joined.
- Where a number decides the form, English has `{"one": …, "other": …}`, chosen by `{n}`.
- `t()` gives text, `tHtml()` gives HTML in which the words and all values are escaped. Only HTML that this program made goes in unescaped, marked with `safeHtml()`. A word file never contains HTML.
- Numbers, dates and durations come from `Intl`. The server sends days as `2026-12-24` and moments in ms; moments are shown in the time zone of the server. Chinese has a space between a number and a word (24 日), Japanese has none (24日).

### How the words are written

Short and natural, as a product made in that language would say it, not word for word.

| English | 繁體中文 | 日本語 | |
|---|---|---|---|
| Overview, Team overview | 總覽、團隊工作總覽 | 概要、チームの作業状況 | page |
| Project board | 專案看板 | プロジェクトボード | page of all projects |
| Single project | 單一專案 | 個別プロジェクト | page of one project; its heading is the project's name |
| Item | 項目、工作 | 作業 | |
| Needs you | 待你處理 | 要対応 | status |
| Waiting | 等待中 | 待ち | status |
| In progress | 進行中 | 進行中 | status |
| Planned | 已規劃 | 予定 | status |
| Done | 已完成 | 完了 | status |
| Canceled | 已取消 | キャンセル | status |
| Closed (done or canceled) | 結案 | 終了 | |
| Open | 未結案 | 未終了 | |
| No project | 未分類 | 未分類 | group |
| Unknown | 未知 | 不明 | |
| Settings | 設定 | 設定 | page |
| View (what the pages show) | 檢視 | 表示 | settings |
| Group (of projects) | 群組 | グループ | settings; without one: No group, 未分類, 未分類 |
| Merge, Separate (projects) | 合併、拆開 | 統合、統合を解除 | settings |

- **English:** sentence case, American spelling, 24-hour times, “curly quotes”, no full stop after a label. A message of the server that is put into a sentence begins with a small letter and has no full stop.
- **繁體中文:** the words of Taiwan, full-width punctuation, 「」 for quotes, a space between Chinese and Latin letters or numbers.
- **日本語:** です・ます in full sentences, nouns for labels. Full-width punctuation, half-width numbers without a space.
- The three READMEs use the words of the pages.

### Texts from outside

Titles, notes, comments and names are never translated, and nobody says which language they are in. The same character can look different in Chinese and Japanese, so they do not simply take the language of the page:

- A text with kana has `lang="ja"`, because only Japanese uses kana.
- Any other text has `lang=""`, "not known". On the Chinese page it has the same fonts as the page. On the English and the Japanese page no Chinese or Japanese font is named for it, so the system picks one, in the order of the reader's own languages.

A few things inside these texts were written by this program: `[已遮蔽]` for a masked value and 擁有者 for the owner. They are stored in Chinese and shown in the language of the page. The line that counts the pictures of a comment is stored in Chinese, too, for older versions; the page shows the pictures instead. The group of items without a project is called 未分類 in the data and in addresses, whatever the page shows.

What picks a sentence, a question or a project out of these texts (`dashboard/text.py`, `dashboard/projects.py`) works for all three languages, whatever the page speaks.

### Adding a language

1. Copy `static/words/en.js` to `static/words/<tag>.js`. The tag is the one for `lang`, such as `fr` or `pt-BR`. Change the tag, `name` (in its own language), `locale`, `dates` and all words. For the forms that a number decides, use the names of `Intl.PluralRules`; `other` is always needed.
2. Load the file in `static/index.html`. The order there is the order in the menu, and decides between two languages that share their first part, such as `zh`. Add a line to `<noscript>`.
3. If the language needs fonts of its own, name them beside the others in `static/tokens.css`.
4. Run `make test`. It names every key that is missing, unknown or has other values. The test asks for the forms of English only; widen `test_forms_for_one_and_many` if the new language has others, and add the tag to `test_the_page_loads_every_language`.
5. Look at every page and state at 420, 900, 1440 and 1920 px in both themes, and check the sentence rules in `dashboard/text.py` for this language.

## Pages

**Overview.** Needs your decision shows up to five questions, Longest waits the three longest ones, and See all only when there are more. A block with nothing in it is one quiet line without a heading, and the other one takes the full width; the line speaks of now only after a good sync and a good load. Then one counter per status, the last seven days, undelivered messages with items that had no activity for 72 hours, the two matrices, the trend and the list. Only numbers above zero filter the list; zero is a quiet dash. The period changes new, completed and canceled items and the trend. Open counts always come from the last successful sync.

**Project board.** The headings stay on top. Projects are sorted by decisions, waits that are too long, open items and name, with No project last. A cell shows 3, 4, 3, 3 and 4 items before "N more", and the title of a closed item takes one line. From 801 to 1120 px the face, Canceled and the time move above the title; at 800 px and below everything is stacked. Four rows fit into 1440 × 900 with a normal amount of work. The page is at `/board`; its older address `/wall` leads there. In the code it is still called `wall` (`wall.js`, `/api/wall`), and `board` (`board.js`, `/api/board`) is one project.

The project board follows the work while somebody looks at it:

- **What waits for you** is one line at the top, and not there when nothing waits. It counts questions, not items; an item can hold several. Items that only have to be looked at are counted as items, and so is everything when the questions of one of them are not known. An item that went on without an answer and came back without a new question is one to look at. Beside a project the line is short, and read aloud it is the whole sentence. Orca has no address that opens an item from a browser, so the line says where to answer, and the titles open the item here. Nothing can be answered here.
- **The team** can be folded; the choice is stored under `dashboard.team`. Each bot has one state, the first that fits: Needs you, Working, Waiting, Idle, Asleep (no activity for more than 24 hours), Unknown. Twelve are shown before "N more", six on narrow windows.
- **A step** on a card in progress is a kind of work, such as Running a command. It comes from the name of the tool in use and never from a command, a file name or a chat. A card without such data has no such line.
- **A card that changes its column** slides there in 400 ms and is then marked for 3 seconds with a frame and "Just moved", without blinking and without moving anything else. This only happens when the page saw the change: not on the first load, after another filter, a failure, a full sync, another page, time in the background or sleep of the computer. When several cards change at once, or the card is not in sight at both ends, nothing slides and the headings say "N moved in" for 3 seconds. With reduced motion the card is there at once and still marked.
- **Today by the hour** counts the items that moved on, by bots and by the owner, each item once per hour and side. The hour that still counts says up to when. An hour after the last look at Orca is a gap.

The page asks the server for news every 10 seconds, only while it is visible. The server then reads from Orca which bots are at work. It reads the newest 20 items of each bot only when the files of Orca have a new time or a minute has passed. These answers hold texts of chats, so `dashboard/live.py` keeps bot names, numbers and its own codes, and stores nothing of it. When Orca cannot be read, the page says so and keeps the last data. A single item that cannot be read stops nothing: the log says so once, and it is read again later.

**Single project.** One project from plan to outcome. The title of a card opens the item; links to pull requests and other projects are separate. At 900 px and below the columns are stacked; a little above that the columns scroll sideways, not the page.

**Item.** A native dialog, up to 860 px or 92 % wide and 88 % high, that scrolls inside. It opens with the focus on its close button and closes with Escape, the buttons or a click beside it. The focus then returns to where it was. Not synced yet, No longer in Orca and (not filled in) are three different things.

Pictures stand below the text of their comment:

- **Small ones** in rows of five, three on a phone, cut from the top. Four are shown, then "+N". Only what is nearly in sight is loaded.
- **The large view** is a second dialog above the item window. Arrows and the arrow keys go round the pictures of the same comment. It shows the name and "2 of 5". Escape, the button or a click beside it closes only this view, and the focus returns to the small picture.
- **Animations** can flash, so they never start by themselves. The server sends only their first frame, marked GIF, APNG or WebP; the moving file is asked for when somebody presses Play. Every GIF has that button, also one with a single frame.
- **A picture that is gone,** too large to show or no picture says "No longer on this computer", with its name. A long name is cut in the middle and keeps its ending. There is never a broken image.
- **When the service or its database does not answer,** the picture is not called gone: its place says that it cannot be read right now, and a click tries again.
- On a phone the buttons of the large view are at least 44 × 44 px.
- The page asks with `/api/picture?item=…&comment=…&n=…` and never learns where a file is. `dashboard/pictures.py` says what is stored and which files are allowed. Whether an item can be seen is decided in one place for its texts and its pictures (`_item` in `dashboard/server.py`).
- When the text of a comment or a status note names a file in Orca's folder by its whole path, every page shows only the name of the file. The stored text keeps the path, and other paths stay as they are.
- Text inside a picture is not masked.

## Settings and what is hidden

A view shows some projects and hides all others. All shows everything and is always there. The pages other than the settings page never say which view is active or that something is hidden.

**Filtered first.** `dashboard/visible.py` is the only way from the database to a page: it merges the projects, then filters the items, and only the rest is counted and drawn. Every address with data is in a table in `dashboard/server.py`, and `tests/test_visible.py` asks all of them for what is hidden; an address that the test does not know makes it fail.

- An item is there only when every project it belongs to is recognised, in a chosen group and not hidden by itself. Items without a project, new projects and items that also belong to a hidden project are not there. The same goes for an item with a pull request or a GitHub address in a repository of a hidden project, or of one that nobody named.
- An item is also hidden when its whole title, or the label or address of any of its links, names a project that is not shown: by its name, an alias, an earlier name that the settings still know, or its repository. This decides only whether the item is seen; the project it is counted for stays the same, and All is not affected. See "Names in texts" below.
- What is hidden answers exactly like what does not exist.
- A bot is listed only when it has an item that is shown, and has a state only while its worker is busy with one. Undelivered messages name no project, so a view of your own has none. An error of Orca loses the number of the item and the name of the bot.
- An item that is hidden is no gap in a chart. An item that Orca removed before it was stored still is.
- An item is hidden, too, when its description, its done-means or the question that waits for the owner names such a project. A comment that does, in its text or in the name of a picture, is not there, and the picture is not either. A change of the status stays and looks as if it had no note; a new note on the same status is not there at all. No number and no time counts what is left out: the last activity, for one, is that of the newest event that is shown. Only the settings page says how many are left out. The author of a comment is still named.
- Without pictures, neither a title nor the reason of a wait keeps the place or the name of one. An item has no pictures, no number of them, no names and no places of files, and `/api/picture` answers as if there were none.
- The two signs of news of `/api/look` are mixed with a random value as soon as there are settings, so they tell nothing.
- When the settings change while an answer is made, it is made again.
- An open page keeps nothing of what may be hidden now. It empties itself at once and loads again, so an answer that is still on its way is never drawn. The settings page tells the other tabs of the same browser (`BroadcastChannel`, without any content). Any other page learns it from `X-Page-State`, a header of every answer with data that is there only with settings and is mixed like the signs of news: within 10 seconds on the project board and a minute elsewhere, while the page is seen. A page that the browser brings back loads again, too.
- The name in the address of a single project is no title before the server knows the project. With settings, the address of a project that is not there becomes that of the project board.
- The page sends a range of closed items only after the reader chose one. Until then the one of the view counts.

**Names in texts** (`dashboard/names.py`). In doubt a name counts, because what is missed here is seen by others:

- Upper and lower case, full-width letters and invisible characters make no difference. An address counts as it is and with its `%20` and the like written out.
- A name in Latin letters has to be a word of its own. `-`, `_`, a full stop, a digit and a new capital letter end a word: `Dragon` is in `dragon-ios`, `my_dragon`, `dragon2` and `DragonKit`, but not in `dragonfly`. A name that ends with a digit is not in one with more digits. Short names follow the same rule: `AI` is in `ai-tool`, not in `main`.
- The words of a name can be written together, or with spaces, `-`, `_`, full stops, `+`, `/`, `·` or `–` between them: `Star Quest` is also `star-quest`, `StarQuest`, `Star + Quest` and the folder `star/quest`. A name of one word is never found in pieces, and `C++` keeps its signs.
- The marks of Markdown between two words of a name make no difference (`**Star** Quest`). A name with a mark inside a word is not found.
- A Chinese name counts anywhere. A name in katakana is not in a longer run of katakana.
- A name does not count where it is only a part of a longer name that is shown: `orca` in `orca-bot-dashboard`. `+`, `/`, `·` and `–` can also stand between two projects, so in `Star + Quest` a hidden `Star` counts, also when `Star Quest` is shown.
- Folders above all work can be called like a project. The beginning of a path, the site and owner of an address and the owner of a repository say nothing when more than half of all links of that kind have it, in items of at least three projects. They say nothing in a description or a comment either.

**The settings page** (`/settings`) has files of its own, which the other pages do not load, and is the only one that asks for `/api/settings`.

- It opens with two closed sections. What is closed is not in the page at all, so neither a tip nor a screen reader tells a name or a number. The sections close again when the view is switched and when the page is opened or comes back.
- The check mark under “Switch view” is always the view that the server uses. A change is drawn when it is stored. When it is not, the page says so, keeps the old state and offers to try again or to discard it. After no answer at all it first asks the server what it has.
- The arrow keys only move the focus along the views; Space or Enter switches. With the usual behaviour of a radio group, passing All would show everything for a moment. It is marked up as a radio group in a toolbar, the pattern in which arrows do not choose.
- “Contents of the views” can change a view that is not in use. Moving projects to a group asks first when a view would show or hide others than before.
- Two checked projects can be merged. The page asks which one stays, and then says how many items it will have and, for every view, how many items, comments and notes it will show more or less. Separating asks in the same way. The server counts both times by the rules of the pages (`"try": true`), so what is said is what comes. What was merged into a project goes along when that one is merged, and stays in the other one when only the first is separated again; the question says so. It also says that the name of a merged project stays in full titles, links and comments.
- The list has the order of the project board. A row is moved by its handle, with a mouse, a long press or the keys (Space takes it, the arrows move it, Enter drops it, Escape puts it back), or with the menu at its end. While the list is searched or filtered, and while something is stored, nothing can be moved. When a move is not stored, the row is back where it was.
- “Restore automatic order” stands beside the words about dragging once there is an order of your own. It asks first, with the focus on Cancel, and clears only the order: groups, merged projects, what is hidden and the views stay.
- On a wide window all rows of the list share their columns, and the one with “Shown” and “Hidden” is as wide as its longest word in that language, so nothing moves when one changes. In a narrower window a row has two lines, and on a phone everything to press is at least 44 px high and wide.
- While there is no group, a line under “Switch view” says how to begin and opens “Manage projects”. The menu that chooses which view is edited has the word “Editing” before it, so nobody takes it for the switch.
- Deleting a group leaves its projects without one, so views of your own do not show them any more. The question says so.
- How many comments and notes a view leaves out stands there, in the open section, and nowhere else.
- When the settings became others meanwhile, the page loads them and says so. It never sends an old draft on a new state.

**The file** is `settings.json` beside `projects.ini`, readable only for its owner and not in Git. `projects.ini` stays yours; the page never writes it. A change is written to a new file (`settings.json.writing-…`) that then replaces the old one; what a killed program left of such files goes with the next change. The page sends back the state it started from (`base`, made of both files), and when one of them is another one by then, nothing is saved.

**In doubt nothing is shown.** When the file cannot be read, is not valid or names a view that does not exist, the pages say only that the data cannot be read; the settings page says why. The database remembers that there was a file (`settings_saved`, one row without any name), so a file that is gone counts as unreadable as well, not as All. Only when there never was one, everything is shown. An older version of the program does not know the file and shows everything.

**How a project is recognised.** It has an id in the file, together with every name and alias it had. When `projects.ini` and the file disagree:

- A project is the one in the file when that one's last name is still among its names and aliases. So give the old name as an alias when you change a name. A new name without the old one is a new project.
- A project that has names of two projects in the file is in doubt, and hidden, until you put it into a group. Exception: the two are merged on the settings page. Then it is the one that stays, whichever comes first in the file.
- An alias that you move to another project puts that project in doubt for the same reason.
- A name that is no longer in `projects.ini` still counts in titles, so a hidden project does not come back through items that name it beside another one. It is as visible as the project in the file that had it, as that one is called now, and a merged one goes with the one it is in. When several had it, or a repository that counts as a project has the same name, all of them have to be shown.
- Merging on the settings page comes after the aliases. The merged project takes the group, the place and the name of the one it is in; its own are kept for when it is separated. That a project was hidden by itself does not go along: merged into one that is shown, it is shown. The other pages know only the project it is in: they list no name of a merged project and answer to it as to one that does not exist. The titles of items stay as they were written.
- The first move stores the place of every project, also of those that are merged, hidden or gone. They keep it unseen, so a separated project is back where it was. A project that comes later stands at the end. Until the first move the project board sorts by itself, as before. The order says nothing on the other pages: they get the rows sorted, without a number.
- A project in doubt has no place; it is last in the list and cannot be moved.
- Saving something else decides nothing about a project in doubt.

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
- A counter shows two different things. The large number is a total: the items that have the status now, and for Closed the items closed in the chosen period (overview) or range (project board). The line is a flow: the items that entered the status, or were closed, on each of the seven days. The line does not add up to the number.
- The line counts each item once per day and status it entered; a new note on the same status is no entry. Closed goes by closing time and includes canceled items.
- The activity counts status changes and comments of bots, not of the owner. The table per bot uses the bands 0, 1, 2–3, 4–7 and 8 or more; the totals compare with the busiest day.
- The trend shows created and closed items per day, week (from Monday) or month.
- An item with an unknown time is on no day, least of all today.
- A day is unknown before the first item, after the last successful sync, while an item number is missing (Orca numbers items one after the other), and for status changes also where an item's earlier events are gone.
- A gap breaks the line; a day or month without data has a dash. With fewer than two known days there is no line, and a trend without any data says "Not enough data".
- Every chart has its dates and values as text: in its label, and as a table for the activity, the trend and the hours of today.

## If a page is added later

Use the navigation, the filter pills, the cards and the item window again. A timeline would group the same cards by local date, a page per bot the same cards by bot. A mode for screen sharing would have to replace titles, texts, labels and tooltips by item numbers before drawing, and leave the item window out.
