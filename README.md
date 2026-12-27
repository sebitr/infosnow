<p><img src="docs/images/banner.png" alt="InfoSnow: Swiss ski resorts in Home Assistant" width="100%"></p>

See which lifts and slopes are open, how much snow there is and how high the avalanche
danger is, for Swiss ski resorts that report to [InfoSnow](https://www.infosnow.ch/).
Verbier, Nendaz, Leysin, Davos, Arosa and many more are in the list. Resorts in Austria,
France, Italy, Germany and 16 other countries come from [LiftRadar](https://liftradar.eu/).

<p><img src="docs/images/dashboard.png" alt="Home Assistant dashboard for Leysin with open lifts, open slopes, avalanche danger, snow and weather" width="100%"></p>

## Install

You need Home Assistant 2026.3 or later.

1. Open InfoSnow in the Marketplace, confirm that you want to add it and select **Install**.

   <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=sebitr&repository=infosnow&category=integration"><img src="docs/images/btn-marketplace.png" alt="Open in the Marketplace" height="40"></a>

2. Restart Home Assistant if it asks you to.
3. Add your resort. Repeat this step for every resort you want.

   <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=infosnow"><img src="docs/images/btn-setup.png" alt="Set up a resort" height="40"></a>

If a button does not work, add `https://github.com/sebitr/infosnow` as a custom repository
in the Marketplace (HACS before Home Assistant 2026.11), with the type **Integration**.

## What you get

| Topic | Sensors |
|---|---|
| **Open today** | Whether the ski area is open, and how many lifts, slopes, connections, sledge runs, snowparks, tracks, trails and restaurants are |
| **Snow** | Depth and fresh snow per place, date of the last snowfall |
| **Avalanches** | The official level from the [SLF](https://www.slf.ch/), the new snow it expects, and the level the resort shows |
| **Weather** | Temperature and wind per station, forecast for three days |
| **Practical** | Today's hours, news from the resort |
| **Every lift and slope** | One status sensor each. They are off at first, because a large resort has hundreds |

What a resort shows depends on what it publishes.
[Outside Switzerland](docs/sensors.md#outside-switzerland) there is less, and it changes
about three times a day. Everything is available in English,
French and German. [All sensors](docs/sensors.md)

## Alerts

Seven blueprints are included. One sends you a report on the mornings that matter. The
others tell you when there is enough fresh snow, when a lift, slope or connection opens or
stops, when the wind gets strong, when the avalanche danger rises, and when it is time for
the last lifts. [Set up an alert](docs/alerts.md)

## Wrong values are worse than none

<p><img src="docs/images/how-it-works.png" alt="An InfoSnow page is checked before it reaches your sensors. A damaged page is refused." width="100%"></p>

Outside Switzerland, the data comes from LiftRadar's public files. InfoSnow has no public
data feed, so there this integration reads its web pages. Every page has
to be complete, intact and about the right resort. If it is not, the sensors become
unavailable until the next good page. [Troubleshooting](docs/troubleshooting.md)

> [!WARNING]
> Do not base decisions off the marked slopes on a sensor. Read the full
> [avalanche bulletin](https://www.slf.ch/en/avalanche-bulletin-and-snow-situation/) first,
> or that of the [country you are in](https://www.avalanches.org/).

## More

- [Copy the dashboard above](docs/dashboard.md)
- [All sensors](docs/sensors.md)
- [Alerts](docs/alerts.md)
- [Troubleshooting](docs/troubleshooting.md)

This is a private project. It is not affiliated with InfoSnow, APG|SGA, LiftRadar, the SLF
or another avalanche service, any resort or Home Assistant. The code is under the
[MIT License](LICENSE). The licence does not cover the reports.

- **InfoSnow:** the reports belong to their publishers and have no open licence, so use them
  for yourself only.
- **[LiftRadar](https://liftradar.eu/):** [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
  Each sensor names the sources of its report in the attribute `attribution`.
- **Avalanche bulletins:** the SLF, the services on
  [avalanche.report](https://avalanche.report/more/open-data) and
  [AINEVA](https://bollettini.aineva.it/more/open-data). Outside Switzerland they are under
  CC BY 4.0. The sensor shows a summary, not the original: the highest level of the day.
