# Alerts

Import a blueprint, then select **Create automation** and fill in the form. The morning
report, the closing, wind and avalanche alerts and the last lifts reminder also have an
**Only if** field, for example to stay quiet when you are away.

## Outside Switzerland

Values change about three times a day there, the first time between 08:20 and 09:30, Central
European Time.

| Alert | Outside Switzerland |
|---|---|
| Morning report, powder alert | Set the time to 09:30 or later. At the preset time you can get the values of the day before |
| Opening alert, closing alert | For lifts and slopes. Can be hours late |
| Avalanche alert | Works |
| Wind alert, last lifts reminder | Do not work, because the sensors they need only exist in Switzerland |

## Morning report

One message at 8:30 with the fresh snow, the avalanche danger, the open lifts and the
weather. [Choose a later time outside Switzerland](#outside-switzerland). You only get it
on days that matter:

- at least 10 cm of fresh snow
- avalanche danger of 3 or higher
- wind of 50 km/h or more
- less than half of the lifts open

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsebitr%2Finfosnow%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Finfosnow%2Fmorning_report.yaml"><img src="images/btn-blueprint.png" alt="Import the morning report blueprint" height="40"></a>

You can change each limit, turn a reason off, or get the report every day. All sensors are
optional. It runs from December to April, unless you choose other months. During an outage
it waits for up to 20 minutes.

## Powder alert

Checks the fresh snow at a set time, and tells you when there is enough. The message can
include the avalanche danger and the number of open lifts.

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsebitr%2Finfosnow%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Finfosnow%2Fpowder_alert.yaml"><img src="images/btn-blueprint.png" alt="Import the powder alert blueprint" height="40"></a>

[Choose a later time outside Switzerland](#outside-switzerland).

In Switzerland, you can also get the alert the evening before. Choose the **SLF new snow
forecast** sensor and a time after 17:00, when the new bulletin comes out.

## Opening alert

Tells you when a lift, slope or connection opens, also if that happens during an outage of
up to two hours. Turn on its sensor first if it is
[still off](sensors.md#turn-on-single-lifts-and-slopes).

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsebitr%2Finfosnow%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Finfosnow%2Fopening_alert.yaml"><img src="images/btn-blueprint.png" alt="Import the opening alert blueprint" height="40"></a>

## Closing alert

Tells you when a lift, slope or connection stops during the day, for example the link you
need to get home. Turn on its sensor first if it is
[still off](sensors.md#turn-on-single-lifts-and-slopes).

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsebitr%2Finfosnow%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Finfosnow%2Fclosing_alert.yaml"><img src="images/btn-blueprint.png" alt="Import the closing alert blueprint" height="40"></a>

Stops shorter than 15 minutes are ignored, and so is everything after 15:30, because
connections often close half an hour before the official end of the day. You can change
both.

## Wind alert

Tells you once a day at most when the wind gets strong, because lifts may close soon. Only
for Swiss resorts.

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsebitr%2Finfosnow%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Finfosnow%2Fwind_alert.yaml"><img src="images/btn-blueprint.png" alt="Import the wind alert blueprint" height="40"></a>

Look at the history of the station first. Some stations stop reporting and show the same
value for days.

## Avalanche alert

Tells you when the avalanche danger rises to level 3 or higher, or to another level you
choose. Use the **SLF avalanche danger** sensor in Switzerland, and **Avalanche danger** in
other countries. The alert does not replace the avalanche bulletin of the
[country you are in](https://www.avalanches.org/).

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsebitr%2Finfosnow%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Finfosnow%2Favalanche_alert.yaml"><img src="images/btn-blueprint.png" alt="Import the avalanche alert blueprint" height="40"></a>

After an outage you may get the same level twice, so that you never miss a rise.

## Last lifts reminder

Reminds you an hour before the ski area closes, and tells you whether the connections you
need are still open. Only for Swiss resorts.

<a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fsebitr%2Finfosnow%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Finfosnow%2Flast_lifts_reminder.yaml"><img src="images/btn-blueprint.png" alt="Import the last lifts reminder blueprint" height="40"></a>

## The notification

In **What to do**, add the action that notifies you, and use the texts that the
blueprint prepares:

```yaml
action: notify.mobile_app_your_phone
data:
  title: "{{ title }}"
  message: "{{ message }}"
```

A powder alert then reads: "22 cm of fresh snow. Avalanche danger 3 of 5. 18 of 33 lifts
open."
