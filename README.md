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

Then: **Settings → Devices & services → Add integration → E.ON Next**, and sign in with the email and password you use for the E.ON Next website or app.

## Options

*Settings → Devices & services → E.ON Next → Configure*

- **Check for new data every (minutes):** default 30, minimum 15.
- **Gas units:** most SMETS2 gas meters report in m³, but some SMETS1 meters report in kWh. If your daily gas figures look about 11 times too high, switch to kWh.
- **Add half-hourly history to the Energy dashboard:** on by default.

## Things to check after first setup

- **Balance sign:** Kraken reports a signed balance. Compare it with the E.ON Next app to confirm whether positive means credit or debt on your account.
- **Missing meters:** only active meters are added. Old meters you've had replaced won't show.
- If E.ON Next changes your password or locks the login, Home Assistant will ask you to sign in again.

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
