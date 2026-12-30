# Orca Bot Dashboard

**One local page that shows what all your [Orca](https://github.com/stablyai/orca) bots are working on.**

*Unofficial project; not made, endorsed by or affiliated with the Orca project.*

English · [日本語](README.ja.md) · [繁體中文](README.zh-TW.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/overview-dark.png">
  <img src="docs/screenshots/en/overview.png" alt="Overview: questions for you, the longest waits, one counter per status and the last seven days">
</picture>

It collects the work items of every Orca bot on your computer into one list and shows what waits for you, what has stalled, and what was finished. It only reads from Orca, and the data stays on your computer.

- The pages speak **English, Japanese and Traditional Chinese**. The language of your browser decides; the globe button at the top right changes it. The titles, notes and comments of your items are shown as they were written.
- Days, weeks, months and all times follow the **time zone of your computer**.
- **Light and dark**: the pages follow your system. The button beside the globe changes to the other theme.
- Tested with **Orca 1.4.321** on macOS. Other systems were not tested.

## Requirements

- macOS with Orca installed, including the `orca` command, and at least one bot
- Python 3.9 or later (tests pass on 3.9 and 3.14); nothing to install with pip
- `make`
- A current browser

## Install

```sh
git clone https://github.com/g761007/orca-bot-dashboard.git
cd orca-bot-dashboard
make start
```

Open the address it prints, normally <http://127.0.0.1:8770/>. The first sync reads every item and can take half a minute or more with a few hundred items; later ones read only what changed.

## Commands

| Command | What it does |
|---|---|
| `make start` | Syncs once, then serves the pages and prints the address |
| `make serve` | Serves without syncing first (opening a page still syncs) |
| `make sync` | Syncs once and exits; the exit code is not 0 when it failed |
| `make test` | Runs the unit tests, with invented data only |
| `make help` | Lists the commands and variables |

While it runs, it syncs every 15 minutes and whenever a page is opened. While the project board is open and visible, it also looks for changes every 10 seconds. Stop it with Ctrl+C.

## Settings

Pass them to `make`, for example `make start PORT=9000`.

| Variable | Default | Meaning |
|---|---|---|
| `PORT` | 8770 | Port. Without it, a free port is used when 8770 is taken |
| `DB` | `data/dashboard.sqlite3` | Database file. Without `make`, set `DASHBOARD_DB` instead |
| `ORCA_BIN` | found automatically | Path of the `orca` command. Looked for in `PATH`, then in Orca.app in `/Applications` and `~/Applications` |
| `PYTHON` | `python3` | Python to use |

Without `make`: `python3 -m dashboard start` (or `serve`, `sync`), with `--port` and `--db`.

The `orca` command is called without any `ORCA_*` environment variables, so it answers the same as in a plain terminal, no matter where you start the dashboard.

## Pages

An item is **Planned**, **In progress**, **Waiting**, **Needs you**, **Done** or **Canceled**. **Closed** means done or canceled. Items without a project are under **No project**.

### Overview, `/`

- **Needs your decision** shows the questions your bots asked you, longest waiting first. **Longest waits** shows the three items that wait longest, and for what.
- One counter per status shows how many items there are now. **Closed** is the exception: it counts the items closed in the chosen period. The line beside a number shows how many items entered that status, or were closed, on each of the last seven days.
- **Last 7 days** counts the status changes and comments of your bots per day, in total and per bot.
- Below are messages that were not delivered at the last sync, open items without any activity for 72 hours, items per project and per bot, and created and closed items over time.
- Open items always show the last successful sync. The **period** (day, week or month) only changes what was created, done and canceled, and the trend.
- Click a number to filter the list at the bottom. Click an item to read its description, definition of done, links, status history and comments with their pictures. `#item-<number>` in the address opens that item directly.
- The charts never guess: a day without complete data is a gap or a dash (—), not 0. That is the case before your first item, after the last successful sync, and where Orca had already removed something before the dashboard saw it.
- Text is shown with a safe subset of Markdown. HTML stays plain text, and only `http://` and `https://` addresses become links. When the text of a link looks like the address of another site, the real one is shown beside it.
- "Unknown" means the data is not enough to tell. Nothing is estimated.
- Work without an item is not counted.

### Project board, `/board`

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/en/wall-dark.png">
  <img src="docs/screenshots/en/wall.png" alt="Project board: the questions for you, the team, and one row per project with one column per status">
</picture>

- One row per project, one column per status. Projects with items that need you come first, until you put the projects into an order of your own on the settings page.
- A waiting item shows what it waits for, and a red ⚠ after more than 24 hours.
- Closed items show the last 7 days; you can choose 30 days or all.
- The coloured bar under a project name divides its open items by status.
- Projects without open items are at the bottom.
- Click a project name to open that project on its own page. Click an item to read it.

### Single project, `/project?name=<project>`

One project with a column per status. Cards that need you show the question; waiting cards show the reason; other open cards show the first sentence of the latest comment, or of the description. You can bookmark the address. The page is for reading only: cards cannot be moved, and nothing is written to Orca.

Card titles on the project board and on the page of a single project leave out the project name at the start and, in closing parentheses, some working terms such as "Draft PR" or "不合併" (do not merge). Most of these terms are Chinese. The full title is in the item window. The terms are in `_WORK` in `dashboard/text.py`.

### Settings, `/settings`

The gear at the top right of every page. A change is saved at once, and pages that are open load again.

- **Switch view:** **All** shows every project. Add views of your own, for example to show the pages to others, and switch between them with one click. The other pages never say which view is in use or that something is left out.
- **Contents of the views:** choose which groups a view shows, whether it shows the screenshots in comments, and whether the project board also lists projects that have only recently completed items.
- **Manage projects:** put projects into groups and hide single ones in a view. Merge two projects into one and separate them again; you see how many items each view gains or loses before you confirm. Drag a project by its handle, or use the keyboard or the menu, to change the order on the project board. Projects with open items still come first.

A view of your own shows an item only when all its projects are shown. Projects that are new or have no group are left out, and so is an item whose title, links, description, definition of done or open question names a project that is left out. A comment or status note that names one is left out alone. Messages that were not delivered name no project, so such a view never lists them.

All this is saved in `settings.json` beside `projects.ini`. The page never changes `projects.ini`. If you rename a project there, keep the old name as another name. Otherwise it counts as a new project.

### Bots

Any bot name works. Ten names come first in a fixed order; the others follow by name. Every bot gets a face drawn from its name, and up to 12 bots have 12 different colours.

To use your own pictures, put them into a folder `avatars/` beside `projects.ini`, with exactly the bot's name as the file name, and reload the page:

```text
avatars/Builder.png
avatars/小幫手.webp
```

- PNG, JPEG and WebP work (`.png`, `.jpg`, `.jpeg`, `.webp`), up to 2 MB each. They are shown round, so square pictures look best.
- A bot without a picture, or with one that cannot be read, keeps its drawn face. A name with a `/` cannot be a file name.
- Links and subfolders are ignored, and only pictures of bots that Orca knows are shown.
- `avatars/` is ignored by Git, so your pictures stay out of commits.

## Project mapping

Orca items have no project field. Without any setup, an item belongs to the repository of its pull request, and to "No project" when it has none.

To use your own names, copy the example and edit it:

```sh
cp projects.example.ini projects.ini
```

```ini
[projects]
Acorn = acorn-ios, acorn_web
Birch = birch-app
Cedar =
```

- The first line is `[projects]`; `[專案]` works too, but not both in one file. Left of `=` is the name to show; right of it are other names for the same project, separated by commas.
- The first match wins: a name before the first colon of the title, then a name anywhere in the title, then the repository of the pull request, then "No project".
- When one step finds two projects, the item appears in both. Totals count it once.
- Latin names ignore case and match whole words only: `Cedar` does not match `Cedarwood`, and `Birch` does not match `birch-app`. Chinese and Japanese names match anywhere in the title, because these languages have no spaces between words. Only a name in katakana has to be a whole word: `メモ` does not match `メモリ`.
- Save the file and reload the page. No restart or sync is needed, and older items change too.
- If the file has a mistake, a red message on the page names the line or the name. Until it is fixed, the project board and the pages of single projects stay empty and the overview puts everything under "No project".

`projects.ini` is ignored by Git, so your project names stay out of commits.

## Privacy

- **What is stored:** `data/dashboard.sqlite3` holds the bots' names, and for each item its title, description, definition of done, links, pull request references, status history with notes, and comments. For messages between bots it holds only sender, receiver, type and times, never the subject or the text. Of a picture in a comment it holds the file name, the size and where the file is inside Orca's folder. It also keeps the time and result of each sync.
- **Kept on purpose:** nothing is deleted from this file, so items and comments stay readable here after Orca has removed them.
- **Masked before storing:** home folder names in paths, UUIDs, Orca session and message ids, commit hashes and mail addresses. Also keys and passwords in the shapes below. When a new version knows more shapes, it masks what is already stored once more at its first start. It then writes the database file anew, so that the replaced text does not stay in unused parts of it. If that fails, for example because the disk is full or another program has the database open, the log says what to run by hand.
  - private key blocks (PEM), JWT, `Bearer …`, passwords in addresses such as `postgres://user:…@host`
  - keys of OpenAI, Anthropic, GitHub, GitLab, AWS, Google, Stripe, Slack, npm, PyPI, Hugging Face, Linear, Notion, SendGrid and Telegram, and Slack and Discord webhooks
  - named values that look like a secret, such as `password=…`, `secret: …`, `api_key = …`, `--password …` or `password is …`
- **Do not put keys or passwords into items all the same.** Masking works by pattern and misses, for example, a password without any digit. If one got into an item, replace it: deleting it in Orca does not delete it here. Project names, repository names and everything else in the text are stored as they are.
- **Pictures in comments are not masked.** Whatever can be read in a screenshot can be read here, too. The files stay in Orca's own folder (`~/Library/Application Support/orca/agent-session-attachments`) and are read from there each time, never copied or changed. A picture that Orca has deleted is gone here as well. Only PNG, JPEG, GIF and WebP up to 20 MB and 40 megapixels are shown, with no side longer than 20,000 pixels.
- **Where a picture is inside Orca's folder is stored unmasked,** because it is needed to find the file. It holds part of an Orca chat id. It is never sent to a page.
- **Your pictures:** files in `avatars/` are only read, never changed, copied or sent anywhere.
- **In the browser:** the page itself stores only your choice of a language, and of light or dark while it differs from your system. Your browser's history keeps the addresses and titles of the pages, and the address of a single project holds its name. If your browser syncs its history, that goes to your other devices too.
- **It stays on this computer:** the dashboard sends nothing over the network. It runs the local `orca` command with read commands only (`bot list`, `bot chats`, `bot item list`, `bot item show`, `orchestration inbox`), and the pages load nothing from other sites. Links to pull requests open GitHub when you click them.
- **Who can open it:** it listens on `127.0.0.1` only, so other computers cannot reach it. Other websites that you open cannot read the pages, start a sync in the background or show the dashboard inside themselves. There is no login: while it runs, every account on this computer can open the pages, with the pictures in comments. The database can only be read by your own account (file mode 0600), but it is not encrypted.
- **Settings:** `settings.json` holds the names of your projects, groups and views. Only your own account can read it (file mode 0600), and it is not encrypted.
- **How to delete it:** stop the dashboard and delete `settings.json` and the `data/` folder (or the file you chose with `DB`, together with the `-wal` and `-shm` files beside it). The next sync only brings back what Orca still has.

`data/`, `projects.ini`, `settings.json` and `avatars/` are ignored by Git.

### Showing it to others

A view of your own (saved in `settings.json`) leaves projects out of the pages. It is made for showing the pages to others and is no access control: every program and account on this computer can still read all names, and whoever sits in front of it can switch the view.

- Look at the main pages once yourself before you show them. Names are found by their spelling, so a nickname, a misspelt name or a name inside a picture is not noticed. The address of a repository in a comment is still shown, too, when no project is registered with that repository. A bot that commented on an item that is shown is still named there.
- After you switch the view, reload the pages in any other browser. Until then they can still show what they had.
- Do not merge a private project into one that you show to others. Its name stays in the full titles of items, in links to pull requests and in comments.
- Your browser may suggest addresses and titles of pages you opened before. Use a separate browser profile to show the pages.
- When you move to another computer or folder, copy `settings.json` together with `projects.ini` and `data/`. Without both, everything is shown.
- An older version of the program does not know the file and shows everything.

## Tests

```sh
make test
```

The unit tests use invented data and never call the real `orca` command. Seven more test pages run in a browser: open `tests/bots.test.html`, `tests/charts.test.html`, `tests/language.test.html`, `tests/markdown.test.html`, `tests/pages.test.html`, `tests/settings.test.html` and `tests/theme.test.html`; each shows `PASS` or `FAIL` in its title. Clicking through the pages is not covered by automatic tests.

How the pages are designed, which files hold the colours and the words, and how to add a language: [docs/DESIGN.md](docs/DESIGN.md).

## Troubleshooting

- **The orca command was not found:** start it with `make start ORCA_BIN=/path/to/orca`.
- **The last sync failed:** usually Orca is not running. The page keeps showing the last good data. Open Orca and reload the page, or run `make sync` to see the message.
- **There is a problem in projects.ini:** fix the line named in the message in the file yourself, save and reload. The settings page never changes this file. With a view of your own nothing is shown until then; switch to **All** to see the overview meanwhile.
- **The data cannot be read right now:** often `settings.json` is damaged or missing, or in a view of your own `projects.ini` has a mistake. The settings page says which. It can replace `settings.json`, but a mistake in `projects.ini` you have to fix in the file yourself, or you switch to **All**. Until then nothing is shown.
- **… could not be loaded:** the dashboard is not running, or it was updated but not restarted. Restart it and reload.
- **Project not found:** the project was renamed or removed in `projects.ini`. Open it again from the project board.
- **A bot does not show my picture:** the file name must be exactly the bot's name, with the same capital letters, and the file a real PNG, JPEG or WebP of at most 2 MB. Reload the page after adding it.
- **The port is taken:** choose another one with `make start PORT=<port>`.
- **Start over:** stop the dashboard, delete `data/`, and run `make sync`. What Orca has already removed does not come back.

## License

[MIT](LICENSE)
