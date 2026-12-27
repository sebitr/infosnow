# Sensors

Each resort is one device. Sensors only exist for what the resort publishes.

## Turn on single lifts and slopes

They are off at first. Go to **Settings > Devices & services > InfoSnow**, open the
entities, filter by **Disabled**, select the ones you want and choose **Enable**.

A status is `open`, `in_preparation` or `closed`. Attributes such as the length, the type
or a remark are added when the resort gives them.

## Overview

| Sensor | Value | Attributes |
|---|---|---|
| Ski area open | On when a lift runs and a slope is open. Without a status for the slopes, a lift is enough | |
| Lifts open, Slopes open, and the same for connections, sledge runs, snowparks, cross-country tracks, trails and restaurants | Number open | `total`, `open_names`, `in_preparation_names`, `closed_names`, `by_type` |
| Open slope length | Kilometres | `total_km` |
| Operating hours | For example `08:30–16:15` | `opens`, `closes`, `details` |
| News | The start of the text | `text` |
| Report updated | When the resort last changed its report | |

Counts for car parks and other facilities are off at first.

To show the number of open red slopes:

```yaml
{{ state_attr('sensor.leysin_slopes_open', 'by_type')['Slope - red'].open }}
```

## Snow and weather

| Sensor | Value |
|---|---|
| *Place* snow height, *Place* fresh snow | cm |
| Last snowfall | Date |
| *Station* temperature, wind speed, wind direction | °C, km/h, degrees |
| Forecast today, tomorrow, day after tomorrow | `sunny`, `partly_cloudy`, `cloudy`, `overcast`, `fog`, `rain`, `snow`, `rain_and_snow` or `thunderstorm`. The attribute `description` has the words of the resort |

## Avalanches

| Sensor | Value |
|---|---|
| SLF avalanche danger | 1 to 5, from the official bulletin for the warning region |
| SLF new snow forecast | cm expected until the end of the bulletin, at the highest elevation it gives |
| Avalanche risk degree | 1 to 5, as entered by the resort. It can be out of date |

The warning region is preset where the resort links to it. Change it with **Configure** on
the InfoSnow entry. Clear the field to go without the bulletin.

## Outside Switzerland

These resorts come from [LiftRadar](https://liftradar.eu/), which reads most of them at
about 08:20, 09:40 and 13:40. The sensors check once an hour, but a lift that opens at 14:00
may only show up the next morning.

| Sensor | Difference |
|---|---|
| Lifts open, Slopes open, Open slope length | `by_type` has `gondola`, `chairlift` and so on, or `easy`, `intermediate`, `difficult` and `ski_route`. The length is unknown where LiftRadar only estimates it |
| Snow height on the mountain, Snow height in the valley, Fresh snow | For the whole resort, in cm. Some resorts add places |
| *Station* temperature | Where the resort gives it |
| Single lifts and slopes | Where the resort lists them. LiftRadar calls this part experimental. If it ends, the counts stay |
| Avalanche danger | 1 to 5, for the warning region of the resort. It has the same attributes as the SLF sensor |

There is no wind, forecast, news, opening hours or new snow forecast.

**Avalanche danger** comes from the official bulletin, checked every hour, in:

- Tyrol and Carinthia
- Piedmont, Aosta Valley, Lombardy (except Livigno), South Tyrol, Trentino, Veneto, Friuli
  Venezia Giulia and Marche
- Liechtenstein

Elsewhere it is the level that LiftRadar passes on, if it has one. A new bulletin then
arrives at about 19:10. The attribute `attribution` names the service. A bulletin for the
next day only replaces today's once it is valid. `above_elevation_m` is missing when the
level holds everywhere, or above the treeline.

LiftRadar decides the warning region, and there is nothing to configure.

## Languages

Everything is available in English, French and German. Names of sensors follow the
language of the system, under **Settings > System > General**. States and attributes follow
the language in your own profile. Names of lifts, slopes and places, and texts such as news
and remarks, stay as the resort writes them.

Automations always use the values shown in the tables above, in any language.
