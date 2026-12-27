<p><img src="docs/images/banner.png" alt="InfoSnow: European ski resorts in Home Assistant" width="100%"></p>

See which lifts and slopes are open, how much snow there is and how high the avalanche
danger is, for ski resorts in 21 European countries. Verbier, Davos, Chamonix, Val Thorens,
Kitzbühel, Sölden, Cortina d'Ampezzo, Garmisch, Åre and more than 900 others are in the list.

<p><img src="docs/images/dashboard.png" alt="Home Assistant dashboard for Leysin in Switzerland with open lifts, open slopes, avalanche danger, snow and weather" width="100%"></p>

## Install

You need Home Assistant 2026.3 or later.

1. Open InfoSnow in the Marketplace, confirm that you want to add it and select **Install**.

   <a href="https://my.home-assistant.io/redirect/hacs_repository/?owner=sebitr&repository=infosnow&category=integration"><img src="docs/images/btn-marketplace.png" alt="Open in the Marketplace" height="40"></a>

2. Restart Home Assistant if it asks you to.
3. Choose the country, then the resort. Repeat this step for every resort you want.

   <a href="https://my.home-assistant.io/redirect/config_flow_start/?domain=infosnow"><img src="docs/images/btn-setup.png" alt="Set up a resort" height="40"></a>

If a button does not work, add `https://github.com/sebitr/infosnow` as a custom repository
in the Marketplace (HACS before Home Assistant 2026.11), with the type **Integration**.

## Where it works

| | Switzerland | 20 other countries |
|---|---|---|
| **Source** | [InfoSnow](https://www.infosnow.ch/) | [LiftRadar](https://liftradar.eu/) |
| **New values** | About once an hour | About three times a day |
| **Lifts, slopes and snow** | Yes | Yes |
| **Avalanche danger** | Official bulletin | [Official bulletin](docs/sensors.md#avalanche-danger-by-country) in Liechtenstein and parts of Austria and Italy, elsewhere the level that LiftRadar passes on, if it has one |
| **Temperature** | Yes | Some resorts |
| **Wind, forecast, opening hours and news** | Yes | No |
| **Connections, sledge runs, snowparks, tracks, trails and restaurants** | Yes | No |

The other countries are Andorra, Austria, Bosnia and Herzegovina, Bulgaria, Czechia,
Finland, France, Germany, Greece, Italy, Liechtenstein, Norway, Poland, Romania, Serbia,
Slovakia, Slovenia, Spain, Sweden and the United Kingdom.

## What you get

| Topic | Sensors |
|---|---|
| **Open today** | Whether the ski area is open, and how many lifts and slopes are. In Switzerland also connections, sledge runs, snowparks, tracks, trails and restaurants |
| **Snow** | Depth and fresh snow per place, date of the last snowfall |
| **Avalanches** | The danger level for the warning region of the resort. In Switzerland also the new snow that the [SLF](https://www.slf.ch/) expects, and the level the resort shows |
| **Weather** | Temperature per station. In Switzerland also wind, and a forecast for three days |
| **Practical** | Date of the last report. In Switzerland also today's hours and news from the resort |
| **Every lift and slope** | One status sensor each. They are off at first, because a large resort has hundreds |

What a resort shows depends on what it publishes. Everything is available in English,
French and German. [All sensors](docs/sensors.md)

## Alerts

Seven blueprints are included. One sends you a report on the mornings that matter. The
others tell you when there is enough fresh snow, when a lift, slope or connection opens or
stops, when the wind gets strong, when the avalanche danger rises, and when it is time for
the last lifts. The wind alert and the last lifts reminder only work in Switzerland.
[Set up an alert](docs/alerts.md)

## Wrong values are worse than none

<p><img src="docs/images/how-it-works.png" alt="A resort report is checked before it reaches your sensors. A damaged report is refused." width="100%"></p>

Every report has to be complete and intact. If it is not, the sensors become unavailable
until the next good one. LiftRadar publishes data files for this purpose. InfoSnow does not,
so its web pages are read, and each page also has to be about the right resort.
[Troubleshooting](docs/troubleshooting.md)

> [!WARNING]
> Do not base decisions off the marked slopes on a sensor. Read the full
> avalanche bulletin of the [country you are in](https://www.avalanches.org/) first. In
> Switzerland, that is the
> [SLF bulletin](https://www.slf.ch/en/avalanche-bulletin-and-snow-situation/).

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
