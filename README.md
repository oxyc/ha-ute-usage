# UTE Usage for Home Assistant

Shows your own electricity use hour by hour in Home Assistant's Energy dashboard, read from your account at
[UTE](https://www.ute.com.uy/), Uruguay's electricity company.

*En español: muestra tu consumo de luz hora por hora en el panel de Energía, con los datos de tu cuenta de UTE,
separado en punta, llano y valle. Necesita un medidor inteligente y tu contraseña de la app de UTE. La integración
está traducida.*

Works when UTE's app shows hourly bars under **Mi consumo**, which means that you have a smart meter.

## What you get

**Hourly usage** of the past year, and from then on every new hour, about a day late. Each hour is in one of three
bands:

| Band | Hours |
|---|---|
| punta | Your four peak hours, Monday to Friday except holidays |
| valle | 00:00–07:00, every day |
| llano | Everything else |

These are the bands of *triple horario*, but you get them on every tariff, so you can see what another one would mean:

- **Simple:** all three have the same price. *Punta* is 17:00–21:00, because UTE has no peak hours for you.
- **Doble horario:** *llano* and *valle* have the same price.

**Two sensors** for each account, with UTE's own numbers since the last bill:

| Entity | Shows |
|---|---|
| `sensor.ute_…_used_this_period` | kWh used |
| `sensor.ute_…_cost_this_period` | Cost in pesos |

## Install

Needs Home Assistant 2026.12 or newer.

1. In **Settings > Marketplace** (formerly HACS), choose **Add from link** and paste
   `https://github.com/oxyc/ha-ute-usage`. It asks you to connect a GitHub account.
2. Download **UTE Usage** and restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration**, choose **UTE Usage** and sign in with the user name and
   password you have for UTE's app. The user name is your cédula, or the RUT for a company, without dots or dashes. ID
   Uruguay doesn't work: if you use it for the app,
   [create a UTE password](https://identityserver.ute.com.uy/Account/Register) first.
4. Go to **Settings > Dashboards > Energy** and add all three **UTE … punta**, **llano** and **valle** as grid
   consumption.

## Good to know

- Home Assistant stores your UTE password unencrypted, like it does for most integrations. Anyone who can read its files
  or backups can read the password. It is only ever sent to UTE's own login address.
- UTE is slow, so it takes a few minutes until the past year shows up.
- Other people's accounts are left out unless UTE lets you see their usage.
- It signs in every 6 hours and only reads.
- UTE says that *punta* doesn't apply on holidays, but not which ones. This uses 1 January, 1 May, 18 July, 25 August
  and 25 December.
- If you choose other peak hours, older usage keeps the old ones.
- UTE doesn't document this data and can change or close it without notice.
- This project is not affiliated with UTE.

For power cuts in your area, see [UTE Outages](https://github.com/oxyc/ha-ute-outages).

## Development

```sh
uv run --python 3.14 --no-project --with pytest-homeassistant==2026.12.4 pytest
```

## Credits

Juan Reyes and contributors worked out how UTE's app gets its data, in
[ute-ha-uruguay](https://github.com/juanmreyesa/ute-ha-uruguay). The hourly usage was
[found by jvitali](https://github.com/juanmreyesa/ute-ha-uruguay/pull/3).
