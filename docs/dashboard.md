# Dashboard

These views use only cards that come with Home Assistant. The first is for a Swiss resort.
There is another for [resorts outside Switzerland](#outside-switzerland).

<p><img src="images/dashboard-dark.png" alt="The dashboard in dark mode" width="100%"></p>

1. Open a dashboard, select the pencil, then **+** to add a view.
2. Open the menu of the view editor and choose **Edit in YAML**.
3. Paste the text below, or the one for other countries. Replace `leysin` and the names of the places with your own.
   Set `max` to the number in the `total` attribute of your sensor.

```yaml
type: sections
title: Skiing
path: skiing
max_columns: 3
sections:
  - type: grid
    cards:
      - type: heading
        heading: Leysin
        icon: mdi:ski
        badges:
          - type: entity
            entity: sensor.leysin_operating_hours
      - type: tile
        entity: binary_sensor.leysin_ski_area_open
        name: Ski area
        color: green
      - type: tile
        entity: sensor.leysin_slf_avalanche_danger
        name: Avalanche danger
        color: orange
      - type: gauge
        entity: sensor.leysin_lifts_open
        name: Lifts open
        min: 0
        max: 27
        severity:
          red: 0
          yellow: 1
          green: 10
        grid_options:
          columns: 6
          rows: 3
      - type: gauge
        entity: sensor.leysin_slopes_open
        name: Slopes open
        min: 0
        max: 46
        severity:
          red: 0
          yellow: 1
          green: 15
        grid_options:
          columns: 6
          rows: 3
      - type: tile
        entity: sensor.leysin_trails_open
        name: Trails open
        color: brown
      - type: tile
        entity: sensor.leysin_snowparks_open
        name: Snowparks open
        color: purple
  - type: grid
    cards:
      - type: heading
        heading: Snow
        icon: mdi:snowflake
        badges:
          - type: entity
            entity: sensor.leysin_last_snowfall
      - type: tile
        entity: sensor.leysin_la_berneuse_snow_height
        name: La Berneuse
        color: blue
      - type: tile
        entity: sensor.leysin_la_berneuse_fresh_snow
        name: Fresh snow
        color: light-blue
      - type: tile
        entity: sensor.leysin_parchet_snow_height
        name: Parchet
        color: blue
      - type: tile
        entity: sensor.leysin_slf_new_snow_forecast
        name: Expected by SLF
        color: light-blue
      - type: heading
        heading: Weather
        icon: mdi:weather-partly-cloudy
      - type: tile
        entity: sensor.leysin_la_berneuse_temperature
        name: La Berneuse
        color: red
      - type: tile
        entity: sensor.leysin_la_berneuse_wind_speed
        name: Wind
        color: teal
      - type: tile
        entity: sensor.leysin_forecast_today
        name: Today
      - type: tile
        entity: sensor.leysin_forecast_tomorrow
        name: Tomorrow
```

## Outside Switzerland

Resorts in other countries have no opening hours, wind, forecast or SLF sensors, so they
need a shorter view. This one is for the Hintertux Glacier in Austria. Replace
`hintertuxer_gletscher` and `gefrorene_wand` with your own names, and remove the cards of
sensors that your resort does not have.

```yaml
type: sections
title: Skiing
path: skiing
max_columns: 3
sections:
  - type: grid
    cards:
      - type: heading
        heading: Hintertux
        icon: mdi:ski
      - type: tile
        entity: binary_sensor.hintertuxer_gletscher_ski_area_open
        name: Ski area
        color: green
      - type: tile
        entity: sensor.hintertuxer_gletscher_avalanche_danger
        name: Avalanche danger
        color: orange
      - type: gauge
        entity: sensor.hintertuxer_gletscher_lifts_open
        name: Lifts open
        min: 0
        max: 22
        severity:
          red: 0
          yellow: 1
          green: 8
        grid_options:
          columns: 6
          rows: 3
      - type: gauge
        entity: sensor.hintertuxer_gletscher_slopes_open
        name: Slopes open
        min: 0
        max: 32
        severity:
          red: 0
          yellow: 1
          green: 10
        grid_options:
          columns: 6
          rows: 3
      - type: tile
        entity: sensor.hintertuxer_gletscher_open_slope_length
        name: Open slopes
        color: blue
  - type: grid
    cards:
      - type: heading
        heading: Snow
        icon: mdi:snowflake
        badges:
          - type: entity
            entity: sensor.hintertuxer_gletscher_last_snowfall
      - type: tile
        entity: sensor.hintertuxer_gletscher_snow_height_on_the_mountain
        name: Mountain
        color: blue
      - type: tile
        entity: sensor.hintertuxer_gletscher_snow_height_in_the_valley
        name: Valley
        color: blue
      - type: tile
        entity: sensor.hintertuxer_gletscher_gefrorene_wand_temperature
        name: Gefrorene Wand
        color: red
```
