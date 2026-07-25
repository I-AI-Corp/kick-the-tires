# Apple Canada Refurbished Mac mini Monitor

Checks [Apple Canada's refurbished Mac mini page](https://www.apple.com/ca/shop/refurbished/mac/mac-mini)
and texts you the details (model, specs, price) and a direct link for every
Mac mini it finds.

- **No dependencies** — pure Python 3.9+ standard library. No `pip install`,
  no virtualenv. If `python3` runs on your machine, this runs.
- **SMS via Twilio** — a free trial account works (trial messages carry a
  "Sent from your Twilio trial account" prefix and can only text your own
  verified number, which is exactly this use case).
- **Configurable frequency** — run it on any schedule you like via cron /
  launchd on your own machine, or via the included GitHub Actions workflow.

## How it works

Apple embeds the full refurbished product grid as JSON
(`window.REFURB_GRID_BOOTSTRAP`) in the page HTML. The script fetches the
page, parses that JSON, filters to Mac minis, and formats an SMS like:

```
Apple CA refurb Mac mini: 2 in stock

1) Mac mini Apple M4 Chip with 10-Core CPU and 10-Core GPU, Gigabit Ethernet (256GB, 2024) - $1,189.00
https://www.apple.com/ca/shop/product/fu9e3ll/a/...

2) Mac mini Apple M4 Chip with 10-Core CPU and 10-Core GPU, Gigabit Ethernet (512GB, 2024) - $1,569.00
https://www.apple.com/ca/shop/product/g1cf7ll/a/...

All listings: https://www.apple.com/ca/shop/refurbished/mac/mac-mini
```

## Setup

1. **Twilio**: create an account at <https://www.twilio.com>, get a phone
   number, and note your Account SID and Auth Token from the
   [console](https://console.twilio.com). On a trial account, also verify
   your own cell number as an allowed recipient.

2. **Configure**:

   ```sh
   cd mac-mini-monitor
   cp monitor.env.example monitor.env
   # edit monitor.env with your Twilio credentials and phone numbers
   ```

   `monitor.env` is gitignored so your credentials stay off GitHub.

3. **Test it** (prints the message without sending a text):

   ```sh
   python3 check_refurb_mac_mini.py --dry-run
   ```

   Then send yourself a real one:

   ```sh
   python3 check_refurb_mac_mini.py
   ```

## Options (set in `monitor.env` or as environment variables)

| Variable | Default | What it does |
| --- | --- | --- |
| `MAX_PRICE` | unset | Only report minis at or under this CAD price, e.g. `1200`. |
| `ONLY_NEW` | `false` | Only text about listings not seen on a previous run. **Turn this on for any frequent schedule**, otherwise you'll get the same text every run. |
| `NOTIFY_WHEN_NONE` | `false` | Text you even when nothing is in stock. |
| `STATE_FILE` | `seen_items.json` next to the script | Where previously-seen listings are remembered for `ONLY_NEW`. |

## Scheduling — pick your frequency

### Option A: cron (macOS / Linux)

`crontab -e`, then add **one** line — the schedule field is the frequency:

```cron
# every 30 minutes
*/30 * * * * /usr/bin/python3 /path/to/kick-the-tires/mac-mini-monitor/check_refurb_mac_mini.py >> $HOME/mac-mini-monitor.log 2>&1

# every hour, on the hour
0 * * * * /usr/bin/python3 /path/to/kick-the-tires/mac-mini-monitor/check_refurb_mac_mini.py >> $HOME/mac-mini-monitor.log 2>&1

# twice a day (9am and 6pm)
0 9,18 * * * /usr/bin/python3 /path/to/kick-the-tires/mac-mini-monitor/check_refurb_mac_mini.py >> $HOME/mac-mini-monitor.log 2>&1
```

Use [crontab.guru](https://crontab.guru) to build other schedules. With
anything more frequent than daily, set `ONLY_NEW=true` in `monitor.env`.

Note for macOS: cron jobs only run while the Mac is awake. For a laptop
that sleeps, prefer launchd with `StartInterval` (runs missed jobs on
wake) — or use Option B so it runs in the cloud regardless.

### Option B: GitHub Actions (runs in the cloud, machine can be off)

The repo includes [`.github/workflows/mac-mini-monitor.yml`](../.github/workflows/mac-mini-monitor.yml).

1. In the repo: **Settings → Secrets and variables → Actions**, add secrets
   `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`,
   `SMS_TO_NUMBER`. Optionally add repository *variables* `MAX_PRICE`,
   `ONLY_NEW`, `NOTIFY_WHEN_NONE`.
2. **Change the frequency** by editing the `cron:` line at the top of the
   workflow file (times are UTC; examples are in the file's comments).
3. Test it from the **Actions** tab with "Run workflow" (there's a dry-run
   checkbox).

GitHub scheduled runs are best-effort and can start several minutes late;
for anything time-critical, cron on your own machine is more punctual.

## Caveats

- The script scrapes Apple's page, and Apple can change its markup at any
  time. If that happens the script exits with a clear error
  (`Could not find REFURB_GRID_BOOTSTRAP...`) rather than texting garbage —
  check the log if texts stop arriving.
- Refurb inventory moves fast; a mini can sell out between the check and
  your tap on the link.
