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
| Ski area open | On when at least one lift runs | |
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
| Forecast today, tomorrow, day after tomorrow | In the words and the language of the resort |

## Avalanches

| Sensor | Value |
|---|---|
| SLF avalanche danger | 1 to 5, from the official bulletin for the warning region |
| SLF new snow forecast | cm expected until the end of the bulletin, at the highest elevation it gives |
| Avalanche risk degree | 1 to 5, as entered by the resort. It can be out of date |

The warning region is preset where the resort links to it. Change it with **Configure** on
the InfoSnow entry. Clear the field to go without the bulletin.
