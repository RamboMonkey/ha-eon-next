# E.ON Next for Home Assistant

An unofficial custom integration that signs in to your E.ON Next account and brings your smart meter data into Home Assistant. E.ON Next runs on the Kraken platform (the same one Octopus uses), and this integration talks to its API at `api.eonnext-kraken.energy`.

## What you get

For each electricity and gas meter:

| Sensor | What it shows |
|---|---|
| **Latest half-hour usage** | The most recent half-hour E.ON Next has published, with its start/end time as attributes |
| **Last full day usage** | Total for the most recent complete day |
| **Meter reading** | The latest register reading E.ON Next holds (all rates added together, e.g. Economy 7 day + night) |
| **Live power** (W) | Only appears if E.ON Next returns live readings for your meter through the API. Most accounts won't have this; see below |

For each account: **Balance** (£).

**Energy dashboard history:** half-hourly usage is added to Home Assistant's long-term statistics at the time it actually happened (up to 30 days back on first run). In **Settings → Dashboards → Energy**, add
`E.ON Next electricity <serial>` under *Electricity grid → Grid consumption*, and `E.ON Next gas <serial>` under *Gas consumption*.

## About "real-time"

E.ON Next publishes usage **in half-hour blocks, usually 1–2 days late**. The integration checks every 30 minutes and picks up new data as soon as it appears, but it can't make the data any newer than E.ON Next does.

For truly live data (watts, about every 10 seconds), you need a device that reads the meter's home network directly. The common choice in the UK is a **Hildebrand Glow display or Glow stick**, which can send readings to Home Assistant over MQTT. This integration and Glow work well together: use Glow for live power and E.ON Next for billing-grade history and balance.

## Install

**HACS:** HACS → ⋮ → *Custom repositories* → add `https://github.com/RamboMonkey/ha-eon-next` as type *Integration* → install → restart Home Assistant.

**Manual:** copy `custom_components/eon_next` into `config/custom_components/` and restart.

Then: **Settings → Devices & services → Add integration → E.ON Next**, and paste your API key (see below).

## Getting your API key

Since October 2026, E.ON Next signs customers in through Auth0, and its API no longer accepts an email and password. Instead the integration uses your account's **API key**, which starts with `sk_live_`. E.ON Next doesn't have a button for it, but you can get it from their website while signed in:

1. On a computer, sign in at **https://www.eonnext.com** and open your account page.
2. Open the browser's developer console: press **F12** (or **Ctrl+Shift+J** in Chrome/Edge, **Cmd+Option+J** on a Mac) and click the **Console** tab.
3. Open [`tools/get_eon_api_key.js`](tools/get_eon_api_key.js) in this repo, copy all of it, paste it into the console and press **Enter**.
   Chrome may ask you to type `allow pasting` first. That's a standard warning about pasting code; read the script first if you like, since it only talks to E.ON Next.
4. A box shows your key. Copy it and paste it into Home Assistant.

If you don't have a key yet, the script asks before creating one. E.ON Next allows **one key per account**, and creating a new one stops the old one working anywhere else it's used.

Keep the key private: anyone with it can read your account data.

If you set the integration up with an email and password before version 0.2.0, Home Assistant will ask for the key instead. Your sensors and history are kept.

## Options

*Settings → Devices & services → E.ON Next → Configure*

- **Check for new data every (minutes):** default 30, minimum 15.
- **Gas units:** most SMETS2 gas meters report in m³, but some SMETS1 meters report in kWh. If your daily gas figures look about 11 times too high, switch to kWh.
- **Add half-hourly history to the Energy dashboard:** on by default.

## Things to check after first setup

- **Balance sign:** Kraken reports a signed balance. Compare it with the E.ON Next app to confirm whether positive means credit or debt on your account.
- **Missing meters:** only active meters are added. Old meters you've had replaced won't show.
- If your API key stops working (for example, you created a new one), Home Assistant will ask you for the new key.

## Troubleshooting

Add this to `configuration.yaml` and restart to see what the API returns:

```yaml
logger:
  logs:
    custom_components.eon_next: debug
```

## Tests

```
pip install pytest-homeassistant-custom-component
pytest
```

## Disclaimer

This is not made or supported by E.ON Next. It uses the same API as their website, which could change without notice.
